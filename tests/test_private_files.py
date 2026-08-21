import datetime
import os
import stat
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

from nfe.api_client import _extract_mutual_tls_files
from nfe.cli import PRIVATE_DIR_MODE, PRIVATE_FILE_MODE, _mkdir_private, _write_private

somente_posix = pytest.mark.skipif(os.name == "nt", reason="modos POSIX")

SENHA = "senha-de-teste"


@pytest.fixture
def pfx(tmp_path) -> str:
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "EMPRESA TESTE")])
    agora = datetime.datetime.now(datetime.timezone.utc)
    certificado = (
        x509.CertificateBuilder()
        .subject_name(nome)
        .issuer_name(nome)
        .public_key(chave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(agora - datetime.timedelta(days=1))
        .not_valid_after(agora + datetime.timedelta(days=365))
        .sign(chave, hashes.SHA256())
    )
    caminho = tmp_path / "certificado.pfx"
    caminho.write_bytes(
        pkcs12.serialize_key_and_certificates(
            b"teste",
            chave,
            certificado,
            None,
            serialization.BestAvailableEncryption(SENHA.encode()),
        )
    )
    return str(caminho)


def _modo(caminho) -> int:
    return stat.S_IMODE(os.stat(caminho).st_mode)


@somente_posix
def test_arquivos_mtls_ficam_em_diretorio_privado(pfx):
    cert, key, temp_dir = _extract_mutual_tls_files(pfx, SENHA)
    try:
        assert _modo(temp_dir) == 0o700
        assert _modo(cert) == 0o600
        assert _modo(key) == 0o600
        assert Path(cert).parent == Path(temp_dir)
        assert Path(key).parent == Path(temp_dir)
    finally:
        import shutil

        shutil.rmtree(temp_dir, ignore_errors=True)


def test_diretorio_temporario_some_ao_sair_do_contexto(pfx):
    from nfe.api_client import NfseApiClient
    from nfe.models import NfseParams

    params = NfseParams.model_validate(
        {
            "environment": "producao_restrita",
            "certificate": {"path": pfx, "password": SENHA},
            "issuer": {"tax_id": "12345678000199", "name": "Prestador"},
            "service_taker": {
                "tax_id": None,
                "name": "Tomador Estrangeiro",
                "is_foreign": True,
                "country_code": "US",
                "city": "San Francisco",
                "street": "Market Street",
                "number": "2261",
            },
            "service": {"description": "Servico", "amount": "10.00"},
            "dps": {
                "municipality_code": "3550308",
                "series": "70000",
                "number": "1",
                "issue_date": "2026-05-24",
                "competence_date": "2026-05-24",
            },
        }
    )

    with NfseApiClient(params) as cliente:
        temp_dir = cliente._temp_dir
        assert Path(temp_dir).is_dir()
        assert _modo(temp_dir) == 0o700

    assert not Path(temp_dir).exists()


def test_senha_errada_nao_deixa_diretorio_para_tras(pfx, tmp_path):
    antes = set(Path(os.environ.get("TMPDIR", "/tmp")).glob("nfe-mtls-*"))
    with pytest.raises(Exception):
        _extract_mutual_tls_files(pfx, "senha-errada")
    depois = set(Path(os.environ.get("TMPDIR", "/tmp")).glob("nfe-mtls-*"))
    assert depois == antes


@somente_posix
def test_saidas_do_cli_sao_privadas(tmp_path):
    destino = tmp_path / "results" / "2026-05-24_355030821234567800019910000000000000001"
    _mkdir_private(destino)
    arquivo = destino / "dps-assinada.xml"
    _write_private(arquivo, b"<DPS>CNPJ e dados do tomador</DPS>")

    assert _modo(destino) == PRIVATE_DIR_MODE
    assert _modo(destino.parent) == PRIVATE_DIR_MODE
    assert _modo(arquivo) == PRIVATE_FILE_MODE


@somente_posix
def test_diretorio_de_results_preexistente_e_corrigido(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    frouxo = tmp_path / "results"
    frouxo.mkdir(mode=0o755)
    assert _modo(frouxo) == 0o755

    _mkdir_private(frouxo)

    assert _modo(frouxo) == PRIVATE_DIR_MODE
