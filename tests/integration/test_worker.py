"""Worker contra PostgreSQL real e TikTok simulado, incluindo as falhas pedidas na especificação."""
import threading
from datetime import timedelta

import httpx
import pytest
from sqlalchemy.exc import IntegrityError

from app.database.models import ScheduledPost, TikTokAccount
from app.integrations.tiktok import transfer
from app.scheduler.recovery import recover_interrupted
from app.scheduler.tasks import run_cycle
from app.services import scheduling_service as sched
from app.services.publishing_service import LEASE
from app.services.settings_service import scheduler_state
from app.services.storage_service import get_storage
from app.utils.datetime_utils import utcnow
from tests.fake_tiktok import api_error, ok

PREFIX = "https://exemplo.test/media/"


def run(publisher, db, post, cycles=1):
    for _ in range(cycles):
        run_cycle(publisher)
    db.expire_all()
    return db.get(ScheduledPost, post.id)


def make_due(db, post, **fields):
    for key, value in fields.items():
        setattr(post, key, value)
    db.commit()


def names(post):
    return [entry.event for entry in post.logs]


def test_direct_post_so_vira_publicado_com_confirmacao(db, fake, publisher, due_post):
    fake.status = {"status": "PROCESSING_UPLOAD", "uploaded_bytes": 5000}
    post = run(publisher, db, due_post())
    assert post.status == "PUBLISHING" and post.publish_id and post.published_at is None
    assert fake.uploaded == b"v" * 5000
    body = fake.body("direct")
    assert body["post_info"]["title"] == "Olá #teste" and body["post_info"]["privacy_level"] == "SELF_ONLY"
    assert body["source_info"] == {"source": "FILE_UPLOAD", "video_size": 5000, "chunk_size": 5000, "total_chunk_count": 1}
    fake.status = {"status": "PUBLISH_COMPLETE", "publicaly_available_post_id": [7512345678901234567]}
    make_due(db, post, next_poll_at=utcnow())
    post = run(publisher, db, post)
    assert post.status == "PUBLISHED" and post.published_at and post.tiktok_post_ids == ["7512345678901234567"]
    run(publisher, db, post, 3)
    assert fake.count("direct") == 1


def test_creator_info_e_consultado_antes_do_envio(db, fake, publisher, due_post):
    run(publisher, db, due_post())
    routes = [r for r, _ in fake.calls]
    assert routes.index("creator") < routes.index("direct")


def test_rascunho_nunca_vira_publicado(db, fake, publisher, due_post):
    fake.status = {"status": "SEND_TO_USER_INBOX"}
    post = run(publisher, db, due_post("DRAFT_UPLOAD"), 2)
    assert post.status == "UPLOADED_TO_INBOX" and "post_info" not in fake.body("draft")
    fake.status = {"status": "PUBLISH_COMPLETE"}
    sched.request_status_check(db, post.id)
    post = run(publisher, db, post)
    assert post.status == "UPLOADED_TO_INBOX" and post.published_at is None and "DRAFT_POSTED_BY_USER" in names(post)


def test_banco_recusa_rascunho_publicado(db, due_post):
    post = due_post("DRAFT_UPLOAD")
    post.status = "PUBLISHED"
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_pull_from_url_envia_endereco_assinado(db, fake, publisher, due_post, settings):
    settings(tiktok_verified_url_prefix=PREFIX)
    post = run(publisher, db, due_post(), 2)
    source = fake.body("direct")["source_info"]
    assert source["source"] == "PULL_FROM_URL" and source["video_url"].startswith(PREFIX)
    assert post.status == "PUBLISHED" and fake.count("upload") == 0


def test_modo_manual_so_lembra(db, fake, publisher, due_post):
    post = run(publisher, db, due_post("MANUAL"))
    assert post.status == "MANUAL_ACTION_REQUIRED" and not post.outcome_unknown and fake.calls == []


def test_atraso_excessivo_pede_confirmacao(db, fake, publisher, due_post):
    post = run(publisher, db, due_post(scheduled_at=utcnow() - timedelta(days=3)))
    assert post.status == "MANUAL_ACTION_REQUIRED" and fake.count("direct") == 0


def test_conta_desconectada_ou_trocada(db, fake, publisher, due_post, account):
    first = due_post()
    account.connection_status = "DISCONNECTED"
    db.commit()
    assert run(publisher, db, first).status == "MANUAL_ACTION_REQUIRED"
    db.add(TikTokAccount(open_id="outra", scopes=account.scopes, connection_status="CONNECTED",
                         access_token_encrypted=account.access_token_encrypted,
                         refresh_token_encrypted=account.refresh_token_encrypted,
                         access_token_expires_at=account.access_token_expires_at,
                         refresh_token_expires_at=account.refresh_token_expires_at))
    db.commit()
    post = run(publisher, db, due_post())
    assert "confirmar novamente" in post.last_error and fake.calls == []


def test_token_vencido_e_renovado(db, fake, publisher, due_post, account):
    account.access_token_expires_at = utcnow() - timedelta(minutes=1)
    db.commit()
    assert run(publisher, db, due_post(), 2).status == "PUBLISHED"
    assert fake.count("token") == 1


def test_token_recusado_renova_uma_vez_e_segue(db, fake, publisher, due_post):
    fake.on("direct", api_error("access_token_invalid", 401))
    assert run(publisher, db, due_post(), 2).status == "PUBLISHED"
    assert fake.count("token") == 1 and fake.count("direct") == 2


def test_autorizacao_expirada_para_e_avisa(db, fake, publisher, due_post, account):
    account.access_token_expires_at = utcnow()
    db.commit()
    fake.on("token", httpx.Response(400, json={"error": "invalid_grant", "error_description": "x"}))
    post = run(publisher, db, due_post())
    db.refresh(account)
    assert post.status == "MANUAL_ACTION_REQUIRED" and account.connection_status == "EXPIRED"
    assert account.access_token_encrypted is None and fake.count("direct") == 0


def test_privacidade_indisponivel_na_hora(db, fake, publisher, due_post):
    fake.on("creator", ok({"privacy_level_options": ["PUBLIC_TO_EVERYONE"], "max_video_post_duration_sec": 300}))
    post = run(publisher, db, due_post())
    assert post.status == "MANUAL_ACTION_REQUIRED" and fake.count("direct") == 0


def test_interacao_desativada_na_conta_prevalece(db, fake, publisher, due_post):
    run(publisher, db, due_post(disable_duet=False, disable_stitch=False))
    info = fake.body("direct")["post_info"]
    assert info["disable_duet"] is True and info["disable_stitch"] is False


def test_queda_de_rede_antes_do_envio_repete_ate_o_limite(db, fake, publisher, due_post):
    fake.on("creator", *[httpx.ConnectError("x")] * 3)
    post = due_post()
    for _ in range(2):
        post = run(publisher, db, post)
        assert post.status == "RETRY_PENDING" and post.next_attempt_at > utcnow()
        make_due(db, post, next_attempt_at=utcnow())
    post = run(publisher, db, post)
    assert post.status == "FAILED" and post.retry_safe and fake.count("direct") == 0
    sched.retry(db, post.id)
    assert run(publisher, db, post, 2).status == "PUBLISHED"


def test_pull_sem_resposta_e_resultado_desconhecido(db, fake, publisher, due_post, settings):
    settings(tiktok_verified_url_prefix=PREFIX)
    fake.on("direct", httpx.ReadTimeout("x"))
    post = run(publisher, db, due_post(), 4)
    assert post.status == "MANUAL_ACTION_REQUIRED" and post.outcome_unknown and fake.count("direct") == 1


def test_pull_sem_conexao_pode_repetir(db, fake, publisher, due_post, settings):
    settings(tiktok_verified_url_prefix=PREFIX)
    fake.on("direct", httpx.ConnectError("x"))
    assert run(publisher, db, due_post()).status == "RETRY_PENDING"


def test_file_upload_sem_resposta_na_inicializacao_pode_repetir(db, fake, publisher, due_post):
    fake.on("direct", httpx.ReadTimeout("x"))
    assert run(publisher, db, due_post()).status == "RETRY_PENDING"


def test_limite_de_publicacao(db, fake, publisher, due_post):
    fake.on("creator", api_error("spam_risk_too_many_posts", 200))
    post = run(publisher, db, due_post(), 3)
    assert post.status == "FAILED" and post.retry_safe and fake.count("direct") == 0


def test_conta_banida_nao_repete(db, fake, publisher, due_post):
    fake.on("direct", api_error("spam_risk_user_banned_from_posting", 403))
    post = run(publisher, db, due_post(), 3)
    assert post.status == "FAILED" and not post.retry_safe and fake.count("direct") == 1


def test_falhas_de_processamento(db, fake, publisher, due_post):
    fake.status = {"status": "FAILED", "fail_reason": "frame_rate_check_failed"}
    post = run(publisher, db, due_post(), 2)
    assert post.status == "FAILED" and not post.retry_safe
    fake.status = {"status": "FAILED", "fail_reason": "internal"}
    assert run(publisher, db, due_post(), 2).status == "RETRY_PENDING"


def test_envio_interrompido_consulta_status_antes_de_repetir(db, fake, publisher, due_post):
    fake.on("upload", *[httpx.Response(500)] * transfer.RETRIES)
    fake.status = {"status": "PROCESSING_UPLOAD", "uploaded_bytes": 0}
    post = run(publisher, db, due_post())
    assert post.status == "PROCESSING" and post.publish_id
    post = run(publisher, db, post)
    assert post.status == "RETRY_PENDING" and fake.count("status") == 1 and fake.count("direct") == 1


def test_arquivo_grande_vai_em_blocos(fake, tiktok, monkeypatch):
    monkeypatch.setattr(transfer, "SINGLE_CHUNK_MAX", 100)
    monkeypatch.setattr(transfer, "CHUNK", 40)
    data = bytes(range(250)) + b"fim"
    fake.on("upload", httpx.ReadTimeout("x"), httpx.Response(416))  # a primeira parte chegou sem resposta
    transfer.upload_file(tiktok.client, "https://upload.test/v", len(data), "video/mp4",
                         lambda s, n: iter([data[s:s + n]]), sleep=lambda _: None)
    ranges = [r.headers["content-range"] for name, r in fake.calls if name == "upload"]
    assert ranges[2:] == ["bytes 40-79/253", "bytes 80-119/253", "bytes 120-159/253", "bytes 160-199/253", "bytes 200-252/253"]
    assert fake.uploaded == data[40:]


def test_consulta_de_status_com_erro_transitorio_e_definitivo(db, fake, publisher, due_post):
    fake.on("status", api_error("internal_error", 500), api_error("invalid_publish_id", 400))
    post = run(publisher, db, due_post(status="PUBLISHING", publish_id="p", next_poll_at=utcnow(), init_requested_at=utcnow()))
    assert post.status == "PUBLISHING" and post.next_poll_at > utcnow()
    make_due(db, post, next_poll_at=utcnow())
    post = run(publisher, db, post)
    assert post.status == "MANUAL_ACTION_REQUIRED" and post.outcome_unknown
    sched.request_status_check(db, post.id)  # nova consulta resolve sem publicar de novo
    post = run(publisher, db, post)
    assert post.status == "PUBLISHED" and not post.outcome_unknown and fake.count("direct") == 0


def test_processamento_sem_fim_vira_desconhecido(db, fake, publisher, due_post):
    fake.status = {"status": "PROCESSING_DOWNLOAD"}
    post = run(publisher, db, due_post(status="PUBLISHING", publish_id="p", next_poll_at=utcnow(),
                                      init_requested_at=utcnow() - timedelta(hours=25)))
    assert post.outcome_unknown


def test_arquivo_ausente(db, fake, publisher, due_post, video):
    get_storage().delete(video.storage_path)
    assert run(publisher, db, due_post()).status == "FAILED" and fake.calls == []


def test_reinicio_retoma_reserva_vencida(db, fake, publisher, due_post):
    post = due_post()
    assert publisher.claim_due()  # o worker "caiu" depois de reservar
    assert run(publisher, db, post).status == "READY"
    make_due(db, post, lease_until=utcnow() - timedelta(seconds=1))
    assert run(publisher, db, post, 2).status == "PUBLISHED" and fake.count("direct") == 1


@pytest.mark.parametrize("method,status,unknown", [("FILE_UPLOAD", "RETRY_PENDING", False),
                                                   ("PULL_FROM_URL", "MANUAL_ACTION_REQUIRED", True)])
def test_reinicio_durante_a_inicializacao(db, publisher, due_post, method, status, unknown):
    post = due_post(status="PROCESSING", transfer_method=method, lease_until=utcnow() - timedelta(seconds=1),
                    init_requested_at=utcnow() - LEASE, attempts=1)
    assert recover_interrupted(publisher) == 1
    db.expire_all()
    assert (post.status, post.outcome_unknown) == (status, unknown)


def test_quem_perde_a_concessao_nao_grava(db, fake, publisher, due_post):
    post = due_post()
    post_id, old = publisher.claim_due()
    make_due(db, post, lease_until=utcnow() - timedelta(seconds=1))
    publisher.claim_due()
    publisher.execute(post_id, old)
    db.expire_all()
    assert post.status == "READY" and fake.calls == []


def test_workers_concorrentes_nao_duplicam(db, fake, publisher, due_post):
    posts = [due_post() for _ in range(6)]
    barrier = threading.Barrier(4)

    def worker():
        barrier.wait()
        while claimed := publisher.claim_due():
            publisher.execute(*claimed)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    db.expire_all()
    assert fake.count("direct") == 6 and {p.attempts for p in posts} == {1}
    assert len({p.publish_id for p in posts}) == 6


def test_ciclo_registra_sinal_de_vida(db, publisher):
    assert not scheduler_state(db).running
    run_cycle(publisher)
    assert scheduler_state(db).running


def test_erro_inesperado_nao_derruba_o_ciclo(db, publisher, due_post, monkeypatch):
    due_post()
    monkeypatch.setattr(publisher, "_execute", lambda *_: 1 / 0)
    run_cycle(publisher)
    assert scheduler_state(db).error
