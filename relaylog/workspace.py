"""Identify projects and read local checkout state."""

import hashlib
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Workspace:
    root: Path
    key: str
    identity_kind: str
    git: bool
    branch: str | None
    head: str | None
    dirty: bool | None


_GIT_WORKSPACE_ENV = {
    "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_PREFIX",
    "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_QUARANTINE_PATH",
}


def _git(path: Path, *args: str) -> str | None:
    # Optional locks would let git status refresh the user's index.
    # From inside a Git hook, inherited repository locations can defeat -C.
    env = {key: value for key, value in os.environ.items() if key not in _GIT_WORKSPACE_ENV}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        result = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-C", str(path), *args],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
            errors="surrogateescape",
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.rstrip("\r\n") if result.returncode == 0 else None


_DEFAULT_PORTS = {"http": 80, "https": 443, "ssh": 22, "git": 9418}
_SCP_URL = re.compile(r"(?:[^/@:\s]+@)?(?P<host>[^/:\s]+|\[[^\]]+\]):(?P<path>[^\\]+)")


def _normalized_origin(origin: str) -> str | None:
    # Keep normalized identities internal. Never persist or display origin URLs.
    if "://" in origin:
        try:
            parsed = urlsplit(origin)
            if parsed.scheme not in _DEFAULT_PORTS or not parsed.hostname:
                return None
            host, path = parsed.hostname, parsed.path
            if parsed.port and parsed.port != _DEFAULT_PORTS[parsed.scheme]:
                host = f"[{host}]:{parsed.port}" if ":" in host else f"{host}:{parsed.port}"
        except ValueError:
            return None
    else:
        # Exclude drive paths, local relative paths, and bare repository names.
        if re.match(r"^[A-Za-z]:", origin):
            return None
        match = _SCP_URL.fullmatch(origin)
        if not match:
            return None
        host, path = match.group("host").strip("[]"), match.group("path")
        path = re.split(r"[?#]", path, maxsplit=1)[0]

    path = path.strip("/").removesuffix(".git").rstrip("/")
    if not path or "\\" in path:
        return None
    return f"{host.lower()}/{path}"


def discover(path: Path, project: str | None = None, *, read_status: bool = True) -> Workspace:
    root = path.expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"Workspace is not a directory: {root}")
    git_root = _git(root, "rev-parse", "--show-toplevel")
    branch = head = dirty = None
    origin = None
    fallback = root
    if git_root:
        root = Path(git_root).resolve()
        remote = _git(root, "config", "--local", "--get", "remote.origin.url")
        origin = _normalized_origin(remote) if remote else None
        if not origin and project is None:
            common_dir = _git(root, "rev-parse", "--git-common-dir")
            fallback = (root / common_dir).resolve() if common_dir else root
        if read_status:
            branch = _git(root, "symbolic-ref", "--quiet", "--short", "HEAD")
            head = _git(root, "rev-parse", "--verify", "HEAD")
            status = _git(root, "status", "--porcelain", "--untracked-files=normal", "--ignore-submodules=none")
            dirty = bool(status) if status is not None else None

    if project is not None:
        kind, identity = "explicit project", project
    elif origin:
        kind, identity = "Git origin", origin
    else:
        kind, identity = "local directory", os.path.normcase(str(fallback))
    key = hashlib.sha256(f"{kind}\0{identity}".encode("utf-8", "surrogateescape")).hexdigest()
    return Workspace(root, key, kind, bool(git_root), branch, head, dirty)
