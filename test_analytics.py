import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import hl_analytics as analytics
from honlader_server import Runtime, write_caddyfile


class SharedUmamiTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rt = rt = Runtime(Path(tmp.name))
        rt.run_dir.mkdir(parents=True)
        rt.config_file.write_text("roles:\n  umami: true\n  account_web: true\n  account_bff: true\nweb:\n  url: http://localhost:3001\n")
        rt.secrets_file.write_text("HL_UMAMI_DATABASE_URL=postgresql://localhost/analytics\n")
        rt.load()
        self.custom = dict(key="store", orgId="22", name="Store", pages=["home"], origins=["https://store.example.org"])
        self.path = rt.root / "analytics-sites.json"
        self.path.write_text(json.dumps([self.custom]))

    @patch("hl_analytics.subprocess.run")
    def test_one_node_many_sites(self, run):
        run.return_value.returncode = 0
        rt = self.rt
        _, env = analytics.prepare(rt)
        self.assertEqual(run.call_count, 2)
        self.assertNotIn("HL_UMAMI_DATABASE_URL", rt.env)
        self.assertEqual(env["TZ"], "UTC")
        path = Path(env["HL_NODE_CONFIG"])
        first = analytics.read(path, {})
        self.assertEqual(len(set(first["ids"].values())), 4)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(first["sites"][2]["origins"], ["http://localhost:8080"])
        analytics.prepare(rt)
        self.assertEqual(analytics.read(path, {})["ids"], first["ids"])
        manifest = analytics.read(Path(analytics.registry(rt, True)), [])
        self.assertEqual(len(manifest), 1)
        self.assertEqual(len(manifest[0]["sites"]), 4)
        self.path.write_text(json.dumps([{**self.custom, "orgId": "23"}]))
        with self.assertRaises(ValueError):
            analytics.prepare(rt)

    def test_invalid_alias(self):
        self.path.write_text(json.dumps([{**self.custom, "pages": ["home?name=private"]}]))
        with self.assertRaises(ValueError):
            analytics.prepare(self.rt)

    def test_analytics_only_proxy(self):
        rt = self.rt
        rt.config_file.write_text("roles:\n  umami: true\n  postgres: false\n  login: false\n  redis: false\n  zitadel: false\n  console_bff: false\n")
        rt.load()
        cfg = write_caddyfile(rt).read_text()
        self.assertEqual(cfg.count("reverse_proxy"), 1)
        self.assertIn("handle /_hl/analytics/view", cfg)
        self.assertIn("header_up -Cookie", cfg)
        self.assertNotIn("/api/websites", cfg)
