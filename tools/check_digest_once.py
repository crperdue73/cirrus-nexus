#!/usr/bin/env python3
"""Witness: a session record resolves its live digest ONCE, not twice.

WHY THIS EXISTS
===============
RUN 231/232 added `runtime_digest_live` and `runtime_digest_matches` to
`GET /api/sessions` and `GET /api/sessions/{id}`, so a reader can see whether the
substrate the session was pinned to still describes the containers running now.
The two fields were written as TWO separate calls of the same resolver:

    "runtime_digest_live": _resolve_runtime_digest_once(s.get("nodes") or {}),
    "runtime_digest_matches": bool(s.get("runtime_digest"))
                             and s.get("runtime_digest") == _resolve_runtime_digest_once(s.get("nodes") or {}),

Each call does a docker inspect per node plus a docker image inspect per node
(RepoTags, then the layer chain) -- ~40-60ms of subprocess per node, measured
2026-12-25 on dept-dragon-tech. MEASURED LIVE, one 3-node demo-01 session:

    GET /api/sessions        1213 ms
    GET /api/sessions/feb4dddd 1288 ms

with the same resolver run twice inside one response. Two costs, one of them a
correctness bug:

  1. WASTE. Every list call doubles the docker work, on a read the UI polls.
  2. CONTRADICTION. The two fields come from two different reads of the same
     mutable thing. A substrate swap landing between them yields one response
     whose `runtime_digest_live` and `runtime_digest_matches` disagree about the
     same session -- the exact failure RUN 232 set out to make impossible.

The fix (RUN 267): resolve once per session, use the one value for both fields.

WHAT THIS CHECKS
================
  1. STATIC: in backend/main.py, the `runtime_digest_live` field and the
     `runtime_digest_matches` field are NOT each built from their own call to
     `_resolve_runtime_digest_once` -- each endpoint (list and get) calls the
     resolver at most ONCE, and `matches` is derived from the value already
     assigned to `live`.
  2. BEHAVIOURAL: load backend/main.py with a counting stub for
     `_resolve_runtime_digest_once` and call the two endpoints against a fake
     one-session SESSIONS; the resolver must be called exactly once per session
     per request, and `matches` must agree with the single returned value.
  3. CONTROL: a session whose pinned digest DIFFERS from the resolved one still
     reports `runtime_digest_matches: False` and the live value beside it --
     the one-call fix must not turn a real mismatch into a match.
  4. CONTROL: a session with no pinned digest reports `matches: False` (as
     before) regardless of the live value.

Usage:  python3 tools/check_digest_once.py    # rc=0 when every claim holds
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN = ROOT / "backend" / "main.py"

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((bool(ok), name, detail))


def _static() -> None:
    src = MAIN.read_text()
    # Count the resolver calls in the two endpoints by slicing the functions.
    def body(fn_name: str) -> str:
        m = re.search(rf"^def {fn_name}\(", src, re.M)
        if not m:
            return ""
        start = m.start()
        nxt = re.search(r"^(@|def )", src[m.end():], re.M)
        end = m.end() + nxt.start() if nxt else len(src)
        return src[start:end]

    # RUN 268 moved each endpoint's body into a helper (so the endpoint wrapper can
    # open the per-request image-read scope); the one-resolve-per-session claims are
    # about the body, so look there. The wrapper must also still exist.
    for fn, body_fn in (("list_sessions", "_list_sessions_body"),
                        ("get_session", "_get_session_body")):
        check(f"static: endpoint {fn} exists in backend/main.py",
              bool(body(fn)), f"len={len(body(fn))}")
        b = body(body_fn)
        check(f"static: {body_fn} exists in backend/main.py", bool(b), f"len={len(b)}")
        calls = b.count("_resolve_runtime_digest_once(")
        # the field-name string itself does not contain the call; count real calls
        decl = len(re.findall(r"_live\s*=\s*_resolve_runtime_digest_once\(", b))
        check(f"static: {fn} calls _resolve_runtime_digest_once() exactly once",
              calls == 1, f"calls={calls}")
        check(f"static: {fn} assigns that one value to `_live`",
              decl == 1, f"decl={decl}")
        # both fields must reference the variable, not call the resolver inline
        check(f"static: {fn} seeds runtime_digest_live from `_live`",
              '"runtime_digest_live": _live,' in b, "")
        check(f"static: {fn} derives runtime_digest_matches from `_live`",
              "== _live," in b, "")
        check(f"static: {fn} does not inline a second resolver call in matches",
              "_resolve_runtime_digest_once(" not in b.split("runtime_digest_matches")[1][:200]
              if "runtime_digest_matches" in b else False, "")


def _behavioural() -> None:
    """Load main.py with a counting resolver and call both endpoints."""
    sys.path.insert(0, str(ROOT / "backend"))
    try:
        import importlib
        main = importlib.import_module("main")
    except Exception as exc:  # pragma: no cover
        check("behavioural: backend/main.py imports", False, f"{type(exc).__name__}: {exc}")
        return
    check("behavioural: backend/main.py imports", True)

    calls = {"n": 0, "val": "aegis-less:abc123"}

    def fake_resolver(containers):
        calls["n"] += 1
        return calls["val"]

    real = main._resolve_runtime_digest_once
    main._resolve_runtime_digest_once = fake_resolver
    try:
        sid = "deadbeef"
        main.SESSIONS.clear()
        main.SESSIONS[sid] = {
            "lab_id": "", "student_name": "witness", "status": "running",
            "created_at": 0, "nodes": {"pc-a": "clab-x-"+sid+"-pc-a"},
            "ttyd": {}, "runtime_digest": "aegis-less:abc123",
            "degraded_nodes": [],
        }

        # --- list endpoint: exactly one resolver call for one session
        calls["n"] = 0
        out = main.list_sessions(None)
        s = out["sessions"][0]
        check("behavioural: list calls the resolver ONCE per session",
              calls["n"] == 1, f"calls={calls['n']}")
        check("behavioural: list live == the resolved value",
              s["runtime_digest_live"] == "aegis-less:abc123",
              s["runtime_digest_live"])
        check("behavioural: list matches is True for the same digest",
              s["runtime_digest_matches"] is True, str(s["runtime_digest_matches"]))

        # --- get endpoint: exactly one resolver call
        calls["n"] = 0
        rec = main.get_session(sid)
        check("behavioural: get calls the resolver ONCE per session",
              calls["n"] == 1, f"calls={calls['n']}")
        check("behavioural: get matches is True for the same digest",
              rec["runtime_digest_matches"] is True, str(rec["runtime_digest_matches"]))

        # --- CONTROL: pinned digest differs -> matches False even with one read
        main.SESSIONS[sid]["runtime_digest"] = "aegis-less:OTHER"
        calls["n"] = 0
        rec = main.get_session(sid)
        check("control: a differing pinned digest reports matches False",
              rec["runtime_digest_matches"] is False, str(rec["runtime_digest_matches"]))
        check("control: the live value is still reported beside it",
              rec["runtime_digest_live"] == "aegis-less:abc123", rec["runtime_digest_live"])
        check("control: the mismatch path is still ONE resolver call",
              calls["n"] == 1, f"calls={calls['n']}")

        # --- CONTROL: no pinned digest -> matches False
        main.SESSIONS[sid]["runtime_digest"] = ""
        rec = main.get_session(sid)
        check("control: no pinned digest reports matches False",
              rec["runtime_digest_matches"] is False, str(rec["runtime_digest_matches"]))

        # --- two sessions in the list -> two calls, not four
        main.SESSIONS["cafebabe"] = dict(main.SESSIONS[sid], nodes={"pc-a": "clab-y-cafebabe-pc-a"})
        main.SESSIONS[sid]["runtime_digest"] = "aegis-less:abc123"
        calls["n"] = 0
        out = main.list_sessions(None)
        check("behavioural: two sessions in the list cost exactly two resolver calls",
              calls["n"] == 2, f"calls={calls['n']}")
    finally:
        main._resolve_runtime_digest_once = real
        main.SESSIONS.clear()


def main_() -> int:
    _static()
    _behavioural()
    bad = 0
    for ok, name, detail in RESULTS:
        print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))
        bad += 0 if ok else 1
    print(f"\n{len(RESULTS) - bad}/{len(RESULTS)} passed")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main_())
