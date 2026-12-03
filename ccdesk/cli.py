"""Command line entry point: ccdesk doctor | firefox | install | mcp | peek | screen | upgrade | version."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys

from ccdesk import __version__
from ccdesk.cursor import AgentCursor, claim_color, valid_color
from ccdesk.seat import lock_dir, seat_key


def _policy_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--allow-launch", action="store_true", help="enable the launch(command) tool")
    p.add_argument("--read-only", action="store_true", help="disable every input tool (screenshots only)")
    p.add_argument("--confirm-keys", metavar="COMBOS", type=_confirm_keys,
                   help='extra key combos that need confirm=true, e.g. "super+x,ctrl+alt+super+p"')
    p.add_argument("--yield-ms", metavar="MS", type=_yield_ms, default=0,
                   help="on your own screen: hold input until you have left mouse and keyboard alone this "
                        "long (e.g. 3000; needs xprintidle). Default 0, never wait. Ignored with "
                        "--own-pointer and --input cua-driver, which use independent input")


def _size_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--size", default="1920x1080", metavar="WxH", help="headless screen size (default 1920x1080)")
    p.add_argument("--wm", default="auto", metavar="CMD",
                   help='headless window manager: "auto" (default), "none", or a command')


def _headless_flags(p: argparse.ArgumentParser) -> None:
    g = p.add_mutually_exclusive_group()
    g.add_argument("--headless", action="store_true",
                   help="work on a private invisible screen (Xvfb) instead of yours; implies --allow-launch")
    g.add_argument("--screen", metavar="NAME",
                   help="join the private screen started with `ccdesk screen start NAME`; implies --allow-launch")
    _size_flags(p)


def _confirm_keys(spec: str) -> str:
    from ccdesk.errors import ValidationError
    from ccdesk.parsing import parse_confirm_keys

    try:
        parse_confirm_keys(spec)
    except ValidationError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None
    return spec


def _yield_ms(spec: str) -> int:
    try:
        ms = int(spec)
    except ValueError:
        ms = -1
    if not 0 <= ms <= 60_000:
        raise argparse.ArgumentTypeError(f"--yield-ms must be 0 to 60000 milliseconds, got {spec!r}")
    return ms


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ccdesk", description="Desktop control for Claude Code on Linux.")
    sub = parser.add_subparsers(dest="command", metavar="{doctor,firefox,install,mcp,peek,screen,upgrade,version}")

    p = sub.add_parser("doctor", help="report session type, helper tools, screen size and scale")
    p.add_argument("--json", action="store_true", help="print the report as JSON")
    p.add_argument("--backend", choices=["x11", "wayland"], help="force a backend instead of auto-detecting")
    p.add_argument("--cua-driver", metavar="PATH", help="cua-driver binary to diagnose")

    p = sub.add_parser("install", help="register the MCP server with Claude Code and install the skill")
    p.add_argument("--dry-run", action="store_true", help="print what would be written and run, then exit")
    p.add_argument("--always-load", action="store_true",
                   help="load the tool schemas in every session (saves a round trip when you use the "
                        "desktop, costs ~2.6k tokens per request when you don't)")
    p.add_argument("--firefox", nargs="?", const="agent", choices=["agent", "mine"],
                   help="also register Mozilla's firefox-devtools MCP server: Claude's own Firefox "
                        "(agent, the default) or yours, started with `ccdesk firefox` (mine)")
    _policy_flags(p)
    _headless_flags(p)

    p = sub.add_parser("mcp", help="run the MCP server over stdio")
    _policy_flags(p)
    p.add_argument("--backend", choices=["x11", "wayland"], help="force a backend instead of auto-detecting")
    p.add_argument("--audit-log", metavar="PATH", help="audit log path (default ~/.cache/ccdesk/audit.log)")
    p.add_argument("--agent", metavar="NAME",
                   help="this server is one of several agents on the same screen: tag its audit entries "
                        "with NAME and take its window back when another agent moved focus")
    p.add_argument("--cursor-color", metavar="#RRGGBB",
                   help="with --agent on X11: the colour of this agent's drawn cursor (default: one picked from its name)")
    p.add_argument("--no-cursor", action="store_true", help="with --agent: do not draw a cursor for this agent")
    input_group = p.add_mutually_exclusive_group()
    input_group.add_argument("--input", choices=["cua-driver"], help="with --agent: window-addressed background input")
    p.add_argument("--cua-driver", metavar="PATH", help="cua-driver 0.38.0 executable (default: PATH)")
    input_group.add_argument("--own-pointer", action="store_true",
                   help="with --agent, X11 only: give this agent its own pointer and keyboard focus "
                        "(an XInput2 master pair made with xinput), so it never moves yours and "
                        "agents do not take turns; removed when the server exits")
    _headless_flags(p)

    p = sub.add_parser("firefox", help="start your Firefox with automation on (for install --firefox mine)")
    p.add_argument("--off", action="store_true", help="start it normally again (quit the automated one first)")
    p.add_argument("extra", nargs="*", metavar="-- FIREFOX_ARGS", help='passed to firefox, e.g. -- -P work')

    p = sub.add_parser("peek", help="screenshot the headless screens of running ccdesk servers")
    p.add_argument("--open", action="store_true", help="open each screenshot with xdg-open")

    p = sub.add_parser("screen", help="a named private screen that several servers join")
    ssub = p.add_subparsers(dest="screen_command", metavar="{start,list,stop}", required=True)
    q = ssub.add_parser("start", help="start the screen and keep it running in the foreground")
    q.add_argument("name")
    _size_flags(q)
    ssub.add_parser("list", help="list the running screens")
    q = ssub.add_parser("stop", help="stop a running screen")
    q.add_argument("name")

    p = sub.add_parser("upgrade", help="upgrade ccdesk using the package manager or tool that installed it")
    p.add_argument("--check", action="store_true", help="only check whether a newer release is available")
    p.add_argument("--dry-run", action="store_true", help="print the detected upgrade command without running it")

    sub.add_parser("version", help="print the version")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "mcp":
        if args.input and not args.agent:
            parser.error("--input cua-driver needs --agent NAME")
        if args.cua_driver and args.input != "cua-driver":
            parser.error("--cua-driver requires --input cua-driver")

    if args.command == "version":
        print(f"ccdesk {__version__}")
        return 0

    if args.command == "doctor":
        from ccdesk.backends import get_backend
        from ccdesk.doctor import build_report, format_report, housekeeping
        from ccdesk.safety import Policy, default_audit_path

        backend = get_backend(args.backend)
        report = build_report(backend, Policy(), default_audit_path(), cua_driver=args.cua_driver)
        report["cleanup"] = housekeeping(backend)
        print(json.dumps(report, indent=2) if args.json else format_report(report))
        return 0 if report["ready"] and not report["missing"] else 1

    if args.command == "install":
        from ccdesk.install import install

        flags = [f for f, on in (("--allow-launch", args.allow_launch), ("--read-only", args.read_only)) if on]
        if args.confirm_keys:
            flags += ["--confirm-keys", args.confirm_keys]
        if args.yield_ms:
            flags += ["--yield-ms", str(args.yield_ms)]
        if args.screen:
            flags += ["--screen", args.screen]
        if args.headless:
            flags.append("--headless")
            if args.size != "1920x1080":
                flags += ["--size", args.size]
            if args.wm != "auto":
                flags += ["--wm", args.wm]
        return install(flags, dry_run=args.dry_run, always_load=args.always_load, firefox=args.firefox)

    if args.command == "firefox":
        from ccdesk import firefox

        return firefox.start(args.extra, automation=not args.off)

    if args.command == "mcp":
        return _mcp(args)

    if args.command == "peek":
        return _peek(args.open)

    if args.command == "screen":
        return _screen(args)

    if args.command == "upgrade":
        from ccdesk.upgrade import upgrade

        return upgrade(check_only=args.check, dry_run=args.dry_run)

    parser.print_help()
    return 2


def _mcp(args) -> int:
    from ccdesk.backends import X11Backend, get_backend
    from ccdesk.desktop import Desktop
    from ccdesk.errors import CcdeskError
    from ccdesk import screen as screen_mod
    from ccdesk.headless import Headless
    from ccdesk.parsing import parse_confirm_keys
    from ccdesk.safety import AuditLog, Policy

    if args.input and not args.agent:
        print("ccdesk mcp: --input cua-driver needs --agent NAME", file=sys.stderr)
        return 1
    try:
        from ccdesk.server import serve
    except ImportError as exc:
        print(f"ccdesk mcp needs the 'mcp' package: {exc}", file=sys.stderr)
        return 1
    headless = None
    if args.screen:
        try:
            headless = screen_mod.join(args.screen)
        except CcdeskError as exc:
            print(f"ccdesk mcp --screen: {exc}", file=sys.stderr)
            return 1
        backend = X11Backend(env=headless.env)
        args.allow_launch = True
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    elif args.headless:
        try:
            headless = Headless(size=args.size, wm=args.wm)
            backend = X11Backend(env=headless.start())
        except CcdeskError as exc:
            print(f"ccdesk mcp --headless: {exc}", file=sys.stderr)
            return 1
        # A private screen starts empty: the agent has to open the apps it works with.
        args.allow_launch = True
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    else:
        backend = get_backend(args.backend)
    own = None
    cua = None
    previous_signals = {}
    if args.input == "cua-driver":
        from ccdesk.backends.cua_driver import CuaDriverBackend

        try:
            cua = CuaDriverBackend(backend, args.cua_driver, overlay=not args.no_cursor)
        except CcdeskError as exc:
            if headless:
                headless.stop()
            print(f"ccdesk mcp --input cua-driver: {exc}", file=sys.stderr)
            return 1
        backend = cua
        if args.yield_ms:
            print("ccdesk mcp: --yield-ms is ignored with --input cua-driver (background delivery)", file=sys.stderr)
        args.yield_ms = 0
        def on_signal(sig, _frame):
            cua.close()
            if headless:
                headless.stop()
            signal.signal(sig, signal.SIG_DFL)
            os.kill(os.getpid(), sig)

        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            previous_signals[sig] = signal.signal(sig, on_signal)
    if args.own_pointer:
        own = _own_pointer(args, backend)
        if own is None:
            return 1
        backend = own.backend
        if args.yield_ms:
            # The X idle counter counts every agent's XTest input, and own-pointer agents keep
            # separate seats, so each would take the others' input for the user's and wait on it.
            print("ccdesk mcp: --yield-ms is ignored with --own-pointer (it never touches your pointer "
                  "or keyboard)", file=sys.stderr)
            args.yield_ms = 0
    cursor = None
    if args.agent and not args.no_cursor and backend.name == "x11" and cua is None:
        if args.cursor_color and not valid_color(args.cursor_color):
            print("ccdesk mcp: --cursor-color must look like '#RRGGBB'", file=sys.stderr)
            return 1
        color = args.cursor_color or claim_color(
            args.agent, lock_dir() / f"cursors-{seat_key(backend.name, backend.env)}.json")
        cursor = AgentCursor(args.agent, color, env=backend.env)
    try:
        desktop = Desktop(
            backend=backend,
            policy=Policy(read_only=args.read_only, allow_launch=args.allow_launch,
                          confirm_keys=parse_confirm_keys(args.confirm_keys), yield_ms=args.yield_ms),
            audit=AuditLog(args.audit_log, agent=args.agent),
            headless=headless,
            agent=args.agent,
            cursor=cursor,
        )
        desktop.audit.record("server_start", {"read_only": args.read_only, "allow_launch": args.allow_launch,
                                              "confirm_keys": args.confirm_keys, "yield_ms": args.yield_ms,
                                              "backend": desktop.backend.name,
                                              "input": args.input or ("own-pointer" if args.own_pointer else "session"),
                                              "headless": headless.info() if headless else None}, "ok")
        serve(desktop)
    finally:
        if cua:
            cua.close()
        for sig, handler in previous_signals.items():
            signal.signal(sig, handler)
        if own:
            own.mpx.close()
        if headless:
            headless.stop()  # a joined screen's stop does nothing
    return 0


def _own_pointer(args, backend):
    """The agent's own pointer and keyboard: a small object with .mpx and .backend, or None after
    printing why it cannot be had. Its devices are removed when the process exits, however it ends."""
    from types import SimpleNamespace

    from ccdesk.backends.mpx import Mpx, unavailable_reason
    from ccdesk.backends.x11_own import OwnPointerBackend
    from ccdesk.errors import CcdeskError

    if not args.agent:
        print("ccdesk mcp: --own-pointer needs --agent NAME (the name its devices are made with)", file=sys.stderr)
        return None
    reason = unavailable_reason(backend.name, backend.which)
    if reason:
        print(f"ccdesk mcp --own-pointer: {reason}", file=sys.stderr)
        return None
    mpx = Mpx(args.agent, backend.env)
    try:
        mpx.create()
    except CcdeskError as exc:
        print(f"ccdesk mcp --own-pointer: {exc}", file=sys.stderr)
        return None
    if mpx.cleaned:
        print(f"ccdesk mcp: removed leftover devices of dead agents: {', '.join(mpx.cleaned)}", file=sys.stderr)
    own_backend = OwnPointerBackend(mpx, env=backend.env)
    restored = own_backend.click_guard.recover()
    if restored:
        print(f"ccdesk mcp: put bspwm's click_to_focus back to {restored!r} (a crashed agent left it off)",
              file=sys.stderr)

    # Remove the devices and restore bspwm's setting, then die of the signal itself so the exit is
    # prompt and the parent sees how it ended. (sys.exit in a handler is raised in the main thread,
    # which is parked inside the stdio server and kept running.)
    def on_signal(sig, _frame):
        for cleanup in (own_backend.click_guard.abort, mpx.close):
            try:
                cleanup()
            except Exception:
                pass
        signal.signal(sig, signal.SIG_DFL)
        os.kill(os.getpid(), sig)

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, on_signal)
    return SimpleNamespace(mpx=mpx, backend=own_backend)


def _screen(args) -> int:
    from ccdesk import screen
    from ccdesk.errors import CcdeskError

    try:
        if args.screen_command == "start":
            return screen.start(args.name, args.size, args.wm)
        if args.screen_command == "stop":
            screen.stop_screen(args.name)
            return 0
    except CcdeskError as exc:
        print(f"ccdesk screen {args.screen_command}: {exc}", file=sys.stderr)
        return 1
    found = screen.running()
    if not found:
        print("no named screen is running")
    for info in found:
        print(f"{info['name']}: {info['display']} {info['size']}, wm {info.get('wm') or 'none'}, pid {info['pid']}")
    return 0


def _peek(open_it: bool) -> int:
    import subprocess

    from ccdesk.backends import X11Backend
    from ccdesk.errors import CcdeskError
    from ccdesk.headless import running
    from ccdesk.safety import cache_dir

    from ccdesk import screen as screen_mod

    named = screen_mod.running()
    seen = {i["display"] for i in named}
    screens = named + [i for i in running() if i["display"] not in seen]
    if not screens:
        print("no headless ccdesk server is running")
        return 1
    for info in screens:
        path = cache_dir() / f"peek-{info['display'].lstrip(':')}.png"
        backend = X11Backend(env={**os.environ, "DISPLAY": info["display"]})
        try:
            backend.screenshot(str(path), None)
        except CcdeskError as exc:
            print(f"{info['display']}: {exc}", file=sys.stderr)
            continue
        label = f"screen {info['name']}, pid" if info.get("name") else "server pid"
        print(f"{info['display']} ({info['size']}, {label} {info['pid']}): {path}")
        if open_it:
            subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return 0
