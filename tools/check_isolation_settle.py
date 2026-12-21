#!/usr/bin/env python3
"""Witness: a MUST-NOT-REACH (isolation) check is settled, not a single miss.

WHY THIS EXISTS
===============
The 2026-12-09 lab-sweep root cause (notes/lab-sweep-summary.md) was a grade that
landed a few seconds after the lab deployed: the SR Linux IRB and its ARP are not
ready yet, so a ping missed. RUN 256 fixed the POSITIVE side (`_ping_from` retries
a miss). The NEGATIVE side was left alone and is worse:

    for target in p["must_not_reach"]:
        good, _ = _ping_from(container, target)

For a must-not-reach target a miss IS the pass. So the same grade-too-soon window
that made a correct pc-a read "cannot ping the switch" makes a correct-looking but
NOT-segmented lab read "cannot reach (correctly isolated)" — a FALSE PASS. The
student gets L2-segmentation credit for a flat L2.

The fix: `_ping_isolated` settles. It must miss ISO_ATTEMPTS times with
ISO_SETTLE_SECONDS between before it reports isolation. Any one answer (even
late) is a measured hit and is NOT isolated.

WHAT THIS CHECKS (per shipped grader that has a negative check)
==============================================================
  1. ISO_ATTEMPTS > 1 and bounded; ISO_SETTLE_SECONDS short (<= 5s);
  2. miss-always -> ISOLATED (the honest, dead-link case still passes);
  3. miss, miss, then answer -> NOT isolated (a late answer is a measured hit —
     this is the false-PASS control: the old single probe would have passed it);
  4. an answer on the first try -> NOT isolated, and no sleeping happened
     (the happy-path flat-L2 verdict is immediate and unchanged);
  5. every attempt is a real `ping` exec (not a cached string);
  6. the grader's grade() path actually calls _ping_isolated for a
     must_not_reach target, and does NOT call the retrying _ping_from for it
     (a correct check reached the wrong helper is the regression this guards).

docker is stubbed, as in check_ping_retry.py — no container, no image.

Usage:  python3 tools/check_isolation_settle.py     # rc=0 when every claim holds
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
    RESULTS.append((ok, name, detail))


class FakeDocker:
    """Answers a ping probe. `answers_on` is the 1-based attempt that answers;
    None means never. `answers_others` lists tries (1-based) that answer."""

    def __init__(self, answers_on=None, answers_others=()):
        self.answers_on = answers_on
        self.answers_others = set(answers_others)
        self.pings: list[str] = []

    def __call__(self, argv, *a, **kw):
        cmd = " ".join(argv)
        if "ping " in cmd:
            self.pings.append(cmd)
            n = len(self.pings)
            if (self.answers_on is not None and n >= self.answers_on) or n in self.answers_others:
                return subprocess.CompletedProcess(
                    args=argv, returncode=0,
                    stdout="64 bytes from 10.0.20.2: seq=0 ttl=64 time=0.9 ms\n", stderr="")
            return subprocess.CompletedProcess(
                args=argv, returncode=1, stdout="", stderr="1 packets transmitted, 0 received")
        return subprocess.CompletedProcess(args=argv, returncode=0, stdout="", stderr="")


def probe(module, answers_on=None, answers_others=()):
    fake = FakeDocker(answers_on=answers_on, answers_others=answers_others)
    real_run = subprocess.run
    real_sleep = module.time.sleep
    slept: list[float] = []
    module.time.sleep = lambda s: slept.append(s)
    subprocess.run = fake  # type: ignore[assignment]
    try:
        isolated, _out = module._ping_isolated("clab-test-pc-a", "10.0.20.2")
    finally:
        subprocess.run = real_run  # type: ignore[assignment]
        module.time.sleep = real_sleep
    return isolated, len(fake.pings), slept


THE_GRADERS = ["grader_demo_03", "grader_demo_04"]


def exercise(label: str, module) -> None:
    attempts = getattr(module, "ISO_ATTEMPTS", 1)
    settle = getattr(module, "ISO_SETTLE_SECONDS", 0)

    check(f"{label}: ISO_ATTEMPTS is bounded and > 1", 1 < attempts <= 5,
          f"ISO_ATTEMPTS={attempts}")
    check(f"{label}: ISO_SETTLE is short (<= 5s)", 0 < settle <= 5, f"settle={settle}")

    # 2. never answers -> isolated (the honest dead-link case)
    iso, n, slept = probe(module)
    check(f"{label}: always-miss is ISOLATED", iso is True, f"iso={iso} after {n} ping(s)")
    check(f"{label}: always-miss is probed ISO_ATTEMPTS times", n == attempts,
          f"n={n} attempts={attempts}")

    # 3. CONTROL (the false PASS): miss, miss, then answer -> NOT isolated.
    iso, n, _ = probe(module, answers_others=(2,))
    check(f"{label}: late answer is NOT isolated (false-PASS control)", iso is False,
          f"iso={iso} after {n} ping(s)")

    # 4. answers on first try -> NOT isolated, immediate, no sleep
    iso, n, slept = probe(module, answers_on=1)
    check(f"{label}: first-try answer is NOT isolated and sleeps 0",
          iso is False and n == 1 and not slept,
          f"iso={iso} n={n} slept={slept}")

    # 5. miss-always used real ping execs, one per attempt
    fake = FakeDocker()
    real_run = subprocess.run
    real_sleep = module.time.sleep
    module.time.sleep = lambda s: None
    subprocess.run = fake  # type: ignore[assignment]
    try:
        module._ping_isolated("clab-test-pc-a", "10.0.20.2")
    finally:
        subprocess.run = real_run  # type: ignore[assignment]
        module.time.sleep = real_sleep
    check(f"{label}: every attempt is a real ping exec",
          len(fake.pings) == attempts and all("ping -c 2 -W 2 10.0.20.2" in c for c in fake.pings),
          f"pings={len(fake.pings)}")


def exercise_grade_calls_the_settled_probe(label: str, module) -> None:
    """The helper existing is not enough: grade() must call it for must_not_reach
    and must not call the retrying _ping_from for it."""
    calls: list[str] = []

    real_iso = module._ping_isolated
    real_pos = module._ping_from
    real_sleep = module.time.sleep
    module.time.sleep = lambda s: None

    def spy_iso(container, target):
        calls.append("iso")
        return True, ""

    def spy_pos(container, target):
        calls.append("pos")
        return True, ""

    module._ping_isolated = spy_iso
    module._ping_from = spy_pos
    # grade() reads the address first, and only probes when it is OK. Feed it a
    # real-looking `ip -j addr` answer so the ping section is actually reached.
    real_exec = module._exec

    def fake_exec(container, cmd, *a, **kw):
        if "ip link show" in cmd:
            # _iface_missing: a real device answers with its link line (rc 0, non-empty)
            return 0, "5: eth1: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500", ""
        if "ip -j addr" in cmd or "ip addr show" in cmd:
            return 0, json.dumps([{"ifname": "eth1", "addr_info":
                                   [{"local": "10.0.0.1", "prefixlen": 24}]}]), ""
        return 0, "", ""

    module._exec = fake_exec
    try:
        node = next(iter(module.PINGS))
        # Force the address check to read OK for the node's own IP: swap EXPECTED
        # for one matching the stub above, then restore it.
        saved = {k: dict(v) for k, v in getattr(module, "EXPECTED", {}).items()}
        if node in getattr(module, "EXPECTED", {}):
            module.EXPECTED[node] = {"ip": "10.0.0.1", "dev": "eth1"}
        try:
            module.grade({"nodes": {node: "clab-test-" + node}}, node)
        finally:
            module.EXPECTED.clear()
            module.EXPECTED.update(saved)
    finally:
        module._ping_isolated = real_iso
        module._ping_from = real_pos
        module.time.sleep = real_sleep
        module._exec = real_exec

    # node's must_not_reach is checked by the settled probe, and the positive
    # targets go through _ping_from. Count the negative targets it was called for.
    negatives = max(len(v.get("must_not_reach", [])) for v in module.PINGS.values())
    check(f"{label}: grade() calls the settled probe for must_not_reach",
          calls.count("iso") == negatives,
          f"iso={calls.count('iso')} negatives={negatives} calls={calls}")
    check(f"{label}: grade() does not send must_not_reach through the retrying probe",
          calls.count("pos") <= len(module.PINGS[next(iter(module.PINGS))].get("must_reach", [])),
          f"pos={calls.count('pos')} calls={calls}")


def main() -> int:
    for name in THE_GRADERS:
        try:
            m = importlib.import_module(name)
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL  could not import {name}: {exc}")
            print("\n0 PASS, 1 FAIL")
            return 1
        if not hasattr(m, "_ping_isolated"):
            check(f"{name}: has _ping_isolated", False, "missing")
            continue
        exercise(name, m)
        exercise_grade_calls_the_settled_probe(name, m)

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
