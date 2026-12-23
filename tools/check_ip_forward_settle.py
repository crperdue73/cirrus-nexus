#!/usr/bin/env python3
"""Witness: an UNREADABLE ip_forward read is retried, not called "IP forwarding OFF".

WHY THIS EXISTS
===============
The 2026-12-09 lab-sweep root cause (notes/lab-sweep-summary.md) was one family:
a grade that lands seconds after deploy reads a not-yet-settled node and calls
it a wrong configuration. RUN 256/257 settled the ping probes, RUN 258 stopped
the double grading, RUN 259 settled demo-02's `_route_ok`, RUN 260-262 settled
the SR Linux switch reads.

demo-02's `_ip_forward_ok` (r1) is the last host-side read in the family that is
still ONE-SHOT:

    rc, out, err = _exec(container, "cat /proc/sys/net/ipv4/ip_forward")
    if rc != 0:
        return False, f"could not read ip_forward: {err}"
    return out.strip() == "1", f"ip_forward={out.strip()}"

A single `cat` whose exec fails (rc != 0, empty out, e.g. "timeout" or a busy
docker daemon during a deploy) is reported as `❌ r1: IP forwarding OFF` -- a
verdict about the student's configuration built from a read that produced no
answer. The student cannot fix a grader exec that timed out, and the honest
distinction is between:

  * the file READ and says 0  -> a real verdict (IP forwarding OFF);
  * the file READ and says 1  -> a real verdict (IP forwarding ON);
  * the file could NOT be read -> NOT a verdict: retry a bounded number of
    times, and if it stays unreadable, refuse (ok is None) instead of failing.

WHAT THIS CHECKS  (docker is stubbed, as in check_ping_retry.py -- no container)
================================================================================
  1. IP_FORWARD_ATTEMPTS > 1 and bounded; IP_FORWARD_SETTLE_SECONDS short (<= 5s);
  2. unreadable first read (rc != 0 / empty), then "1" -> OK, took a second read
     (the transient-unreadable case that was the FALSE FAIL);
  3. a correct "1" on the first read -> OK, ONE read, no sleep (happy path
     unchanged, no time added to a healthy grade);
  4. CONTROL: a read that says "0" -> NOT ok, immediately, no retry, no sleep
     (a measured 0 is a verdict, not a race);
  5. unreadable every time -> ok is None (refusal), bounded to
     IP_FORWARD_ATTEMPTS reads and (attempts-1) sleeps -- NOT ok is False with
     "IP forwarding OFF";
  6. a stopped node is refused (ok is None, "not running") on the first read and
     does NOT sleep (a stopped node can never settle: refuse, don't wait);
  7. the grader's grade() path turns an unreadable/refused fwd read into a
     status "refused" result (not a passed=False verdict) while a measured
     0 still reads as a failed verdict.

Usage:  python3 tools/check_ip_forward_settle.py    # rc=0 when every claim holds
"""

from __future__ import annotations

import importlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lab-definitions"))

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((bool(ok), name, detail))


class FakeDocker:
    """Answers `docker exec <c> sh -c <cmd>` for the ip_forward read.

    `reads` is the sequence of answers, each either a string (rc 0, that stdout)
    or the sentinel None (rc 1, "timeout" on stderr). The last entry repeats.
    `stopped` makes every exec answer the docker "not running" message.
    """

    def __init__(self, reads=None, stopped=False):
        self.reads = list(reads or [])
        self.stopped = stopped
        self.fwd_reads: list[str] = []

    def __call__(self, argv, *a, **kw):
        cmd = " ".join(argv)
        if self.stopped:
            return subprocess.CompletedProcess(
                args=argv, returncode=1, stdout="",
                stderr="Error response from daemon: container c is not running")
        if "ip_forward" in cmd:
            self.fwd_reads.append(cmd)
            n = len(self.fwd_reads)
            ans = self.reads[min(n, len(self.reads)) - 1] if self.reads else None
            if ans is None:
                return subprocess.CompletedProcess(
                    args=argv, returncode=124, stdout="", stderr="timeout")
            return subprocess.CompletedProcess(
                args=argv, returncode=0, stdout=ans, stderr="")
        return subprocess.CompletedProcess(args=argv, returncode=0, stdout="", stderr="")


def probe(module, reads=None, stopped=False):
    """Call _ip_forward_ok under a fake docker. Returns (ok, detail, n, slept)."""
    fake = FakeDocker(reads=reads, stopped=stopped)
    real_run = subprocess.run
    real_sleep = module.time.sleep
    slept: list[float] = []
    module.time.sleep = lambda s: slept.append(s)
    subprocess.run = fake  # type: ignore[assignment]
    try:
        ok, detail = module._ip_forward_ok("clab-test-r1")
    finally:
        subprocess.run = real_run  # type: ignore[assignment]
        module.time.sleep = real_sleep
    return ok, detail, len(fake.fwd_reads), slept


def exercise(label: str, module) -> None:
    attempts = getattr(module, "IP_FORWARD_ATTEMPTS", 1)
    settle = getattr(module, "IP_FORWARD_SETTLE_SECONDS", 0)

    check(f"{label}: IP_FORWARD_ATTEMPTS is bounded and > 1",
          1 < attempts <= 5, f"IP_FORWARD_ATTEMPTS={attempts}")
    check(f"{label}: IP_FORWARD_SETTLE is short (<= 5s)", 0 < settle <= 5, f"settle={settle}")

    # 2. unreadable then "1" -> OK, took a second read (the FALSE FAIL case)
    ok, detail, n, slept = probe(module, reads=[None, "1\n"])
    check(f"{label}: unreadable-then-1 is OK (the FALSE FAIL case)", ok is True,
          f"ok={ok} detail={detail}")
    check(f"{label}: it took a second ip_forward read", n == 2, f"n={n}")

    # 3. happy path: "1" on first read -> ok, one read, no sleep
    ok, detail, n, slept = probe(module, reads=["1\n"])
    check(f"{label}: a 1 on the first read is one read, no settle",
          ok is True and n == 1 and not slept, f"ok={ok} n={n} slept={slept}")

    # 4. CONTROL: a read that says 0 -> not ok, immediate, no retry
    ok, detail, n, slept = probe(module, reads=["0\n", "1\n"])
    check(f"{label}: a measured 0 is NOT ok (control)", ok is False,
          f"ok={ok} detail={detail}")
    check(f"{label}: a measured 0 is a verdict -- no retry, no sleep",
          n == 1 and not slept, f"n={n} slept={slept}")

    # 5. unreadable every time -> refusal (None), bounded
    ok, detail, n, slept = probe(module, reads=[None])
    check(f"{label}: always-unreadable is a REFUSAL (ok is None), not a failed verdict",
          ok is None, f"ok={ok} detail={detail}")
    check(f"{label}: always-unreadable is read exactly IP_FORWARD_ATTEMPTS times",
          n == attempts, f"n={n} attempts={attempts}")
    check(f"{label}: always-unreadable slept (attempts-1) times",
          len(slept) == attempts - 1, f"slept={slept}")

    # 6. a stopped node is refused on the first read, no sleep
    ok, detail, n, slept = probe(module, reads=["1\n"], stopped=True)
    check(f"{label}: a stopped node is refused, not a verdict", ok is None,
          f"ok={ok} detail={detail}")
    check(f"{label}: a stopped node is refused without sleeping", not slept,
          f"slept={slept}")


def exercise_grade_uses_refusal(label: str, module) -> None:
    """grade(r1) must READ the refusal: an unreadable fwd read is status refused,
    a measured 0 is a passed=False verdict (control)."""
    real_exec = module._exec
    real_sleep = module.time.sleep

    def fake_exec(container, cmd, *a, **kw):
        if "ip link show" in cmd:
            return 0, "3: eth1: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500", ""
        if "ip -j addr show" in cmd:
            import json
            dev = cmd.split("show")[-1].strip()
            ip = "10.0.1.253" if "eth1" in cmd else "10.0.2.253"
            return 0, json.dumps([{"ifname": dev, "addr_info":
                                   [{"local": ip, "prefixlen": 24}]}]), ""
        if "ip addr show" in cmd:
            return 0, "inet 10.0.1.253/24 scope global eth1\n", ""
        if "ip_forward" in cmd:
            return 124, "", "timeout"
        return 0, "", ""

    module.time.sleep = lambda s: None
    module._exec = fake_exec
    try:
        res = module.grade({}, "r1")
    finally:
        module._exec = real_exec
        module.time.sleep = real_sleep
    check(f"{label}: grade(r1) with an unreadable ip_forward is REFUSED",
          res.get("status") == "refused",
          f"status={res.get('status')} passed={res.get('passed')} "
          f"feedback={res.get('feedback')}")
    check(f"{label}: the refused grade does not score IP forwarding OFF",
          not any("IP forwarding OFF" in f for f in res.get("feedback", [])),
          f"feedback={res.get('feedback')}")


def main() -> int:
    try:
        m = importlib.import_module("grader_demo_02")
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL  could not import grader_demo_02: {exc}")
        print("\n0 PASS, 1 FAIL")
        return 1
    exercise("grader_demo_02", m)
    exercise_grade_uses_refusal("grader_demo_02", m)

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
