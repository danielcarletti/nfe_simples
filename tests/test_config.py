import json
import os

from nfe.config import _load_dotenv, load_params


def test_load_params_resolves_relative_certificate_path(tmp_path):
    cert_path = tmp_path / "certificado.pfx"
    cert_path.write_bytes(b"fake-pfx")

    params = {
        "environment": "producao_restrita",
        "certificate": {"path": "./certificado.pfx", "password": "123"},
        "issuer": {"tax_id": "12345678000199", "name": "Prestador", "phone": "27999999999"},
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
    params_path = tmp_path / "params.json"
    params_path.write_text(json.dumps(params), encoding="utf-8")

    loaded = load_params(params_path)
    assert loaded.certificate.path == str(cert_path.resolve())


def test_load_params_fills_blank_dps_dates_with_now(tmp_path):
    cert_path = tmp_path / "certificado.pfx"
    cert_path.write_bytes(b"fake-pfx")

    params = {
        "environment": "producao_restrita",
        "certificate": {"path": "./certificado.pfx", "password": "123"},
        "dps": {
            "number": "1",
            "series": "10000",
            "municipality_code": "3550308",
            "issue_date": "",
            "competence_date": "",
            "issue_datetime": "",
        },
        "issuer": {"tax_id": "12345678000199", "name": "Prestador", "phone": "27999999999"},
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
    }
    params_path = tmp_path / "params.json"
    params_path.write_text(json.dumps(params), encoding="utf-8")

    loaded = load_params(params_path)
    assert loaded.dps.issue_date is not None
    assert loaded.dps.competence_date is not None
    assert loaded.dps.issue_datetime is not None
    assert loaded.dps.issue_date == loaded.dps.competence_date
    assert loaded.dps.issue_date == loaded.dps.issue_datetime.date()


def test_load_params_preserves_manual_competence_date(tmp_path):
    cert_path = tmp_path / "certificado.pfx"
    cert_path.write_bytes(b"fake-pfx")

    params = {
        "environment": "producao_restrita",
        "certificate": {"path": "./certificado.pfx", "password": "123"},
        "dps": {
            "number": "2",
            "series": "10000",
            "municipality_code": "3550308",
            "issue_date": "2026-05-24",
            "competence_date": "2026-05-01",
            "issue_datetime": "",
        },
        "issuer": {"tax_id": "12345678000199", "name": "Prestador", "phone": "27999999999"},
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
    }
    params_path = tmp_path / "params.json"
    params_path.write_text(json.dumps(params), encoding="utf-8")

    loaded = load_params(params_path)
    assert loaded.dps.issue_date.isoformat() == "2026-05-24"
    assert loaded.dps.competence_date.isoformat() == "2026-05-01"


def test_load_dotenv_ignores_keys_outside_allowlist(tmp_path, monkeypatch):
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "CERT_PASSWORD=senha-do-certificado\n"
        "HTTPS_PROXY=http://proxy-do-atacante:9999\n"
        "REQUESTS_CA_BUNDLE=/tmp/ca-do-atacante.pem\n"
        "CURL_CA_BUNDLE=/tmp/ca-do-atacante.pem\n"
        "SSL_CERT_FILE=/tmp/ca-do-atacante.pem\n",
        encoding="utf-8",
    )
    for key in (
        "CERT_PASSWORD",
        "HTTPS_PROXY",
        "REQUESTS_CA_BUNDLE",
        "CURL_CA_BUNDLE",
        "SSL_CERT_FILE",
    ):
        monkeypatch.delenv(key, raising=False)

    _load_dotenv(dotenv)

    assert os.environ["CERT_PASSWORD"] == "senha-do-certificado"
    assert "HTTPS_PROXY" not in os.environ
    assert "REQUESTS_CA_BUNDLE" not in os.environ
    assert "CURL_CA_BUNDLE" not in os.environ
    assert "SSL_CERT_FILE" not in os.environ


def test_load_dotenv_accepts_both_password_keys(tmp_path, monkeypatch):
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "# comentario\n"
        "\n"
        "NFE_CERT_PASSWORD=senha-alternativa\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("NFE_CERT_PASSWORD", raising=False)

    _load_dotenv(dotenv)

    assert os.environ["NFE_CERT_PASSWORD"] == "senha-alternativa"


def test_load_dotenv_does_not_override_existing_environment(tmp_path, monkeypatch):
    dotenv = tmp_path / ".env"
    dotenv.write_text("CERT_PASSWORD=senha-do-arquivo\n", encoding="utf-8")
    monkeypatch.setenv("CERT_PASSWORD", "senha-do-ambiente")

    _load_dotenv(dotenv)

    assert os.environ["CERT_PASSWORD"] == "senha-do-ambiente"
