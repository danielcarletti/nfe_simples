from __future__ import annotations

import warnings
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator, model_validator


Environment = Literal["producao", "producao_restrita"]


class CertificateConfig(BaseModel):
    path: str = Field(..., description="Caminho absoluto ou relativo para .pfx/.p12")
    password: str | None = Field(default=None, description="Senha do certificado A1")
    chain_path: str | None = Field(
        default=None,
        description="Caminho opcional para bundle PEM da cadeia intermediaria do certificado cliente",
    )


class RequestConfig(BaseModel):
    timeout_seconds: int = Field(default=30, ge=1, le=180)
    retries: int = Field(default=1, ge=0, le=5)
    verify_tls: bool | str = Field(
        default=True,
        description=(
            "True para usar as CAs do sistema, ou caminho de um bundle PEM de CA. "
            "False desativa a verificacao e nao e aceito em producao."
        ),
    )
    api_base_url_override: str | None = None

    @field_validator("api_base_url_override")
    @classmethod
    def validate_api_base_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = urlparse(value)
        if parsed.scheme != "https":
            raise ValueError(
                "request.api_base_url_override deve usar https:// - a DPS assinada, "
                "com CNPJ e dados do tomador, trafega nesse canal"
            )
        if not parsed.netloc:
            raise ValueError("request.api_base_url_override precisa incluir o host")
        return value


class Issuer(BaseModel):
    tax_id: str = Field(..., description="CPF ou CNPJ do prestador")
    municipal_registration: str | None = None
    name: str = Field(..., min_length=2)
    phone: str | None = None
    email: str | None = None
    simples_nacional_optant: int = Field(default=1, ge=0, le=1)
    special_tax_regime: int = Field(default=0, ge=0, le=9)

    @field_validator("tax_id")
    @classmethod
    def validate_tax_id(cls, value: str) -> str:
        digits = "".join(ch for ch in value if ch.isdigit())
        if len(digits) not in (11, 14):
            raise ValueError("issuer.tax_id deve conter 11 (CPF) ou 14 (CNPJ) digitos")
        return digits


class ServiceTaker(BaseModel):
    tax_id: str | None = Field(default=None, description="CPF ou CNPJ do tomador (quando nacional)")
    name: str = Field(..., min_length=2)
    email: str | None = None
    is_foreign: bool = True
    non_nif_code: int = Field(default=2, ge=1, le=9)
    country_code: str = Field(default="US", min_length=2, max_length=2)
    postal_code: str | None = None
    city: str | None = None
    state_province: str | None = None
    street: str | None = None
    number: str | None = None
    complement: str | None = None
    neighborhood: str | None = None

    @field_validator("tax_id")
    @classmethod
    def validate_tax_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        digits = "".join(ch for ch in value if ch.isdigit())
        if len(digits) not in (11, 14):
            raise ValueError("service_taker.tax_id deve conter 11 (CPF) ou 14 (CNPJ) digitos")
        return digits

    @model_validator(mode="after")
    def validate_foreign_rules(self) -> "ServiceTaker":
        if self.is_foreign:
            required = [self.country_code, self.city, self.street, self.number]
            if any(value in (None, "") for value in required):
                raise ValueError(
                    "Tomador estrangeiro exige country_code, city, street e number em service_taker"
                )
        elif self.tax_id is None:
            raise ValueError("Tomador nacional exige service_taker.tax_id")
        return self


class ServiceData(BaseModel):
    description: str = Field(..., min_length=3)
    amount: Decimal = Field(..., gt=Decimal("0.00"))
    deductions: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    iss_rate: Decimal | None = Field(default=None, ge=Decimal("0.00"), le=Decimal("100.00"))
    withheld_iss: bool = False
    national_service_code: str | None = None
    municipal_tax_code: str | None = None
    nbs_code: str | None = None
    service_country_code: str = Field(default="US", min_length=2, max_length=2)
    export_mode: int = Field(default=1, ge=0, le=9)
    service_link_code: int = Field(default=0, ge=0, le=9)
    currency_type_code: int = Field(default=986, ge=1)
    payment_method_provider: str = Field(default="01", min_length=2, max_length=2)
    payment_method_taker: str = Field(default="01", min_length=2, max_length=2)
    temporary_goods_movement: int = Field(default=1, ge=0, le=9)
    mdic_indicator: int = Field(default=0, ge=0, le=9)
    trib_issqn_code: int = Field(default=3, ge=0, le=9)
    iss_retention_type: int = Field(default=1, ge=0, le=9)
    pis_cofins_cst: str = Field(default="08", min_length=2, max_length=2)
    pis_cofins_retention_type: int = Field(default=0, ge=0, le=9)
    total_tax_federal: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    total_tax_state: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    total_tax_municipal: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))


class DpsData(BaseModel):
    number: str = Field(..., min_length=1, max_length=15)
    series: str = Field(..., min_length=1, max_length=5)
    municipality_code: str = Field(..., min_length=7, max_length=7)
    issue_date: date | None = None
    competence_date: date | None = None
    issue_datetime: datetime | None = None
    app_version: str = Field(default="EmissorWeb_1.4.0.27")
    emitter_type: int = Field(default=1, ge=1, le=9)

    @field_validator("issue_date", "competence_date", "issue_datetime", mode="before")
    @classmethod
    def blank_dates_to_none(cls, value):
        if value is None:
            return None
        if isinstance(value, str) and value.strip() == "":
            return None
        return value

    @field_validator("municipality_code")
    @classmethod
    def validate_municipality_code(cls, value: str) -> str:
        digits = "".join(ch for ch in value if ch.isdigit())
        if len(digits) != 7:
            raise ValueError("dps.municipality_code deve conter 7 digitos (IBGE)")
        return digits

    @model_validator(mode="after")
    def apply_default_dates(self) -> "DpsData":
        now = datetime.now().astimezone().replace(microsecond=0)
        if self.issue_datetime is None:
            self.issue_datetime = now
        if self.issue_date is None:
            self.issue_date = self.issue_datetime.date()
        if self.competence_date is None:
            self.competence_date = self.issue_date
        return self


class NfseParams(BaseModel):
    environment: Environment
    certificate: CertificateConfig
    dps: DpsData
    issuer: Issuer
    service_taker: ServiceTaker
    service: ServiceData
    request: RequestConfig = Field(default_factory=RequestConfig)

    @model_validator(mode="after")
    def enforce_secure_transport(self) -> "NfseParams":
        if self.request.verify_tls is False:
            if self.environment == "producao":
                raise ValueError(
                    "request.verify_tls: false nao e aceito em producao. Se o erro for "
                    "495 SSL Certificate Error, aponte request.verify_tls para o arquivo "
                    "do bundle de CA em vez de desativar a verificacao"
                )
            warnings.warn(
                "request.verify_tls: false - a identidade do servidor nao sera "
                "verificada nesta execucao",
                stacklevel=2,
            )
        return self
