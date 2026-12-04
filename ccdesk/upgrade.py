"""Self-upgrade and update-check support for `ccdesk upgrade`."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ccdesk import __version__

PYPI_JSON_URL = "https://pypi.org/pypi/ccdesk/json"
GITHUB_LATEST_URL = "https://api.github.com/repos/asloth/ccdesk/releases/latest"

_LEVEL = {"dev": 0, "a": 1, "b": 2, "rc": 3}


@dataclass(frozen=True)
class InstallMethod:
    kind: str  # uv, pipx, pacman, apt, dnf, venv, editable, pip
    command: list[str] | None
    note: str | None = None


def version_key(v: str) -> tuple[int, int, int, int, int]:
    """Comparable sort key for PEP 440-like ccdesk version strings."""
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)(?:(a|b|rc)(\d+)|\.dev(\d+))?$", v.strip())
    if not m:
        raise ValueError(f"cannot parse version {v!r}")
    major, minor, patch, pre, pre_n, dev = m.groups()
    if dev:
        return (int(major), int(minor), int(patch), _LEVEL["dev"], int(dev))
    return (int(major), int(minor), int(patch), _LEVEL[pre] if pre else 4, int(pre_n or 0))


def is_newer(latest: str, current: str = __version__) -> bool:
    try:
        return version_key(latest) > version_key(current)
    except ValueError:
        return latest.strip().lstrip("v") != current.strip().lstrip("v")


def fetch_latest_version(timeout: float = 5.0) -> tuple[str | None, str | None]:
    """Return (latest_version, source) from PyPI or GitHub Releases, or (None, error)."""
    headers = {"User-Agent": f"ccdesk/{__version__}", "Accept": "application/json"}
    errors: list[str] = []

    for source, url, extract in (
        ("PyPI", PYPI_JSON_URL, lambda d: d.get("info", {}).get("version")),
        ("GitHub", GITHUB_LATEST_URL, lambda d: (d.get("tag_name") or "").lstrip("v")),
    ):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            ver = extract(data)
            if ver:
                return str(ver), source
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            errors.append(f"{source}: {exc}")

    return None, "; ".join(errors) or "no version found"


def _package_root() -> Path:
    return Path(__file__).resolve().parent


def _is_owned_by(cmd: list[str], runner: Callable[..., subprocess.CompletedProcess]) -> bool:
    try:
        res = runner(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        return res.returncode == 0
    except OSError:
        return False


def _has_pacman_sync_repo(runner: Callable[..., subprocess.CompletedProcess]) -> bool:
    if _is_owned_by(["pacman", "-Si", "ccdesk"], runner):
        return True
    try:
        res = runner(["pacman-conf", "--repo-list"], capture_output=True, text=True, check=False)
        if res.returncode == 0 and "ccdesk" in (res.stdout or "").splitlines():
            return True
    except OSError:
        pass
    return False


def detect_install_method(
    executable: str | None = None,
    prefix: str | None = None,
    package_root: Path | None = None,
    which: Callable[[str], str | None] = shutil.which,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> InstallMethod:
    """Detect how ccdesk was installed and return the right upgrade command.

    IMPORTANT: Do NOT call Path.resolve() on `executable`: venvs symlink `bin/python`
    to the base/system interpreter, so `.resolve()` strips the venv directory name.
    """
    exe_str = os.path.abspath(executable or sys.executable)
    if prefix is not None:
        prefix_str = os.path.abspath(prefix)
    elif executable is None:
        prefix_str = os.path.abspath(sys.prefix)
    else:
        prefix_str = os.path.dirname(os.path.dirname(exe_str))
    pkg = (package_root or _package_root()).resolve()

    # Editable / source checkout (repo has pyproject.toml and .git next to ccdesk/)
    repo_root = pkg.parent
    if (repo_root / "pyproject.toml").is_file() and (repo_root / ".git").exists():
        return InstallMethod(
            kind="editable",
            command=None,
            note=f"running from a local git checkout ({repo_root}); update with `git pull`",
        )

    probe = f"{exe_str} {prefix_str}"

    # uv tool install ccdesk
    if "/uv/tools/ccdesk" in probe or "\\uv\\tools\\ccdesk" in probe:
        return InstallMethod(kind="uv", command=["uv", "tool", "upgrade", "ccdesk"])

    # pipx install ccdesk
    if "/pipx/venvs/ccdesk" in probe or "\\pipx\\venvs\\ccdesk" in probe:
        return InstallMethod(kind="pipx", command=["pipx", "upgrade", "ccdesk"])

    # Distro-managed package checks (system python or /opt/ccdesk/venv from .deb/.rpm).
    # Keep `/usr/bin/ccdesk` un-resolved so symlink ownership in dpkg/rpm/pacman works,
    # and also probe `/usr/share/licenses/ccdesk/LICENSE` which all packages ship as a regular file.
    ccdesk_bin = os.path.abspath(which("ccdesk") or "/usr/bin/ccdesk")
    owned_candidates = [ccdesk_bin, "/usr/share/licenses/ccdesk/LICENSE"]
    in_system = (
        exe_str.startswith(("/usr/", "/opt/ccdesk/"))
        or prefix_str.startswith(("/usr", "/opt/ccdesk"))
        or str(pkg).startswith(("/usr/", "/opt/ccdesk/"))
    )
    if in_system:
        if which("pacman") and any(_is_owned_by(["pacman", "-Qo", p], runner) for p in owned_candidates):
            if _has_pacman_sync_repo(runner):
                return InstallMethod(kind="pacman", command=["sudo", "pacman", "-Syu", "ccdesk"])
            if which("yay"):
                return InstallMethod(kind="pacman", command=["yay", "-Syu", "ccdesk"])
            if which("paru"):
                return InstallMethod(kind="pacman", command=["paru", "-Syu", "ccdesk"])
            return InstallMethod(
                kind="pacman",
                command=None,
                note="installed via pacman/AUR; update with your AUR helper (e.g. `yay -Syu ccdesk`)",
            )
        if which("dpkg") and any(_is_owned_by(["dpkg", "-S", p], runner) for p in owned_candidates):
            return InstallMethod(
                kind="apt",
                command=["sudo", "sh", "-c", "apt-get update && apt-get install --only-upgrade -y ccdesk"],
            )
        if which("rpm") and any(_is_owned_by(["rpm", "-qf", p], runner) for p in owned_candidates):
            if which("dnf"):
                return InstallMethod(kind="dnf", command=["sudo", "dnf", "upgrade", "-y", "ccdesk"])
            return InstallMethod(
                kind="dnf",
                command=None,
                note="installed via rpm; update with `sudo dnf upgrade ccdesk`",
            )

    # Private venv created by install.sh (~/.local/share/ccdesk/venv)
    if "/ccdesk/venv" in probe:
        return InstallMethod(kind="venv", command=[exe_str, "-m", "pip", "install", "--upgrade", "ccdesk"])

    # Generic pip fallback
    return InstallMethod(kind="pip", command=[exe_str, "-m", "pip", "install", "--upgrade", "ccdesk"])


def upgrade(
    *,
    check_only: bool = False,
    dry_run: bool = False,
    method: InstallMethod | None = None,
    fetcher: Callable[[], tuple[str | None, str | None]] = fetch_latest_version,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> int:
    """Check for or perform a ccdesk upgrade. Returns a process exit code."""
    m = method or detect_install_method()

    if check_only:
        latest, info = fetcher()
        if not latest:
            print(f"ccdesk {__version__} (could not check latest version: {info})", file=sys.stderr)
            return 1
        if is_newer(latest, __version__):
            print(f"update available: ccdesk {__version__} -> {latest} (via {info})")
            if m.command:
                print(f"run `ccdesk upgrade` (or: {shlex.join(m.command)})")
            elif m.note:
                print(m.note)
            return 0
        print(f"ccdesk {__version__} is up to date (latest on {info}: {latest})")
        return 0

    if not m.command:
        print(f"ccdesk {__version__} ({m.kind}): {m.note}")
        return 0

    cmd_str = shlex.join(m.command)
    if dry_run:
        print(f"detected install method: {m.kind}")
        print(f"would run: {cmd_str}")
        return 0

    print(f"upgrading ccdesk ({m.kind}): {cmd_str}")
    try:
        res = runner(m.command, check=False)
    except OSError as exc:
        print(f"ccdesk upgrade failed: {exc}", file=sys.stderr)
        return 1
    if res.returncode != 0:
        print(f"ccdesk upgrade exited with status {res.returncode}", file=sys.stderr)
        return res.returncode
    print("upgrade complete. Run `ccdesk version` to confirm, or `ccdesk install` to refresh the skill.")
    return 0
