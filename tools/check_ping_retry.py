#!/usr/bin/env python3
"""Witness: a ping the grader calls a FAIL was actually tried more than once.

WHY THIS EXISTS
===============
2026-12-09 lab sweep, root-caused and written down in notes/lab-sweep-summary.md:
a grade that lands a few seconds after the lab deploys could read a MISS on the
switch IRB. The same run's sw1 graded 1.0 (the IRB was up); only pc-a's ping
missed, so pc-a scored 0.75 with "cannot ping the switch" -- a FALSE FAIL of a
correct configuration. It cleared on a retry with a 10s settle.

The cause is the grader's reachability probe: one `ping -c 2 -W 2`, no retry.
The SR Linux IRB and its ARP are not ready in the first seconds. A single miss
is not evidence the link is dead, so it must not be reported as one.

WHAT THIS CHECKS
================
For each shipped grader (`_ping_from` is the shared probe):

  1. a ping that misses ONCE then answers is reported REACHABLE (the retry
     turned a transient miss into a measured hit);
  2. a pass does NOT sleep -- the happy path is one ping, unchanged;
  3. CONTROL: a target that never answers still reports unreachable, and is
     tried exactly PING_ATTEMPTS times (the retry must be bounded, not a hang);
  4. every attempt is a real `ping` exec against the target (not a cached
     verdict string), so a live target that comes up mid-grade is seen;
  5. the retry is a short settle (<= 5s per gap) -- a grade must not sit for
     tens of seconds per target.

How the states are produced WITHOUT docker: each grader calls
`subprocess.run(["docker", ...])` for every node read, so this script swaps
`subprocess.run` for a stub that answers as docker would, and restores it. No
container is touched, no image is needed. Graders come from lab-definitions/,
the same files the app loads.

Usage:  python3 tools/check_ping_retry.py        # rc=0 when every claim holds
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
    RESULTS.append((ok, name, detail))


class FakeDocker:
    """Answers `docker exec` for a ping probe. `answers_on` is the 1-based attempt
    that answers; None means never. Tracks how many attempts were made."""

    def __init__(self, answers_on: int | None):
        self.answers_on = answers_on
        self.pings: list[str] = []

    def __call__(self, argv, *a, **kw):
        cmd = " ".join(argv)
        if "ping " in cmd:
            self.pings.append(cmd)
            n = len(self.pings)
            if self.answers_on is not None and n >= self.answers_on:
                return subprocess.CompletedProcess(
                    args=argv, returncode=0,
                    stdout="64 bytes from 10.0.1.254: seq=0 ttl=64 time=0.9 ms\n",
                    stderr="")
            return subprocess.CompletedProcess(
                args=argv, returncode=1, stdout="", stderr="1 packets transmitted, 0 received")
        return subprocess.CompletedProcess(args=argv, returncode=0, stdout="", stderr="")


def probe(module, answers_on: int | None):
    """Call the grader's _ping_from under a fake docker. Returns (good, n_pings)."""
    fake = FakeDocker(answers_on)
    real_run = subprocess.run
    real_sleep = module.time.sleep
    slept: list[float] = []
    module.time.sleep = lambda s: slept.append(s)
    subprocess.run = fake  # type: ignore[assignment]
    try:
        good, _out = module._ping_from("clab-test-pc-a", "10.0.1.254")
    finally:
        subprocess.run = real_run  # type: ignore[assignment]
        module.time.sleep = real_sleep
    return good, len(fake.pings), slept


def exercise(label: str, module) -> None:
    attempts = getattr(module, "PING_ATTEMPTS", 1)
    settle = getattr(module, "PING_SETTLE_SECONDS", 0)

    check(f"{label}: retry is bounded and > 1", attempts > 1 and attempts <= 5,
          f"PING_ATTEMPTS={attempts}")
    check(f"{label}: settle is short (<= 5s)", 0 < settle <= 5, f"settle={settle}")

    # 1. miss then answer -> reachable
    good, n, _slept = probe(module, answers_on=2)
    check(f"{label}: miss-then-answer is REACHABLE", good is True,
          f"good={good} after {n} ping(s)")
    check(f"{label}: it took a second attempt to get there", n == 2, f"n={n}")

    # 2. a pass does not sleep
    good, n, slept = probe(module, answers_on=1)
    check(f"{label}: a pass is one ping, no settle", good is True and n == 1 and not slept,
          f"good={good} n={n} slept={slept}")

    # 3. CONTROL: never answers -> still unreachable, bounded attempts
    good, n, slept = probe(module, answers_on=None)
    check(f"{label}: never-answers is UNREACHABLE (control)", good is False, f"good={good}")
    check(f"{label}: never-answers is tried exactly PING_ATTEMPTS times",
          n == attempts, f"n={n} attempts={attempts}")
    check(f"{label}: never-answers slept (attempts-1) times",
          len(slept) == attempts - 1, f"slept={slept}")


def main() -> int:
    mods = ["grader_demo_01_srl", "grader_demo_02", "grader_demo_03", "grader_demo_04"]
    for name in mods:
        try:
            m = importlib.import_module(name)
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL  could not import {name}: {exc}")
            print("\n0 PASS, 1 FAIL")
            return 1
        exercise(name, m)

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
