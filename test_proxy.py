import shutil
import tempfile
import unittest
from pathlib import Path

from honlader_server import CONFIG_KEYS, CONFIG_TEMPLATE, Runtime, account_mcp_env, ensure_caddy, write_caddyfile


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

    def test_default_avatar_serves_brand_image(self):
        self._load("  console_bff_port: 8082\nroles:\n  account_bff: true\n")
        text = write_caddyfile(self.rt).read_text(encoding="utf-8")
        route = "handle /default-avatar.jpg {"
        self.assertIn(route, text)
        self.assertIn(f"root * {Path(__file__).resolve().parent}", text)
        self.assertIn("rewrite * /image.jpg", text)
        self.assertLess(text.index(route), text.index("@account path"))

    def test_console_auth_callback_precedes_static_fallback(self):
        self._load("  console_bff_port: 8082\nroles:\n  web: true\n")
        dist = self.rt.root / "console"
        (dist / "current").mkdir(parents=True)
        (dist / "current" / "index.html").write_text("<html></html>")
        self.rt.env["CONSOLE_WEB_DIST"] = str(dist)
        text = write_caddyfile(self.rt).read_text()
        callback = "handle /ui/console/auth/callback {\n        reverse_proxy 127.0.0.1:8082"
        self.assertLess(text.index(callback), text.index("handle_path /ui/console/*"))
        self.assertIn("@consent path /ui/console/oauth/consent /ui/console/auth/result", text)
        self.assertIn("frame-ancestors 'none'", text)

    def test_private_account_grants(self):
        self._load("  console_bff_port: 8082\nroles:\n  account_bff: true\n")
        account, console = account_mcp_env(self.rt)
        self.assertEqual(account["ACCOUNT_MCP_ORIGIN"], "http://127.0.0.1:8082")
        self.assertEqual(account["HONLADER_ACCOUNT_MCP_KEY"], console["HONLADER_ACCOUNT_MCP_KEY"])
        self.assertNotIn("HONLADER_ACCOUNT_MCP_KEY", self.rt.env)
        self.assertIn("handle /internal/account/*", write_caddyfile(self.rt).read_text())
        self.rt.roles["console_bff"] = False
        self.assertEqual(account_mcp_env(self.rt), ({}, {}))
        self.rt.cfg["ACCOUNT_MCP_ORIGIN"] = "https://console.internal"
        with self.assertRaises(RuntimeError):
            account_mcp_env(self.rt)
        self.rt.secrets["HONLADER_ACCOUNT_MCP_KEY"] = "k" * 32
        self.assertEqual(account_mcp_env(self.rt)[0]["ACCOUNT_MCP_ORIGIN"], "https://console.internal")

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

    def test_account_wallpaper_origins_only_allow_images(self):
        self._load("roles:\n  account_web: true\n  account_bff: true\n")
        dist = self.rt.root / "account"
        (dist / "current").mkdir(parents=True)
        (dist / "current" / "index.html").write_text("<html></html>")
        self.rt.env["ACCOUNT_WEB_DIST"] = str(dist)
        text = write_caddyfile(self.rt).read_text()
        policy = next(line for line in text.splitlines() if 'Content-Security-Policy' in line)
        self.assertIn("default-src 'self'; img-src 'self' blob: https://www.loliapi.com/acg/", policy)
        self.assertIn("https://eo-img.loliapi.com/i/", policy)
        self.assertNotIn("*", policy)
        self.assertIn('Referrer-Policy "no-referrer"', text)

    def test_account_web_requires_proxy_without_keyerror(self):
        self.rt.config_file.write_text(
            "roles:\n  proxy: false\n  account_web: true\nnetwork:\n  domain: localhost\n"
        )
        with self.assertRaises(RuntimeError) as ctx:
            self.rt.load()
        self.assertIn("roles.account_web", str(ctx.exception))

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

    def test_standalone_web_bff_env_and_caddy(self):
        self.rt.config_file.write_text(
            "roles:\n  proxy: true\n  login: true\n  console_bff: true\n  web: false\n"
            "network:\n  domain: localhost\n  external_scheme: http\n  external_port: 8080\n"
            "  console_bff_port: 8082\n"
            "web:\n  url: http://localhost:3001\n"
            "  api_base_url: http://localhost:8080\n"
            "  cookie_samesite: lax\n"
        )
        self.rt.secrets_file.write_text("ZITADEL_SESSION_COOKIE_SECRET=" + "x" * 32 + "\n")
        self.rt.load()
        self.assertEqual(self.rt.env["CONSOLE_WEB_URL"], "http://localhost:3001")
        self.assertEqual(self.rt.env["CONSOLE_WEB_ORIGINS"], "http://localhost:3001")
        self.assertEqual(self.rt.env["CONSOLE_COOKIE_SAMESITE"], "lax")
        self.assertEqual(self.rt.env["HONLADER_WEB_API_BASE"], "http://localhost:8080")
        self.assertEqual(self.rt.env["CONSOLE_SECURE_COOKIE"], "false")
        self.assertFalse(self.rt.roles["web"])

    def test_web_only_node_serves_static_and_runtime_config(self):
        self.rt.config_file.write_text(
            "roles:\n  postgres: false\n  redis: false\n  zitadel: false\n  login: false\n"
            "  console_bff: false\n  mcp: false\n  proxy: true\n  web: true\n"
            "network:\n  domain: localhost\n  external_scheme: http\n  external_port: 3001\n"
            "endpoints:\n  console_bff_url: http://localhost:8080\n"
            "web:\n  url: http://localhost:3001\n  api_base_url: http://localhost:8080\n"
        )
        self.rt.secrets_file.write_text("ZITADEL_SESSION_COOKIE_SECRET=" + "x" * 32 + "\n")
        self.rt.load()
        self.assertTrue(self.rt.roles["web"])
        self.assertEqual(self.rt.env["CONSOLE_WEB_URL"], "http://localhost:3001")
        self.assertEqual(self.rt.env["HONLADER_WEB_API_BASE"], "http://localhost:8080")
        text = write_caddyfile(self.rt).read_text(encoding="utf-8")
        self.assertIn(":3001 {", text)
        self.assertIn("@webconfig path /ui/console/runtime-config.js", text)
        self.assertIn("handle_path /ui/console/* {", text)
        self.assertIn("try_files {path} {path}/index.html /index.html", text)
        self.assertIn('respond "Not found" 404', text)
        self.assertNotIn("reverse_proxy 127.0.0.1:8082", text)
        self.assertEqual(
            (self.rt.run_dir / "runtime-config.js").read_text(encoding="utf-8").strip(),
            'window.__CONSOLE_API_BASE__ = "http://localhost:8080";',
        )

    def test_brand_env_and_admin_login_name(self):
        self.rt.config_file.write_text(
            "roles:\n  proxy: true\n  console_bff: true\n  zitadel: true\n"
            "network:\n  domain: localhost\n  external_scheme: http\n  external_port: 8080\n"
            "brand:\n  name: HonLader\n  admin_username: admin\n"
            "  primary_color: '#112233'\n  disable_watermark: true\n"
        )
        self.rt.load()
        self.assertEqual(self.rt.env["ZITADEL_FIRSTINSTANCE_INSTANCENAME"], "HonLader")
        self.assertEqual(self.rt.env["ZITADEL_FIRSTINSTANCE_ORG_NAME"], "HonLader")
        self.assertEqual(self.rt.env["ZITADEL_FIRSTINSTANCE_ORG_HUMAN_USERNAME"], "admin")
        self.assertEqual(self.rt.env["ZITADEL_DEFAULTINSTANCE_LABELPOLICY_PRIMARYCOLOR"], "#112233")
        self.assertEqual(self.rt.env["ZITADEL_DEFAULTINSTANCE_LABELPOLICY_DISABLEWATERMARK"], "true")
        self.assertEqual(self.rt.admin_login_name(), "admin@honlader.localhost")
        self.assertEqual(self.rt.env["ZITADEL_FIRSTINSTANCE_ORG_HUMAN_PASSWORD"],
                         self.rt.env["ZITADEL_LOCAL_ADMIN_PASSWORD"])

    def test_cross_site_cookie_samesite_none_requires_secure(self):
        self.rt.config_file.write_text(
            "roles:\n  proxy: true\n  console_bff: true\n  web: false\n"
            "network:\n  domain: console.example.com\n  external_scheme: https\n  external_port: 443\n"
            "web:\n  url: https://app.example.com\n  cookie_samesite: none\n"
        )
        self.rt.load()
        self.assertEqual(self.rt.env["CONSOLE_WEB_ORIGINS"], "https://app.example.com")
        self.assertEqual(self.rt.env["CONSOLE_COOKIE_SAMESITE"], "none")
        self.assertEqual(self.rt.env["CONSOLE_SECURE_COOKIE"], "true")


class BrandingApplyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rt = Runtime(Path(tmp.name))
        self.rt.config_file.write_text("roles:\n  zitadel: true\nnetwork:\n  domain: localhost\n")
        self.rt.secrets_file.write_text("ZITADEL_SESSION_COOKIE_SECRET=" + "x" * 32 + "\n")
        self.rt.load()
        self.rt.data.mkdir(exist_ok=True)
        self.rt.env["HONLADER_BRAND_LOGO"] = str(self.rt.data / "logo.jpg")
        self.rt.env["HONLADER_BRAND_ICON"] = str(self.rt.data / "logo.jpg")
        (self.rt.data / "logo.jpg").write_bytes(b"fake-image")
        (self.rt.data / "admin.pat").write_text("test-pat", encoding="utf-8")
        self.calls = []
        self.uploads = []

        def fake_admin(method, path, body=None):
            self.calls.append((method, path, body))
            if method == "GET" and path.startswith("/admin/v1/text/default/message/"):
                return {"customText": {
                    "title": "Zitadel - Init User",
                    "preHeader": "Init",
                    "subject": "Init",
                    "greeting": "Hi {{.DisplayName}},",
                    "text": "Created in Zitadel.",
                    "buttonText": "Finish",
                    "details": {},
                }}
            return {}

        def fake_run(cmd, *args, **kwargs):
            self.uploads.append(cmd)

        self.rt._admin_request = fake_admin
        import honlader_server
        self.orig_run = honlader_server.run
        honlader_server.run = fake_run
        self.addCleanup(setattr, honlader_server, "run", self.orig_run)

    def test_apply_branding_order_and_flat_message_body(self):
        self.rt.apply_branding()
        methods = [(m, p) for m, p, _ in self.calls]
        policy_update = methods.index(("PUT", "/admin/v1/policies/label"))
        activation = methods.index(("POST", "/admin/v1/policies/label/_activate"))
        self.assertEqual(len(self.uploads), 4)
        self.assertLess(policy_update, activation)
        self.assertTrue(all("/assets/v1/instance/policy/label/" in cmd[4] for cmd in self.uploads))
        writes = [(p, b) for m, p, b in self.calls if m == "PUT" and p.startswith("/admin/v1/text/message/")]
        self.assertEqual(len(writes), len(self.rt.MESSAGE_TYPES) * 2)
        for path, body in writes:
            self.assertNotIn("customText", body)
            self.assertEqual(body["title"], "HonLader - Init User")
            self.assertEqual(body["text"], "Created in HonLader.")
            self.assertEqual(body["button_text"], "Finish")
        self.assertTrue((self.rt.data / "brand.applied").is_file())


class CaddyBinaryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rt = Runtime(Path(tmp.name))

    def test_system_path_wins_over_data_dir_copy(self):
        local = self.rt.root / "bin" / "caddy"
        local.parent.mkdir(parents=True)
        local.write_bytes(b"stale")
        orig_which = shutil.which
        shutil.which = lambda name: "/usr/bin/caddy" if name == "caddy" else None
        self.addCleanup(setattr, shutil, "which", orig_which)
        self.assertEqual(ensure_caddy(self.rt), Path("/usr/bin/caddy"))

    def test_explicit_binary_wins_over_system_path(self):
        explicit = self.rt.root / "custom-caddy"
        explicit.write_bytes(b"custom")
        self.rt.cfg["HONLADER_CADDY_BINARY"] = str(explicit)
        orig_which = shutil.which
        shutil.which = lambda name: "/usr/bin/caddy" if name == "caddy" else None
        self.addCleanup(setattr, shutil, "which", orig_which)
        self.assertEqual(ensure_caddy(self.rt), explicit)


if __name__ == "__main__":
    unittest.main()
