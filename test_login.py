import json
import tempfile
import unittest
from pathlib import Path

from honlader_server import CONFIG_KEYS, CONFIG_TEMPLATE, REPO, Runtime


class LoginReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rt = Runtime(Path(tmp.name))
        self.dist = self.rt.root / "dist"
        self.rt.config_file.write_text(
            "roles:\n  postgres: false\n  redis: false\n  zitadel: false\n"
            "  console_bff: false\n  login: true\nendpoints:\n"
            "  zitadel_api_url: https://auth.example.org/\n"
            "  login_base_uri: https://auth.example.org/ui/v2/login\n"
        )
        self.rt.secrets_file.write_text(
            "ZITADEL_SESSION_COOKIE_SECRET=" + "x" * 32 + "\nZITADEL_MASTERKEY=should-not-pass\n"
        )
        self.rt.load()

    def test_default_and_environment(self):
        self.assertEqual(self.rt.login_dist, REPO.parent / "HonLader-login/dist")
        self.assertNotIn("login_archive", CONFIG_TEMPLATE)
        self.assertNotIn("paths.login_archive", CONFIG_KEYS)
        self.assertEqual(self.rt.env["HONLADER_LOGIN_BASE_URI"], "https://auth.example.org/ui/v2/login/")
        env = self.rt.login_env()
        self.assertNotIn("ZITADEL_MASTERKEY", env)
        self.assertNotIn("CONSOLE_POSTGRES_DSN", env)
        self.assertEqual(env["ZITADEL_API_URL"], "https://auth.example.org")
        self.assertIn("ZITADEL_SERVICE_USER_TOKEN_FILE", env)
        self.rt.secrets["ZITADEL_LOGIN_CLIENT_PAT"] = "test-only"
        self.assertEqual(self.rt.login_env()["ZITADEL_SERVICE_USER_TOKEN"], "test-only")
        self.assertNotIn("ZITADEL_SERVICE_USER_TOKEN_FILE", self.rt.login_env())

    def test_legacy_install_and_incomplete_release_do_not_start(self):
        with self.rt.config_file.open("a") as f:
            f.write(f"paths:\n  login_dist: {self.dist}\n  login_archive: ignored\n")
        self.rt.load()
        legacy = self.rt.root / "login"
        legacy.mkdir()
        (legacy / "server.mjs").touch()
        with self.assertRaisesRegex(RuntimeError, "HonLader-login"):
            self.rt.login_release()
        version = self.dist / "releases/abc"
        (version / ".next/static").mkdir(parents=True)
        (self.dist / "current").symlink_to("releases/abc")
        (version / "server.js").touch()
        (version / ".next/BUILD_ID").write_text("abc")
        with self.assertRaises(RuntimeError):
            self.rt.login_release()
        manifest = {"name": "honlader-login", "basePath": "/ui/v2/login", "buildId": "abc"}
        (version / "honlader-login.json").write_text(json.dumps(manifest))
        with self.assertRaises(RuntimeError):
            self.rt.login_release()
        (version / ".next/server").mkdir()
        (version / "node_modules/next").mkdir(parents=True)
        (version / "node_modules/next/package.json").touch()
        self.assertEqual(self.rt.login_release(), version)
        (version / ".next/BUILD_ID").write_text("different")
        with self.assertRaises(RuntimeError):
            self.rt.login_release()

    def test_cookie_secret_is_required_for_every_key(self):
        for secret in ("", "x" * 31, "y" * 32 + ",short"):
            with self.subTest(length=len(secret)):
                self.rt.env["ZITADEL_SESSION_COOKIE_SECRET"] = secret
                with self.assertRaisesRegex(RuntimeError, "ZITADEL_SESSION_COOKIE_SECRET"):
                    self.rt.login_env()

    def test_login_only_requires_identity_api(self):
        value = self.rt.config_file.read_text().replace("https://auth.example.org/\n", "\n")
        self.rt.config_file.write_text(value)
        with self.assertRaisesRegex(RuntimeError, "zitadel_api_url"):
            self.rt.load()
