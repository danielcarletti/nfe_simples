from __future__ import annotations

from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.serialization import pkcs12
from lxml import etree
from signxml import SignatureConstructionMethod, XMLSigner, namespaces


class XmlSignatureError(Exception):
    """Erro durante assinatura XML."""


def _load_pfx(pfx_path: str, password: str) -> tuple[bytes, bytes]:
    pfx_bytes = Path(pfx_path).read_bytes()
    private_key, certificate, _additional = pkcs12.load_key_and_certificates(
        pfx_bytes, password.encode("utf-8")
    )
    if private_key is None or certificate is None:
        raise XmlSignatureError("Nao foi possivel extrair chave e certificado do PFX/P12")

    key_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    cert_pem = certificate.public_bytes(encoding=serialization.Encoding.PEM)
    return key_pem, cert_pem


def sign_dps_xml(xml_bytes: bytes, pfx_path: str, pfx_password: str) -> bytes:
    key_pem, cert_pem = _load_pfx(pfx_path, pfx_password)
    doc = etree.fromstring(xml_bytes)

    inf_dps = doc.xpath("//*[local-name()='infDPS']")
    inf_dps = inf_dps[0] if inf_dps else None
    if inf_dps is None:
        raise XmlSignatureError("XML de DPS sem no infDPS para assinatura")

    inf_id = inf_dps.get("Id")
    if not inf_id:
        raise XmlSignatureError("No infDPS sem atributo Id")

    signer = XMLSigner(
        method=SignatureConstructionMethod.enveloped,
        signature_algorithm="rsa-sha256",
        digest_algorithm="sha256",
        c14n_algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315",
    )
    # SEFIN espera XMLDSIG sem prefixo (xmlns default no elemento Signature).
    signer.namespaces = {None: namespaces.ds}
    signed_root = signer.sign(
        doc,
        key=key_pem,
        cert=cert_pem,
        reference_uri=f"#{inf_id}",
        always_add_key_value=False,
        inclusive_ns_prefixes=None,
    )
    return etree.tostring(signed_root, pretty_print=False, xml_declaration=True, encoding="utf-8")
