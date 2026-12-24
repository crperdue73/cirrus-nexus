#!/usr/bin/env python3
"""Witness: an UNREADABLE `docker inspect` is not "not a real SR Linux switch".

WHY THIS EXISTS
===============
The 2026-12-09 lab-sweep root cause (notes/lab-sweep-summary.md) was one family:
a grade that lands seconds after deploy reads a not-yet-settled node and calls
it a wrong configuration. RUN 256/257 settled the ping probes, RUN 258 stopped
the double grading, RUN 259 settled demo-02's `_route_ok`, RUN 260-262 settled
the SR Linux switch reads, RUN 263 settled demo-02's `_ip_forward_ok`, RUN 264
settled `_node_ip_ok`'s `ip addr` read, RUN 265 settled `_iface_missing`.

`_container_kind` (one copy per grader, demo-01..04) was still one-shot and
answered "" on ANY exception:

    try:
        r = subprocess.run(["docker", "inspect", "-f",
                            '{{ index .Config.Labels "clab-node-kind" }}', container], ...)
        return (r.stdout or "").strip()
    except Exception:
        return ""              # <-- timeout and "label absent" are the same ""

"" is also what an answered container with no kind label returns, so an
inspect that TIMED OUT (a busy docker daemon at grade time) reached the caller
as

    ❌ sw1: not a real SR Linux switch (clab-node-kind=absent)

— a failed verdict about the student's lab built from a read that produced no
answer. The honest distinction:

  * docker ANSWERED with a kind   -> the kind string (nokia_srlinux or other)
  * docker ANSWERED, label empty / no such object -> "" (a real verdict: the
    node is not a labelled SR Linux switch, or it is gone)
  * the inspect could NOT BE READ -> settle, retry a bounded number of times,
    and if it still cannot be read return None -- the caller then refuses with
    "could not read the node kind ... the inspect got no answer" instead of
    "not a real SR Linux switch".

WHAT THIS CHECKS  (docker is stubbed, as in check_switch_refusals.py)
=====================================================================
  per grader (demo-01, demo-02, demo-03, demo-04):
  1. KIND_INSPECT_ATTEMPTS > 1 and bounded; KIND_INSPECT_SETTLE_SECONDS short;
  2. a READ kind -> the kind string, ONE inspect, no sleep;
  3. unreadable first inspect (timeout / exception), then the kind -> the kind,
     took a second inspect (the transient-unreadable case that was the false
     "not a real SR Linux switch");
  4. an ANSWERED container with no label (rc 0, empty stdout) -> "" immediately,
     no retry, no sleep (a measured answer is a verdict);
  5. an ANSWERED "No such object" -> "" immediately, no retry, no sleep;
  6. unreadable every time -> None, bounded to KIND_INSPECT_ATTEMPTS inspects
     and (attempts-1) sleeps -- NOT "" (which reads as "not a real switch");
  7. the switch check (`_srl_irb_ok` in demo-01/02, `_srl_vlans_ok` in demo-03,
     `_trunk_ok` in demo-04) turns an unreadable kind into a REFUSAL whose text
     says "could not read the node kind" and does NOT say "not a real SR Linux
     switch", while an ANSWERED non-SRL kind still fails as "not a real SR
     Linux switch".

Usage:  python3 tools/check_container_kind_settle.py   # rc=0 when every claim holds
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


class FakeInspect:
    """Answers `docker inspect ...` for the kind label.

    `reads` is a list of per-attempt answers:
      "nokia_srlinux" / any string -> rc 0, that stdout
      ""                           -> rc 0, empty stdout (answered, no label)
      "NO_SUCH"                    -> rc 1, "Error: No such object"
      None                         -> timeout (raised exception)
    The last entry repeats. `exec_ok` decides `docker exec ... true`.
    """

    def __init__(self, reads=None):
        self.reads = list(reads or [])
        self.inspects = 0

    def __call__(self, argv, *a, **kw):
        cmd = " ".join(argv)
        if "inspect" in cmd and "clab-node-kind" in cmd:
            i = self.inspects
            self.inspects += 1
            ans = self.reads[min(i, len(self.reads) - 1)] if self.reads else None
            if ans is None:
                raise subprocess.TimeoutExpired(argv, 15)
            if ans == "NO_SUCH":
                return subprocess.CompletedProcess(
                    args=argv, returncode=1, stdout="",
                    stderr="Error: No such object: x")
            return subprocess.CompletedProcess(
                args=argv, returncode=0, stdout=ans, stderr="")
        # docker exec (the examinable probe / reads) -- answer as a live container
        return subprocess.CompletedProcess(
            args=argv, returncode=0,
            stdout="network-instance summary\n  default ok\n", stderr="")


def probe(module, reads=None):
    fake = FakeInspect(reads=reads)
    real_run = subprocess.run
    real_sleep = module.time.sleep
    slept: list[float] = []
    module.time.sleep = lambda s: slept.append(s)
    subprocess.run = fake  # type: ignore[assignment]
    try:
        kind = module._container_kind("clab-test-sw1")
    finally:
        subprocess.run = real_run  # type: ignore[assignment]
        module.time.sleep = real_sleep
    return kind, fake.inspects, slept


def exercise(label: str, module) -> None:
    attempts = getattr(module, "KIND_INSPECT_ATTEMPTS", 1)
    settle = getattr(module, "KIND_INSPECT_SETTLE_SECONDS", 0)

    check(f"{label}: KIND_INSPECT_ATTEMPTS is bounded and > 1",
          1 < attempts <= 5, f"KIND_INSPECT_ATTEMPTS={attempts}")
    check(f"{label}: KIND_INSPECT_SETTLE is short (<= 5s)", 0 < settle <= 5,
          f"settle={settle}")

    # 2. a read kind -> the string, one inspect, no sleep
    kind, n, slept = probe(module, reads=["nokia_srlinux"])
    check(f"{label}: a read kind answers in one inspect, no settle",
          kind == "nokia_srlinux" and n == 1 and not slept, f"kind={kind} n={n} slept={slept}")

    # 3. unreadable then read -> the kind, second inspect
    kind, n, slept = probe(module, reads=[None, "nokia_srlinux"])
    check(f"{label}: unreadable-then-read recovers the kind (the false-FAIL case)",
          kind == "nokia_srlinux", f"kind={kind}")
    check(f"{label}: it took a second inspect", n == 2, f"n={n}")

    # 4. answered, empty label -> "" immediately, no retry/sleep
    kind, n, slept = probe(module, reads=[""])
    check(f"{label}: an answered empty label is '' immediately",
          kind == "" and n == 1 and not slept, f"kind={kind!r} n={n} slept={slept}")

    # 5. answered No such object -> "" immediately
    kind, n, slept = probe(module, reads=["NO_SUCH"])
    check(f"{label}: an answered 'No such object' is '' immediately",
          kind == "" and n == 1 and not slept, f"kind={kind!r} n={n} slept={slept}")

    # 6. unreadable every time -> None, bounded
    kind, n, slept = probe(module, reads=[None])
    check(f"{label}: always-unreadable -> None, NOT '' (not a real switch)",
          kind is None, f"kind={kind!r}")
    check(f"{label}: always-unreadable is bounded to the attempts",
          n == attempts and len(slept) == attempts - 1, f"n={n} slept={len(slept)}")


def main() -> int:
    for name in ("grader_demo_01_srl", "grader_demo_02", "grader_demo_03",
                 "grader_demo_04"):
        exercise(name, importlib.import_module(name))

    # 7. the switch check's refusal text follows the three-state kind read.
    checks = {
        "grader_demo_01_srl": ("_srl_irb_ok", ("10.0.1.254",)),
        "grader_demo_02": ("_srl_irb_ok", ("10.0.1.254",)),
        "grader_demo_03": ("_srl_vlans_ok", ()),
        "grader_demo_04": ("_trunk_ok", ("sw1",)),
    }
    for name, (fn, args) in checks.items():
        module = importlib.import_module(name)
        for label, reads, want in (
            ("unreadable kind -> REFUSAL 'could not read the node kind', not 'not a real SR Linux switch'",
             [None], "could not read the node kind"),
            ("answered non-SRL kind -> 'not a real SR Linux switch'",
             ["linux"], "not a real SR Linux switch"),
        ):
            fake = FakeInspect(reads=reads)
            real_run = subprocess.run
            real_sleep = module.time.sleep
            module.time.sleep = lambda s: None
            subprocess.run = fake  # type: ignore[assignment]
            try:
                result = getattr(module, fn)("clab-test-sw1", *args)
            finally:
                subprocess.run = real_run  # type: ignore[assignment]
                module.time.sleep = real_sleep
            ok = result[0]
            detail = result[1] if len(result) > 1 else ""
            if "could not read the node kind" in want:
                check(f"{name} {fn}: {label}",
                      ok is None and want in detail and "not a real SR Linux switch" not in detail,
                      f"ok={ok} detail={detail}")
            else:
                check(f"{name} {fn}: {label}",
                      ok is False and want in detail, f"ok={ok} detail={detail}")

    passed = sum(1 for ok, _, _ in RESULTS if ok)
    failed = len(RESULTS) - passed
    for ok, name, detail in RESULTS:
        if not ok:
            print(f"FAIL: {name}  [{detail}]")
    print(f"\n{passed} PASS, {failed} FAIL")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
