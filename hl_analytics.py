"""One optional headless Umami per host, many isolated websites."""
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import uuid
import time
from urllib.parse import urlparse

PAGES = {
    "login": "accounts loginname password mfa register verify idp device logout signedin",
    "account": "home profile avatar name email phone security password passkeys verification connections activity devices device apps app privacy export delete preferences language appearance help",
    "console": "overview users audit organizations projects analytics actions settings mcp",
}


def private(path, value):
    temp = path.with_suffix(".tmp-" + secrets.token_hex(6))
    with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
        json.dump(value, out, ensure_ascii=False)
    temp.replace(path)


def read(path, default):
    return json.loads(path.read_text()) if path.is_file() else default


def pair_code(data):
    state = read(data / "umami.json", {})
    if not state.get("manager"):
        raise ValueError("Start the upgraded Umami node before pairing")
    code = secrets.token_hex(24)
    private(data / "analytics-pair.json", {"code": code, "expires": int(time.time()) + 600})
    return code


def prepare(rt):
    e, roles = rt.env, rt.roles
    root = rt._resolve_path(rt.cfg.get("HL_UMAMI_ROOT"), Path(__file__).resolve().parent.parent / "umami")
    port = int(e.get("HL_UMAMI_PORT") or 3100)
    node = e.get("HL_NODE_ID") or "local"
    if not re.fullmatch(r"[a-zA-Z][A-Za-z0-9_-]{0,63}", node) or not 1 <= port <= 65535:
        raise ValueError("Invalid analytics node or port")
    path = rt.data / "umami.json"
    state = read(path, {})
    if not state:
        state = dict(owner=str(uuid.uuid4()), token="umami_" + secrets.token_hex(16),
                     secret=secrets.token_hex(32), password=secrets.token_hex(32),
                     databasePassword=secrets.token_hex(24), ids={})
    state.setdefault("manager", secrets.token_hex(32))
    state.update(nodeId=node, nodeName=e.get("HL_NODE_NAME") or node)
    origin = e["HONLADER_ZITADEL_EXTERNAL_URL"].rstrip("/")
    builtin = [key for key, active in [
        ("login", roles["login"]), ("account", roles["account_web"]),
        ("console", roles["web"] or roles["console_bff"])] if active]
    if e.get("HL_SITES"):
        builtin = [k.strip() for k in e["HL_SITES"].split(",") if k.strip() and k != "none"]
    public_origin = e["HONLADER_EXTERNAL_SCHEME"] + "://" + e["HONLADER_CANONICAL_HOST"]
    console_origin = e.get("HONLADER_WEB_URL") or public_origin
    origins = {"console": console_origin, "login": origin, "account": public_origin}
    entries = [dict(key=k, name="HonLader " + k.title(), pages=PAGES[k].split(),
                    origins=list(dict.fromkeys([console_origin, public_origin])) if k == "console" else [origins[k]])
               for k in builtin]
    for extra in read(rt.root / "analytics-sites.json", []):
        if not isinstance(extra, dict) or not isinstance(extra.get("name"), str) or not extra["name"].strip():
            raise ValueError("Expected a site name")
        if extra["key"] in PAGES or not re.fullmatch(r"[0-9]{1,64}", extra["orgId"]):
            raise ValueError("Business sites require a unique key and organization")
        entries.append({k: extra[k] for k in ("key", "name", "orgId", "origins", "pages")})
    for item in state.get("managedSites", []):
        entries.append({**item, "managed": True})
    sites = []
    owners = state.setdefault("siteOwners", {s["key"]: s.get("orgId", "") for s in state.get("sites", [])})
    for entry in entries:
        key = entry["key"]
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", key) or any(s["key"] == key for s in sites):
            raise ValueError("Invalid/duplicate analytics site")
        if not isinstance(entry["pages"], list) or not entry["pages"] or len(entry["pages"]) > 200 or not all(
                re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", p) for p in entry["pages"]):
            raise ValueError("Only fixed page aliases are supported")
        if not isinstance(entry["origins"], list) or not entry["origins"] or any(not re.fullmatch(r"https?://[a-zA-Z0-9.:-]+", o) for o in entry["origins"]):
            raise ValueError("Expected exact origins")
        # Never expose history to another organization when a key is reused.
        owner = entry.get("orgId", "")
        if owners.setdefault(key, owner) != owner:
            raise ValueError("Site organization changed. Use a fresh site key.")
        site_id = state["ids"].setdefault(key, str(uuid.uuid4()))
        sites.append({**entry, "id":site_id, "domain":urlparse(entry["origins"][0]).hostname})
    state["sites"] = sites
    private(path, state)
    dsn = rt.secrets.get("HL_UMAMI_DATABASE_URL")
    if not dsn:
        if not roles["postgres"]:
            raise ValueError("Configure HL_UMAMI_DATABASE_URL for a dedicated external database")
        user = "honlader_analytics"
        if rt.psql_query("postgres", "SELECT 1 FROM pg_roles WHERE rolname='honlader_analytics'") != "1":
            sql = "CREATE ROLE honlader_analytics LOGIN PASSWORD '" + state["databasePassword"] + "';"
            subprocess.run(["psql", "-h", e["HONLADER_PG_HOST"], "-p", e["HONLADER_PG_PORT"],
                            "-U", e.get("ZITADEL_DATABASE_POSTGRES_ADMIN_USERNAME","postgres"),
                            "-d", "postgres", "-v", "ON_ERROR_STOP=1"], input=sql, text=True,
                           env=e, check=True, capture_output=True)
        if rt.psql_query("postgres", "SELECT 1 FROM pg_database WHERE datname='honlader_analytics'") != "1":
            rt.psql_exec("postgres", "CREATE DATABASE honlader_analytics OWNER honlader_analytics")
            rt.psql_exec("postgres", "REVOKE ALL ON DATABASE honlader_analytics FROM PUBLIC")
        dsn = "postgresql://{}:{}@{}:{}/honlader_analytics".format(user, state["databasePassword"], e["HONLADER_PG_HOST"], e["HONLADER_PG_PORT"])
    child = dict(PATH=os.environ["PATH"], HOME=os.environ.get("HOME",""), DATABASE_URL=dsn,
                 TZ="UTC", PGOPTIONS="-c timezone=UTC",
                 APP_SECRET=state["secret"], HL_NODE_CONFIG=str(path), PORT=str(port), NODE_ENV="production",
                 CHECKPOINT_DISABLE="1", SKIP_LOCATION_HEADERS="1")
    for cmd in (["node_modules/.bin/prisma", "migrate", "deploy"], ["node","honlader-node.mjs","--init"]):
        result = subprocess.run(cmd, cwd=root, env=child, capture_output=True, timeout=80)
        if result.returncode:
            raise RuntimeError("Umami initialization failed: " + cmd[0] + " (verify build and dedicated database)")
    manifest = dict(id=node, name=e.get("HL_NODE_NAME") or node,
                    url="http://127.0.0.1:" + str(port), token=state["token"],
                    sites=[{k:v for k,v in s.items() if k in ("key","id","name","orgId","pages","origins","managed","paused")} for s in sites])
    private(rt.data / "analytics-local.json", manifest)
    return root, child


def registry(rt, local):
    path = rt.run_dir / "analytics-nodes.json"
    nodes = read(rt.root / "analytics-nodes.json", [])
    if local:
        entry = read(rt.data / "analytics-local.json", {})
        entry["manager"] = read(rt.data / "umami.json", {})["manager"]
        nodes = [entry] + nodes
    private(path, nodes)
    return str(path)
