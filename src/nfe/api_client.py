from __future__ import annotations

import atexit
import base64
import gzip
import json
import shutil
import tempfile
from pathlib import Path

import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12

from .models import NfseParams


DEFAULT_BASE_URLS = {
    "producao_restrita": "https://sefin.producaorestrita.nfse.gov.br/SefinNacional",
    "producao": "https://sefin.nfse.gov.br/SefinNacional",
}


class ApiClientError(Exception):
    """Erro de comunicacao com API NFS-e."""


def _extract_mutual_tls_files(
    pfx_path: str, password: str, chain_path: str | None = None
) -> tuple[str, str, str]:
    """Extrai certificado e chave do .pfx para arquivos que o requests possa ler.

    A chave sai em PKCS#8 sem criptografia, porque o requests precisa dela assim.
    Por isso os arquivos vao para um diretorio proprio criado com mkdtemp (0700) e
    nao soltos em /tmp, que e world-writable, e sao removidos no __exit__ do
    cliente e tambem no encerramento do processo, para nao deixar a chave privada
    do A1 em disco se algo falhar no meio do caminho.

    Devolve (caminho do certificado, caminho da chave, diretorio temporario).
    """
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

    temp_dir = tempfile.mkdtemp(prefix="nfe-mtls-")
    atexit.register(shutil.rmtree, temp_dir, ignore_errors=True)
    try:
        cert_file = Path(temp_dir) / "client-cert.pem"
        key_file = Path(temp_dir) / "client-key.pem"
        cert_file.write_bytes(cert_pem)
        key_file.write_bytes(key_pem)
        cert_file.chmod(0o600)
        key_file.chmod(0o600)
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise

    return str(cert_file), str(key_file), temp_dir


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
        self._temp_dir: str | None = None
        self.session = requests.Session()

    def __enter__(self) -> "NfseApiClient":
        cert_file, key_file, temp_dir = _extract_mutual_tls_files(
            self.params.certificate.path,
            self.params.certificate.password,
            self.params.certificate.chain_path,
        )
        self._cert_file = cert_file
        self._key_file = key_file
        self._temp_dir = temp_dir
        try:
            self.session.cert = (cert_file, key_file)
            self.session.verify = self.verify_tls
        except Exception:
            self._cleanup_temp_dir()
            raise
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.session.close()
        self._cleanup_temp_dir()

    def _cleanup_temp_dir(self) -> None:
        if self._temp_dir:
            shutil.rmtree(self._temp_dir, ignore_errors=True)
            self._temp_dir = None
        self._cert_file = None
        self._key_file = None

    def _request(self, method: str, path: str, **kwargs) -> dict:
        url = f"{self.base_url}{path}"
        last_exc: Exception | None = None
        attempts = self.retries + 1

        for _ in range(attempts):
            try:
                resp = self.session.request(method, url, timeout=self.timeout, **kwargs)
                return _normalize_response(resp)
            except requests.RequestException as exc:
                last_exc = exc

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
