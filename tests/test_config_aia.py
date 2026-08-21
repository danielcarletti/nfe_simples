import http.server
import socketserver
import threading

import pytest

from nfe.config import _MAX_AIA_RESPONSE_BYTES, _fetch_aia_certificates


class _ReusableServer(socketserver.TCPServer):
    allow_reuse_address = True


def _serve(handler_cls):
    server = _ReusableServer(("127.0.0.1", 0), handler_cls)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def http_server():
    servers = []

    def start(handler_cls):
        server = _serve(handler_cls)
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}"

    yield start

    for server in servers:
        server.shutdown()
        server.server_close()


def test_rejects_file_scheme(tmp_path):
    segredo = tmp_path / "segredo.txt"
    segredo.write_text("conteudo sensivel", encoding="utf-8")

    assert _fetch_aia_certificates(f"file://{segredo}") == []


def test_rejects_ftp_scheme():
    assert _fetch_aia_certificates("ftp://127.0.0.1/cadeia.p7b") == []


def test_does_not_follow_redirect_to_file_scheme(tmp_path, http_server):
    segredo = tmp_path / "segredo.txt"
    segredo.write_text("conteudo sensivel", encoding="utf-8")

    class Redirecionador(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"file://{segredo}")
            self.end_headers()

        def log_message(self, *args):
            pass

    base_url = http_server(Redirecionador)

    with pytest.raises(Exception):
        _fetch_aia_certificates(f"{base_url}/cadeia.p7b")


def test_discards_response_above_size_cap(http_server):
    class Gigante(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            corpo = b"A" * (_MAX_AIA_RESPONSE_BYTES + 1024)
            self.send_response(200)
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def log_message(self, *args):
            pass

    base_url = http_server(Gigante)

    assert _fetch_aia_certificates(f"{base_url}/cadeia.p7b") == []


def test_parses_certificate_served_over_http(http_server, tmp_path):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    import datetime

    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "AC Teste")])
    agora = datetime.datetime.now(datetime.timezone.utc)
    certificado = (
        x509.CertificateBuilder()
        .subject_name(nome)
        .issuer_name(nome)
        .public_key(chave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(agora - datetime.timedelta(days=1))
        .not_valid_after(agora + datetime.timedelta(days=365))
        .sign(chave, hashes.SHA256())
    )
    der = certificado.public_bytes(encoding=serialization.Encoding.DER)

    class ServidorDaAC(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(der)))
            self.end_headers()
            self.wfile.write(der)

        def log_message(self, *args):
            pass

    base_url = http_server(ServidorDaAC)

    baixados = _fetch_aia_certificates(f"{base_url}/ac.cer")
    assert [c.fingerprint(hashes.SHA256()) for c in baixados] == [
        certificado.fingerprint(hashes.SHA256())
    ]
