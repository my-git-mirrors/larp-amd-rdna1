"""Check CA discovery for frozen builds on multiple Linux distributions."""
import os
import ssl
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import system_certificates as certs


class CertificateDiscoveryTest(unittest.TestCase):
    def test_context_verifies_certificates_and_hostnames(self):
        context = certs.create_ssl_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)

    def check_distribution(self, path):
        with patch.dict(os.environ, {}, clear=True), patch.object(Path, "is_file", lambda p: str(p) == path):
            self.assertEqual(certs.system_ca_bundle(), path)
            with patch.object(certs.ssl, "create_default_context") as create:
                certs.create_ssl_context()
                create.assert_called_once_with(cafile=path)
            certs.configure_system_certificates()
            self.assertEqual(os.environ["SSL_CERT_FILE"], path)

    def test_common_distributions(self):
        for path in certs.CA_BUNDLES:
            with self.subTest(path=path):
                self.check_distribution(path)

    def test_explicit_user_paths_are_not_overridden(self):
        for name in ("SSL_CERT_FILE", "SSL_CERT_DIR"):
            with self.subTest(name=name), patch.dict(os.environ, {name: "/custom/ca"}, clear=True):
                with patch.object(Path, "is_file", return_value=True):
                    self.assertIsNone(certs.system_ca_bundle())
                    certs.configure_system_certificates()
                    self.assertEqual(dict(os.environ), {name: "/custom/ca"})
                    with patch.object(certs.ssl, "create_default_context") as create:
                        certs.create_ssl_context()
                        create.assert_called_once_with(cafile=None)

    def test_no_bundle_uses_openssl_defaults(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(Path, "is_file", return_value=False), patch.object(certs, "CA_DIRECTORIES", ()):
            with patch.object(certs.ssl, "create_default_context") as create:
                certs.create_ssl_context()
                create.assert_called_once_with(cafile=None)
            certs.configure_system_certificates()
            self.assertNotIn("SSL_CERT_FILE", os.environ)

    def test_hashed_certificate_directory_without_bundle(self):
        with tempfile.TemporaryDirectory() as td:
            Path(td, "a1b2c3d4.0").touch()
            with patch.dict(os.environ, {}, clear=True), patch.object(certs, "CA_BUNDLES", ()), patch.object(certs, "CA_DIRECTORIES", (td,)):
                with patch.object(certs.ssl, "create_default_context") as create:
                    certs.create_ssl_context()
                    create.assert_called_once_with(capath=td)
                certs.configure_system_certificates()
                self.assertEqual(os.environ["SSL_CERT_DIR"], td)


if __name__ == "__main__":
    unittest.main()
