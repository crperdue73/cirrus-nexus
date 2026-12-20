#!/usr/bin/env python3
"""End-to-end proof driver for AEGIS demo labs.

Drives the LIVE API the way a student would, then grades:
  start -> configure each host to the PASSING state -> submit every gradeable node
  -> assert passed on all -> stop -> assert no clab containers left.

This is the check the heartbeat demands: a lab must START and GRADE CLEAN, not
merely have scripts that read correctly. e2e_demo01.sh proved demo-01; this
covers the shipping demo labs from one table (demo-04 added 2026-12-18 — it is
the first lab whose answer is a SWITCH config, so its spec carries a "switches"
block that is committed through sr_cli as one candidate session).

Usage:
  python3 tools/e2e_labs.py                # all labs
  python3 tools/e2e_labs.py demo-03        # one (substring match on lab id)
  KEEP=1 python3 tools/e2e_labs.py demo-03 # leave the session up
Env: AEGIS_BASE (default http://127.0.0.1:8000)
"""
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
import urllib.error

BASE = os.environ.get("AEGIS_BASE", "http://127.0.0.1:8000")
KEEP = os.environ.get("KEEP", "0") == "1"

# The session this driver currently holds open, so a SIGTERM/SIGINT/timeout can
# still stop it (2026-12-20: a killed run leaked 3 sessions / 16 clab
# containers). Set the moment the start response names it, cleared on a clean
# stop. One slot is enough: run_lab drives one lab at a time.
_LIVE_SID = None


def _stop_quiet(sid):
    """Best-effort stop of a session we started; never raises."""
    if not sid:
        return
    try:
        api("POST", f"/api/sessions/{sid}/stop", timeout=60)
        print(f"teardown: stopped {sid}")
    except Exception as e:  # noqa: BLE001 - teardown must not mask the real error
        print(f"teardown: could not stop {sid}: {e}")


def _on_signal(signum, _frame):
    """A killed run must not leave a lab running behind it.

    Clears the slot before the SystemExit unwinds: the `finally` in run_lab
    would otherwise spend a second stop on a session that is already gone
    (measured 2026-12-20 as a spurious 404 in the teardown output).
    """
    global _LIVE_SID
    sid, _LIVE_SID = _LIVE_SID, None
    _stop_quiet(sid)
    raise SystemExit(128 + signum)


# host config: node -> (ip, dev). Must be exactly what the grader expects.
LABS = {
    "demo-01-two-pcs-and-a-real-switch-unsolved": {
        "hosts": {
            "pc-a": ["ip addr add 10.0.1.1/24 dev eth1 2>/dev/null; ip link set eth1 up"],
            "pc-b": ["ip addr add 10.0.1.2/24 dev eth1 2>/dev/null; ip link set eth1 up"],
        },
        "grade": ["pc-a", "pc-b", "sw1"],
        "converge": 5,
    },
    # demo-02 needs routes on the hosts, a dual-homed router with ip_forward.
    # 'hosts' maps node -> list of shell commands to reach the passing state.
    "demo-02-two-switches-one-router-unsolved": {
        "hosts": {
            "pc-a": [
                "ip addr add 10.0.1.1/24 dev eth1", "ip link set eth1 up",
                "ip route add 10.0.2.0/24 via 10.0.1.253",
            ],
            "pc-b": [
                "ip addr add 10.0.2.1/24 dev eth1", "ip link set eth1 up",
                "ip route add 10.0.1.0/24 via 10.0.2.253",
            ],
            "r1": [
                "sysctl -w net.ipv4.ip_forward=1",
                "ip addr add 10.0.1.253/24 dev eth1", "ip link set eth1 up",
                "ip addr add 10.0.2.253/24 dev eth2", "ip link set eth2 up",
            ],
        },
        "grade": ["pc-a", "pc-b", "sw1", "sw2", "r1"],
        "converge": 10,
    },
    "demo-03-vlan-segmentation-on-a-real-switch-unsolved": {
        "hosts": {
            "pc-a": ["ip addr add 10.0.0.1/24 dev eth1 2>/dev/null; ip link set eth1 up"],
            "pc-b": ["ip addr add 10.0.0.2/24 dev eth1 2>/dev/null; ip link set eth1 up"],
            "pc-c": ["ip addr add 10.0.0.3/24 dev eth1 2>/dev/null; ip link set eth1 up"],
            "pc-d": ["ip addr add 10.0.0.4/24 dev eth1 2>/dev/null; ip link set eth1 up"],
        },
        "grade": ["pc-a", "pc-b", "pc-c", "pc-d", "sw1"],
        "converge": 6,
    },
    "demo-04-trunk-and-vlan-carriage-unsolved": {
        "hosts": {
            "pc-a": ["ip addr add 10.0.10.1/24 dev eth1 2>/dev/null; ip link set eth1 up"],
            "pc-b": ["ip addr add 10.0.10.2/24 dev eth1 2>/dev/null; ip link set eth1 up"],
            "pc-c": ["ip addr add 10.0.20.1/24 dev eth1 2>/dev/null; ip link set eth1 up"],
            "pc-d": ["ip addr add 10.0.20.2/24 dev eth1 2>/dev/null; ip link set eth1 up"],
        },
        "switches": {
            "sw1": [
                # vlan-tagging true is REQUIRED before any tagged subinterface:
                # SR Linux rejects `vlan encap single-tagged` on a port that is
                # not vlan-tagged ("only allowed 1 subinterface when not
                # vlan-tagged"). Costs a commit round-trip if you learn it live.
                # NOTE: no `vlan encap untagged false` line — that is a JSON
                # leaf name, not CLI syntax (the CLI rejects the literal `false`).
                "set / interface ethernet-1/5 vlan-tagging true",
                "set / interface ethernet-1/5 subinterface 10 admin-state enable",
                "set / interface ethernet-1/5 subinterface 10 type bridged",
                "set / interface ethernet-1/5 subinterface 10 vlan encap single-tagged vlan-id 10",
                "set / network-instance vlan10 interface ethernet-1/5.10",
                "set / interface ethernet-1/5 subinterface 20 admin-state enable",
                "set / interface ethernet-1/5 subinterface 20 type bridged",
                "set / interface ethernet-1/5 subinterface 20 vlan encap single-tagged vlan-id 20",
                "set / network-instance vlan20 interface ethernet-1/5.20",
            ],
            "sw2": [
                "set / interface ethernet-1/5 vlan-tagging true",
                "set / interface ethernet-1/5 subinterface 10 admin-state enable",
                "set / interface ethernet-1/5 subinterface 10 type bridged",
                "set / interface ethernet-1/5 subinterface 10 vlan encap single-tagged vlan-id 10",
                "set / network-instance vlan10 interface ethernet-1/5.10",
                "set / interface ethernet-1/5 subinterface 20 admin-state enable",
                "set / interface ethernet-1/5 subinterface 20 type bridged",
                "set / interface ethernet-1/5 subinterface 20 vlan encap single-tagged vlan-id 20",
                "set / network-instance vlan20 interface ethernet-1/5.20",
            ],
        },
        "grade": ["pc-a", "pc-b", "pc-c", "pc-d", "sw1", "sw2"],
        "converge": 12,
    },
}


def api(method, path, timeout=300):
    req = urllib.request.Request(BASE + path, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        raise RuntimeError(f"HTTP {e.code} {path}: {body[:400]}")


def cname(node):
    out = subprocess.run(
        ["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True
    ).stdout.splitlines()
    for n in out:
        if n.endswith("-" + node):
            return n
    return None


def run_lab(lab_id, spec):
    global _LIVE_SID
    print(f"\n=== {lab_id} ===")
    t0 = time.time()
    started = api("POST", f"/api/sessions/start?lab_id={lab_id}&student_name=e2e", timeout=300)
    print(f"start returned in {time.time()-t0:.1f}s")
    sid = started["session_id"]
    # From here until the stop below, this run holds a live lab. If anything
    # raises (a config command fails, a grade 500s) or a signal arrives, the
    # finally block spends the one stop the run owes the box.
    _LIVE_SID = sid
    nodes = list((started.get("nodes") or {}).keys())
    print(f"start: sid={sid} status={started.get('status')} nodes={nodes}")

    try:
        for node, cmds in spec["hosts"].items():
            c = cname(node)
            if not c:
                raise RuntimeError(f"no container for {node}")
            # 'cmds' is a list; tolerate the old (ip, dev) tuple form defensively.
            if isinstance(cmds, tuple):
                ip, dev = cmds
                cmds = [f"ip addr add {ip}/24 dev {dev} 2>/dev/null; ip link set {dev} up"]
            for cmd in cmds:
                subprocess.run(["docker", "exec", c, "sh", "-c", cmd], check=True)
            print(f"configured {node}: {len(cmds)} cmd(s)")

        # SR Linux switches: the lab asks the student to commit a config via sr_cli.
        # sr_cli has no -f flag; it takes the commands as positional args OR on
        # stdin (`sr_cli -e -c -d < cmds`). We pipe the block on stdin with -e
        # (enter candidate) -c (commit at end), so a partial apply cannot leave
        # half a trunk committed.
        for node, cmds in (spec.get("switches") or {}).items():
            c = cname(node)
            if not c:
                raise RuntimeError(f"no container for {node}")
            script = "\n".join(cmds) + "\n"
            r = subprocess.run(
                ["docker", "exec", "-i", c, "sr_cli", "-e", "-c", "-d"],
                input=script, capture_output=True, text=True,
            )
            print(f"configured {node}: rc={r.returncode} {r.stdout.strip()[:200]}")
            if r.returncode != 0 or "Commit failed" in (r.stdout + r.stderr):
                raise RuntimeError(f"sr_cli failed on {node}: {(r.stderr or r.stdout).strip()[:300]}")

        print(f"waiting {spec['converge']}s for switch commit / forwarding to converge")
        time.sleep(spec["converge"])

        all_pass = True
        for node in spec["grade"]:
            g = api("POST", f"/api/sessions/{sid}/submit?node={node}")
            grade = g.get("grade") or {}
            passed = bool(grade.get("passed"))
            fb = " | ".join((grade.get("feedback") or [])[:3])
            print(("PASS" if passed else "FAIL"), node, "-", fb)
            all_pass = all_pass and passed

        if KEEP:
            print(f"KEEP=1 -> leaving {sid} running")
        else:
            api("POST", f"/api/sessions/{sid}/stop")
            _LIVE_SID = None
            time.sleep(2)
            leaked = [n for n in subprocess.run(
                ["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True
            ).stdout.splitlines() if "clab-" in n]
            print(f"stopped {sid}; leaked clab containers: {len(leaked)}")
            if leaked:
                all_pass = False

        print(f"RESULT {lab_id}: {'CLEAN' if all_pass else 'NOT-CLEAN'}")
        return all_pass
    finally:
        # The guarantee: if we leave run_lab with a session still held (an
        # exception, a signal) it is stopped here. A clean stop above already
        # cleared _LIVE_SID, so this is a no-op on the happy path.
        if _LIVE_SID == sid and not KEEP:
            _stop_quiet(sid)
            _LIVE_SID = None


def main():
    # A killed run must not leave a lab running behind it (measured 2026-12-20:
    # a SIGTERMed all-labs run leaked 3 sessions / 16 clab containers).
    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)
    selector = sys.argv[1] if len(sys.argv) > 1 else ""
    targets = {k: v for k, v in LABS.items() if selector in k}
    if not targets:
        print(f"no lab matches {selector!r}; known: {list(LABS)}")
        return 2
    ok = True
    for lab_id, spec in targets.items():
        try:
            ok = run_lab(lab_id, spec) and ok
        except Exception as e:
            print(f"ERROR {lab_id}: {e}")
            ok = False
    print("\nOVERALL:", "CLEAN" if ok else "NOT-CLEAN")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
