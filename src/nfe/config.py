from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import (
    HTTPDefaultErrorHandler,
    HTTPErrorProcessor,
    HTTPHandler,
    HTTPRedirectHandler,
    HTTPSHandler,
    OpenerDirector,
)

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.serialization import Encoding, pkcs12, pkcs7
from cryptography.x509.oid import AuthorityInformationAccessOID, ExtensionOID

from pydantic import ValidationError

from .models import NfseParams


class ConfigError(Exception):
    """Erro de leitura/validacao de configuracao."""


def _load_dotenv(dotenv_path: Path) -> None:
    if not dotenv_path.exists():
        return

    for line in dotenv_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _parse_certificates_from_bytes(raw_bytes: bytes) -> list[x509.Certificate]:
    certs: list[x509.Certificate] = []

    for parser in (
        x509.load_der_x509_certificate,
        x509.load_pem_x509_certificate,
    ):
        try:
            certs.append(parser(raw_bytes))
            return certs
        except Exception:
            pass

    for parser in (
        pkcs7.load_der_pkcs7_certificates,
        pkcs7.load_pem_pkcs7_certificates,
    ):
        try:
            parsed = parser(raw_bytes)
            if parsed:
                certs.extend(parsed)
                return certs
        except Exception:
            pass

    return certs


_ALLOWED_AIA_SCHEMES = frozenset({"http", "https"})
_MAX_AIA_RESPONSE_BYTES = 1 << 20  # 1 MiB; cadeias reais tem alguns KB


class _SchemeCheckingRedirectHandler(HTTPRedirectHandler):
    """Nao segue redirecionamento para fora de http(s)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        if urlparse(newurl).scheme not in _ALLOWED_AIA_SCHEMES:
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _build_aia_opener() -> OpenerDirector:
    """Opener sem FileHandler e sem FTPHandler.

    O opener padrao do urllib entende file:// e ftp://. Aqui so http(s) existe,
    entao um esquema fora disso falha por ausencia de handler, e nao por
    depender de uma checagem que alguem possa remover depois.
    """
    opener = OpenerDirector()
    for handler in (
        HTTPHandler(),
        HTTPSHandler(),
        HTTPDefaultErrorHandler(),
        HTTPErrorProcessor(),
        _SchemeCheckingRedirectHandler(),
    ):
        opener.add_handler(handler)
    return opener


def _fetch_aia_certificates(url: str) -> list[x509.Certificate]:
    """Baixa certificados de uma URL de CA_ISSUERS declarada no certificado.

    A URL vem do proprio .pfx, que e entrada do usuario e nao do runtime, entao
    e tratada como nao confiavel: com o opener padrao, um certificado podia
    apontar para file:///etc/passwd ou para um host da rede interna e o emissor
    buscava. So http(s) passa, redirecionamento para outro esquema nao e
    seguido, e a resposta tem teto de tamanho.
    """
    if urlparse(url).scheme not in _ALLOWED_AIA_SCHEMES:
        return []

    with _build_aia_opener().open(url, timeout=10) as resp:
        downloaded = resp.read(_MAX_AIA_RESPONSE_BYTES + 1)

    if len(downloaded) > _MAX_AIA_RESPONSE_BYTES:
        return []

    return _parse_certificates_from_bytes(downloaded)


def _generate_chain_pem_from_pfx(cert_path: Path, password: str) -> Path | None:
    try:
        _key, certificate, additional = pkcs12.load_key_and_certificates(
            cert_path.read_bytes(), password.encode("utf-8")
        )
    except Exception:
        return None

    if certificate is None:
        return None

    chain: list[x509.Certificate] = list(additional or [])

    if not chain:
        try:
            aia = certificate.extensions.get_extension_for_oid(
                ExtensionOID.AUTHORITY_INFORMATION_ACCESS
            ).value
            urls = [
                desc.access_location.value
                for desc in aia
                if desc.access_method == AuthorityInformationAccessOID.CA_ISSUERS
            ]
        except Exception:
            urls = []

        for url in urls:
            try:
                chain.extend(_fetch_aia_certificates(url))
            except Exception:
                continue

    if not chain:
        return None

    unique: dict[str, x509.Certificate] = {}
    for cert in chain:
        fingerprint = cert.fingerprint(hashes.SHA256()).hex()
        unique[fingerprint] = cert

    pem_path = cert_path.with_suffix(".chain.pem")
    pem_content = b"\n".join(
        cert.public_bytes(encoding=Encoding.PEM) for cert in unique.values()
    )
    pem_path.write_bytes(pem_content + b"\n")
    return pem_path


def load_params(path: str | Path) -> NfseParams:
    params_path = Path(path)
    if not params_path.exists():
        raise ConfigError(f"Arquivo de parametros nao encontrado: {params_path}")

    try:
        raw = json.loads(params_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"JSON invalido em {params_path}: {exc}") from exc

    _load_dotenv(params_path.parent / ".env")

    cert_raw = raw.get("certificate", {})
    cert_password = cert_raw.get("password")
    if not cert_password:
        cert_password = os.getenv("CERT_PASSWORD") or os.getenv("NFE_CERT_PASSWORD")
        cert_raw["password"] = cert_password
        raw["certificate"] = cert_raw
    if not cert_password:
        raise ConfigError(
            "Senha do certificado ausente. Defina certificate.password no params.json "
            "ou CERT_PASSWORD no arquivo .env"
        )

    try:
        params = NfseParams.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(f"Falha na validacao do params.json: {exc}") from exc

    cert_path = Path(params.certificate.path)
    if not cert_path.is_absolute():
        cert_path = (params_path.parent / cert_path).resolve()

    if not cert_path.exists():
        raise ConfigError(f"Certificado nao encontrado: {cert_path}")

    params.certificate.path = str(cert_path)

    if params.certificate.chain_path:
        chain_path = Path(params.certificate.chain_path)
        if not chain_path.is_absolute():
            chain_path = (params_path.parent / chain_path).resolve()
        if not chain_path.exists():
            raise ConfigError(f"Cadeia do certificado nao encontrada: {chain_path}")
        params.certificate.chain_path = str(chain_path)
    else:
        generated_chain = _generate_chain_pem_from_pfx(cert_path, cert_password)
        if generated_chain is not None:
            params.certificate.chain_path = str(generated_chain.resolve())

    return params
