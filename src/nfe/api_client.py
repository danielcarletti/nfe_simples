from __future__ import annotations

import base64
import gzip
import json
import tempfile
import time
from pathlib import Path

import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12

from .models import NfseParams


# Metodos seguros de repetir: reexecutar nao cria nem altera recurso no servidor.
# POST /nfse fica de fora de proposito - ver _request.
IDEMPOTENT_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

RETRY_BACKOFF_SECONDS = 0.5


DEFAULT_BASE_URLS = {
    "producao_restrita": "https://sefin.producaorestrita.nfse.gov.br/SefinNacional",
    "producao": "https://sefin.nfse.gov.br/SefinNacional",
}


class ApiClientError(Exception):
    """Erro de comunicacao com API NFS-e."""


def _extract_mutual_tls_files(
    pfx_path: str, password: str, chain_path: str | None = None
) -> tuple[str, str]:
    pfx_bytes = Path(pfx_path).read_bytes()
    private_key, certificate, additional = pkcs12.load_key_and_certificates(
        pfx_bytes, password.encode("utf-8")
    )
    if private_key is None or certificate is None:
        raise ApiClientError("Nao foi possivel extrair chave/certificado para mTLS")

    key_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    cert_pem_parts: list[bytes] = [certificate.public_bytes(encoding=serialization.Encoding.PEM)]
    for ca_cert in additional or []:
        cert_pem_parts.append(ca_cert.public_bytes(encoding=serialization.Encoding.PEM))
    if chain_path:
        cert_pem_parts.append(Path(chain_path).read_bytes())
    cert_pem = b"\n".join(cert_pem_parts)

    cert_file = tempfile.NamedTemporaryFile(prefix="nfe-cert-", suffix=".pem", delete=False)
    key_file = tempfile.NamedTemporaryFile(prefix="nfe-key-", suffix=".pem", delete=False)
    cert_file.write(cert_pem)
    key_file.write(key_pem)
    cert_file.flush()
    key_file.flush()
    cert_file.close()
    key_file.close()
    return cert_file.name, key_file.name


def _normalize_response(resp: requests.Response) -> dict:
    content_type = resp.headers.get("content-type", "")
    payload: dict | str
    if "application/json" in content_type:
        try:
            payload = resp.json()
        except json.JSONDecodeError:
            payload = resp.text
    else:
        payload = resp.text

    return {
        "status_code": resp.status_code,
        "ok": resp.ok,
        "headers": dict(resp.headers),
        "payload": payload,
    }


class NfseApiClient:
    def __init__(self, params: NfseParams):
        self.params = params
        self.base_url = (
            params.request.api_base_url_override
            or DEFAULT_BASE_URLS.get(params.environment)
            or DEFAULT_BASE_URLS["producao_restrita"]
        ).rstrip("/")
        self.timeout = params.request.timeout_seconds
        self.verify_tls = params.request.verify_tls
        self.retries = params.request.retries

        self._cert_file: str | None = None
        self._key_file: str | None = None
        self.session = requests.Session()

    def __enter__(self) -> "NfseApiClient":
        cert_file, key_file = _extract_mutual_tls_files(
            self.params.certificate.path,
            self.params.certificate.password,
            self.params.certificate.chain_path,
        )
        self._cert_file = cert_file
        self._key_file = key_file
        self.session.cert = (cert_file, key_file)
        self.session.verify = self.verify_tls
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.session.close()
        for file_path in (self._cert_file, self._key_file):
            if file_path:
                Path(file_path).unlink(missing_ok=True)

    def _request(self, method: str, path: str, **kwargs) -> dict:
        """Executa a requisicao, repetindo apenas metodos idempotentes.

        Uma requests.RequestException nao distingue "nao chegou ao servidor" de
        "chegou, foi processada, e a resposta se perdeu na volta" - ReadTimeout e
        conexao encerrada cobrem os dois casos. Repetir um POST /nfse nessa
        situacao emite a mesma nota de novo, com numero de DPS ja consumido e
        cancelamento manual pela frente. Entao POST vai uma vez so.
        """
        url = f"{self.base_url}{path}"
        last_exc: Exception | None = None
        attempts = self.retries + 1 if method.upper() in IDEMPOTENT_METHODS else 1

        for attempt in range(attempts):
            try:
                resp = self.session.request(method, url, timeout=self.timeout, **kwargs)
                return _normalize_response(resp)
            except requests.RequestException as exc:
                last_exc = exc
                if attempt + 1 < attempts:
                    time.sleep(RETRY_BACKOFF_SECONDS * (2**attempt))

        raise ApiClientError(f"Falha de comunicacao em {method} {url}: {last_exc}") from last_exc

    def emit_nfse(self, signed_dps_xml: bytes) -> dict:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        dps_xml_gzip_b64 = base64.b64encode(gzip.compress(signed_dps_xml)).decode("ascii")
        payload = {"dpsXmlGZipB64": dps_xml_gzip_b64}
        return self._request("POST", "/nfse", json=payload, headers=headers)

    def get_by_dps_id(self, dps_id: str) -> dict:
        return self._request("GET", f"/dps/{dps_id}")

    def head_by_dps_id(self, dps_id: str) -> dict:
        return self._request("HEAD", f"/dps/{dps_id}")
