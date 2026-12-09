"""Exercise certificate verification end to end using a local TLS server."""
import os
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import system_certificates as certs
import updater


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"verified")


class HttpsTest(unittest.TestCase):
    def test_host_ca_bundle_and_untrusted_certificate(self):
        with tempfile.TemporaryDirectory() as td:
            cert, key = Path(td) / "ca.pem", Path(td) / "key.pem"
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                            "-keyout", str(key), "-out", str(cert), "-days", "1",
                            "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            server = HTTPServer(("127.0.0.1", 0), Handler)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key)
            server.socket = context.wrap_socket(server.socket, server_side=True)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(thread.join)
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            url = f"https://localhost:{server.server_port}/"
            with patch.dict(os.environ, {"NO_PROXY": "localhost,127.0.0.1"}, clear=True):
                with patch.object(certs, "CA_BUNDLES", (str(cert),)):
                    self.assertEqual(updater.fetch(url), b"verified")
                with patch.object(certs, "CA_BUNDLES", ()), patch.object(certs, "CA_DIRECTORIES", ()):
                    with self.assertRaises(URLError):
                        updater.fetch(url)


if __name__ == "__main__":
    unittest.main()
