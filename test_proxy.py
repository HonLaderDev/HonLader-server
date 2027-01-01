import tempfile
import unittest
from pathlib import Path

from honlader_server import CONFIG_KEYS, CONFIG_TEMPLATE, Runtime, write_caddyfile


class ProxyConfigTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rt = Runtime(Path(tmp.name))

    def _load(self, extra: str):
        self.rt.config_file.write_text(
            "roles:\n  proxy: true\n  login: true\n  console_bff: true\n"
            "network:\n  domain: localhost\n  external_port: 8080\n"
            + extra
        )
        self.rt.secrets_file.write_text("ZITADEL_SESSION_COOKIE_SECRET=" + "x" * 32 + "\n")
        self.rt.load()

    def test_http_single_entry(self):
        self.assertIn("roles.proxy", CONFIG_KEYS)
        self.assertIn("paths.caddy_binary", CONFIG_KEYS)
        self.assertIn("external_scheme", CONFIG_TEMPLATE)
        self._load("  console_bff_port: 8082\n")
        self.assertEqual(self.rt.env["HONLADER_CONSOLE_BFF_PORT"], "8082")
        self.assertEqual(self.rt.env["CONSOLE_CANONICAL_HOST"], "localhost:8080")
        text = write_caddyfile(self.rt).read_text(encoding="utf-8")
        self.assertIn(":8080 {", text)
        self.assertIn("reverse_proxy 127.0.0.1:3000", text)
        self.assertIn("reverse_proxy 127.0.0.1:8082", text)
        self.assertNotIn("@mcp", text)

    def test_http_mode_mcp_goes_through_proxy(self):
        self._load("  console_bff_port: 8082\nroles:\n  mcp: true\n")
        self.assertEqual(self.rt.env["CONSOLE_MCP_PUBLIC_URL"], "http://localhost:8080/mcp")
        self.assertEqual(self.rt.env["CONSOLE_MCP_REMOTE_ENABLED"], "true")
        text = write_caddyfile(self.rt).read_text(encoding="utf-8")
        self.assertIn("@mcp path /mcp", text)
        self.assertIn("reverse_proxy 127.0.0.1:9092", text)

    def test_https_local_and_mcp(self):
        self._load("  external_scheme: https\n  external_port: 8443\n  console_bff_port: 8082\n"
                   "roles:\n  mcp: true\n"
                   "mcp:\n  public_url: https://localhost:8443/mcp\n")
        self.assertEqual(self.rt.env["HONLADER_ZITADEL_EXTERNAL_URL"], "https://localhost:8443")
        self.assertEqual(self.rt.env["CONSOLE_MCP_PUBLIC_URL"], "https://localhost:8443/mcp")
        self.assertEqual(self.rt.env["CONSOLE_MCP_REMOTE_ENABLED"], "true")
        text = write_caddyfile(self.rt).read_text(encoding="utf-8")
        self.assertIn("localhost:8443 {", text)
        self.assertIn("tls internal", text)
        self.assertIn("@mcp path /mcp", text)
        self.assertIn("reverse_proxy 127.0.0.1:9092", text)

    def test_proxy_only_node_uses_remote_endpoints(self):
        self.rt.config_file.write_text(
            "roles:\n  postgres: false\n  redis: false\n  zitadel: false\n  login: false\n"
            "  console_bff: false\n  mcp: false\n  proxy: true\n"
            "network:\n  domain: auth.example.com\n  external_scheme: https\n  external_port: 443\n"
            "endpoints:\n  console_bff_url: http://10.0.0.4:8082\n"
            "  zitadel_external_url: https://auth.example.com\n"
            "  login_base_uri: http://10.0.0.3:3000/ui/v2/login/\n"
            "  mcp_url: http://10.0.0.5:9092\n"
            "mcp:\n  public_url: https://auth.example.com/mcp\n"
        )
        self.rt.load()
        text = write_caddyfile(self.rt).read_text(encoding="utf-8")
        self.assertIn("reverse_proxy 10.0.0.4:8082", text)
        self.assertIn("reverse_proxy 10.0.0.3:3000", text)
        self.assertIn("reverse_proxy 10.0.0.5:9092", text)

    def test_https_public_domain_acme(self):
        self._load("  external_scheme: https\n  external_port: 443\n  domain: auth.example.com\n"
                   "  console_bff_port: 8082\n")
        text = write_caddyfile(self.rt).read_text(encoding="utf-8")
        self.assertIn("auth.example.com {", text)
        self.assertNotIn("tls internal", text)


if __name__ == "__main__":
    unittest.main()
