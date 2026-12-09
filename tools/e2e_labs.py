#!/usr/bin/env python3
"""End-to-end proof driver for AEGIS demo labs.

Drives the LIVE API the way a student would, then grades:
  start -> configure each host to the PASSING state -> submit every gradeable node
  -> assert passed on all -> stop -> assert no clab containers left.

This is the check the heartbeat demands: a lab must START and GRADE CLEAN, not
merely have scripts that read correctly. e2e_demo01.sh proved demo-01; this
covers all three labs from one table.

Usage:
  python3 tools/e2e_labs.py                # all labs
  python3 tools/e2e_labs.py demo-03        # one (substring match on lab id)
  KEEP=1 python3 tools/e2e_labs.py demo-03 # leave the session up
Env: AEGIS_BASE (default http://127.0.0.1:8000)
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
import urllib.error

BASE = os.environ.get("AEGIS_BASE", "http://127.0.0.1:8000")
KEEP = os.environ.get("KEEP", "0") == "1"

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
    print(f"\n=== {lab_id} ===")
    t0 = time.time()
    started = api("POST", f"/api/sessions/start?lab_id={lab_id}&student_name=e2e", timeout=300)
    print(f"start returned in {time.time()-t0:.1f}s")
    sid = started["session_id"]
    nodes = list((started.get("nodes") or {}).keys())
    print(f"start: sid={sid} status={started.get('status')} nodes={nodes}")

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
        time.sleep(2)
        leaked = [n for n in subprocess.run(
            ["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True
        ).stdout.splitlines() if "clab-" in n]
        print(f"stopped {sid}; leaked clab containers: {len(leaked)}")
        if leaked:
            all_pass = False

    print(f"RESULT {lab_id}: {'CLEAN' if all_pass else 'NOT-CLEAN'}")
    return all_pass


def main():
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
