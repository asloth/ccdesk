#!/usr/bin/env python3
"""Render packaging/aur/PKGBUILD and packaging/aur/.SRCINFO for a given version and sha256."""

from __future__ import annotations

import argparse
import hashlib
import pathlib
import re
import sys


def render_srcinfo(pkgbuild_text: str, version: str, sha256: str) -> str:
    url = "https://github.com/asloth/ccdesk"
    source = f"ccdesk-{version}.tar.gz::{url}/archive/refs/tags/v{version}.tar.gz"
    lines = [
        "pkgbase = ccdesk",
        "\tpkgdesc = Desktop control for Claude Code and MCP clients on Linux",
        f"\tpkgver = {version}",
        "\tpkgrel = 1",
        f"\turl = {url}",
        "\tarch = any",
        "\tlicense = MIT",
        "\tmakedepends = python-build",
        "\tmakedepends = python-installer",
        "\tmakedepends = python-hatchling",
        "\tdepends = python>=3.10",
        "\tdepends = python-mcp>=1.10",
    ]
    for opt in re.findall(r"^\s*'([^']+)'\s*$", _extract_array(pkgbuild_text, "optdepends"), re.M):
        lines.append(f"\toptdepends = {opt}")
    lines += [
        f"\tsource = {source}",
        f"\tsha256sums = {sha256}",
        "",
        "pkgname = ccdesk",
        "",
    ]
    return "\n".join(lines)


def _extract_array(text: str, name: str) -> str:
    m = re.search(rf"^{name}=\((.*?)\n\)", text, re.M | re.S)
    return m.group(1) if m else ""


def main() -> int:
    ap = argparse.ArgumentParser(description="Update PKGBUILD and .SRCINFO for an AUR release.")
    ap.add_argument("--version", required=True, help="Release version without leading v (e.g. 0.3.0)")
    ap.add_argument("--sha256", help="SHA256 checksum of the GitHub release tarball")
    ap.add_argument("--tarball", type=pathlib.Path, help="Compute SHA256 from a local tarball file")
    ap.add_argument("--dir", type=pathlib.Path, default=pathlib.Path("packaging/aur"))
    args = ap.parse_args()

    version = args.version.lstrip("v")
    if args.tarball:
        sha256 = hashlib.sha256(args.tarball.read_bytes()).hexdigest()
    elif args.sha256:
        sha256 = args.sha256
    else:
        sha256 = "SKIP"

    pkgbuild_path = args.dir / "PKGBUILD"
    text = pkgbuild_path.read_text(encoding="utf-8")
    text, n1 = re.subn(r"^pkgver=.*$", f"pkgver={version}", text, count=1, flags=re.M)
    text, n2 = re.subn(r"^sha256sums=.*$", f"sha256sums=('{sha256}')", text, count=1, flags=re.M)
    if n1 != 1 or n2 != 1:
        print("error: failed to update pkgver or sha256sums in PKGBUILD", file=sys.stderr)
        return 1
    pkgbuild_path.write_text(text, encoding="utf-8")

    srcinfo_path = args.dir / ".SRCINFO"
    srcinfo_path.write_text(render_srcinfo(text, version, sha256), encoding="utf-8")
    print(f"updated {pkgbuild_path} and {srcinfo_path} for {version} ({sha256[:12]}...)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
