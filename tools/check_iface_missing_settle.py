#!/usr/bin/env python3
"""Witness: an UNREADABLE `ip link show` is not an answer that the link is gone.

WHY THIS EXISTS
===============
The 2026-12-09 lab-sweep root cause (notes/lab-sweep-summary.md) was one family:
a grade that lands seconds after deploy reads a not-yet-settled node and calls
it a wrong configuration. RUN 256/257 settled the ping probes, RUN 258 stopped
the double grading, RUN 259 settled demo-02's `_route_ok`, RUN 260-262 settled
the SR Linux switch reads, RUN 263 settled demo-02's `_ip_forward_ok`, RUN 264
settled `_node_ip_ok`'s `ip addr` read.

`_iface_missing`, the guard in front of every host read in all four graders
(called from _node_ip_ok, and from demo-02's _route_ok), was still one-shot:

    rc, out, err = _exec(container, f"ip link show {dev} 2>&1 || true")
    blob = f"{out} {err}".lower()
    if "does not exist" in blob ...:
        return True
    return rc != 0 or not out          # <-- cannot tell ABSENT from UNREADABLE

`rc != 0 or not out` folds "the link really is gone" together with "the read
timed out" (rc 124, empty stdout, a busy docker daemon at grade time). A
timed-out read therefore produced the REFUSAL

    ⚠️ pc-a: eth1 does not exist on this node -- its link is gone (a switch or
       peer was stopped, or the lab was torn down). ... Restart the lab ...

which is an assertion about the node built from a read that produced NO answer
and tells the student to restart a perfectly good lab.

The honest distinction (the same three states as _node_ip_ok):

  * the link WAS ANSWERED as absent  -> True  (a refusal, the RUN 179 story)
  * the link WAS SEEN in the answer  -> False (no refusal; go read addresses)
  * the link could NOT BE READ       -> settle, retry a bounded number of
    times, and if it stays unreadable return None -> the caller refuses with
    "could not read <dev> ... the link check got no answer", NOT "it is gone".

WHAT THIS CHECKS  (docker is stubbed, as in check_node_ip_settle.py)
====================================================================
  per grader (demo-01, demo-02, demo-03, demo-04):
  1. LINK_READ_ATTEMPTS > 1 and bounded; LINK_READ_SETTLE_SECONDS short (<= 5s);
  2. an ANSWERED "does not exist" -> True, ONE read, no sleep (a measured
     answer is never retried);
  3. unreadable first read, then the link line -> False, took a second read
     (the transient-unreadable case that used to be the "link is gone" lie);
  4. happy path: link present on first read -> False, one read, no sleep;
  5. unreadable every time -> None, bounded to LINK_READ_ATTEMPTS reads and
     (attempts-1) sleeps -- NOT True (a "link is gone" refusal built from no
     answer);
  6. a stopped node is refused while settling (returns None, stops early)
     without burning every attempt/sleep;
  7. demo-02's _route_ok: an unreadable link check no longer returns the
     "does not exist on this node -- its link is gone" text (it returns a
     "could not read" refusal instead) while an ANSWERED absent link still
     returns the link-gone refusal.

Usage:  python3 tools/check_iface_missing_settle.py    # rc=0 when every claim holds
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lab-definitions"))

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((bool(ok), name, detail))


LINK_LINE = "3: eth1: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc noqueue state UP"


class FakeDocker:
    """Answers `docker exec <c> sh -c <cmd>` for the link check.

    `link_reads` is the sequence of per-attempt answers for `ip link show`,
    each either a string (stdout), or the sentinel None (rc 124, "timeout" on
    stderr). The last entry repeats. `stopped` makes every exec answer the
    docker "is not running" message.
    """

    def __init__(self, link_reads=None, stopped=False, route_unreadable=False):
        self.link_reads = list(link_reads or [])
        self.stopped = stopped
        self.route_unreadable = route_unreadable
        self.link_reads_made: list[str] = []
        self.attempt = -1

    def __call__(self, argv, *a, **kw):
        cmd = " ".join(argv)
        if "ip link show" in cmd:
            self.attempt += 1
            self.link_reads_made.append(cmd)
            if self.stopped:
                return subprocess.CompletedProcess(
                    args=argv, returncode=1, stdout="",
                    stderr="Error response from daemon: container c is not running")
            ans = (self.link_reads[min(self.attempt, len(self.link_reads) - 1)]
                   if self.link_reads else None)
            if ans is None:
                return subprocess.CompletedProcess(
                    args=argv, returncode=124, stdout="", stderr="timeout")
            return subprocess.CompletedProcess(
                args=argv, returncode=0, stdout=ans, stderr="")
        if self.stopped:
            return subprocess.CompletedProcess(
                args=argv, returncode=1, stdout="",
                stderr="Error response from daemon: container c is not running")
        if "ip route" in cmd and self.route_unreadable:
            return subprocess.CompletedProcess(
                args=argv, returncode=124, stdout="", stderr="timeout")
        return subprocess.CompletedProcess(args=argv, returncode=0, stdout="ok", stderr="")


def probe(module, dev="eth1", link_reads=None, stopped=False):
    """Call _iface_missing under a fake docker. Returns (ans, n, slept)."""
    fake = FakeDocker(link_reads=link_reads, stopped=stopped)
    real_run = subprocess.run
    real_sleep = module.time.sleep
    slept: list[float] = []
    module.time.sleep = lambda s: slept.append(s)
    subprocess.run = fake  # type: ignore[assignment]
    try:
        ans = module._iface_missing("clab-test-pc-a", dev)
    finally:
        subprocess.run = real_run  # type: ignore[assignment]
        module.time.sleep = real_sleep
    return ans, len(fake.link_reads_made), slept


def exercise(label: str, module) -> None:
    attempts = getattr(module, "LINK_READ_ATTEMPTS", 1)
    settle = getattr(module, "LINK_READ_SETTLE_SECONDS", 0)
    dev = "eth1"

    check(f"{label}: LINK_READ_ATTEMPTS is bounded and > 1",
          1 < attempts <= 5, f"LINK_READ_ATTEMPTS={attempts}")
    check(f"{label}: LINK_READ_SETTLE is short (<= 5s)", 0 < settle <= 5,
          f"settle={settle}")

    # 2. an ANSWERED "does not exist" -> True, one read, no sleep
    absent = "Device \"eth1\" does not exist."
    ans, n, slept = probe(module, dev, link_reads=[absent])
    check(f"{label}: an answered 'does not exist' -> True", ans is True, f"ans={ans}")
    check(f"{label}: an answered 'does not exist' is one read, no sleep",
          n == 1 and not slept, f"n={n} slept={slept}")

    # 3. unreadable first read, then the link line -> False, second read
    ans, n, slept = probe(module, dev, link_reads=[None, LINK_LINE])
    check(f"{label}: unreadable-then-link is NOT missing (the false-refusal case)",
          ans is False, f"ans={ans}")
    check(f"{label}: it took a second link read", n == 2, f"n={n}")

    # 4. happy path: link present on the first read -> False, one read, no sleep
    ans, n, slept = probe(module, dev, link_reads=[LINK_LINE])
    check(f"{label}: a link on the first read is one read, no settle",
          ans is False and n == 1 and not slept, f"ans={ans} n={n} slept={slept}")

    # 5. unreadable every time -> None, bounded, NOT True
    ans, n, slept = probe(module, dev, link_reads=[None])
    check(f"{label}: always-unreadable -> None, NOT 'the link is gone'",
          ans is None, f"ans={ans}")
    check(f"{label}: always-unreadable is bounded to the attempts",
          n == attempts and len(slept) == attempts - 1, f"n={n} slept={len(slept)}")

    # 6. a stopped node refuses while settling: None and stops early
    ans, n, slept = probe(module, dev, link_reads=[None], stopped=True)
    check(f"{label}: a stopped node settles to None", ans is None, f"ans={ans}")
    check(f"{label}: a stopped node does not burn every attempt",
          n == 1 and not slept, f"n={n} slept={slept}")


def main() -> int:
    import importlib

    for name in ("grader_demo_01_srl", "grader_demo_02", "grader_demo_03",
                 "grader_demo_04"):
        module = importlib.import_module(name)
        exercise(name, module)

    # 7. demo-02 _route_ok: the refusal text follows the three-state link read.
    import grader_demo_02 as g2

    fake = FakeDocker(link_reads=[None], route_unreadable=True)
    real_run = subprocess.run
    real_sleep = g2.time.sleep
    g2.time.sleep = lambda s: None
    subprocess.run = fake  # type: ignore[assignment]
    try:
        ok, detail = g2._route_ok("clab-test-pc-b", "pc-b")
    finally:
        subprocess.run = real_run  # type: ignore[assignment]
        g2.time.sleep = real_sleep
    check("demo-02 _route_ok: an unreadable link check is 'could not read', not 'is gone'",
          ok is None and detail and "could not read" in detail and "does not exist" not in detail,
          f"ok={ok} detail={detail}")

    fake = FakeDocker(link_reads=['Device "eth1" does not exist.'], route_unreadable=True)
    real_sleep = g2.time.sleep
    g2.time.sleep = lambda s: None
    subprocess.run = fake  # type: ignore[assignment]
    try:
        ok, detail = g2._route_ok("clab-test-pc-b", "pc-b")
    finally:
        subprocess.run = real_run  # type: ignore[assignment]
        g2.time.sleep = real_sleep
    check("demo-02 _route_ok: an ANSWERED absent link still says 'the link is gone'",
          ok is None and detail and "does not exist" in detail,
          f"ok={ok} detail={detail}")

    passed = sum(1 for ok, _, _ in RESULTS if ok)
    failed = len(RESULTS) - passed
    for ok, name, detail in RESULTS:
        if not ok:
            print(f"FAIL: {name}  [{detail}]")
    print(f"\n{passed} PASS, {failed} FAIL")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
