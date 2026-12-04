#!/usr/bin/env python3
"""Witness: the ghost-reaper must tell a half-dead lab from a live one, and a dead one apart.

WHY THIS EXISTS
===============
The periodic ghost reaper (`backend.main._ghost_reap_loop`) keeps the in-memory SESSIONS registry
matching the host. Two decision classes live in it:

  * a session with NO live container  -> drop it entirely (the classic ghost);
  * a session with SOME live containers but registry nodes that have no container -> mark it
    `degraded` and prune the dead nodes (PARTIAL loss, added 2026-11-29).

The second path is load-bearing: `grade_config` reads `status=="degraded"` / `degraded_nodes` to
refuse grading with a *system-fault* message instead of telling the student their config is wrong.
If classification regresses — a degraded session returned as `dropped` (student loses a live,
stoppable lab), or a half-dead session left as "running" (GET /api/sessions lies), or a live node
wrongly pruned — the surface lies about what exists. Last beat added this path; it had no unit.

The decision logic was extracted on 2026-12-04 into the pure function
`_classify_lost_nodes(sessions, live_names)` so it can be exercised WITHOUT docker or the async
loop. This script calls that function against constructed registries and asserts the split. It
does not touch a container and starts no server (importing backend.main only registers the
startup hook; it does not fire on import).

WHAT THIS CHECKS (each assertion must hold):
  1. every session with no live container          -> dropped, and NOT in degraded
  2. a session with some containers up but a node  -> degraded with exactly the missing node(s),
     missing from the host                            and NOT dropped
  3. a fully-live session (all nodes present)      -> neither dropped NOR degraded
  4. an empty live set                             -> every session dropped, none degraded
  5. no sessions                                   -> empty/empty (no crash on empty registry)

Assertion 3 is the control that matters: it proves the checker does not mark a healthy lab
degraded. Assertion 2's "exactly the missing node(s)" proves it prunes the dead node and keeps
the live ones named.

Usage:  python3 tools/check_ghost_reap_classification.py     # rc=0 when every assertion holds
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((ok, name, detail))


def sess(nodes: dict[str, str]) -> dict:
    """A minimal session dict shaped like SESSIONS values (only `.nodes` is read here)."""
    return {"nodes": dict(nodes), "status": "running"}


def main() -> int:
    import main as app  # backend/main.py
    classify = app._classify_lost_nodes

    # --- 1. no live container at all -> dropped ---
    sessions = {"sidA": sess({"pc-a": "clab-x-sidA-pc-a", "sw1": "clab-x-sidA-sw1"})}
    live: set[str] = set()
    dropped, degraded = classify(sessions, live)
    check("all-gone -> dropped", dropped == ["sidA"], f"dropped={dropped}")
    check("all-gone -> not degraded", degraded == [], f"degraded={degraded}")

    # --- 2. SOME gone -> degraded with exactly the dead nodes; survives ---
    sessions = {"sidB": sess({"pc-a": "clab-x-sidB-pc-a", "pc-b": "clab-x-sidB-pc-b",
                              "sw1": "clab-x-sidB-sw1"})}
    live = {"clab-x-sidB-pc-a", "clab-x-sidB-sw1"}  # pc-b's container is gone
    dropped, degraded = classify(sessions, live)
    check("partial -> not dropped", dropped == [], f"dropped={dropped}")
    check("partial -> degraded names only the dead node",
          len(degraded) == 1 and degraded[0][0] == "sidB" and sorted(degraded[0][1]) == ["pc-b"],
          f"degraded={degraded}")

    # --- 3. fully live -> neither dropped nor degraded (CONTROL) ---
    sessions = {"sidC": sess({"pc-a": "clab-y-sidC-pc-a", "sw1": "clab-y-sidC-sw1"})}
    live = {"clab-y-sidC-pc-a", "clab-y-sidC-sw1"}
    dropped, degraded = classify(sessions, live)
    check("healthy lab -> neither dropped nor degraded",
          dropped == [] and degraded == [], f"dropped={dropped} degraded={degraded}")

    # --- 2b. the `-<sid>-` anchor must not confuse two sessions sharing a prefix ---
    # sidB and sidBC: a container for sidBC must NOT be counted as a container for sidB.
    sessions = {"sidB": sess({"pc-a": "clab-x-sidB-pc-a"}),
                "sidBC": sess({"pc-a": "clab-x-sidBC-pc-a"})}
    live = {"clab-x-sidBC-pc-a"}  # only sidBC's container is up
    dropped, degraded = classify(sessions, live)
    check("sid-prefix boundary: sidB dropped, sidBC healthy",
          dropped == ["sidB"] and degraded == [], f"dropped={dropped} degraded={degraded}")

    # --- 4. empty live set drops all, degrades none ---
    sessions = {"s1": sess({"pc-a": "clab-x-s1-pc-a"}), "s2": sess({"sw1": "clab-x-s2-sw1"})}
    dropped, degraded = classify(sessions, set())
    check("empty live -> all dropped, none degraded",
          sorted(dropped) == ["s1", "s2"] and degraded == [],
          f"dropped={dropped} degraded={degraded}")

    # --- 5. no sessions -> no crash, empty result ---
    dropped, degraded = classify({}, set())
    check("empty registry -> empty/empty", dropped == [] and degraded == [],
          f"dropped={dropped} degraded={degraded}")

    n_fail = 0
    for ok, name, detail in RESULTS:
        print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  :: " + detail))
        n_fail += 0 if ok else 1
    print(f"\n{len(RESULTS) - n_fail}/{len(RESULTS)} assertions hold")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
