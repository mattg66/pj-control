#!/usr/bin/env python3
"""
Projector + shutter control over PJLink (Class 1) and a simple HTTP shutter API.

No third-party dependencies - standard library only.

Examples:
    python projector_control.py list
    python projector_control.py status
    python projector_control.py on all
    python projector_control.py on sl-bottom sl-top
    python projector_control.py off projector
    python projector_control.py blank sl-top
    python projector_control.py unblank all
    python projector_control.py shutter close
    python projector_control.py shutter open
    python projector_control.py close      # blank shuttered projectors + close shutter
    python projector_control.py open       # open shutter + unblank shuttered projectors
"""

import argparse
import hashlib
import os
import socket
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# name:     short name used on the command line (case-insensitive)
# label:    friendly description
# ip:       projector IP address
# port:     PJLink port (4352 is the standard)
# password: PJLink password, or None if authentication is disabled
#           (falls back to the PJLINK_PASSWORD environment variable)
# shutter:  True if this projector sits behind the physical shutter
PROJECTORS = [
    {"name": "sl-bottom", "label": "SL Bottom Projector", "ip": "192.168.0.216", "port": 4352, "password": "admin", "shutter": True},
    {"name": "sl-top",    "label": "SL Top Projector",    "ip": "192.168.0.217", "port": 4352, "password": "admin", "shutter": True},
    {"name": "projector", "label": "Projector",           "ip": "192.168.0.219", "port": 4352, "password": None, "shutter": False},
]

SHUTTER = {"label": "SL Pi Shutter", "ip": "192.168.0.218", "port": 8000}

TIMEOUT = 5.0  # seconds, for both PJLink and HTTP

# ---------------------------------------------------------------------------
# PJLink
# ---------------------------------------------------------------------------

PJLINK_ERRORS = {
    "ERR1": "undefined command",
    "ERR2": "out of parameter",
    "ERR3": "unavailable time (projector busy / warming up / cooling down)",
    "ERR4": "projector/display failure",
    "ERRA": "authentication failed (check password)",
}

POWER_STATES = {"0": "off", "1": "on", "2": "cooling", "3": "warming"}

AVMT_STATES = {
    "11": "video blanked",
    "21": "audio muted",
    "31": "video blanked + audio muted",
    "10": "not blanked",
    "20": "not blanked",
    "30": "not blanked",
}


class PJLinkError(Exception):
    pass


def _recv_line(sock):
    data = b""
    while not data.endswith(b"\r"):
        chunk = sock.recv(1024)
        if not chunk:
            break
        data += chunk
    return data.decode("ascii", errors="replace").strip()


def pjlink_command(projector, command, param):
    """Send one PJLink Class 1 command (e.g. POWR 1) and return the response value."""
    password = projector.get("password") or os.environ.get("PJLINK_PASSWORD")
    try:
        with socket.create_connection((projector["ip"], projector.get("port", 4352)), timeout=TIMEOUT) as sock:
            sock.settimeout(TIMEOUT)
            greeting = _recv_line(sock)  # "PJLINK 0" or "PJLINK 1 <random>"
            parts = greeting.split()
            if len(parts) < 2 or parts[0].upper() != "PJLINK":
                raise PJLinkError(f"unexpected greeting: {greeting!r}")
            if parts[1] == "ERRA":
                raise PJLinkError(PJLINK_ERRORS["ERRA"])

            prefix = ""
            if parts[1] == "1":
                if not password:
                    raise PJLinkError("projector requires a password (set 'password' or PJLINK_PASSWORD)")
                prefix = hashlib.md5((parts[2] + password).encode("ascii")).hexdigest()

            sock.sendall(f"{prefix}%1{command} {param}\r".encode("ascii"))
            response = _recv_line(sock)  # e.g. "%1POWR=OK"
    except (OSError, socket.timeout) as exc:
        raise PJLinkError(f"connection failed: {exc}") from exc

    if response.upper().startswith("PJLINK ERRA"):
        raise PJLinkError(PJLINK_ERRORS["ERRA"])
    if "=" not in response:
        raise PJLinkError(f"unexpected response: {response!r}")
    value = response.split("=", 1)[1]
    if value in PJLINK_ERRORS:
        raise PJLinkError(f"{value}: {PJLINK_ERRORS[value]}")
    return value


def power_on(p):
    pjlink_command(p, "POWR", "1")
    return "power on sent"


def power_off(p):
    pjlink_command(p, "POWR", "0")
    return "power off sent"


def blank(p):
    pjlink_command(p, "AVMT", "31")  # video + audio mute
    return "blanked"


def unblank(p):
    pjlink_command(p, "AVMT", "30")
    return "unblanked"


def status(p):
    power = POWER_STATES.get(pjlink_command(p, "POWR", "?"), "unknown")
    try:
        avmt = AVMT_STATES.get(pjlink_command(p, "AVMT", "?"), "unknown")
    except PJLinkError:
        avmt = "n/a"  # many projectors refuse AVMT ? while off
    return f"power={power}, blank={avmt}"


# ---------------------------------------------------------------------------
# Shutter
# ---------------------------------------------------------------------------

def shutter(action):
    """POST to the shutter's /open or /close endpoint."""
    url = f"http://{SHUTTER['ip']}:{SHUTTER['port']}/{action}"
    req = urllib.request.Request(url, data=b"", method="POST")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            body = resp.read().decode(errors="replace").strip()
            print(f"  [OK]   {SHUTTER['label']} ({SHUTTER['ip']}): {action} -> HTTP {resp.status} {body}")
            return True
    except urllib.error.HTTPError as exc:
        print(f"  [FAIL] {SHUTTER['label']} ({SHUTTER['ip']}): {action} -> HTTP {exc.code} {exc.reason}")
    except (urllib.error.URLError, OSError) as exc:
        print(f"  [FAIL] {SHUTTER['label']} ({SHUTTER['ip']}): {action} -> {exc}")
    return False


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def resolve_targets(names):
    """Turn command-line names into projector dicts. 'all' or no names = every projector."""
    if not names or any(n.lower() == "all" for n in names):
        return list(PROJECTORS)
    lookup = {p["name"].lower(): p for p in PROJECTORS}
    lookup.update({p["ip"]: p for p in PROJECTORS})
    targets, unknown = [], []
    for n in names:
        p = lookup.get(n.lower())
        if p is None:
            unknown.append(n)
        elif p not in targets:
            targets.append(p)
    if unknown:
        valid = ", ".join(p["name"] for p in PROJECTORS)
        sys.exit(f"Unknown projector(s): {', '.join(unknown)}. Valid names: {valid}, all")
    return targets


def run_on(targets, action, label):
    """Run an action against several projectors in parallel. Returns True if all succeeded."""
    print(f"{label}:")
    if not targets:
        print("  (no projectors)")
        return True

    def _do(p):
        try:
            return p, True, action(p)
        except PJLinkError as exc:
            return p, False, str(exc)

    ok_all = True
    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        for p, ok, msg in pool.map(_do, targets):
            ok_all &= ok
            tag = "[OK]  " if ok else "[FAIL]"
            print(f"  {tag} {p['name']:<10} {p['label']} ({p['ip']}): {msg}")
    return ok_all


def shuttered():
    return [p for p in PROJECTORS if p.get("shutter")]


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    names_help = "projector names (or 'all'); omit for all. Valid: " + ", ".join(p["name"] for p in PROJECTORS)

    parser = argparse.ArgumentParser(description="Control PJLink projectors and the projector shutter.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="list configured projectors and shutter")
    for cmd, desc in [
        ("on", "power projectors on"),
        ("off", "power projectors off"),
        ("blank", "blank (AV mute) projectors"),
        ("unblank", "unblank projectors"),
        ("status", "query power / blank state"),
    ]:
        sp = sub.add_parser(cmd, help=desc)
        sp.add_argument("names", nargs="*", help=names_help)

    sp = sub.add_parser("shutter", help="open or close the physical shutter only")
    sp.add_argument("action", choices=["open", "close"])

    sub.add_parser("close", help="blank the shuttered projectors AND close the shutter")
    sub.add_parser("open", help="open the shutter AND unblank the shuttered projectors")

    args = parser.parse_args()
    ok = True

    if args.cmd == "list":
        for p in PROJECTORS:
            note = "  (behind shutter)" if p.get("shutter") else ""
            print(f"  {p['name']:<10} {p['ip']:<15} {p['label']}{note}")
        print(f"  {'shutter':<10} {SHUTTER['ip']:<15} {SHUTTER['label']} (port {SHUTTER['port']})")
    elif args.cmd in ("on", "off", "blank", "unblank", "status"):
        action = {"on": power_on, "off": power_off, "blank": blank, "unblank": unblank, "status": status}[args.cmd]
        ok = run_on(resolve_targets(args.names), action, args.cmd.capitalize())
    elif args.cmd == "shutter":
        print(f"Shutter {args.action}:")
        ok = shutter(args.action)
    elif args.cmd == "close":
        ok = run_on(shuttered(), blank, "Blank shuttered projectors")
        print("Shutter close:")
        ok = shutter("close") and ok
    elif args.cmd == "open":
        print("Shutter open:")
        ok = shutter("open")
        ok = run_on(shuttered(), unblank, "Unblank shuttered projectors") and ok

    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
