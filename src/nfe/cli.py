from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .api_client import ApiClientError, NfseApiClient
from .config import ConfigError, load_params
from .dps_builder import build_dps_identifier, build_dps_xml
from .xml_signer import XmlSignatureError, sign_dps_xml

# A DPS assinada e o resultado carregam CNPJ, valores e dados do tomador. Sao
# gravados so para o dono do processo, em vez do 0755/0644 que o umask daria.
PRIVATE_DIR_MODE = 0o700
PRIVATE_FILE_MODE = 0o600


def _mkdir_private(path: Path) -> None:
    # mkdir(parents=True) aplica o modo so ao ultimo nivel; os intermediarios
    # sairiam com o padrao do umask. Cria um nivel por vez, e so os que faltam,
    # para nao mexer no modo de diretorios que ja existiam.
    faltantes = [candidato for candidato in (path, *path.parents) if not candidato.exists()]
    for candidato in reversed(faltantes):
        candidato.mkdir(mode=PRIVATE_DIR_MODE)
        candidato.chmod(PRIVATE_DIR_MODE)
    path.chmod(PRIVATE_DIR_MODE)


def _write_private(path: Path, data: bytes) -> None:
    path.write_bytes(data)
    path.chmod(PRIVATE_FILE_MODE)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Emissor NFS-e via API Contribuintes")
    parser.add_argument("--params", required=True, help="Caminho para params.json")
    parser.add_argument(
        "--output-json",
        default=None,
        help="Caminho opcional para salvar resultado final em JSON",
    )
    parser.add_argument(
        "--output-xml",
        default=None,
        help="Caminho opcional para salvar XML assinado enviado",
    )
    parser.add_argument(
        "--check-dps-after-emit",
        action="store_true",
        help="Realiza HEAD e GET /dps/{id} apos a tentativa de emissao",
    )
    return parser.parse_args(argv)


def run(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    try:
        results_dir = Path("results")
        _mkdir_private(results_dir)

        params = load_params(args.params)
        dps_id = build_dps_identifier(params)
        folder_prefix = params.dps.issue_date.isoformat()
        nf_results_dir = results_dir / f"{folder_prefix}_{dps_id}"
        _mkdir_private(nf_results_dir)
        output_json = nf_results_dir / (
            Path(args.output_json).name if args.output_json else "resultado.json"
        )
        output_xml = nf_results_dir / (
            Path(args.output_xml).name if args.output_xml else "dps-assinada.xml"
        )
        dps_xml = build_dps_xml(params)
        signed_xml = sign_dps_xml(
            dps_xml,
            pfx_path=params.certificate.path,
            pfx_password=params.certificate.password,
        )
        result = {
            "environment": params.environment,
            "dps_id": dps_id,
            "steps": {
                "load_params": "ok",
                "build_dps_xml": "ok",
                "sign_xml": "ok",
            },
        }
        _write_private(output_xml, signed_xml)
        result["signed_xml_path"] = str(output_xml.resolve())

        with NfseApiClient(params) as api:
            emit_result = api.emit_nfse(signed_xml)
            result["emit"] = emit_result

            if args.check_dps_after_emit:
                result["head_dps"] = api.head_by_dps_id(dps_id)
                result["get_dps"] = api.get_by_dps_id(dps_id)

        result["result_json_path"] = str(output_json.resolve())
        serialized = json.dumps(result, ensure_ascii=True, indent=2, default=str)
        print(serialized)
        _write_private(output_json, (serialized + "\n").encode("utf-8"))

        return 0 if result["emit"].get("ok") else 2

    except (ConfigError, XmlSignatureError, ApiClientError) as exc:
        error = {"ok": False, "error_type": type(exc).__name__, "message": str(exc)}
        print(json.dumps(error, ensure_ascii=True, indent=2), file=sys.stderr)
        return 1
    except Exception as exc:  # pragma: no cover - fallback defensivo
        error = {"ok": False, "error_type": type(exc).__name__, "message": str(exc)}
        print(json.dumps(error, ensure_ascii=True, indent=2), file=sys.stderr)
        return 1


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()
