from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

from nfe.xml_signer import sign_dps_xml


def _create_test_pfx(path, password: str) -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "BR"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Teste NFS-e"),
            x509.NameAttribute(NameOID.COMMON_NAME, "teste.local"),
        ]
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.now(timezone.utc) - timedelta(days=1))
        .not_valid_after(datetime.now(timezone.utc) + timedelta(days=30))
        .sign(key, hashes.SHA256())
    )

    pfx_data = pkcs12.serialize_key_and_certificates(
        name=b"test-cert",
        key=key,
        cert=cert,
        cas=None,
        encryption_algorithm=serialization.BestAvailableEncryption(password.encode("utf-8")),
    )
    path.write_bytes(pfx_data)


def test_sign_dps_xml_adds_signature(tmp_path):
    pfx_path = tmp_path / "cert.pfx"
    _create_test_pfx(pfx_path, "123")

    xml = b"""<?xml version="1.0" encoding="utf-8"?>
<DPS versao="1.01" xmlns="http://www.sped.fazenda.gov.br/nfse">
  <infDPS Id="DPS123">
    <tpAmb>2</tpAmb>
  </infDPS>
</DPS>
"""
    signed = sign_dps_xml(xml, str(pfx_path), "123").decode("utf-8")
    assert "<ds:Signature" in signed or "<Signature" in signed
