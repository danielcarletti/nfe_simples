from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.request import urlopen

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.serialization import Encoding, pkcs12, pkcs7
from cryptography.x509.oid import AuthorityInformationAccessOID, ExtensionOID

from pydantic import ValidationError

from .models import NfseParams


class ConfigError(Exception):
    """Erro de leitura/validacao de configuracao."""


_ALLOWED_ENV_KEYS = frozenset({"CERT_PASSWORD", "NFE_CERT_PASSWORD"})


def _load_dotenv(dotenv_path: Path) -> None:
    """Importa do .env apenas as chaves de senha do certificado.

    O .env e lido do diretorio do params.json, que pode vir de terceiro (do
    contador, de um diretorio compartilhado, de um runner de CI). Importar
    qualquer chave permitiria injetar variaveis que o requests le em tempo de
    requisicao - HTTPS_PROXY, REQUESTS_CA_BUNDLE, CURL_CA_BUNDLE - e assim
    desviar ou interceptar o canal mTLS com a SEFIN mesmo com verify_tls: true.
    """
    if not dotenv_path.exists():
        return

    for line in dotenv_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        if key not in _ALLOWED_ENV_KEYS or key in os.environ:
            continue
        os.environ[key] = value.strip().strip('"').strip("'")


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
                with urlopen(url, timeout=10) as resp:  # nosec B310 - trusted CA endpoints from cert
                    downloaded = resp.read()
                chain.extend(_parse_certificates_from_bytes(downloaded))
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
