import json

import pytest
from pydantic import ValidationError

from nfe.api_client import NfseApiClient
from nfe.config import ConfigError, load_params
from nfe.models import NfseParams, RequestConfig


def _params(**overrides):
    base = {
        "environment": "producao",
        "certificate": {"path": "./certificado.pfx", "password": "123"},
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
        "request": {},
    }
    base.update(overrides)
    return base


def test_rejects_http_base_url_override():
    with pytest.raises(ValidationError, match="https://"):
        RequestConfig(api_base_url_override="http://api-qualquer.example/SefinNacional")


def test_rejects_base_url_override_without_host():
    with pytest.raises(ValidationError, match="host"):
        RequestConfig(api_base_url_override="https:///SefinNacional")


def test_accepts_https_base_url_override():
    config = RequestConfig(api_base_url_override="https://sefin.nfse.gov.br/SefinNacional")
    assert config.api_base_url_override == "https://sefin.nfse.gov.br/SefinNacional"


def test_rejects_disabled_tls_in_production():
    with pytest.raises(ValidationError, match="producao"):
        NfseParams.model_validate(_params(request={"verify_tls": False}))


def test_warns_on_disabled_tls_outside_production():
    params = _params(environment="producao_restrita", request={"verify_tls": False})
    with pytest.warns(UserWarning, match="verify_tls"):
        loaded = NfseParams.model_validate(params)
    assert loaded.request.verify_tls is False


def test_accepts_ca_bundle_path_in_production():
    loaded = NfseParams.model_validate(_params(request={"verify_tls": "./ca-bundle.pem"}))
    assert loaded.request.verify_tls == "./ca-bundle.pem"


def test_ca_bundle_path_is_resolved_relative_to_params(tmp_path):
    (tmp_path / "certificado.pfx").write_bytes(b"fake-pfx")
    bundle = tmp_path / "ca-bundle.pem"
    bundle.write_bytes(b"-----BEGIN CERTIFICATE-----\n")

    params_path = tmp_path / "params.json"
    params_path.write_text(
        json.dumps(_params(request={"verify_tls": "./ca-bundle.pem"})), encoding="utf-8"
    )

    loaded = load_params(params_path)
    assert loaded.request.verify_tls == str(bundle.resolve())


def test_missing_ca_bundle_is_reported(tmp_path):
    (tmp_path / "certificado.pfx").write_bytes(b"fake-pfx")
    params_path = tmp_path / "params.json"
    params_path.write_text(
        json.dumps(_params(request={"verify_tls": "./nao-existe.pem"})), encoding="utf-8"
    )

    with pytest.raises(ConfigError, match="Bundle de CA"):
        load_params(params_path)


def test_client_passes_ca_bundle_to_requests():
    loaded = NfseParams.model_validate(_params(request={"verify_tls": "/etc/ssl/ca.pem"}))
    assert NfseApiClient(loaded).verify_tls == "/etc/ssl/ca.pem"
