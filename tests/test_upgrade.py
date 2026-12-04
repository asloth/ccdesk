"""Tests for ccdesk.upgrade and `ccdesk upgrade` CLI."""

from __future__ import annotations

import subprocess
import venv
from pathlib import Path

from ccdesk import cli
from ccdesk.upgrade import InstallMethod, detect_install_method, is_newer, upgrade, version_key


def _cp(rc: int) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=[], returncode=rc)


def _make_symlinked_venv(venv_dir: Path) -> Path:
    venv.create(venv_dir, symlinks=True, with_pip=False)
    exe = venv_dir / "bin/python"
    assert exe.is_symlink(), "expected venv bin/python to be a symlink to base interpreter"
    return exe


def test_version_key_ordering():
    assert version_key("0.3.0") > version_key("0.2.0")
    assert version_key("0.3.0") > version_key("0.3.0rc1")
    assert version_key("0.3.0rc1") > version_key("0.3.0b1")
    assert version_key("0.3.0b1") > version_key("0.3.0a1")
    assert version_key("0.3.0a1") > version_key("0.3.0.dev1")
    assert version_key("v0.3.1") > version_key("0.3.0")
    assert is_newer("0.4.0", "0.3.0")
    assert not is_newer("0.3.0", "0.3.0")
    assert not is_newer("0.2.9", "0.3.0")


def test_detect_editable_checkout(tmp_path: Path):
    (tmp_path / "pyproject.toml").write_text("[project]\nname='ccdesk'\n")
    (tmp_path / ".git").mkdir()
    pkg = tmp_path / "ccdesk"
    pkg.mkdir()
    m = detect_install_method(executable=str(tmp_path / ".venv/bin/python"), package_root=pkg)
    assert m.kind == "editable"
    assert m.command is None
    assert "git pull" in (m.note or "")


def test_detect_real_uv_tool_venv_symlink(tmp_path: Path):
    venv_dir = tmp_path / "uv/tools/ccdesk"
    exe = _make_symlinked_venv(venv_dir)
    pkg = venv_dir / "lib/site-packages/ccdesk"
    pkg.mkdir(parents=True)
    m = detect_install_method(executable=str(exe), package_root=pkg)
    assert m == InstallMethod(kind="uv", command=["uv", "tool", "upgrade", "ccdesk"])


def test_detect_real_pipx_venv_symlink(tmp_path: Path):
    venv_dir = tmp_path / "pipx/venvs/ccdesk"
    exe = _make_symlinked_venv(venv_dir)
    pkg = venv_dir / "lib/site-packages/ccdesk"
    pkg.mkdir(parents=True)
    m = detect_install_method(executable=str(exe), package_root=pkg)
    assert m == InstallMethod(kind="pipx", command=["pipx", "upgrade", "ccdesk"])


def test_detect_real_private_venv_preserves_venv_python(tmp_path: Path):
    venv_dir = tmp_path / "ccdesk/venv"
    exe = _make_symlinked_venv(venv_dir)
    pkg = venv_dir / "lib/site-packages/ccdesk"
    pkg.mkdir(parents=True)
    m = detect_install_method(executable=str(exe), package_root=pkg, which=lambda _: None)
    assert m == InstallMethod(kind="venv", command=[str(exe), "-m", "pip", "install", "--upgrade", "ccdesk"])


def test_detect_pacman_sync_repo(tmp_path: Path):
    pkg = tmp_path / "ccdesk"
    pkg.mkdir()
    bins = {"ccdesk": "/usr/bin/ccdesk", "pacman": "/usr/bin/pacman", "yay": "/usr/bin/yay"}

    def fake_pacman(cmd, **kw):
        if cmd == ["pacman", "-Qo", "/usr/bin/ccdesk"]:
            return _cp(0)
        if cmd == ["pacman", "-Si", "ccdesk"]:
            return _cp(0)
        return _cp(1)

    m = detect_install_method(
        executable="/usr/bin/python3",
        package_root=pkg,
        which=lambda name: bins.get(name),
        runner=fake_pacman,
    )
    assert m == InstallMethod(kind="pacman", command=["sudo", "pacman", "-Syu", "ccdesk"])


def test_detect_pacman_configured_repo_before_first_sync(tmp_path: Path):
    pkg = tmp_path / "ccdesk"
    pkg.mkdir()
    bins = {"ccdesk": "/usr/bin/ccdesk", "pacman": "/usr/bin/pacman"}

    def fake_pacman(cmd, **kw):
        if cmd == ["pacman", "-Qo", "/usr/bin/ccdesk"]:
            return _cp(0)
        if cmd == ["pacman", "-Si", "ccdesk"]:
            return _cp(1)  # local sync db not downloaded yet
        if cmd == ["pacman-conf", "--repo-list"]:
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="core\nextra\nccdesk\n", stderr="")
        return _cp(1)

    m = detect_install_method(
        executable="/usr/bin/python3",
        package_root=pkg,
        which=lambda name: bins.get(name),
        runner=fake_pacman,
    )
    assert m == InstallMethod(kind="pacman", command=["sudo", "pacman", "-Syu", "ccdesk"])


def test_detect_pacman_with_yay(tmp_path: Path):
    pkg = tmp_path / "ccdesk"
    pkg.mkdir()
    bins = {"ccdesk": "/usr/bin/ccdesk", "pacman": "/usr/bin/pacman", "yay": "/usr/bin/yay"}
    m = detect_install_method(
        executable="/usr/bin/python3",
        package_root=pkg,
        which=lambda name: bins.get(name),
        runner=lambda cmd, **kw: _cp(0 if cmd == ["pacman", "-Qo", "/usr/bin/ccdesk"] else 1),
    )
    assert m == InstallMethod(kind="pacman", command=["yay", "-Syu", "ccdesk"])


def test_detect_apt_deb_via_license_fallback_when_bin_unowned(tmp_path: Path):
    pkg = tmp_path / "ccdesk"
    pkg.mkdir()
    bins = {"ccdesk": "/usr/local/bin/ccdesk", "dpkg": "/usr/bin/dpkg"}

    def fake_dpkg(cmd, **kw):
        # Simulate /usr/local/bin/ccdesk not owned, but /usr/share/licenses/ccdesk/LICENSE owned by deb
        if cmd[:2] == ["dpkg", "-S"] and cmd[2] == "/usr/share/licenses/ccdesk/LICENSE":
            return _cp(0)
        return _cp(1)

    m = detect_install_method(
        executable="/opt/ccdesk/venv/bin/python",
        package_root=pkg,
        which=lambda name: bins.get(name),
        runner=fake_dpkg,
    )
    assert m.kind == "apt"
    assert m.command is not None and "apt-get" in " ".join(m.command)


def test_detect_dnf_rpm(tmp_path: Path):
    pkg = tmp_path / "ccdesk"
    pkg.mkdir()
    bins = {"ccdesk": "/usr/bin/ccdesk", "rpm": "/usr/bin/rpm", "dnf": "/usr/bin/dnf"}
    m = detect_install_method(
        executable="/opt/ccdesk/venv/bin/python",
        package_root=pkg,
        which=lambda name: bins.get(name),
        runner=lambda cmd, **kw: _cp(0 if cmd[:2] == ["rpm", "-qf"] and cmd[2] == "/usr/bin/ccdesk" else 1),
    )
    assert m == InstallMethod(kind="dnf", command=["sudo", "dnf", "upgrade", "-y", "ccdesk"])


def test_upgrade_check_only_reports_newer(capsys):
    rc = upgrade(
        check_only=True,
        method=InstallMethod(kind="uv", command=["uv", "tool", "upgrade", "ccdesk"]),
        fetcher=lambda: ("9.9.9", "PyPI"),
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert "update available" in out
    assert "9.9.9" in out
    assert "uv tool upgrade ccdesk" in out


def test_upgrade_dry_run_does_not_execute(capsys):
    called = []
    rc = upgrade(
        dry_run=True,
        method=InstallMethod(kind="pipx", command=["pipx", "upgrade", "ccdesk"]),
        runner=lambda cmd, **kw: called.append(cmd) or _cp(0),
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert not called
    assert "pipx upgrade ccdesk" in out


def test_cli_upgrade_dry_run_subcommand(capsys):
    rc = cli.main(["upgrade", "--dry-run"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "(editable): running from a local git checkout" in out
