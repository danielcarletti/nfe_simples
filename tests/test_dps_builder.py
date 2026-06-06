from nfe.dps_builder import build_dps_identifier, build_dps_xml
from nfe.models import (
    CertificateConfig,
    DpsData,
    Issuer,
    NfseParams,
    ServiceData,
    ServiceTaker,
)


def _params() -> NfseParams:
    return NfseParams(
        environment="producao_restrita",
        certificate=CertificateConfig(path="/tmp/cert.pfx", password="123"),
        issuer=Issuer(tax_id="12345678000199", name="Prestador", phone="27999999999"),
        service_taker=ServiceTaker(
            tax_id=None,
            name="Tomador Estrangeiro",
            is_foreign=True,
            country_code="US",
            city="San Francisco",
            street="Market Street",
            number="2261",
        ),
        service=ServiceData(
            description="Servico de teste",
            amount="100.00",
            nbs_code="115025000",
            national_service_code="010401",
        ),
        dps=DpsData(
            municipality_code="3550308",
            series="70000",
            number="7",
            issue_date="2026-05-24",
            competence_date="2026-05-24",
        ),
    )


def test_build_dps_identifier():
    value = build_dps_identifier(_params())
    assert value.startswith("35503082")
    assert len(value) == 42


def test_build_dps_xml_contains_expected_nodes():
    xml_bytes = build_dps_xml(_params())
    xml_text = xml_bytes.decode("utf-8")
    assert "<DPS" in xml_text
    assert "<infDPS Id=" in xml_text
    assert "<cNaoNIF>2</cNaoNIF>" in xml_text
    assert "<cPaisPrestacao>US</cPaisPrestacao>" in xml_text
    assert "<vServ>100.00</vServ>" in xml_text
