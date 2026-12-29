"""GitHub and GitLab: the people's connections, what each agent may use of
them (grants), and the workspaces (clones) the agents work in.

A token is given to an agent only while it runs, and only when a grant says
so. A personal token cannot be narrowed by anyone but its owner, so "read" has
to mean something else for it: the runner fetches the code itself, and the
agent gets no token at all. A GitHub App can be narrowed: its agents get a
one-hour token for the repositories of the grant, and nothing more.

Part of the agent runner (see agent_runner.py).
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import http.client
import ipaddress
import json
import os
import re
import shlex
import shutil
import socket
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import ar_core
import ar_sandbox
from ar_core import AGENT_OF, VAULT, RunnerError, now

GITHUB_API = os.environ.get("MAV_GITHUB_API", "https://api.github.com").rstrip("/")
GITHUB_URL = os.environ.get("MAV_GITHUB_URL", "https://github.com").rstrip("/")
DAY = 86400
MAX_TOKEN_DAYS = 90
REPO_RE = {
    "github": re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}"),
    "gitlab": re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_][A-Za-z0-9_.-]*){1,20}"),
}


def git_provider(provider: str) -> str:
    if provider not in ar_core.GIT_PROVIDERS:
        raise RunnerError(404, "Unknown Git provider.")
    return provider


def check_repo(provider: str, repo) -> str:
    repo = str(repo or "").strip().strip("/")
    if not REPO_RE[git_provider(provider)].fullmatch(repo) or ".." in repo or repo.endswith(".git"):
        raise RunnerError(400, f"“{repo[:80]}” is not a repository name (owner/name).")
    return repo


def gitlab_url() -> str:
    """The GitLab everybody here uses. Chosen by the owner only: the runner
    sends requests to it, so a family member cannot point it anywhere."""
    return (ar_core.get_global("gitlab_url") or os.environ.get("MAV_GITLAB_URL") or "https://gitlab.com").strip().rstrip("/")


def ca_file() -> Path | None:
    """The certificate authority of a private GitLab, given by the owner."""
    path = ar_core.ROOT / "state" / "gitlab-ca.pem"
    return path if path.is_file() else None


def base_url(provider: str) -> str:
    return GITHUB_URL if provider == "github" else gitlab_url()


def clean_gitlab_url(url: str) -> str:
    """An address as people type it: "gitlab.lan" is https://gitlab.lan."""
    url = url.strip() or "https://gitlab.com"
    url = (url if "://" in url else f"https://{url}").rstrip("/")
    try:
        p = urllib.parse.urlparse(url)
        host, _ = p.hostname, p.port  # a port that is not a number raises
    except ValueError:
        host = None
    if (not host or p.scheme not in ("https", "http") or p.username is not None or p.query or p.fragment
            or not re.fullmatch(r"[A-Za-z0-9.:\[\]_-]+", p.netloc) or not re.fullmatch(r"(/[A-Za-z0-9._~-]+)*", p.path)):
        raise RunnerError(400, "Give GitLab's address, like https://gitlab.example.com.")
    return f"{p.scheme}://{p.netloc.lower()}{p.path}"


def refuse_plain(url: str) -> None:
    """Without TLS a token travels in the clear: only on a private network."""
    p = urllib.parse.urlparse(url)
    if p.scheme != "http":
        return
    try:
        found = {ipaddress.ip_address(a[4][0].partition("%")[0]) for a in socket.getaddrinfo(p.hostname, p.port or 80, type=socket.SOCK_STREAM)}
    except (OSError, ValueError) as exc:
        raise RunnerError(502, f"{url} cannot be reached ({p.hostname} has no address here: check the name or its DNS).", kind="unreachable") from exc
    if any(ip.is_global for ip in found):
        raise RunnerError(400, "This address is on the Internet: use https://, or the tokens would travel in the clear.")


def _tls(ca: str = "") -> ssl.SSLContext:
    """What this machine trusts, and an authority the owner gave. People make
    those by hand: they are checked as git and curl do, not to the letter of
    the standard as recent Pythons would."""
    ctx = ssl.create_default_context()
    if ca:
        ctx.load_verify_locations(cadata=ca)
        ctx.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)
        ctx.verify_flags |= getattr(ssl, "VERIFY_X509_PARTIAL_CHAIN", 0)
    return ctx


def probe_gitlab(url: str, ca: str) -> None:
    """Does a GitLab answer there? Asked without any token, and said in words
    that help when it does not."""
    refuse_plain(url)
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=_tls(ca)))
    req = urllib.request.Request(f"{url}/api/v4/version", headers={"Accept": "application/json", "User-Agent": "mav-agent-runner"})
    kind, raw, to = "", b"", ""
    try:
        with opener.open(req, timeout=10) as r:
            code, kind, raw = r.status, r.headers.get("Content-Type", ""), r.read(10_000)
    except urllib.error.HTTPError as exc:
        with exc:
            code, kind, to, raw = exc.code, exc.headers.get("Content-Type", ""), exc.headers.get("Location", ""), exc.read(10_000)
    except (OSError, ValueError, http.client.HTTPException) as exc:
        why = str(getattr(exc, "reason", exc))
        if "CERTIFICATE_VERIFY_FAILED" in why:
            why = ("its certificate is for another name" if "ostname mismatch" in why or "IP address mismatch" in why else
                   "its certificate is not known here: paste the certificate authority that signed it")
        elif "WRONG_VERSION_NUMBER" in why or "RECORD_LAYER" in why:
            why = "it does not speak https there: check the port, or use http:// on a private network"
        elif isinstance(getattr(exc, "reason", None), socket.gaierror):
            why = "this server does not know that name: check its DNS, or give an IP address"
        raise RunnerError(502, f"{url} cannot be reached ({why}).", kind="unreachable") from exc
    if 300 <= code < 400:
        there = urllib.parse.urljoin(f"{url}/", to).split("?")[0].split("/api/v4")[0]
        raise RunnerError(400, f"{url} sends elsewhere: {there[:200]}. Give the address GitLab itself answers at.", kind="unreachable")
    try:
        answer = json.loads(raw)
    except ValueError:
        answer = None
    # Without a token GitLab says 401, in JSON, whatever its version.
    if code not in (200, 401) or "json" not in kind or not isinstance(answer, dict) or not {"message", "version"} & set(answer):
        raise RunnerError(400, f"{url} answers, but not like a GitLab (code {code}). Is it the right address, with no sign-in page in front?",
                          kind="unreachable")


def set_gitlab(url: str | None, ca: str | None, force: bool = False) -> None:
    """The GitLab to use, checked before it is kept. `force`: keep it even if
    it does not answer now."""
    current = gitlab_url()
    url = current if url is None else clean_gitlab_url(url)
    path = ar_core.ROOT / "state" / "gitlab-ca.pem"
    if ca is not None:
        ca = ca.strip() and ca.strip() + "\n"
        if "PRIVATE KEY" in ca:
            raise RunnerError(400, "That is a private key: give only the certificate.")
        try:
            if ca:
                ssl.create_default_context().load_verify_locations(cadata=ca)
        except (ssl.SSLError, ValueError) as exc:
            raise RunnerError(400, "That is not a certificate (PEM, -----BEGIN CERTIFICATE-----).") from exc
    if url != current and ar_core.row("SELECT 1 FROM git_connections WHERE provider='gitlab'"):
        raise RunnerError(409, "Disconnect the GitLab accounts first: their tokens belong to the current address.")
    if url != current or ca:
        try:
            probe_gitlab(url, path.read_text() if ca is None and path.is_file() else ca or "")
        except RunnerError as exc:
            if not force or exc.extra.get("kind") != "unreachable":
                raise
    if url != current:
        ar_core.set_global("gitlab_url", url)
    if ca:
        ar_core.atomic_write(path, ca, mode=0o644)
    elif ca is not None:
        path.unlink(missing_ok=True)


# --------------------------------------------------------------------- HTTP
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect could carry the token to another server."""

    def redirect_request(self, *a, **kw):  # noqa: ARG002
        return None


def _http(provider: str, url: str, *, token: str = "", method: str = "GET", body: dict | None = None,
          form: bool = False, plain: bool = False, timeout: float = 20) -> tuple[object, dict]:
    """`plain`: for the assistant, which reads the answer itself: a text (a
    file, a job's log) comes as it is, a refusal in the server's own words."""
    headers = {"Accept": "application/json", "User-Agent": "mav-agent-runner"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if provider == "github" and url.startswith(GITHUB_API):
        headers["Accept"] = "application/vnd.github+json"
        headers["X-GitHub-Api-Version"] = "2022-11-28"
    data = None
    if body is not None:
        # Signing in (OAuth) is documented with a form, the APIs with JSON.
        data = (urllib.parse.urlencode(body) if form else json.dumps(body)).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded" if form else "application/json"
    if provider == "gitlab":
        refuse_plain(url)
    ctx = _tls(ca_file().read_text() if provider == "gitlab" and ca_file() else "")
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=ctx))
    try:
        with opener.open(urllib.request.Request(url, data=data, method=method, headers=headers), timeout=timeout) as r:
            raw = r.read(20_000_000)
            if plain and raw and "json" not in r.headers.get("Content-Type", ""):
                return raw[:200_000].decode("utf-8", "replace"), {}
            return (json.loads(raw) if raw else None), {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as exc:
        name = "GitHub" if provider == "github" else "GitLab"
        if exc.code == 401:
            raise RunnerError(400, f"{name} refused this token: it is wrong, expired or revoked.", kind="auth") from exc
        if plain:
            with contextlib.suppress(OSError, ValueError):
                said = json.loads(exc.read(20_000))
                why = {k: said[k] for k in ("message", "error", "errors") if said.get(k)} if isinstance(said, dict) else said
                raise RunnerError(400, f"{name} said no ({exc.code}): {json.dumps(why, ensure_ascii=False)[:1000]}") from exc
            raise RunnerError(400, f"{name} said no ({exc.code}).") from exc
        if exc.code in (403, 404):
            raise RunnerError(400, f"{name} says this token has no access to that.", kind="forbidden") from exc
        raise RunnerError(502, f"{name} answered with an error ({exc.code}).") from exc
    except urllib.error.URLError as exc:
        why = str(exc.reason)
        if "CERTIFICATE_VERIFY_FAILED" in why:
            why = "its certificate is not known here: give its certificate authority in Settings → Agents"
        raise RunnerError(502, f"{base_url(provider)} cannot be reached ({why}).") from exc
    except (OSError, ValueError) as exc:
        raise RunnerError(502, f"{base_url(provider)} cannot be reached ({exc}).") from exc


def _epoch(value) -> int | None:
    """A date as GitHub or GitLab writes it, in seconds."""
    text = str(value or "").strip()
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S %Z", "%Y-%m-%d %H:%M:%S %z", "%Y-%m-%d"):
        try:
            d = datetime.strptime(text, fmt)
            return int((d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp())
        except ValueError:
            continue
    return None


# --------------------------------------------------------------- checking a token
def _check_github(token: str) -> dict:
    me, headers = _http("github", f"{GITHUB_API}/user", token=token)
    # A token may be scoped to the user only: /user is enough to prove it.
    try:
        _http("github", f"{GITHUB_API}/user/repos?per_page=1", token=token)
    except RunnerError as exc:
        if exc.extra.get("kind") == "auth":
            raise
    expires = _epoch(headers.get("github-authentication-token-expiration"))
    raw_scopes = headers.get("x-oauth-scopes", "")
    scopes = [x.strip() for x in raw_scopes.split(",") if x.strip()]
    if not scopes:
        if token.startswith("github_pat_"):
            scopes = ["fine-grained"]
        elif token.startswith("ghu_"):
            scopes = ["oauth"]
        else:
            scopes = ["classic"]
    login = str(me.get("login") or "")
    return {"account": login, "expires_at": expires, "scopes": scopes, "name": str(me.get("name") or login),
            "email": f"{me.get('id')}+{login}@users.noreply.github.com"}


def _check_gitlab(token: str) -> dict:
    api = f"{gitlab_url()}/api/v4"
    me, _ = _http("gitlab", f"{api}/user", token=token)
    try:
        info, _ = _http("gitlab", f"{api}/personal_access_tokens/self", token=token)
    except RunnerError as exc:
        if exc.extra.get("kind") == "auth":
            raise
        info = {}
    try:
        _http("gitlab", f"{api}/projects?membership=true&per_page=1", token=token)
    except RunnerError as exc:
        if exc.extra.get("kind") == "auth":
            raise
    scopes = [str(s) for s in info.get("scopes") or []]
    return {"account": str(me.get("username") or ""), "expires_at": _epoch(info.get("expires_at")), "scopes": scopes,
            "name": str(me.get("name") or me.get("username") or ""),
            "email": str(me.get("commit_email") or me.get("email") or me.get("public_email") or "")}


def _jwt(app_id: str, key_pem: str) -> str:
    """The signed note a GitHub App shows to ask for a token."""
    from cryptography.hazmat.primitives import hashes, serialization  # noqa: PLC0415
    from cryptography.hazmat.primitives.asymmetric import padding  # noqa: PLC0415

    def b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    try:
        key = serialization.load_pem_private_key(key_pem.encode(), password=None)
        head = b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
        claims = b64(json.dumps({"iat": now() - 60, "exp": now() + 540, "iss": app_id}).encode())
        return f"{head}.{claims}." + b64(key.sign(f"{head}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256()))
    except (ValueError, TypeError, AttributeError) as exc:
        raise RunnerError(400, "That is not the App's private key (the .pem file GitHub gave you).") from exc


def _app_token(secret: dict, repos: list[str] | None = None, write: bool = False) -> str:
    """A one-hour token of a GitHub App, for these repositories only.

    A write grant asks for no permission subset: the token gets every
    permission the App was installed with (administration included). A read
    grant keeps the standard read-only subset.
    """
    body: dict = {}
    if repos is not None:
        body["repositories"] = [r.split("/", 1)[1] for r in repos]
        if not write:
            body["permissions"] = {"contents": "read", "pull_requests": "read", "issues": "read", "metadata": "read"}
    res, _ = _http("github", f"{GITHUB_API}/app/installations/{secret['installation_id']}/access_tokens",
                   token=_jwt(secret["app_id"], secret["private_key"]), method="POST", body=body)
    return str(res["token"])


# ------------------------------------------------------------- connections
def _limit(provider: str, expires: int | None) -> str:  # noqa: ARG001
    """A token is the user's choice: only an already-expired one is refused.
    Longer or non-expiring tokens are accepted, with a warning."""
    days = None if expires is None else (expires - now()) / DAY
    if days is not None and days <= 0:
        raise RunnerError(400, "This token has already expired.")
    if days is None:
        return "This token has no expiration: it stays valid until you revoke it."
    if days <= MAX_TOKEN_DAYS + 1:
        return ""
    return f"This token lives longer than {MAX_TOKEN_DAYS} days: a shorter one is safer."


def _public(c: dict) -> dict:
    meta = json.loads(c["metadata"])
    return {"id": c["id"], "provider": c["provider"], "mode": c["auth_mode"], "label": c["label"],
            "account": c["account_label"], "status": _state(c), "error": c["error"], "scopes": json.loads(c["scopes"]),
            "expires_at": c["expires_at"], "last_check_at": c["last_check_at"], "warning": meta.get("warning", ""),
            "read_token": _can_only_read(c)}


READ_SCOPES = {"read_api", "read_repository", "read_user", "read_registry"}


def _can_only_read(c: dict) -> bool:
    """Can this connection give a token that writes nothing? A GitHub App
    makes one on demand; a GitLab token says what it may do. What another
    GitHub token may do is not known here: it counts as able to write."""
    if c["auth_mode"] == "github_app":
        return True
    scopes = set(json.loads(c["scopes"]))
    return c["provider"] == "gitlab" and bool(scopes) and not scopes - READ_SCOPES


def _state(c: dict) -> str:
    if c["status"] == "connected" and c["expires_at"] and c["expires_at"] <= now():
        return "expired"
    return c["status"]


def connections(user: str, provider: str = "") -> list[dict]:
    found = ar_core.rows("SELECT * FROM git_connections WHERE user_id=? ORDER BY provider, id", (user,))
    return [c for c in found if not provider or c["provider"] == provider]


def _connection(user: str, cid) -> dict:
    try:
        found = ar_core.row("SELECT * FROM git_connections WHERE id=? AND user_id=?", (int(cid), user))
    except (TypeError, ValueError):
        found = None
    if not found:
        raise RunnerError(404, "That connection does not exist any more.")
    return found


def _pick(user: str, provider: str, cid) -> dict:
    """The connection named, or the only one there is."""
    if cid:
        c = _connection(user, cid)
        if c["provider"] != provider:
            raise RunnerError(404, "That connection does not exist any more.")
        return c
    found = connections(user, provider)
    if len(found) == 1:
        return found[0]
    raise RunnerError(400 if found else 404, "Say which connection." if found else "Nothing is connected.")


def _validate(provider: str, mode: str, payload: dict) -> tuple[dict, dict]:
    """(the secret to keep, what it is) of a token or an App just given."""
    if mode == "github_app":
        if provider != "github":
            raise RunnerError(400, "Only GitHub has Apps.")
        secret = {k: str(payload.get(k) or "").strip() for k in ("app_id", "installation_id", "private_key")}
        if not secret["app_id"].isalnum() or not secret["installation_id"].isdigit() or not secret["private_key"]:
            raise RunnerError(400, "Give the App's id, its installation id and its private key.")
        app, _ = _http("github", f"{GITHUB_API}/app", token=_jwt(secret["app_id"], secret["private_key"]))
        granted, _ = _http("github", f"{GITHUB_API}/app/installations/{secret['installation_id']}",
                           token=_jwt(secret["app_id"], secret["private_key"]))
        rights = granted.get("permissions") or {}
        slug = str(app.get("slug") or "app")
        return secret, {"account": f"{slug}[bot]", "expires_at": None, "scopes": [f"{k}:{v}" for k, v in sorted(rights.items())],
                        "name": f"{slug}[bot]", "email": f"{slug}[bot]@users.noreply.github.com"}
    if mode not in (("pat",) if provider == "github" else ("pat", "bot")):
        raise RunnerError(400, "Unknown way to connect.")
    token = str(payload.get("token") or "").strip()
    if not re.fullmatch(r"[\x21-\x7e]{8,1000}", token):
        raise RunnerError(400, "Paste the whole token.")
    info = _check_github(token) if provider == "github" else _check_gitlab(token)
    info["warning"] = _limit(provider, info["expires_at"])
    return {"token": token}, info


def _store(user: str, provider: str, mode: str, label: str, secret: dict, info: dict, replace: dict | None = None) -> dict:
    label = re.sub(r"\s+", " ", label or "").strip()[:40] or info["account"] or provider
    ref = VAULT.new_ref(provider, user)
    VAULT.put(ref, secret)
    meta = json.dumps({"name": info["name"], "email": info["email"], "warning": info.get("warning", "")})
    values = (mode, label, info["account"], "connected", "", json.dumps(info["scopes"]), ref, info["expires_at"], now(), meta)
    try:
        if replace:
            ar_core.execute("UPDATE git_connections SET auth_mode=?, label=?, account_label=?, status=?, error=?, scopes=?, "
                            "token_ref=?, expires_at=?, last_check_at=?, metadata=? WHERE id=?", (*values, replace["id"]))
            VAULT.drop(replace["token_ref"])
            cid = replace["id"]
        else:
            cid = ar_core.execute(
                "INSERT INTO git_connections (auth_mode, label, account_label, status, error, scopes, token_ref, expires_at, "
                "last_check_at, metadata, user_id, provider) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (*values, user, provider))
    except Exception as exc:
        VAULT.drop(ref)
        if "UNIQUE" in str(exc):
            raise RunnerError(409, f"There is already a connection called “{label}”: give this one another name.") from exc
        raise
    return _public(_connection(user, cid))


# A GitHub sign-in by code (device flow), waiting for the person.
_device: dict[tuple[str, str], dict] = {}


def connect_start(user: str, provider: str, payload: dict) -> dict:
    git_provider(provider)
    mode = str(payload.get("mode") or "pat")
    if mode == "oauth":
        return _device_start(user, provider, payload)
    secret, info = _validate(provider, mode, payload)
    return {"ok": True, "connection": _store(user, provider, mode, str(payload.get("label") or ""), secret, info)}


def _device_start(user: str, provider: str, payload: dict) -> dict:
    client = ar_core.get_global("github_client_id")
    if provider != "github" or not client:
        raise RunnerError(400, "Signing in on GitHub needs the owner to give a GitHub App's client ID first. "
                               "A fine-grained token works without it.")
    try:
        res, _ = _http("github", f"{GITHUB_URL}/login/device/code", method="POST", form=True, body={"client_id": client})
    except RunnerError as exc:
        if exc.extra.get("kind") not in ("auth", "forbidden"):
            raise
        raise RunnerError(400, "GitHub does not know this client ID: the owner has to check it under Git servers.") from exc
    if not res.get("device_code"):
        raise RunnerError(502, str(res.get("error_description") or "GitHub did not start the sign-in."))
    _device[(user, provider)] = {"client": client, "device_code": res["device_code"], "label": str(payload.get("label") or ""),
                                 "next": time.time() + int(res.get("interval") or 5), "interval": int(res.get("interval") or 5),
                                 "until": time.time() + int(res.get("expires_in") or 900)}
    return {"ok": True, "pending": True, "url": str(res.get("verification_uri") or ""), "code": str(res.get("user_code") or "")}


def connect_complete(user: str, provider: str) -> dict:
    """Has the person said yes on GitHub? Asked by the app every few seconds."""
    flow = _device.get((user, provider))
    if not flow:
        raise RunnerError(404, "No sign-in is in progress.")
    if time.time() > flow["until"]:
        _device.pop((user, provider), None)
        raise RunnerError(400, "The sign-in was not finished in time.")
    if time.time() < flow["next"]:
        return {"ok": True, "pending": True}
    flow["next"] = time.time() + flow["interval"]
    res, _ = _http("github", f"{GITHUB_URL}/login/oauth/access_token", method="POST", form=True, body={
        "client_id": flow["client"], "device_code": flow["device_code"],
        "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
    err = res.get("error")
    if err == "slow_down":
        flow["interval"] += 5
        flow["next"] += 5
    if err in ("authorization_pending", "slow_down"):
        return {"ok": True, "pending": True}
    _device.pop((user, provider), None)
    if err or not res.get("access_token"):
        raise RunnerError(400, str(res.get("error_description") or "GitHub refused the sign-in."))
    if not str(res["access_token"]).startswith("ghu_"):
        raise RunnerError(400, "That client ID belongs to an OAuth App, whose tokens open every repository. "
                               "The owner has to give a GitHub App's client ID instead.")
    secret = _oauth_secret(res, flow["client"])
    info = _check_github(secret["token"])
    info["expires_at"] = secret.get("refresh_until")
    return {"ok": True, "connection": _store(user, provider, "oauth", flow["label"], secret, info)}


def _oauth_secret(res: dict, client: str) -> dict:
    return {"token": str(res["access_token"]), "client": client, "refresh": str(res.get("refresh_token") or ""),
            "until": now() + int(res["expires_in"]) if res.get("expires_in") else None,
            "refresh_until": now() + int(res["refresh_token_expires_in"]) if res.get("refresh_token_expires_in") else None}


def disconnect(user: str, provider: str, cid=None) -> dict:
    _device.pop((user, provider), None)
    c = _pick(user, git_provider(provider), cid)
    ar_core.execute("UPDATE agent_grants SET revoked_at=? WHERE connection_id=? AND revoked_at IS NULL", (now(), c["id"]))
    ar_core.execute("DELETE FROM git_connections WHERE id=?", (c["id"],))
    VAULT.drop(c["token_ref"])
    return {"ok": True}


def rotate(user: str, provider: str, payload: dict) -> dict:
    """Another token for the same connection: its grants go on."""
    c = _pick(user, git_provider(provider), payload.get("id"))
    if c["auth_mode"] == "oauth":
        raise RunnerError(400, "Disconnect and sign in on GitHub again.")
    secret, info = _validate(provider, c["auth_mode"], payload)
    if info["account"] != c["account_label"]:
        raise RunnerError(400, f"This token belongs to {info['account']}, not to {c['account_label']}: add it as a new connection.")
    return {"ok": True, "connection": _store(user, provider, c["auth_mode"], c["label"], secret, info, replace=c)}


_refresh_lock = threading.Lock()


def _token(c: dict, repos: list[str] | None = None, write: bool = False) -> str:
    """A working token of this connection, for the runner or for a grant."""
    if _state(c) == "expired":
        raise RunnerError(409, f"The {c['provider']} token “{c['label']}” has expired: replace it in Settings → Agents.", kind="git_auth")
    if c["auth_mode"] == "github_app":
        return _app_token(VAULT.get(c["token_ref"]), repos, write)
    with _refresh_lock:
        secret = VAULT.get(c["token_ref"])
        # A run may last: never hand over a token about to end.
        if secret.get("refresh") and (secret.get("until") or 0) - now() < 3 * 3600:
            res, _ = _http("github", f"{GITHUB_URL}/login/oauth/access_token", method="POST", form=True, body={
                "client_id": secret["client"], "grant_type": "refresh_token", "refresh_token": secret["refresh"]})
            if not res.get("access_token"):
                _mark(c, "expired", "Sign in on GitHub again.")
                raise RunnerError(409, "The GitHub sign-in has expired: sign in again in Settings → Agents.", kind="git_auth")
            secret = _oauth_secret(res, secret["client"])
            VAULT.put(c["token_ref"], secret)
            ar_core.execute("UPDATE git_connections SET expires_at=? WHERE id=?", (secret["refresh_until"], c["id"]))
    return secret["token"]


def _mark(c: dict, status: str, error: str = "") -> None:
    ar_core.execute("UPDATE git_connections SET status=?, error=?, last_check_at=? WHERE id=?", (status, error, now(), c["id"]))


def integrations(user: str, refresh: bool = False) -> dict:
    if refresh:
        for c in connections(user):
            try:
                token = _token(c)
                url = f"{GITHUB_API}/user" if c["provider"] == "github" else f"{gitlab_url()}/api/v4/user"
                if c["auth_mode"] != "github_app":
                    _http(c["provider"], url, token=token)
                _mark(c, "connected")
            except RunnerError as exc:
                if exc.extra.get("kind") == "auth":
                    _mark(c, "error", str(exc))
    return {"connections": [_public(c) for c in connections(user)],
            "github": {"url": GITHUB_URL, "oauth": bool(ar_core.get_global("github_client_id"))},
            "gitlab": {"url": gitlab_url(), "ca": bool(ca_file())}}


def repos(user: str, provider: str, cid=None, query: str = "") -> list[dict]:
    """The repositories a connection opens, most recently used first."""
    c = _pick(user, git_provider(provider), cid)
    token = _token(c)
    out: list[dict] = []
    for page in range(1, 6):
        if provider == "gitlab":
            q = urllib.parse.urlencode({"membership": "true", "simple": "true", "per_page": 100, "page": page,
                                        "order_by": "last_activity_at", **({"search": query} if query else {})})
            batch, _ = _http(provider, f"{gitlab_url()}/api/v4/projects?{q}", token=token)
            out += [{"repo": r["path_with_namespace"], "default_branch": r.get("default_branch") or ""} for r in batch]
        else:
            app = c["auth_mode"] == "github_app"
            path = "installation/repositories" if app else "user/repos"
            batch, _ = _http(provider, f"{GITHUB_API}/{path}?per_page=100&page={page}{'' if app else '&sort=pushed'}", token=token)
            batch = batch["repositories"] if app else batch
            out += [{"repo": r["full_name"], "default_branch": r.get("default_branch") or "",
                     "write": bool((r.get("permissions") or {}).get("push", True))} for r in batch]
        if len(batch) < 100:
            break
    return [r for r in out if query.lower() in r["repo"].lower()]


def mav_connections(user: str) -> dict:
    """The Git accounts Mav can use in a conversation (never the tokens)."""
    out = integrations(user)
    return {"connections": out["connections"], "github": out["github"], "gitlab": out["gitlab"]}


def mav_repos(user: str, provider: str | None = None, cid=None, query: str = "") -> list[dict]:
    """What the accounts open, those of every one of them unless one is named."""
    given = [_connection(user, cid)] if cid else connections(user, git_provider(provider) if provider else "")
    out: dict[tuple, dict] = {}
    failed: RunnerError | None = None
    for c in given:
        try:
            for r in repos(user, c["provider"], c["id"], query):
                out.setdefault((c["provider"], r["repo"]), {"provider": c["provider"], "connection": c["id"], **r})
        except RunnerError as exc:
            failed = exc
    if failed and not out:
        raise failed
    return list(out.values())


def mav_request(user: str, payload: dict) -> dict:
    """One GitHub/GitLab API request, as Mav, with the user's own connection."""
    provider = git_provider(str(payload.get("provider") or ""))
    method = str(payload.get("method") or "GET").upper()
    if method not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
        raise RunnerError(400, "Unknown HTTP method.")
    path = str(payload.get("path") or "").strip()
    if (not path.startswith("/") or path.startswith("//") or "://" in path
            or ".." in path.split("?", 1)[0].split("/")):
        raise RunnerError(400, "Give an API path starting with /.")
    c = _pick(user, provider, payload.get("connection"))
    token = _token(c)
    base = GITHUB_API if provider == "github" else f"{gitlab_url()}/api/v4"
    if provider == "gitlab" and path.startswith("/api/v4/"):
        path = path.removeprefix("/api/v4")  # written in full, as GitLab's documentation does
    path = urllib.parse.quote(path, safe="/%?&=:,;+@!$'()*~[]")
    body = payload.get("body")
    if body is not None and not isinstance(body, dict):
        raise RunnerError(400, "A request body must be a JSON object.")
    res, _ = _http(provider, base + path, token=token, method=method, body=body, plain=True)
    return {"ok": True, "data": res}


def _repo_info(c: dict, repo: str, token: str) -> dict:
    if c["provider"] == "github":
        r, _ = _http("github", f"{GITHUB_API}/repos/{repo}", token=token)
        return {"default_branch": r.get("default_branch") or "main"}
    r, _ = _http("gitlab", f"{gitlab_url()}/api/v4/projects/{urllib.parse.quote(repo, safe='')}", token=token)
    return {"default_branch": r.get("default_branch") or "main"}


# ------------------------------------------------------------------ grants
def _grant_view(g: dict) -> dict:
    state = "revoked" if g["revoked_at"] else "expired" if g["expires_at"] and g["expires_at"] <= now() else "active"
    return {"id": g["id"], "agent": g["agent"], "provider": g["provider"], "connection": g["connection_id"],
            "repos": json.loads(g["repos"]), "mode": g["mode"], "expires_at": g["expires_at"],
            "created_at": g["created_at"], "status": state}


def grants(user: str) -> list[dict]:
    return [_grant_view(g) for g in ar_core.rows(
        "SELECT * FROM agent_grants WHERE user_id=? AND revoked_at IS NULL ORDER BY agent, provider", (user,))]


def grant(user: str, payload: dict) -> dict:
    """What one agent may do with one provider. A new grant replaces the
    agent's previous one for that provider."""
    agent, provider = str(payload.get("agent") or ""), git_provider(str(payload.get("provider") or ""))
    if agent not in ar_core.PROVIDER_OF:
        raise RunnerError(400, "Choose an agent.")
    mode = str(payload.get("mode") or "read")
    if mode not in ("read", "write"):
        raise RunnerError(400, "Choose read or write.")
    c = _pick(user, provider, payload.get("connection"))
    names = payload.get("repos") if isinstance(payload.get("repos"), list) else []
    names = sorted({check_repo(provider, r) for r in names})
    if not names:
        raise RunnerError(400, "Choose at least one repository.")
    if len(names) > 50:
        raise RunnerError(400, "Fifty repositories at most.")
    if c["auth_mode"] == "github_app" and len({n.split("/")[0].lower() for n in names}) > 1:
        raise RunnerError(400, "A GitHub App's installation covers one account: choose repositories of the same one.")
    token = _token(c)
    for name in names:
        try:
            _repo_info(c, name, token)
        except RunnerError as exc:
            raise RunnerError(400, f"“{c['label']}” cannot open {name}: {exc}") from exc
    try:
        days = int(payload.get("days") or MAX_TOKEN_DAYS)
    except (TypeError, ValueError):
        days = MAX_TOKEN_DAYS
    expires = now() + max(1, min(days, MAX_TOKEN_DAYS)) * DAY
    with ar_core.db() as con:
        con.execute("UPDATE agent_grants SET revoked_at=? WHERE user_id=? AND agent=? AND provider=? AND revoked_at IS NULL",
                    (now(), user, agent, provider))
        gid = con.execute("INSERT INTO agent_grants (user_id, agent, provider, connection_id, repos, mode, expires_at, created_at) "
                          "VALUES (?,?,?,?,?,?,?,?)",
                          (user, agent, provider, c["id"], json.dumps(names), mode, expires, now())).lastrowid
    return {"ok": True, "grant": next(g for g in grants(user) if g["id"] == gid)}


def revoke(user: str, gid) -> dict:
    if not ar_core.row("SELECT 1 FROM agent_grants WHERE id=? AND user_id=? AND revoked_at IS NULL", (gid, user)):
        raise RunnerError(404, "That grant does not exist any more.")
    ar_core.execute("UPDATE agent_grants SET revoked_at=? WHERE id=?", (now(), gid))
    return {"ok": True}


def for_run(user: str, provider: str, read_only: bool = False) -> tuple[list[dict], list[str]]:
    """What the grants of an agent give to its run: ([{provider, host, token,
    repos, mode}], what to tell the person). `read_only`: a run that may
    change nothing here may change nothing on the server either, so a grant
    to write counts as one to read."""
    out, notes = [], []
    for g in grants(user):
        if g["agent"] != AGENT_OF[provider]:
            continue
        name = "GitHub" if g["provider"] == "github" else "GitLab"
        if g["status"] == "expired":
            notes.append(f"The {name} access of this agent has expired: it runs without it. Renew it in Settings → Agents.")
            continue
        try:
            c = _connection(user, g["connection"])
            if g["provider"] == "gitlab":
                refuse_plain(base_url("gitlab"))
            mode = "read" if read_only else g["mode"]
            if mode == "read" and not _can_only_read(c):
                continue  # this token can write: a reading agent does not get it
            out.append({"provider": g["provider"], "url": base_url(g["provider"]), "repos": g["repos"], "mode": mode,
                        "token": _token(c, g["repos"], mode == "write"), "account": c["account_label"],
                        "identity": json.loads(c["metadata"])})
        except RunnerError as exc:
            notes.append(f"{name}: {exc}")
    return out, notes


# ----------------------------------------------------------- git, for a run
HELPER = """#!/bin/sh
# Answers git when it needs a password, for the repositories of the grant only.
[ "$1" = get ] || exit 0
proto= host= path=
while IFS='=' read -r key value; do
  [ -n "$key" ] || break
  case "$key" in protocol) proto=$value ;; host) host=$value ;; path) path=${value%.git} ;; esac
done
"""

PRE_PUSH = """#!/bin/sh
# Work goes to its own branch, and history is never rewritten. (The server's
# protected branches are the real lock; this says it early and clearly.)
none=0000000000000000000000000000000000000000
while read -r _ local_sha remote_ref remote_sha; do
  case "$remote_ref" in
    refs/heads/main|refs/heads/master%s) echo "Mav: push to a branch of your own, then open a merge request." >&2; exit 1 ;;
  esac
  [ "$local_sha" = "$none" ] && { echo "Mav: deleting a branch on the server is not allowed." >&2; exit 1; }
  [ "$remote_sha" = "$none" ] || git merge-base --is-ancestor "$remote_sha" "$local_sha" 2>/dev/null ||
    { echo "Mav: force pushing is not allowed." >&2; exit 1; }
done
exit 0
"""


COMMIT_MSG = """#!/bin/sh
# The commits are the person's: a tool does not sign them.
sed -i -E '/^Co-authored-by: .*(@anthropic\\.com|@openai\\.com)/Id; /^(.. )?Generated with .*(Claude|Codex)/Id' "$1"
"""


def write_setup(folder: Path, given: list[dict], default_branch: str = "", identity: dict | None = None,
                workspace: str = "") -> dict:
    """Git's configuration for one run, in the run's own folder (seen read
    only at /run/mav, deleted after). The tokens are not in it: they go in the
    environment, returned here."""
    env: dict[str, str] = {"GIT_CONFIG_GLOBAL": f"{ar_sandbox.RUN}/gitconfig", "GIT_CONFIG_NOSYSTEM": "1"}
    (folder / "bin").mkdir(mode=0o700, exist_ok=True)
    (folder / "hooks").mkdir(mode=0o700, exist_ok=True)
    helper = HELPER
    ident = identity or (given[0]["identity"] if given else {})
    lines = ["[user]", f"\tname = {_quoted(ident.get('name') or 'Mav')}",
             f"\temail = {_quoted(ident.get('email') or 'mav@localhost')}",
             "[init]", "\tdefaultBranch = main", "[push]", "\tautoSetupRemote = true",
             "[core]", f"\thooksPath = {ar_sandbox.RUN}/hooks"]
    if workspace:
        lines += ["[safe]", f"\tdirectory = {_quoted(workspace)}"]
    for g in given:
        # A GitLab may live under a path (https://example.com/gitlab): git asks
        # with the host and the whole path.
        at = urllib.parse.urlparse(g["url"])
        host, root, under = at.netloc, f"{at.scheme}://{at.netloc}", at.path.strip("/")
        var = "GITHUB_TOKEN" if g["provider"] == "github" else "GITLAB_TOKEN"
        env[var] = g["token"]
        if g["provider"] == "github":
            env["GH_TOKEN"] = g["token"]
        else:
            env["GITLAB_HOST"] = g["url"]
        login = "x-access-token" if g["provider"] == "github" else "oauth2"
        allowed = "|".join(shlex.quote(f"{under}/{r}" if under else r) for r in g["repos"])
        helper += (f"case \"$proto://$host\" in {shlex.quote(root)}) case \"$path\" in {allowed}) "
                   f"printf 'username={login}\\npassword=%s\\n' \"${var}\" ;; esac ;; esac\n")
        lines += [f'[credential "{root}"]', f"\thelper = {ar_sandbox.RUN}/bin/git-credential-mav", "\tuseHttpPath = true",
                  f'[url "{g["url"]}/"]', f"\tinsteadOf = git@{host}:", f"\tinsteadOf = ssh://git@{host}/"]
    if ca_file():
        shutil.copyfile(ca_file(), folder / "gitlab-ca.pem")
        lines += [f'[http "{gitlab_url()}"]', f"\tsslCAInfo = {ar_sandbox.RUN}/gitlab-ca.pem"]
        known = _system_cas()
        if known and any(g["provider"] == "gitlab" for g in given):
            # For glab, curl and the like, to open a merge request there: the
            # usual authorities and this one.
            (folder / "ca-bundle.pem").write_text(f"{known.rstrip()}\n{ca_file().read_text()}")
            env.update(dict.fromkeys(("SSL_CERT_FILE", "CURL_CA_BUNDLE", "REQUESTS_CA_BUNDLE", "NODE_EXTRA_CA_CERTS"),
                                     f"{ar_sandbox.RUN}/ca-bundle.pem"))
    (folder / "gitconfig").write_text("\n".join(lines) + "\n")
    extra = f"|refs/heads/{default_branch}" if re.fullmatch(r"[\w./-]+", default_branch) else ""
    for path, text in ((folder / "bin" / "git-credential-mav", helper), (folder / "hooks" / "pre-push", PRE_PUSH % extra),
                       (folder / "hooks" / "commit-msg", COMMIT_MSG)):
        path.write_text(text)
        path.chmod(0o700)
    return env


def _system_cas() -> str:
    """The certificate authorities this machine trusts, in one text."""
    for path in (os.environ.get("SSL_CERT_FILE"), ssl.get_default_verify_paths().cafile,
                 "/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt"):
        with contextlib.suppress(OSError):
            if path and (text := Path(path).read_text("utf-8", "replace")).strip():
                return text
    return ""


def _quoted(value: str) -> str:
    return '"' + re.sub(r"[\x00-\x1f]", " ", str(value)).replace("\\", "\\\\").replace('"', '\\"') + '"'


# -------------------------------------------------------------- workspaces
_ws_locks: dict[tuple[str, str], threading.Lock] = {}
_ws_guard = threading.Lock()


def ws_lock(user: str, wid: str) -> threading.Lock:
    """One thing at a time in a workspace."""
    with _ws_guard:
        return _ws_locks.setdefault((user, wid), threading.Lock())


def ws_id(provider: str, repo: str) -> str:
    name = f"{provider}--{repo.replace('/', '--')}"
    # a/b--c and a--b/c must not end up in the same folder.
    return f"{name}--{hashlib.sha256(repo.encode()).hexdigest()[:8]}" if "--" in repo else name


def parse_workspace(value: str) -> tuple[str, str]:
    """"github:owner/name" → ("github", "owner/name")."""
    provider, _, repo = str(value or "").partition(":")
    return git_provider(provider), check_repo(provider, repo)


def workspace(user: str, wid: str) -> dict:
    found = ar_core.row("SELECT * FROM workspaces WHERE user_id=? AND id=?", (user, str(wid)))
    if not found:
        raise RunnerError(404, "That workspace does not exist any more.")
    return found


def ws_path(user: str, wid: str) -> Path:
    return ar_core.user_dir(user, "workspaces") / wid


def mirror_path(user: str, wid: str) -> Path:
    return ar_core.user_dir(user, "mirrors") / f"{wid}.git"


def inside(wid: str) -> str:
    """Where a workspace is seen by the agent. One path each: the CLIs keep
    their notes by folder, and two repositories must not share them."""
    return f"/workspace/{wid}"


def _git(args: list[str], env: dict, cwd: Path | None = None, timeout: float = 900) -> str:
    """git with the runner's own set-up, only ever on the mirrors, which no
    agent can write to: a repository's configuration can run commands."""
    try:
        p = subprocess.run(["git", *args], env=env, cwd=cwd, capture_output=True, text=True, errors="replace",
                           timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as exc:
        raise RunnerError(504, "Git took too long.") from exc
    if p.returncode:
        line = next((x for x in reversed(p.stderr.strip().splitlines()) if x.strip()), "git failed")
        raise RunnerError(502, f"Git: {ar_core.Redactor(env.get('MAV_GIT_TOKEN') and [env['MAV_GIT_TOKEN']] or []).clean(line)[:240]}")
    return p.stdout


def _fetch_mirror(user: str, provider: str, repo: str, wid: str) -> str:
    """Bring the runner's own bare copy up to date; its default branch."""
    c, token = _opener(user, provider, repo)
    branch = _repo_info(c, repo, token)["default_branch"]
    login = "x-access-token" if provider == "github" else "oauth2"
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/nonexistent", "LANG": "C.UTF-8", "GIT_TERMINAL_PROMPT": "0",
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "MAV_GIT_TOKEN": token,
           **{k: os.environ[k] for k in ar_sandbox.PASSED_ENV if os.environ.get(k)}}
    # The token stays in the environment: a command line can be read by all.
    opts = ["-c", "credential.helper=", "-c",
            f"credential.helper=!f() {{ [ \"$1\" = get ] && printf 'username={login}\\npassword=%s\\n' \"$MAV_GIT_TOKEN\"; }}; f",
            "-c", "http.followRedirects=false", "-c", "protocol.allow=never", "-c", "protocol.https.allow=always"]
    # Plain http: a GitLab on a private network (refuse_plain, asked just above
    # by _repo_info), or the tests' local server.
    if os.environ.get("MAV_GIT_INSECURE") or (provider == "gitlab" and gitlab_url().startswith("http://")):
        opts += ["-c", "protocol.http.allow=always"]
    if provider == "gitlab" and ca_file():
        opts += ["-c", f"http.sslCAInfo={ca_file()}"]
    mirror, url = mirror_path(user, wid), f"{base_url(provider)}/{repo}.git"
    if not (mirror / "HEAD").exists():
        shutil.rmtree(mirror, ignore_errors=True)
        _git(["init", "--bare", "-q", str(mirror)], env)
    _git([*opts, "fetch", "-q", "--prune", "--no-tags", url, "+refs/heads/*:refs/heads/*"], env, cwd=mirror)
    if _git(["for-each-ref", "--format=%(refname)", f"refs/heads/{branch}"], env, cwd=mirror).strip():
        _git(["symbolic-ref", "HEAD", f"refs/heads/{branch}"], env, cwd=mirror)
    return branch


def _opener(user: str, provider: str, repo: str) -> tuple[dict, str]:
    """A connection that opens this repository, and its token: those of the
    grants that name it first, then any other."""
    named = {g["connection"] for g in grants(user) if g["provider"] == provider and repo in g["repos"]}
    found = sorted(connections(user, provider), key=lambda c: c["id"] not in named)
    if not found:
        raise RunnerError(409, f"Connect {'GitHub' if provider == 'github' else 'GitLab'} first (Settings → Agents).", kind="git_auth")
    last: RunnerError | None = None
    for c in found:
        try:
            token = _token(c, [repo] if c["auth_mode"] == "github_app" else None)
            _repo_info(c, repo, token)
            return c, token
        except RunnerError as exc:
            last = exc
    raise RunnerError(400, f"None of your connections opens {repo}. {last}", kind="git_auth")


def in_workspace(user: str, wid: str, script: str, timeout: float = 300, mirror: bool = False,
                 environment: dict | None = None) -> tuple[int, str]:
    """A small shell script in a workspace, in the box and without any token:
    what the agent left there (hooks, filters, configuration) runs there too."""
    binds = [(ws_path(user, wid), inside(wid), True)]
    if mirror:
        binds.append((mirror_path(user, wid), "/mirror", False))
    code, out, err = ar_sandbox.run(["/bin/sh", "-ec", script], binds=binds, cwd=inside(wid), timeout=timeout, environment={
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_COUNT": "3", "GIT_CONFIG_KEY_0": "safe.directory", "GIT_CONFIG_VALUE_0": "*",
        "GIT_CONFIG_KEY_1": "user.name", "GIT_CONFIG_VALUE_1": "Mav", "GIT_CONFIG_KEY_2": "user.email",
        "GIT_CONFIG_VALUE_2": "mav@localhost", "GIT_OPTIONAL_LOCKS": "0", **(environment or {})})
    return code, (out or err).strip() if code else out.strip()


def clone(user: str, provider: str, repo: str) -> dict:
    """Clone a repository, or bring the workspace that exists up to date. The
    files being worked on are never touched: only the known state of the
    server (origin/…) moves."""
    git_provider(provider)
    repo = check_repo(provider, repo)
    wid = ws_id(provider, repo)
    ar_sandbox.require()
    lock = ws_lock(user, wid)
    if not lock.acquire(timeout=1):
        raise RunnerError(409, "An agent is working in this workspace: wait for it to finish.", kind="busy")
    try:
        return ensure(user, provider, repo)
    finally:
        lock.release()


def ensure(user: str, provider: str, repo: str) -> dict:
    """`clone`, for a caller that holds the workspace's lock."""
    wid, url = ws_id(provider, repo), f"{base_url(provider)}/{repo}.git"
    branch = _fetch_mirror(user, provider, repo, wid)
    path = ws_path(user, wid)
    quoted = shlex.quote(branch)
    if not (path / ".git").exists():
        shutil.rmtree(path, ignore_errors=True)
        path.mkdir(mode=0o700)
        script = (f"git init -q -b {quoted} .\ngit remote add origin {shlex.quote(url)}\n"
                  "git fetch -q /mirror '+refs/heads/*:refs/remotes/origin/*'\n"
                  f"if git rev-parse -q --verify origin/{quoted} >/dev/null; then git checkout -q -B {quoted} origin/{quoted}; "
                  f"git remote set-head origin {quoted}; fi")
    else:
        script = (f"git remote set-url origin {shlex.quote(url)} 2>/dev/null || git remote add origin {shlex.quote(url)}\n"
                  "git fetch -q --prune /mirror '+refs/heads/*:refs/remotes/origin/*'")
    code, out = in_workspace(user, wid, script, mirror=True, timeout=600)
    if code:
        raise RunnerError(502, f"Git: {out.splitlines()[-1][:200] if out else 'the workspace could not be made'}")
    ar_core.execute("INSERT INTO workspaces (user_id, id, provider, repo, url, default_branch, created_at, updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(user_id, id) DO UPDATE SET default_branch=excluded.default_branch, "
                    "updated_at=excluded.updated_at, url=excluded.url", (user, wid, provider, repo, url, branch, now(), now()))
    return ws_view(user, workspace(user, wid))


def ws_view(user: str, w: dict, detail: bool = True) -> dict:
    out = {"id": w["id"], "ref": f"{w['provider']}:{w['repo']}", "provider": w["provider"], "repo": w["repo"],
           "default_branch": w["default_branch"], "updated_at": w["updated_at"]}
    if detail:
        out.update(state(user, w["id"]))
    return out


def state(user: str, wid: str) -> dict:
    """The branch, how many files changed, how many commits the server does
    not have."""
    code, out = in_workspace(user, wid, "git symbolic-ref -q --short HEAD || echo; git status --porcelain | wc -l; "
                                        "git rev-list --count --branches --not --remotes", timeout=60)
    lines = out.splitlines()
    if code or len(lines) < 3:
        return {"branch": "", "changed": None, "unpushed": None}
    return {"branch": lines[0].strip(), "changed": int(lines[1]), "unpushed": int(lines[2])}


def workspaces(user: str) -> list[dict]:
    found = ar_core.rows("SELECT * FROM workspaces WHERE user_id=? ORDER BY updated_at DESC", (user,))
    return [ws_view(user, w, detail=not ar_sandbox.problem()) for w in found]


def show(user: str, wid: str) -> dict:
    """What there is to see of a workspace: its last commits and what changed."""
    w = workspace(user, wid)
    base = shlex.quote(f"origin/{w['default_branch']}")
    _, log = in_workspace(user, wid, "git log -n 15 --format='%h %s (%cr)' 2>/dev/null || true", timeout=60)
    _, diff = in_workspace(user, wid, f"git diff --no-ext-diff --no-textconv \"$(git merge-base HEAD {base} 2>/dev/null || echo HEAD)\" "
                                      "2>/dev/null | head -c 200000 || true", timeout=60)
    red = ar_core.Redactor()
    return {**ws_view(user, w), "log": red.clean(log), "diff": red.clean(diff)}


def delete_workspace(user: str, wid: str, force: bool = False) -> dict:
    w = workspace(user, wid)
    lock = ws_lock(user, wid)
    if not lock.acquire(timeout=1):
        raise RunnerError(409, "An agent is working in this workspace: wait for it to finish.", kind="busy")
    try:
        if not force:
            st = state(user, w["id"])
            if st["changed"] != 0 or st["unpushed"] != 0:
                raise RunnerError(409, "This workspace holds work that is not on the server.", kind="unsaved")
        shutil.rmtree(ws_path(user, wid), ignore_errors=True)
        shutil.rmtree(mirror_path(user, wid), ignore_errors=True)
        ar_core.execute("DELETE FROM workspaces WHERE user_id=? AND id=?", (user, wid))
    finally:
        lock.release()
    return {"ok": True}


def new_branch(user: str, w: dict, slug: str) -> str:
    """Put a new task on a branch of its own, from the server's latest state.
    Work left unfinished stays where it is: the task goes on from there."""
    st = state(user, w["id"])
    if st["branch"].startswith("agent/") and st["changed"]:
        return st["branch"]
    slug = re.sub(r"[^a-z0-9]+", "-", slug.lower()).strip("-")[:40].strip("-") or "task"
    name = f"agent/{slug}-{time.strftime('%Y%m%d-%H%M%S')}"
    start = "" if st["changed"] else f" {shlex.quote('origin/' + w['default_branch'])}"
    code, out = in_workspace(user, w["id"], f"git rev-parse -q --verify HEAD >/dev/null || exec git checkout -q -b {name}\n"
                                            f"git checkout -q --no-track -b {name}{start}")
    if code:
        raise RunnerError(502, f"Git: {out.splitlines()[-1][:200] if out else 'no branch could be made'}")
    return name


def back_to(user: str, w: dict, name: str) -> bool:
    """Put a conversation that goes on back on its own branch, when nothing
    is in the way. False when the workspace stays where it is."""
    st = state(user, w["id"])
    if st["branch"] == name:
        return True
    if st["changed"] or not re.fullmatch(r"agent/[a-z0-9-]{1,80}", name):
        return False
    code, _ = in_workspace(user, w["id"], f"git checkout -q {name} --")
    return code == 0
