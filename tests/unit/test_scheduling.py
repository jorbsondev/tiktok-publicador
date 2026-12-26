from datetime import timedelta

import pytest

from app.database.models import ScheduledPost
from app.integrations.tiktok.creator_info import CreatorInfo
from app.schemas.scheduled_post import PostInput
from app.services import history_service, scheduling_service as sched, settings_service
from app.services.errors import DomainError
from app.utils.datetime_utils import to_local, utcnow

CREATOR = CreatorInfo("conta", "Conta", None, ["PUBLIC_TO_EVERYONE", "SELF_ONLY"], False, True, False, 300)


def form(video, delta=timedelta(hours=2), **kw):
    when = to_local(utcnow() + delta, "America/Bahia")
    return PostInput(**{**dict(video_id=video.id, title="T", caption="Oi #a @b", day=when.date(),
                               hour=when.time().replace(second=0, microsecond=0)), **kw})


def direct(video, **kw):
    return form(video, **{**dict(publishing_mode="DIRECT_POST", privacy_level="SELF_ONLY", consent=True), **kw})


def events(db, post):
    db.expire_all()
    return [entry.event for entry in db.get(ScheduledPost, post.id).logs]


def test_rascunho_sem_data_e_agendamento(db, video):
    post = sched.save_post(db, form(video, day=None), schedule=False)
    assert post.status == "DRAFT" and post.hashtags == ["#a"] and post.mentions == ["@b"]
    sched.save_post(db, form(video), schedule=True, post_id=post.id)
    assert post.status == "SCHEDULED" and "SCHEDULED" in events(db, post)


def test_agendar_no_passado_ou_sem_data_e_recusado(db, video):
    for data in (form(video, -timedelta(hours=1)), form(video, day=None)):
        with pytest.raises(DomainError):
            sched.save_post(db, data, schedule=True)


def test_edicao_registra_antes_e_depois(db, video):
    post = sched.save_post(db, form(video), schedule=True)
    sched.save_post(db, form(video, caption="Nova"), schedule=True, post_id=post.id)
    db.expire_all()
    change = next(e for e in post.logs if e.event == "EDITED").details["alteracoes"]
    assert change["caption"] == {"antes": "Oi #a @b", "depois": "Nova"}


def test_cancelamento_e_definitivo(db, video):
    post = sched.save_post(db, form(video), schedule=True)
    sched.cancel(db, post.id)
    with pytest.raises(DomainError):
        sched.save_post(db, form(video), schedule=True, post_id=post.id)


@pytest.mark.parametrize("status", ["READY", "PROCESSING", "PUBLISHING", "PUBLISHED", "UPLOADED_TO_INBOX"])
def test_nao_edita_nem_cancela_em_andamento_ou_concluida(db, video, due_post, status):
    post = due_post(status=status)
    with pytest.raises(DomainError):
        sched.save_post(db, form(video), schedule=True, post_id=post.id)
    db.rollback()
    with pytest.raises(DomainError):
        sched.cancel(db, post.id)


def test_direct_post_valido_guarda_escolhas_e_consentimento(db, video, account):
    post = sched.save_post(db, direct(video, allow_comment=True), True, CREATOR)
    assert (post.disable_comment, post.disable_duet, post.disable_stitch) == (False, True, True)
    assert post.consent_at and post.account_id == account.id


@pytest.mark.parametrize("change", [
    dict(privacy_level=None), dict(privacy_level="FOLLOWER_OF_CREATOR"), dict(allow_duet=True), dict(consent=False),
    dict(commercial_content_disclosure=True),
    dict(commercial_content_disclosure=True, brand_content=True)])
def test_direct_post_recusa_escolhas_invalidas(db, video, account, change):
    with pytest.raises(DomainError):
        sched.save_post(db, direct(video, **change), True, CREATOR)


def test_direct_post_exige_duracao_permitida_e_auditoria(db, video, account, settings):
    with pytest.raises(DomainError):
        sched.save_post(db, direct(video), True, CreatorInfo(privacy_level_options=["SELF_ONLY"], max_video_post_duration_sec=5))
    settings(tiktok_app_audited=False)
    with pytest.raises(DomainError):
        sched.save_post(db, direct(video, privacy_level="PUBLIC_TO_EVERYONE"), True, CREATOR)
    sched.save_post(db, direct(video), True, CREATOR)


def test_modos_da_api_respeitam_autorizacao(db, video, account, settings):
    draft = form(video, publishing_mode="DRAFT_UPLOAD", consent=True)
    assert sched.save_post(db, draft, True).status == "SCHEDULED"
    settings(tiktok_draft_upload_enabled=False)
    with pytest.raises(DomainError):
        sched.save_post(db, draft, True)
    settings(app_env="production", tiktok_app_audited=False)
    assert "auditoria" in settings_service.capability("DIRECT_POST", account).reason
    account.scopes = "user.info.basic"
    settings(app_env="test")
    assert "video.publish" in settings_service.capability("DIRECT_POST", account).reason


def test_editar_apaga_o_consentimento(db, video, account):
    post = sched.save_post(db, direct(video), True, CREATOR)
    sched.save_post(db, direct(video, caption="outra", consent=False), False, post_id=post.id)
    assert post.consent_at is None and post.status == "DRAFT"


def test_video_incompativel_so_no_modo_manual(db, video, account):
    video.validation_issues = ["Codec av1 não aceito."]
    db.commit()
    with pytest.raises(DomainError):
        sched.save_post(db, form(video, publishing_mode="DRAFT_UPLOAD", consent=True), True)
    assert sched.save_post(db, form(video), True).status == "SCHEDULED"


def test_repetir(db, video, account):
    when = to_local(utcnow() + timedelta(days=1), "America/Bahia")
    manual = sched.save_post(db, form(video), True)
    assert sched.repeat(db, manual.id, when.date(), when.time()).status == "SCHEDULED"
    post = sched.save_post(db, direct(video), True, CREATOR)
    copy = sched.repeat(db, post.id, when.date(), when.time())
    assert copy.status == "DRAFT" and copy.privacy_level is None and copy.consent_at is None


def test_reorganizar_troca_horarios(db, video):
    a = sched.save_post(db, form(video), True)
    b = sched.save_post(db, form(video, timedelta(hours=4)), True)
    first, second = a.scheduled_at, b.scheduled_at
    sched.swap_with_neighbor(db, b.id, "up")
    db.expire_all()
    assert (a.scheduled_at, b.scheduled_at) == (second, first)
    with pytest.raises(DomainError):
        sched.swap_with_neighbor(db, b.id, "up")


def test_resultado_desconhecido_bloqueia_ate_o_usuario_conferir(db, video, due_post):
    post = due_post(status="MANUAL_ACTION_REQUIRED", outcome_unknown=True)
    for operation in (lambda: sched.cancel(db, post.id), lambda: sched.retry(db, post.id),
                      lambda: sched.save_post(db, form(video), True, post_id=post.id)):
        with pytest.raises(DomainError):
            operation()
        db.rollback()
    assert sched.confirm_not_published(db, post.id).status == "DRAFT"


def test_conclusao_manual_nao_vira_publicado(db, due_post):
    post = due_post("MANUAL", status="MANUAL_ACTION_REQUIRED")
    assert history_service.alert_count(db) == 1
    sched.mark_manual_done(db, post.id)
    assert post.status == "MANUAL_ACTION_REQUIRED" and post.published_at is None
    assert history_service.alert_count(db) == 0
    board = history_service.dashboard(db)
    assert (board.published, board.queued) == (0, 0)


def test_historico_filtra(db, due_post):
    due_post(status="PUBLISHED", publish_id="p1")
    due_post("DRAFT_UPLOAD", status="UPLOADED_TO_INBOX")
    due_post("MANUAL", status="MANUAL_ACTION_REQUIRED")
    due_post(status="FAILED")
    tz, today = "America/Bahia", to_local(utcnow() - timedelta(minutes=1), "America/Bahia").date()
    count = lambda **kw: len(history_service.search(db, tz, **kw)[0])  # noqa: E731
    assert count() == 4 and count(group="direct") == 2 and count(group="drafts") == 1
    assert count(group="manual") == 1 and count(group="failures") == 1 and count(status="PUBLISHED") == 1
    assert count(start=today, end=today) == 4 and count(end=today - timedelta(days=1)) == 0


def test_preferencias(db):
    settings_service.save_preferences(db, "America/Sao_Paulo", 5)
    assert settings_service.get_timezone(db) == "America/Sao_Paulo" and settings_service.get_upload_limit_mb(db) == 5
    for bad in (("Marte/Base", 5), ("America/Bahia", 0), ("America/Bahia", 10**6)):
        with pytest.raises(DomainError):
            settings_service.save_preferences(db, *bad)
