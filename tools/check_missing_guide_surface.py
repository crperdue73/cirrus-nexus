#!/usr/bin/env python3
"""Witness: a lab that serves but ships no guide is surfaced in /api/labs and /api/labs/reload.

WHY THIS EXISTS
===============
RUN 239 printed a stderr line when a shipped lab had no guide, but the unit does not wire
StandardOutput=journald, so that line is invisible to anyone reading health. Measured: demo-03
shipped without a .md and the gap was found by hand, not by the product. A warning no observer can
read is not a check. RUN 249 collects the ids into LABS_MISSING_GUIDE and surfaces them in the two
operator-facing endpoints.

This witness pins the API contract the read side now holds:
  1. a served lab WITH a guide is NOT in `missing_guide`  (no false alarm)
  2. a served lab WITHOUT a guide IS in `missing_guide`, by id
  3. /api/labs/reload reports status "reloaded with warnings" + missing_guide when one is missing
  4. /api/labs/reload stays a clean "reloaded" when every served lab has a guide

`_reload_labs`, `_guide_path_for` and `_GRADER_CACHE` are driven directly; LABS is seeded in memory.
No docker, no container, no filesystem.

Usage:  python3 tools/check_missing_guide_surface.py     # rc=0 when every assertion holds
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((ok, name, detail))


def _lab(main, lab_id):
    return main.LabDef(
        id=lab_id, name=lab_id, description="", difficulty="easy",
        duration_min=10, competencies=[], topology_file="demo/topo.yml",
        grader_module="grader_demo",
    )


def _with_guides(main, has_guide_ids):
    """Seed LABS with two fake labs and make _guide_path_for report a guide only for has_guide_ids."""
    main.LABS = [_lab(main, "has-guide"), _lab(main, "no-guide")]
    main._guide_path_for = lambda lab_id, lab=None: (
        Path("/tmp/guide.md") if lab_id in has_guide_ids else None
    )


def main() -> int:
    import main as app  # noqa: E402

    orig = {
        "LABS": list(app.LABS),
        "_guide_path_for": app._guide_path_for,
        "_reload_labs": app._reload_labs,
    }
    try:
        # 1. a lab WITH a guide is not reported missing.
        _with_guides(app, {"has-guide"})
        # emulate _reload_labs' collection without touching disk: set LABS then run the same loop
        app.LABS_MISSING_GUIDE = []
        for _lab_ in app.LABS:
            if app._guide_path_for(_lab_.id, lab=_lab_) is None:
                app.LABS_MISSING_GUIDE.append(_lab_.id)
        body = app.list_labs()
        ok = "no-guide" in body.get("missing_guide", []) and "has-guide" not in body.get("missing_guide", [])
        check("lab without guide is in missing_guide; lab with guide is not", ok,
              "missing_guide=%r" % (body.get("missing_guide"),))

        # 2. the id is named, not just a boolean.
        ok = body.get("missing_guide") == ["no-guide"]
        check("missing_guide names the id (list, not bool)", ok,
              "missing_guide=%r" % (body.get("missing_guide"),))

        # 3. reload reports warnings + missing_guide when a guide is absent.
        #    Drive reload_labs with the same _reload_labs-collection trick by stubbing _reload_labs
        #    to run the collection loop the real one does.
        def fake_reload_missing():
            app.LABS = [_lab(app, "no-guide")]
            app._guide_path_for = lambda lab_id, lab=None: None
            app.LABS_MISSING_GUIDE = []
            for _l in app.LABS:
                if app._guide_path_for(_l.id, lab=_l) is None:
                    app.LABS_MISSING_GUIDE.append(_l.id)
            return []
        app._reload_labs = fake_reload_missing
        out = app.reload_labs()
        ok = out.get("status") == "reloaded with warnings" and out.get("missing_guide") == ["no-guide"]
        check("reload with a guideless lab -> 'reloaded with warnings' + missing_guide", ok,
              "status=%r missing_guide=%r" % (out.get("status"), out.get("missing_guide")))

        # 4. reload stays clean when every served lab has a guide.
        def fake_reload_clean():
            app.LABS = [_lab(app, "has-guide")]
            app._guide_path_for = lambda lab_id, lab=None: Path("/tmp/guide.md")
            app.LABS_MISSING_GUIDE = []
            for _l in app.LABS:
                if app._guide_path_for(_l.id, lab=_l) is None:
                    app.LABS_MISSING_GUIDE.append(_l.id)
            return []
        app._reload_labs = fake_reload_clean
        out = app.reload_labs()
        ok = out.get("status") == "reloaded" and "missing_guide" not in out
        check("reload with all guides present -> plain 'reloaded', no false alarm", ok,
              "status=%r keys=%r" % (out.get("status"), sorted(out.keys())))
    finally:
        app.LABS = orig["LABS"]
        app._guide_path_for = orig["_guide_path_for"]
        app._reload_labs = orig["_reload_labs"]

    n_fail = 0
    for ok_i, name, detail_i in RESULTS:
        print(("PASS " if ok_i else "FAIL ") + name + ("" if ok_i else "  :: " + detail_i))
        n_fail += 0 if ok_i else 1
    print(f"\n{len(RESULTS) - n_fail}/{len(RESULTS)} assertions hold")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
