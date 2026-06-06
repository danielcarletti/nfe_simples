from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

from lxml import etree

from .models import NfseParams

NFSE_NS = "http://www.sped.fazenda.gov.br/nfse"


def format_decimal(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _qname(tag: str) -> str:
    return f"{{{NFSE_NS}}}{tag}"


def _issue_datetime_text(params: NfseParams) -> str:
    issue_dt = params.dps.issue_datetime
    if issue_dt is None:
        return f"{params.dps.issue_date.isoformat()}T00:00:00-03:00"
    return issue_dt.isoformat()


def build_dps_identifier(params: NfseParams) -> str:
    """
    Monta o identificador da DPS no formato de consulta /dps/{id}:
    codigoMunicipio(7) + tipoInscricao(1) + inscricaoFederal(14) + serie(5) + numero(15)
    """
    issuer_digits = params.issuer.tax_id
    tipo_inscricao = "2" if len(issuer_digits) == 14 else "1"
    inscricao_federal_14 = issuer_digits.zfill(14)
    serie_5 = params.dps.series.upper()[:5].rjust(5, "0")
    numero_15 = params.dps.number.zfill(15)
    return f"{params.dps.municipality_code}{tipo_inscricao}{inscricao_federal_14}{serie_5}{numero_15}"


def build_dps_xml(params: NfseParams) -> bytes:
    """
    Gera XML da DPS a partir do params.json.
    O leiaute pode evoluir; este builder concentra o mapeamento para facilitar ajuste.
    """
    dps_id = build_dps_identifier(params)
    root = etree.Element(_qname("DPS"), nsmap={None: NFSE_NS}, versao="1.01")
    inf = etree.SubElement(root, _qname("infDPS"), Id=f"DPS{dps_id}")

    tp_amb = "1" if params.environment == "producao" else "2"
    etree.SubElement(inf, _qname("tpAmb")).text = tp_amb
    etree.SubElement(inf, _qname("dhEmi")).text = _issue_datetime_text(params)
    etree.SubElement(inf, _qname("verAplic")).text = params.dps.app_version
    etree.SubElement(inf, _qname("serie")).text = params.dps.series
    etree.SubElement(inf, _qname("nDPS")).text = params.dps.number
    etree.SubElement(inf, _qname("dCompet")).text = params.dps.competence_date.isoformat()
    etree.SubElement(inf, _qname("tpEmit")).text = str(params.dps.emitter_type)
    etree.SubElement(inf, _qname("cLocEmi")).text = params.dps.municipality_code

    prestador = etree.SubElement(inf, _qname("prest"))
    issuer_tag = "CNPJ" if len(params.issuer.tax_id) == 14 else "CPF"
    etree.SubElement(prestador, _qname(issuer_tag)).text = params.issuer.tax_id
    if params.issuer.phone:
        etree.SubElement(prestador, _qname("fone")).text = params.issuer.phone
    if params.issuer.email:
        etree.SubElement(prestador, _qname("email")).text = params.issuer.email
    reg_trib = etree.SubElement(prestador, _qname("regTrib"))
    etree.SubElement(reg_trib, _qname("opSimpNac")).text = str(params.issuer.simples_nacional_optant)
    etree.SubElement(reg_trib, _qname("regEspTrib")).text = str(params.issuer.special_tax_regime)

    tomador = etree.SubElement(inf, _qname("toma"))
    if params.service_taker.is_foreign:
        etree.SubElement(tomador, _qname("cNaoNIF")).text = str(params.service_taker.non_nif_code)
    elif params.service_taker.tax_id:
        taker_tag = "CNPJ" if len(params.service_taker.tax_id) == 14 else "CPF"
        etree.SubElement(tomador, _qname(taker_tag)).text = params.service_taker.tax_id
    etree.SubElement(tomador, _qname("xNome")).text = params.service_taker.name

    end = etree.SubElement(tomador, _qname("end"))
    if params.service_taker.is_foreign:
        end_ext = etree.SubElement(end, _qname("endExt"))
        etree.SubElement(end_ext, _qname("cPais")).text = params.service_taker.country_code
        if params.service_taker.postal_code:
            etree.SubElement(end_ext, _qname("cEndPost")).text = params.service_taker.postal_code
        etree.SubElement(end_ext, _qname("xCidade")).text = params.service_taker.city
        if params.service_taker.state_province:
            etree.SubElement(end_ext, _qname("xEstProvReg")).text = params.service_taker.state_province
    if params.service_taker.street:
        etree.SubElement(end, _qname("xLgr")).text = params.service_taker.street
    if params.service_taker.number:
        etree.SubElement(end, _qname("nro")).text = params.service_taker.number
    if params.service_taker.complement:
        etree.SubElement(end, _qname("xCpl")).text = params.service_taker.complement
    if params.service_taker.neighborhood:
        etree.SubElement(end, _qname("xBairro")).text = params.service_taker.neighborhood

    serv = etree.SubElement(inf, _qname("serv"))
    loc_prest = etree.SubElement(serv, _qname("locPrest"))
    etree.SubElement(loc_prest, _qname("cPaisPrestacao")).text = params.service.service_country_code

    c_serv = etree.SubElement(serv, _qname("cServ"))
    if params.service.national_service_code:
        etree.SubElement(c_serv, _qname("cTribNac")).text = params.service.national_service_code
    etree.SubElement(c_serv, _qname("xDescServ")).text = params.service.description
    if params.service.nbs_code:
        etree.SubElement(c_serv, _qname("cNBS")).text = params.service.nbs_code

    com_ext = etree.SubElement(serv, _qname("comExt"))
    etree.SubElement(com_ext, _qname("mdPrestacao")).text = str(params.service.export_mode)
    etree.SubElement(com_ext, _qname("vincPrest")).text = str(params.service.service_link_code)
    etree.SubElement(com_ext, _qname("tpMoeda")).text = str(params.service.currency_type_code)
    etree.SubElement(com_ext, _qname("vServMoeda")).text = format_decimal(params.service.amount)
    etree.SubElement(com_ext, _qname("mecAFComexP")).text = params.service.payment_method_provider
    etree.SubElement(com_ext, _qname("mecAFComexT")).text = params.service.payment_method_taker
    etree.SubElement(com_ext, _qname("movTempBens")).text = str(params.service.temporary_goods_movement)
    etree.SubElement(com_ext, _qname("mdic")).text = str(params.service.mdic_indicator)

    valores = etree.SubElement(inf, _qname("valores"))
    v_serv_prest = etree.SubElement(valores, _qname("vServPrest"))
    etree.SubElement(v_serv_prest, _qname("vServ")).text = format_decimal(params.service.amount)

    trib = etree.SubElement(valores, _qname("trib"))
    trib_mun = etree.SubElement(trib, _qname("tribMun"))
    etree.SubElement(trib_mun, _qname("tribISSQN")).text = str(params.service.trib_issqn_code)
    etree.SubElement(trib_mun, _qname("tpRetISSQN")).text = str(params.service.iss_retention_type)

    trib_fed = etree.SubElement(trib, _qname("tribFed"))
    piscofins = etree.SubElement(trib_fed, _qname("piscofins"))
    etree.SubElement(piscofins, _qname("CST")).text = params.service.pis_cofins_cst
    etree.SubElement(piscofins, _qname("tpRetPisCofins")).text = str(params.service.pis_cofins_retention_type)

    tot_trib = etree.SubElement(trib, _qname("totTrib"))
    v_tot_trib = etree.SubElement(tot_trib, _qname("vTotTrib"))
    etree.SubElement(v_tot_trib, _qname("vTotTribFed")).text = format_decimal(params.service.total_tax_federal)
    etree.SubElement(v_tot_trib, _qname("vTotTribEst")).text = format_decimal(params.service.total_tax_state)
    etree.SubElement(v_tot_trib, _qname("vTotTribMun")).text = format_decimal(params.service.total_tax_municipal)

    return etree.tostring(root, pretty_print=True, xml_declaration=True, encoding="utf-8")
