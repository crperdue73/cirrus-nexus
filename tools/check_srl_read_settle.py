#!/usr/bin/env python3
"""Witness: an SR Linux switch read that has not settled yet is retried, not called a wrong config.

WHY THIS EXISTS
===============
The 2026-12-09 lab sweep (notes/lab-sweep-summary.md) root-caused a FALSE FAIL to a
grade that landed a few seconds after deploy. RUN 256/257 fixed the ping probes, RUN
259 fixed demo-02's routing-table read. The SR Linux switch reads were still ONE-SHOT:
demo-01's `_srl_irb_ok` runs `sr_cli 'show interface irb0'` once and `_srl_bridge_ok`
runs `show network-instance mac-vrf-1 interfaces` once. A switch that is up but has
not finished applying its IRB answers with an empty output on that first look, and the
grader reported "10.0.1.254 not found on irb0.0" -- a verdict about the student's
configuration, for a switch that graded 1.0 on the retry with a settle.

The fix (RUN 260): demo-01's two SR Linux reads retry an UNREADABLE answer
SRL_READ_ATTEMPTS times with SRL_READ_SETTLE_SECONDS between. A read answer is a
verdict: the IRB missing from a returned table, the bridge ports missing from a
returned JSON list, or a non-SR-Linux kind all return immediately with no sleep.
A switch that cannot be examined is refused on the FIRST look, no sleep.

WHAT THIS CHECKS  (docker is stubbed, as in check_ping_retry.py -- no container)
================================================================================
  1. SRL_READ_ATTEMPTS > 1 and bounded; SRL_READ_SETTLE_SECONDS short (<= 5s);
  2. empty first read, correct on the second -> ok, and it took a second read
     (the transient-empty case that was the FALSE FAIL);
  3. a correct read on the first look -> ok, ONE read, no sleep (happy path unchanged);
  4. CONTROL: a read answer without the address -> NOT ok, immediately, no retry,
     no sleep (an honest wrong config still fails fast);
  5. CONTROL: an irb0 present but not "up" in a read answer -> NOT ok, immediately;
  6. always-empty -> NOT ok, bounded to SRL_READ_ATTEMPTS reads and (attempts-1) sleeps;
  7. a stopped switch is refused (ok is None) on the first look and does NOT sleep;
  8. the bridge read obeys the same rule: empty-then-correct -> ok; a returned JSON
     with a missing port -> NOT ok immediately, no sleep;
  9. the grader still calls the settled reads from grade() (a check reached the wrong
     helper is the regression this guards).

Usage:  python3 tools/check_srl_read_settle.py      # rc=0 when every claim holds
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


IRB_OK = "irb0 is up\n  irb0.0 is up\n  10.0.1.254/24\n"
IRB_WRONG = "irb0 is up\n  irb0.0 is up\n  10.0.1.99/24\n"
IRB_DOWN = "irb0 is up\n  irb0.0 is down\n  10.0.1.254/24\n"
BRIDGE_OK = ('{"Network Interfaces": [{"Interface": "ethernet-1/1.0"},'
             ' {"Interface": "ethernet-1/2.0"}, {"Interface": "irb0.0"}]}')
BRIDGE_MISSING = '{"Network Interfaces": [{"Interface": "ethernet-1/1.0"}]}'


class FakeDocker:
    """Answers `docker exec` / `docker inspect` the way a switch would.

    `kind` is the clab-node-kind label the inspect answers.  `irb` and `bridge` are the
    sequences of outputs for each read (last entry repeats).  `stopped` makes every
    container read answer the docker "not running" message; the inspect then reports
    a readable SR Linux label?  No -- a stopped container is still labelled, so kind is
    answered and only the exec fails.  Tracks each read separately."""

    def __init__(self, irb=None, bridge=None, kind="nokia_srlinux", stopped=False):
        self.irb = list(irb or [])
        self.bridge = list(bridge or [])
        self.kind = kind
        self.stopped = stopped
        self.irb_reads: list[str] = []
        self.bridge_reads: list[str] = []
        self.examine_probes: list[str] = []

    def __call__(self, argv, *a, **kw):
        cmd = " ".join(argv)
        if "inspect" in cmd and "clab-node-kind" in cmd:
            return subprocess.CompletedProcess(
                args=argv, returncode=0, stdout=self.kind + "\n", stderr="")
        if self.stopped:
            # docker exec returns 1 with this message on a stopped container
            return subprocess.CompletedProcess(
                args=argv, returncode=1, stdout="",
                stderr="Error response from daemon: container c is not running")
        if "show interface irb0" in cmd:
            self.irb_reads.append(cmd)
            n = len(self.irb_reads)
            return subprocess.CompletedProcess(
                args=argv, returncode=0,
                stdout=self.irb[min(n, len(self.irb)) - 1] if self.irb else "",
                stderr="")
        if "mac-vrf-1 interfaces" in cmd:
            self.bridge_reads.append(cmd)
            n = len(self.bridge_reads)
            return subprocess.CompletedProcess(
                args=argv, returncode=0,
                stdout=self.bridge[min(n, len(self.bridge)) - 1] if self.bridge else "",
                stderr="")
        self.examine_probes.append(cmd)
        return subprocess.CompletedProcess(args=argv, returncode=0, stdout="", stderr="")


def probe_irb(module, irb=None, kind="nokia_srlinux", stopped=False, ip="10.0.1.254"):
    fake = FakeDocker(irb=irb, kind=kind, stopped=stopped)
    real_run = subprocess.run
    real_sleep = module.time.sleep
    slept: list[float] = []
    module.time.sleep = lambda s: slept.append(s)
    subprocess.run = fake  # type: ignore[assignment]
    try:
        ok, detail = module._srl_irb_ok("clab-test-sw1", ip)
    finally:
        subprocess.run = real_run  # type: ignore[assignment]
        module.time.sleep = real_sleep
    return ok, detail, len(fake.irb_reads), slept


def probe_bridge(module, bridge=None, kind="nokia_srlinux", stopped=False):
    fake = FakeDocker(bridge=bridge, kind=kind, stopped=stopped)
    real_run = subprocess.run
    real_sleep = module.time.sleep
    slept: list[float] = []
    module.time.sleep = lambda s: slept.append(s)
    subprocess.run = fake  # type: ignore[assignment]
    try:
        ok, detail = module._srl_bridge_ok("clab-test-sw1", "sw1")
    finally:
        subprocess.run = real_run  # type: ignore[assignment]
        module.time.sleep = real_sleep
    return ok, detail, len(fake.bridge_reads), slept


def exercise(label: str, module) -> None:
    attempts = getattr(module, "SRL_READ_ATTEMPTS", 1)
    settle = getattr(module, "SRL_READ_SETTLE_SECONDS", 0)

    check(f"{label}: SRL_READ_ATTEMPTS is bounded and > 1",
          1 < attempts <= 5, f"SRL_READ_ATTEMPTS={attempts}")
    check(f"{label}: SRL_READ_SETTLE is short (<= 5s)", 0 < settle <= 5, f"settle={settle}")

    # 2. empty-then-correct -> ok, took a second read (the FALSE FAIL case)
    ok, detail, n, slept = probe_irb(module, irb=["", IRB_OK])
    check(f"{label}: empty-then-correct IRB read is OK (the FALSE FAIL case)",
          ok is True, f"ok={ok} detail={detail}")
    check(f"{label}: it took a second IRB read", n == 2, f"n={n}")

    # 3. happy path: correct first read -> ok, one read, no sleep
    ok, detail, n, slept = probe_irb(module, irb=[IRB_OK])
    check(f"{label}: a correct IRB read is one read, no settle",
          ok is True and n == 1 and not slept, f"ok={ok} n={n} slept={slept}")

    # 4. CONTROL: a READ answer with the wrong address -> not ok, immediate
    ok, detail, n, slept = probe_irb(module, irb=[IRB_WRONG, IRB_OK])
    check(f"{label}: an IRB without the address is NOT ok (control)", ok is False,
          f"ok={ok} detail={detail}")
    check(f"{label}: a wrong address is a verdict -- no retry, no sleep",
          n == 1 and not slept, f"n={n} slept={slept}")

    # 5. CONTROL: address present but irb0.0 down -> not ok, immediate
    ok, detail, n, slept = probe_irb(module, irb=[IRB_DOWN, IRB_OK])
    check(f"{label}: irb0.0 down is NOT ok (control)", ok is False,
          f"ok={ok} detail={detail}")
    check(f"{label}: irb0.0 down is a verdict -- no retry, no sleep",
          n == 1 and not slept, f"n={n} slept={slept}")

    # 6. always empty -> bounded retry
    ok, detail, n, slept = probe_irb(module, irb=[""])
    check(f"{label}: always-empty IRB is NOT ok (control)", ok is False, f"ok={ok}")
    check(f"{label}: always-empty IRB read exactly SRL_READ_ATTEMPTS times",
          n == attempts, f"n={n} attempts={attempts}")
    check(f"{label}: always-empty IRB slept (attempts-1) times",
          len(slept) == attempts - 1, f"slept={slept}")

    # 7. a stopped switch is refused on the first look, no sleep
    ok, detail, n, slept = probe_irb(module, irb=[IRB_OK], stopped=True)
    check(f"{label}: a stopped switch is refused, not a verdict", ok is None,
          f"ok={ok} detail={detail}")
    check(f"{label}: a stopped switch is refused without sleeping",
          not slept, f"slept={slept}")

    # 8. the bridge read: empty-then-correct ok; missing port is a verdict, no sleep
    ok, detail, n, slept = probe_bridge(module, bridge=["", BRIDGE_OK])
    check(f"{label}: empty-then-correct bridge read is OK",
          ok is True and n == 2, f"ok={ok} n={n} detail={detail}")
    ok, detail, n, slept = probe_bridge(module, bridge=[BRIDGE_MISSING, BRIDGE_OK])
    check(f"{label}: a bridge missing a required port is NOT ok (control)",
          ok is False, f"ok={ok} detail={detail}")
    check(f"{label}: a missing bridge port is a verdict -- no retry, no sleep",
          n == 1 and not slept, f"n={n} slept={slept}")

    # 9. the grade() path still calls the settled reads
    src = Path(module.__file__).read_text()
    check(f"{label}: grade() still calls _srl_irb_ok",
          "= _srl_irb_ok(container, ip)" in src, "grade() must use the settled read")
    check(f"{label}: grade() still calls _srl_bridge_ok",
          "= _srl_bridge_ok(container, node)" in src, "grade() must use the settled read")


def main() -> int:
    try:
        m = importlib.import_module("grader_demo_01_srl")
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL  could not import grader_demo_01_srl: {exc}")
        print("\n0 PASS, 1 FAIL")
        return 1
    exercise("grader_demo_01_srl", m)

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
