import http.server
import json
import socketserver
import threading

import pytest

from nfe.api_client import ApiClientError, NfseApiClient
from nfe.models import NfseParams


def _params(retries: int) -> NfseParams:
    return NfseParams.model_validate(
        {
            "environment": "producao_restrita",
            "certificate": {"path": "./certificado.pfx", "password": "123"},
            "issuer": {"tax_id": "12345678000199", "name": "Prestador"},
            "service_taker": {
                "tax_id": None,
                "name": "Tomador Estrangeiro",
                "is_foreign": True,
                "country_code": "US",
                "city": "San Francisco",
                "street": "Market Street",
                "number": "2261",
            },
            "service": {"description": "Servico", "amount": "10.00"},
            "dps": {
                "municipality_code": "3550308",
                "series": "70000",
                "number": "1",
                "issue_date": "2026-05-24",
                "competence_date": "2026-05-24",
            },
            "request": {"retries": retries, "timeout_seconds": 2},
        }
    )


class _ReusableServer(socketserver.TCPServer):
    allow_reuse_address = True


@pytest.fixture
def servidor_que_perde_a_resposta():
    """Processa a requisicao e derruba a conexao antes de responder."""
    recebidas = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def _registrar_e_derrubar(self):
            tamanho = int(self.headers.get("content-length", 0))
            if tamanho:
                self.rfile.read(tamanho)
            recebidas.append((self.command, self.path))
            self.close_connection = True

        do_POST = _registrar_e_derrubar
        do_GET = _registrar_e_derrubar
        do_HEAD = _registrar_e_derrubar

        def log_message(self, *args):
            pass

    server = _ReusableServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", recebidas
    server.shutdown()
    server.server_close()


def _cliente(base_url: str, retries: int) -> NfseApiClient:
    params = _params(retries)
    client = NfseApiClient(params)
    client.base_url = base_url  # evita exigir um .pfx real neste teste
    return client


def test_post_nao_e_repetido_quando_a_resposta_se_perde(servidor_que_perde_a_resposta):
    base_url, recebidas = servidor_que_perde_a_resposta
    client = _cliente(base_url, retries=3)

    with pytest.raises(ApiClientError):
        client.emit_nfse(b"<DPS>nota-unica</DPS>")

    assert [metodo for metodo, _ in recebidas] == ["POST"]


def test_get_e_repetido_ate_o_limite(servidor_que_perde_a_resposta):
    base_url, recebidas = servidor_que_perde_a_resposta
    client = _cliente(base_url, retries=2)

    with pytest.raises(ApiClientError):
        client.get_by_dps_id("355030821234567800019910000000000000001")

    assert [metodo for metodo, _ in recebidas] == ["GET", "GET", "GET"]


def test_head_e_repetido_ate_o_limite(servidor_que_perde_a_resposta):
    base_url, recebidas = servidor_que_perde_a_resposta
    client = _cliente(base_url, retries=1)

    with pytest.raises(ApiClientError):
        client.head_by_dps_id("355030821234567800019910000000000000001")

    assert [metodo for metodo, _ in recebidas] == ["HEAD", "HEAD"]


def test_post_bem_sucedido_continua_funcionando():
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            tamanho = int(self.headers.get("content-length", 0))
            self.rfile.read(tamanho)
            corpo = json.dumps({"nfseId": "abc"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def log_message(self, *args):
            pass

    server = _ReusableServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        client = _cliente(f"http://127.0.0.1:{server.server_address[1]}", retries=1)
        resultado = client.emit_nfse(b"<DPS>nota</DPS>")
        assert resultado["ok"] is True
        assert resultado["payload"] == {"nfseId": "abc"}
    finally:
        server.shutdown()
        server.server_close()
