import contextlib
import io
import pathlib
import re
import ssl
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_pqc_tls  # noqa: E402


class CheckOpenSSLTest(unittest.TestCase):
    def test_accepts_3_5_and_later(self):
        for info, text in [
            ((3, 5, 0, 0, 0), "OpenSSL 3.5.0 8 Apr 2025"),
            ((3, 6, 0, 3, 0), "OpenSSL 3.6.3 9 Jun 2026"),
            ((4, 1, 0, 0, 0), "OpenSSL 4.1.0 23 Oct 2026"),
        ]:
            ok, _ = check_pqc_tls.check_openssl(info, text)
            self.assertTrue(ok, text)

    def test_rejects_older_openssl(self):
        for info, text in [
            ((3, 0, 15, 0, 15), "OpenSSL 3.0.15 3 Sep 2024"),
            ((3, 4, 1, 0, 0), "OpenSSL 3.4.1 11 Feb 2025"),
            ((1, 1, 1, 23, 15), "OpenSSL 1.1.1w 11 Sep 2023"),
        ]:
            ok, message = check_pqc_tls.check_openssl(info, text)
            self.assertFalse(ok, text)
            self.assertIn("too old", message)

    def test_rejects_libressl(self):
        ok, message = check_pqc_tls.check_openssl((4, 0, 0, 0, 0), "LibreSSL 4.0.0")
        self.assertFalse(ok)
        self.assertIn("not OpenSSL", message)


class ContextTest(unittest.TestCase):
    def test_context_requires_tls13_and_verification(self):
        ctx = check_pqc_tls.make_context()
        self.assertEqual(ctx.minimum_version, ssl.TLSVersion.TLSv1_3)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.check_hostname)

    def test_probe_uses_tls13_context_and_sni(self):
        tls = mock.MagicMock()
        tls.__enter__.return_value = tls
        tls.version.return_value = "TLSv1.3"
        tls.cipher.return_value = ("TLS_AES_256_GCM_SHA384", "TLSv1.3", 256)
        ctx = mock.MagicMock()
        ctx.wrap_socket.return_value = tls
        sock = mock.MagicMock()
        sock.__enter__.return_value = sock
        with mock.patch.object(check_pqc_tls, "make_context", return_value=ctx), \
                mock.patch.object(check_pqc_tls.socket, "create_connection", return_value=sock) as conn:
            result = check_pqc_tls.probe("api.example.test")
        conn.assert_called_once_with(("api.example.test", 443), timeout=10.0)
        ctx.wrap_socket.assert_called_once_with(sock, server_hostname="api.example.test")
        self.assertEqual(result["version"], "TLSv1.3")
        tls.send.assert_not_called()
        tls.sendall.assert_not_called()


class MainTest(unittest.TestCase):
    def run_main(self, argv, info, text):
        out = io.StringIO()
        with mock.patch.object(check_pqc_tls.ssl, "OPENSSL_VERSION_INFO", info), \
                mock.patch.object(check_pqc_tls.ssl, "OPENSSL_VERSION", text), \
                contextlib.redirect_stdout(out):
            return check_pqc_tls.main(argv), out.getvalue()

    def test_exit_1_on_old_openssl_without_probing(self):
        with mock.patch.object(check_pqc_tls, "probe") as probe:
            code, _ = self.run_main(["--probe"], (3, 0, 15, 0, 15), "OpenSSL 3.0.15 3 Sep 2024")
        self.assertEqual(code, 1)
        probe.assert_not_called()

    def test_exit_0_without_probe_makes_no_connections(self):
        with mock.patch.object(check_pqc_tls, "probe") as probe:
            code, _ = self.run_main([], (3, 5, 0, 0, 0), "OpenSSL 3.5.0 8 Apr 2025")
        self.assertEqual(code, 0)
        probe.assert_not_called()

    def test_probe_default_hosts_and_failure_exit_2(self):
        def fake_probe(host):
            if host == "api.openai.com":
                raise ssl.SSLError("handshake failure")
            return {"host": host, "version": "TLSv1.3", "cipher": "TLS_AES_128_GCM_SHA256"}

        with mock.patch.object(check_pqc_tls, "probe", side_effect=fake_probe) as probe:
            code, out = self.run_main(["--probe"], (3, 5, 0, 0, 0), "OpenSSL 3.5.0 8 Apr 2025")
        self.assertEqual(code, 2)
        self.assertEqual([c.args[0] for c in probe.call_args_list], ["api.multimail.dev", "api.openai.com"])
        self.assertIn("api.openai.com: FAIL", out)


class ExampleCodeTest(unittest.TestCase):
    INSECURE = re.compile(
        r"verify\s*=\s*False|CERT_NONE|_create_unverified_context|check_hostname\s*=\s*False"
        r"|PYTHONHTTPSVERIFY|ssl_version\s*="
    )
    PLAINTEXT = re.compile(r"http://(?!localhost|127\.0\.0\.1)")

    def sources(self):
        files = sorted((ROOT / "openai-functions").glob("*.py")) + sorted((ROOT / "scripts").glob("*.py"))
        self.assertTrue(files)
        return files

    def test_no_insecure_ssl_overrides(self):
        for path in self.sources():
            self.assertIsNone(self.INSECURE.search(path.read_text()), path)

    def test_no_plaintext_http_endpoints(self):
        for path in self.sources():
            self.assertIsNone(self.PLAINTEXT.search(path.read_text()), path)


if __name__ == "__main__":
    unittest.main()
