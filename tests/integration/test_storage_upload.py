import boto3
import pytest
from moto import mock_aws

from app.config import get_settings
from app.services import upload_service
from app.services.errors import DomainError
from app.services.storage_service import LocalStorage, S3Storage, StorageError, get_storage


@pytest.fixture(params=["local", "s3"])
def storage(request, tmp_path, settings):
    if request.param == "local":
        yield LocalStorage(tmp_path / "s")
        return
    with mock_aws():
        settings(s3_bucket="balde-teste", s3_region="us-east-1", s3_access_key="x", s3_secret_key="y")
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="balde-teste")
        yield S3Storage(get_settings())


def test_contrato_do_armazenamento(storage):
    temp = storage.temp_dir / "x.part"
    temp.write_bytes(b"0123456789")
    storage.put_file(temp, "videos/x.mp4")
    assert not temp.exists() and storage.size("videos/x.mp4") == 10
    assert b"".join(storage.read("videos/x.mp4")) == b"0123456789"
    assert b"".join(storage.read("videos/x.mp4", 3, 4)) == b"3456"
    assert storage.health().ok
    storage.delete("videos/x.mp4")
    assert storage.size("videos/x.mp4") is None


def test_local_nao_sai_da_pasta(tmp_path):
    with pytest.raises(StorageError):
        LocalStorage(tmp_path).size("../fora")


def _temp(source):
    temp = upload_service.new_temp_path(get_storage())
    temp.write_bytes(source if isinstance(source, bytes) else source.read_bytes())
    return temp


@pytest.mark.parametrize("name,codec,mime", [("a.mp4", "libx264", "video/mp4"), ("a.mov", "libx264", "video/quicktime"),
                                             ("a.webm", "libvpx-vp9", "video/webm")])
def test_cadastro_extrai_metadados(db, make_video, name, codec, mime):
    temp = _temp(make_video(name, codec=codec))
    video = upload_service.register_upload(db, get_storage(), temp, name)
    assert (video.width, video.height, video.fps, video.mime_type) == (360, 640, 30, mime)
    assert video.validation_issues == [] and 0.9 < video.duration < 1.2
    assert get_storage().size(video.storage_path) == video.file_size and get_storage().size(video.thumbnail_path)
    assert not temp.exists()
    upload_service.delete_video(db, get_storage(), video.id)
    assert get_storage().size(video.storage_path) is None


def test_video_incompativel_e_cadastrado_com_aviso(db, make_video):
    video = upload_service.register_upload(db, get_storage(), _temp(make_video("lento.mp4", fps=10)), "lento.mp4")
    assert len(video.validation_issues) == 1


@pytest.mark.parametrize("content", [b"", b"<html>nao e video</html>"])
def test_arquivo_invalido_e_recusado_e_apagado(db, content):
    temp = _temp(content)
    with pytest.raises(DomainError):
        upload_service.register_upload(db, get_storage(), temp, "falso.mp4")
    assert not temp.exists()


def test_video_com_publicacao_nao_e_excluido(db, due_post, video):
    due_post()
    with pytest.raises(DomainError):
        upload_service.delete_video(db, get_storage(), video.id)
