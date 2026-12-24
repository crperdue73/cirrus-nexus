#!/usr/bin/env python3
"""Witness: an UNREADABLE `ip addr` read is retried, not called "eth1 is wrong".

WHY THIS EXISTS
===============
The 2026-12-09 lab-sweep root cause (notes/lab-sweep-summary.md) was one family:
a grade that lands seconds after deploy reads a not-yet-settled node and calls
it a wrong configuration. RUN 256/257 settled the ping probes, RUN 258 stopped
the double grading, RUN 259 settled demo-02's `_route_ok`, RUN 260-262 settled
the SR Linux switch reads, RUN 263 settled demo-02's `_ip_forward_ok`.

`_node_ip_ok`, shared (one copy per grader) by demo-01, demo-02, demo-03 and
demo-04, was the LAST one-shot read left:

    rc, out, err = _exec(container, f"ip addr show {dev} 2>&1 || true")
    if rc != 0 or not out:
        return False, f"could not read {dev} on {container}: {err or 'no output'}"

An exec that timed out (rc 124, empty stdout, "timeout" on stderr) -- a busy
docker daemon during a deploy, the same window 259/263 closed -- was returned as
ok=False and printed as:

    ❌ pc-a: expected 10.0.1.1/24 on eth1 — could not read eth1 on clab-...: timeout

a verdict about the student's configuration built from a read that produced no
answer. The honest distinction is the one the rest of the family already makes:

  * the address WAS READ and matches        -> ok (a real pass)
  * the address WAS READ and differs/absent -> False (a real verdict)
  * the address could NOT be READ           -> NOT a verdict: settle, retry a
    bounded number of times, and if it stays unreadable return ok=None (a
    REFUSAL, rendered as 409 "Cannot grade") instead of False.

WHAT THIS CHECKS  (docker is stubbed, as in check_ip_forward_settle.py)
=======================================================================
  per grader (demo-01, demo-02, demo-03, demo-04):
  1. NODE_IP_ATTEMPTS > 1 and bounded; NODE_IP_SETTLE_SECONDS short (<= 5s);
  2. unreadable first read, then the right address -> OK, took a second read
     (the transient-unreadable case that was the FALSE FAIL);
  3. happy path: right address on the first read -> OK, ONE read, no sleep;
  4. CONTROL: a read that answers with a WRONG mask (/32) -> not ok, immediate,
     no retry, no sleep (a measured answer is a verdict, not a race);
  5. CONTROL: a read that answers and has no such address -> not ok, immediate,
     no retry, no sleep;
  6. unreadable every time -> ok is None (refusal), bounded to
     NODE_IP_ATTEMPTS reads and (attempts-1) sleeps -- NOT ok is False with
     "could not read";
  7. a stopped node is refused (ok is None, "not running") on the first read and
     does NOT sleep;
  8. the grader's grade() path turns an unreadable ip read into a status
     "refused" result while a measured wrong mask still reads as a failed
     verdict.

Usage:  python3 tools/check_node_ip_settle.py    # rc=0 when every claim holds
"""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lab-definitions"))

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((bool(ok), name, detail))


class FakeDocker:
    """Answers `docker exec <c> sh -c <cmd>` for the address read.

    `reads` is the sequence of per-attempt answers, each either a JSON string
    (what `ip -j addr show` prints) or the sentinel None (rc 124, "timeout" on
    stderr, both the JSON probe and the BusyBox fallback). The last entry
    repeats. `stopped` makes every exec answer the docker "is not running"
    message. The BusyBox plain `ip addr show` is derived from the same JSON so
    one fixture drives both branches.
    """

    def __init__(self, reads=None, stopped=False):
        self.reads = list(reads or [])
        self.stopped = stopped
        self.ip_reads: list[str] = []
        self.attempt = -1

    @staticmethod
    def _json_ok(ip, dev):
        return json.dumps([{"ifname": dev, "addr_info":
                            [{"local": ip, "prefixlen": 24}]}])

    @staticmethod
    def _json_wrong_mask(ip, dev):
        return json.dumps([{"ifname": dev, "addr_info":
                            [{"local": ip, "prefixlen": 32}]}])

    @staticmethod
    def _json_absent(dev):
        return json.dumps([{"ifname": dev, "addr_info": []}])

    @staticmethod
    def _plain_from_json(ans):
        """Render a JSON addr fixture the way BusyBox `ip addr show` prints it."""
        lines = []
        for iface in json.loads(ans):
            lines.append(f"3: {iface.get('ifname')}: <BROADCAST,MULTICAST,UP> mtu 1500")
            for a in iface.get("addr_info", []):
                lines.append(f"    inet {a['local']}/{a['prefixlen']} scope global")
        return "\n".join(lines)

    def __call__(self, argv, *a, **kw):
        cmd = " ".join(argv)
        if self.stopped:
            return subprocess.CompletedProcess(
                args=argv, returncode=1, stdout="",
                stderr="Error response from daemon: container c is not running")
        if "ip -j addr show" in cmd or "ip addr show" in cmd:
            if "ip -j addr show" in cmd:
                self.attempt += 1          # one attempt = one JSON probe
                self.ip_reads.append(cmd)
            n = self.attempt + 1 if self.attempt >= 0 else 0
            ans = self.reads[min(n, len(self.reads)) - 1] if self.reads else None
            if ans is None:
                return subprocess.CompletedProcess(
                    args=argv, returncode=124, stdout="", stderr="timeout")
            if "ip -j addr show" in cmd:
                return subprocess.CompletedProcess(
                    args=argv, returncode=0, stdout=ans, stderr="")
            return subprocess.CompletedProcess(
                args=argv, returncode=0, stdout=self._plain_from_json(ans),
                stderr="")
        if "ip link show" in cmd:
            # the link exists: `_iface_missing` must not fire and mask the race
            return subprocess.CompletedProcess(
                args=argv, returncode=0,
                stdout="3: eth1: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500",
                stderr="")
        return subprocess.CompletedProcess(args=argv, returncode=0, stdout="ok", stderr="")


def probe(module, ip, dev, reads=None, stopped=False):
    """Call _node_ip_ok under a fake docker. Returns (ok, detail, n, slept)."""
    fake = FakeDocker(reads=reads, stopped=stopped)
    real_run = subprocess.run
    real_sleep = module.time.sleep
    slept: list[float] = []
    module.time.sleep = lambda s: slept.append(s)
    subprocess.run = fake  # type: ignore[assignment]
    try:
        ok, detail = module._node_ip_ok("clab-test-" + dev, ip, dev)
    finally:
        subprocess.run = real_run  # type: ignore[assignment]
        module.time.sleep = real_sleep
    return ok, detail, len(fake.ip_reads), slept


def exercise(label: str, module) -> None:
    attempts = getattr(module, "NODE_IP_ATTEMPTS", 1)
    settle = getattr(module, "NODE_IP_SETTLE_SECONDS", 0)
    ip, dev = "10.0.1.1", "eth1"

    check(f"{label}: NODE_IP_ATTEMPTS is bounded and > 1",
          1 < attempts <= 5, f"NODE_IP_ATTEMPTS={attempts}")
    check(f"{label}: NODE_IP_SETTLE is short (<= 5s)", 0 < settle <= 5,
          f"settle={settle}")

    good = FakeDocker._json_ok(ip, dev)

    # 2. unreadable first read, then the right address -> OK (the FALSE FAIL case)
    ok, detail, n, slept = probe(module, ip, dev, reads=[None, good])
    check(f"{label}: unreadable-then-right is OK (the FALSE FAIL case)", ok is True,
          f"ok={ok} detail={detail}")
    check(f"{label}: it took a second ip read", n == 2, f"n={n}")

    # 3. happy path: right address on first read -> ok, one read, no sleep
    ok, detail, n, slept = probe(module, ip, dev, reads=[good])
    check(f"{label}: a right address on the first read is one read, no settle",
          ok is True and n == 1 and not slept, f"ok={ok} n={n} slept={slept}")

    # 4. CONTROL: a read that answers with a WRONG mask -> immediate verdict
    wrong = FakeDocker._json_wrong_mask(ip, dev)
    ok, detail, n, slept = probe(module, ip, dev, reads=[wrong])
    check(f"{label}: a measured wrong mask is NOT ok (control)", ok is False,
          f"ok={ok} detail={detail}")
    check(f"{label}: a measured wrong mask is a verdict -- no retry, no sleep",
          n == 1 and not slept, f"n={n} slept={slept}")

    # 5. CONTROL: a read that answers and has no such address -> immediate verdict
    absent = FakeDocker._json_absent(dev)
    ok, detail, n, slept = probe(module, ip, dev, reads=[absent])
    check(f"{label}: a measured absent address is NOT ok (control)", ok is False,
          f"ok={ok} detail={detail}")
    check(f"{label}: a measured absent address is a verdict -- no retry, no sleep",
          n == 1 and not slept, f"n={n} slept={slept}")

    # 6. unreadable every time -> refusal (None), bounded
    ok, detail, n, slept = probe(module, ip, dev, reads=[None])
    check(f"{label}: always-unreadable is a REFUSAL (ok is None), not a verdict",
          ok is None, f"ok={ok} detail={detail}")
    check(f"{label}: always-unreadable is read exactly NODE_IP_ATTEMPTS times",
          n == attempts, f"n={n} attempts={attempts}")
    check(f"{label}: always-unreadable slept (attempts-1) times",
          len(slept) == attempts - 1, f"slept={slept}")

    # 7. a stopped node is refused on the first read, no sleep
    ok, detail, n, slept = probe(module, ip, dev, stopped=True)
    check(f"{label}: a stopped node is refused, not a verdict", ok is None,
          f"ok={ok} detail={detail}")
    check(f"{label}: a stopped node is refused without sleeping", not slept,
          f"slept={slept}")


def exercise_grade_uses_refusal(label: str, module) -> None:
    """grade(pc-ab) must READ the refusal: an unreadable address read is status
    refused, a measured wrong mask is still a passed=False verdict (control)."""
    real_exec = module._exec
    real_sleep = module.time.sleep

    def make_exec(addr_answer):
        def fake_exec(container, cmd, *a, **kw):
            if "ip link show" in cmd:
                return 0, "3: eth1: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500", ""
            if "ip -j addr show" in cmd:
                return addr_answer
            if "ip addr show" in cmd:
                return addr_answer
            return 0, "", ""
        return fake_exec

    sess = {"nodes": {"pc-a": "clab-test-pc-a"}}
    module.time.sleep = lambda s: None
    try:
        module._exec = make_exec((124, "", "timeout"))
        res = module.grade(sess, "pc-a")
        check(f"{label}: grade(pc-a) with an unreadable ip read is REFUSED",
              res.get("status") == "refused",
              f"status={res.get('status')} passed={res.get('passed')} "
              f"feedback={res.get('feedback')}")
        check(f"{label}: the refused grade does not score the address FAILED",
              not any("expected 10.0.1.1/24" in f
                      for f in res.get("feedback", [])),
              f"feedback={res.get('feedback')}")

        module._exec = make_exec(
            (0, FakeDocker._json_wrong_mask("10.0.1.1", "eth1"), ""))
        res2 = module.grade(sess, "pc-a")
        check(f"{label}: a measured wrong mask is still a failed verdict (control)",
              res2.get("status") != "refused" and res2.get("passed") is False,
              f"status={res2.get('status')} passed={res2.get('passed')} "
              f"feedback={res2.get('feedback')}")
    finally:
        module._exec = real_exec
        module.time.sleep = real_sleep


def main() -> int:
    mods = []
    for name in ("grader_demo_01_srl", "grader_demo_02", "grader_demo_03",
                 "grader_demo_04"):
        try:
            mods.append((name, importlib.import_module(name)))
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL  could not import {name}: {exc}")
            print("\n0 PASS, 1 FAIL")
            return 1
    for name, m in mods:
        exercise(name, m)
        exercise_grade_uses_refusal(name, m)

    passes = sum(1 for ok, _, _ in RESULTS if ok)
    fails = [(n, d) for ok, n, d in RESULTS if not ok]
    for ok, name, detail in RESULTS:
        if ok:
            print(f"PASS  {name}")
        else:
            print(f"FAIL  {name}\n        {detail}")
    print(f"\n{passes} PASS, {len(fails)} FAIL")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
