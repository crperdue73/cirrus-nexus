#!/usr/bin/env python3
"""Witness: a routing-table read that has not settled yet is retried, not called a wrong config.

WHY THIS EXISTS
===============
The 2026-12-09 lab sweep (notes/lab-sweep-summary.md) root-caused a FALSE FAIL to a
grade that landed a few seconds after deploy: the SR Linux IRB and its ARP were not
ready and a single `ping` missed.  RUN 256 fixed the positive ping probe
(`_ping_from` retries a miss), RUN 257 fixed the negative probe (`_ping_isolated`
settles an isolation claim), RUN 258 stopped a submit grading the whole lab twice.

The same one-shot read is still in demo-02's `_route_ok`: it runs `ip route` ONCE.
A node whose config is correct but whose routing table has not finished settling
reads as a routing table WITHOUT the required route -- and `_route_ok` reported that
as "no 10.0.2.0/24 route via 10.0.1.253", a verdict about the student's configuration.
The ping probe was retried for exactly this reason; the route read was not.

The fix (RUN 259): an unreadable/empty table is retried ROUTE_SETTLE_ATTEMPTS times
with ROUTE_SETTLE_SECONDS between.  A table that WAS read and does not contain the
route (or has the wrong mask/next-hop) is a REAL verdict and returns immediately --
a wrong route is never waited on.

WHAT THIS CHECKS  (docker is stubbed, as in check_ping_retry.py -- no container)
================================================================================
  1. ROUTE_SETTLE_ATTEMPTS > 1 and bounded; ROUTE_SETTLE_SECONDS short (<= 5s);
  2. table empty on the first read, correct on the second -> ok, and it took a
     second read (the transient-empty case that was the FALSE FAIL);
  3. a correct table on the first read -> ok, ONE read, no sleep (happy path
     unchanged, no time added to a healthy grade);
  4. CONTROL: a table that IS read and has the wrong mask -> NOT ok, immediately,
     no retry and no sleep (a wrong route is a verdict, not a race);
  5. CONTROL: a table that IS read and has no such route -> NOT ok, immediately,
     no retry and no sleep (the honest empty-config case still fails fast);
  6. an unreadable table every time -> NOT ok, bounded to ROUTE_SETTLE_ATTEMPTS
     reads and (attempts-1) sleeps (the retry must be bounded, not a hang);
  7. a stopped node is refused (ok is None, "not running") on the first read and
     does NOT sleep (a stopped node can never settle: refuse, don't wait);
  8. the grader's grade() path still calls _route_ok for the hosts (the settled
     read is the one used -- a correct check reached the wrong helper is the
     regression this guards).

Usage:  python3 tools/check_route_settle.py      # rc=0 when every claim holds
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


GOOD_TABLE = "10.0.2.0/24 via 10.0.1.253 dev eth1\n"
WRONG_MASK_TABLE = "10.0.2.0/32 via 10.0.1.253 dev eth1\n"
NO_ROUTE_TABLE = "10.0.1.0/24 dev eth1 scope link\n10.0.1.0/24 via 10.0.1.253 dev eth1\n"


class FakeDocker:
    """Answers `docker exec <c> sh -c <cmd>` as a host would.

    `tables` is the sequence of `ip route` outputs, 1-based by read number; the
    last entry repeats for any later read.  `stopped` makes every exec answer
    the docker "not running" message.  Tracks reads/sleeps separately."""

    def __init__(self, tables=None, stopped=False):
        self.tables = list(tables or [])
        self.stopped = stopped
        self.route_reads: list[str] = []
        self.other: list[str] = []

    def __call__(self, argv, *a, **kw):
        cmd = " ".join(argv)
        if self.stopped:
            return subprocess.CompletedProcess(
                args=argv, returncode=1, stdout="",
                stderr="Error response from daemon: container c is not running")
        if "ip route" in cmd:
            self.route_reads.append(cmd)
            n = len(self.route_reads)
            out = self.tables[min(n, len(self.tables)) - 1] if self.tables else ""
            return subprocess.CompletedProcess(args=argv, returncode=0, stdout=out, stderr="")
        self.other.append(cmd)
        # ip link show <dev> -> the link exists; `true` -> rc 0
        if "ip link show" in cmd:
            return subprocess.CompletedProcess(
                args=argv, returncode=0, stdout="2: eth1@if3: <UP> mtu 1500\n", stderr="")
        return subprocess.CompletedProcess(args=argv, returncode=0, stdout="", stderr="")


def probe(module, tables=None, stopped=False, node="pc-a"):
    """Call _route_ok under a fake docker. Returns (ok, detail, n_reads, slept)."""
    fake = FakeDocker(tables=tables, stopped=stopped)
    real_run = subprocess.run
    real_sleep = module.time.sleep
    slept: list[float] = []
    module.time.sleep = lambda s: slept.append(s)
    subprocess.run = fake  # type: ignore[assignment]
    try:
        ok, detail = module._route_ok("clab-test-pc-a", node)
    finally:
        subprocess.run = real_run  # type: ignore[assignment]
        module.time.sleep = real_sleep
    return ok, detail, len(fake.route_reads), slept


def exercise(label: str, module) -> None:
    attempts = getattr(module, "ROUTE_SETTLE_ATTEMPTS", 1)
    settle = getattr(module, "ROUTE_SETTLE_SECONDS", 0)

    check(f"{label}: ROUTE_SETTLE_ATTEMPTS is bounded and > 1",
          1 < attempts <= 5, f"ROUTE_SETTLE_ATTEMPTS={attempts}")
    check(f"{label}: ROUTE_SETTLE is short (<= 5s)", 0 < settle <= 5, f"settle={settle}")

    # 2. empty first read, good second read -> ok, took two reads
    ok, detail, n, slept = probe(module, tables=["", GOOD_TABLE])
    check(f"{label}: empty-then-correct is OK (the FALSE FAIL case)", ok is True,
          f"ok={ok} detail={detail}")
    check(f"{label}: it took a second read", n == 2, f"n={n}")

    # 3. happy path: correct first read -> ok, one read, no sleep
    ok, detail, n, slept = probe(module, tables=[GOOD_TABLE])
    check(f"{label}: a correct table is one read, no settle",
          ok is True and n == 1 and not slept, f"ok={ok} n={n} slept={slept}")

    # 4. CONTROL: a read table with the wrong mask -> not ok, immediate
    ok, detail, n, slept = probe(module, tables=[WRONG_MASK_TABLE, GOOD_TABLE])
    check(f"{label}: a wrong mask is NOT ok (control)", ok is False, f"ok={ok}")
    check(f"{label}: a wrong mask is a verdict -- no retry, no sleep",
          n == 1 and not slept, f"n={n} slept={slept}")

    # 5. CONTROL: a read table with no such route -> not ok, immediate
    ok, detail, n, slept = probe(module, tables=[NO_ROUTE_TABLE, GOOD_TABLE])
    check(f"{label}: a table without the route is NOT ok (control)", ok is False, f"ok={ok}")
    check(f"{label}: no route in a READ table is a verdict -- no retry, no sleep",
          n == 1 and not slept, f"n={n} slept={slept}")

    # 6. unreadable every time -> bounded retry
    ok, detail, n, slept = probe(module, tables=[""])
    check(f"{label}: always-unreadable is NOT ok (control)", ok is False, f"ok={ok}")
    check(f"{label}: always-unreadable is read exactly ROUTE_SETTLE_ATTEMPTS times",
          n == attempts, f"n={n} attempts={attempts}")
    check(f"{label}: always-unreadable slept (attempts-1) times",
          len(slept) == attempts - 1, f"slept={slept}")

    # 7. a stopped node is refused on the first read, no sleep
    ok, detail, n, slept = probe(module, tables=[GOOD_TABLE], stopped=True)
    check(f"{label}: a stopped node is refused, not a verdict", ok is None,
          f"ok={ok} detail={detail}")
    check(f"{label}: a stopped node is refused without sleeping",
          not slept, f"slept={slept}")

    # 8. the grade() path calls _route_ok for the hosts
    src = Path(module.__file__).read_text()
    check(f"{label}: grade() still calls _route_ok", "= _route_ok(container, node)" in src,
          "grade() must use the settled route read")


def main() -> int:
    try:
        m = importlib.import_module("grader_demo_02")
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL  could not import grader_demo_02: {exc}")
        print("\n0 PASS, 1 FAIL")
        return 1
    exercise("grader_demo_02", m)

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
