"""The box every command of an agent runs in (bubblewrap).

An agent runs what a model decides, in repositories other people write in. In
its box it sees the system's programs (read only), its own home for this one
account and this one CLI, and one workspace. Not the vault, not the other
accounts, not the runner, not Mav: they are not there at all. So the box does
not depend on the good will of the CLI, whose own sandbox comes on top.

The runner's own access folder (`ACCESS`) may add the machine's tools: the
Docker socket, a kubeconfig and SSH keys copied there by the web app. They are
the owner's choice; the rest of the machine stays out of reach.

There is no way around it: without bubblewrap, nothing runs.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from ar_core import ROOT, RunnerError

HOME = "/home/agent"  # the agent's home, inside
RUN = "/run/mav"      # this run's own files (Git set-up, attachments), read only
ACCESS = ROOT / "access"  # host tools the web app makes available (docker, kube, ssh)
DOCKER_SOCK = Path("/var/run/docker.sock")  # the host's daemon, when there is one

# The parts of /etc programs need: names, DNS, certificates, the linker.
ETC = ("alternatives", "ca-certificates", "ca-certificates.conf", "crypto-policies", "group", "host.conf", "hosts",
       "ld.so.cache", "ld.so.conf", "ld.so.conf.d", "localtime", "mime.types", "nsswitch.conf", "passwd", "pki",
       "protocols", "resolv.conf", "services", "ssl", "timezone")
# A proxy in front of the machine applies to the agents too.
PASSED_ENV = ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
              "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS", "TZ")


def bwrap_path() -> str:
    return os.environ.get("MAV_BWRAP") or shutil.which("bwrap") or "/usr/bin/bwrap"


def _system() -> list[str]:
    out = ["--ro-bind", "/usr", "/usr"]
    for name in ("bin", "sbin", "lib", "lib32", "lib64", "libx32"):
        path = Path("/") / name
        if path.is_symlink():
            out += ["--symlink", os.readlink(path), str(path)]
        elif path.is_dir():
            out += ["--ro-bind", str(path), str(path)]
    for name in ETC:
        out += ["--ro-bind-try", f"/etc/{name}", f"/etc/{name}"]
    # More tools for the agents (a Node or a Go outside /usr…): a list of
    # folders, shown read only. Never a folder that holds the runner's state.
    for extra in filter(None, os.environ.get("MAV_SANDBOX_TOOLS", "").split(":")):
        real = os.path.realpath(extra)
        if os.path.isabs(extra) and not str(ROOT.resolve()).startswith(real) and not real.startswith(str(ROOT.resolve())):
            out += ["--ro-bind-try", extra, extra]
    for name in ("SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS"):
        if os.access(os.environ.get(name) or "", os.R_OK):  # one it cannot read would stop the box
            out += ["--ro-bind-try", os.environ[name], os.environ[name]]
    return out


def docker_socket() -> Path | None:
    """The host's Docker socket, when this account may use it."""
    try:
        if DOCKER_SOCK.exists() and os.access(DOCKER_SOCK, os.R_OK | os.W_OK):
            return DOCKER_SOCK
    except OSError:
        pass
    return None


def command(argv: list[str], *, home: Path | None = None, binds: list[tuple[Path, str, bool]] = (),
            cwd: str = HOME) -> list[str]:
    """`argv` in its box. `binds`: (folder outside, path inside, writable).
    The environment is given to the process (see `env`), never on this command
    line: anybody on the machine can read a command line."""
    cmd = [bwrap_path(), "--die-with-parent", "--new-session",
           "--unshare-user", "--unshare-pid", "--unshare-ipc", "--unshare-uts", "--unshare-cgroup-try",
           "--hostname", "mav-agent",
           "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/run", "--dir", HOME]
    cmd += _system()
    if home is not None:
        cmd += ["--bind", str(home), HOME]
    sock = docker_socket()
    if sock is not None:
        cmd += ["--bind", str(sock), "/run/docker.sock"]
    for outside, inside, writable in binds:
        cmd += ["--bind" if writable else "--ro-bind", str(outside), inside]
    return cmd + ["--chdir", cwd, "--", *argv]


def env(extra: dict | None = None) -> dict:
    """A fresh environment: nothing of the runner's own (its token above all)."""
    path = [p for p in os.environ.get("MAV_SANDBOX_TOOLS", "").split(":") if p]
    out = {"HOME": HOME, "USER": "agent", "LOGNAME": "agent", "SHELL": "/bin/bash", "LANG": "C.UTF-8",
           "TERM": "dumb", "NO_COLOR": "1", "CI": "1", "GIT_TERMINAL_PROMPT": "0",
           "PATH": ":".join([f"{RUN}/bin", *path, *(f"{p}/bin" for p in path), "/usr/local/bin", "/usr/bin", "/bin"])}
    out.update({k: os.environ[k] for k in PASSED_ENV if os.environ.get(k)})
    if docker_socket() is not None:
        out["DOCKER_HOST"] = "unix:///run/docker.sock"
    out.update(extra or {})
    return out


_probe = {"at": 0.0, "error": ""}
_probe_lock = threading.Lock()


def problem(refresh: bool = False) -> str:
    """Why the box cannot be made here ("" when it can). Checked once, then
    again every minute while it fails."""
    with _probe_lock:
        fresh = _probe["at"] and (not _probe["error"] or time.time() - _probe["at"] < 60)
        if fresh and not refresh:
            return _probe["error"]
        try:
            p = subprocess.run(command(["true"], cwd="/"), env=env(), capture_output=True, text=True, timeout=15)
            error = "" if p.returncode == 0 else (p.stderr.strip().splitlines() or ["unknown reason"])[-1][:200]
        except FileNotFoundError:
            error = "bubblewrap is not installed"
        except Exception as exc:  # noqa: BLE001
            error = str(exc)[:200]
        _probe.update(at=time.time(), error=error)
        return error


def require() -> None:
    why = problem()
    if why:
        raise RunnerError(503, f"The agents' sandbox does not work on this machine ({why}), so nothing is run. "
                               "See Settings → Agents in the documentation.", kind="sandbox")


def run(argv: list[str], *, timeout: float = 60, environment: dict | None = None, stdin: str | None = None,
        **box) -> tuple[int, str, str]:
    """A short command in the box: (exit code, output, errors)."""
    require()
    try:
        p = subprocess.run(command(argv, **box), env=env(environment), capture_output=True, text=True,
                           errors="replace", timeout=timeout, start_new_session=True,
                           **({"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}))
    except subprocess.TimeoutExpired:
        return 124, "", "It took too long."
    return p.returncode, p.stdout, p.stderr
