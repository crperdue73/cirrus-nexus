#!/usr/bin/env python3
"""Witness: demo-03 ships a real guide, and /api/labs/{id}/guide serves it (no 404).

WHY THIS EXISTS
===============
The demo-03 lab guide (`srl-demo3-vlan/demo-03-...md`) existed only in the deployed /opt/aegis
checkout and was never committed to this repo, so `_guide_path_for` returned None here and the
'Lab Guide' button 404'd -- surfaced as `missing_guide` in /api/labs once RUN 249 landed. Recovering
the file fixes the read path; this witness pins that the guide the lab points to is actually served.

  1. demo-03's guide resolves to an existing file (not None)
  2. GET /api/labs/{demo-03}/guide returns 200 with non-empty markdown, NOT a 404
  3. a lab that genuinely has no guide still 404s (the resolver is not falsely forgiving)

`_get_lab` is real; no docker, no container -- only the guide resolver and the route are driven.

Usage:  python3 tools/check_demo_three_guide_served.py     # rc=0 when every assertion holds
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

DEMO03 = "demo-03-vlan-segmentation-on-a-real-switch-unsolved"

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((ok, name, detail))


def main() -> int:
    import main as app  # noqa: E402

    # 1. the guide resolves to a real file on disk.
    path = app._guide_path_for(DEMO03)
    ok = path is not None and Path(path).is_file()
    check("demo-03 guide resolves to an existing file", ok, "path=%r" % (path,))

    # 2. the route serves it (200 + non-empty markdown), not a 404.
    if ok:
        resp = app.get_lab_guide(DEMO03)
        body = resp.body.decode() if isinstance(resp.body, (bytes, bytearray)) else str(resp.body)
        ok2 = len(body.strip()) > 100 and "VLAN" in body
        check("GET /api/labs/{demo-03}/guide returns non-empty markdown with VLAN content",
              ok2, "len=%d" % len(body))
    else:
        check("GET /api/labs/{demo-03}/guide returns non-empty markdown with VLAN content",
              False, "guide did not resolve")

    # 3. a lab with no guide is still a refusal (404), not a false success.
    fake_id = "no-such-lab-xyz"
    try:
        app.get_lab_guide(fake_id)
        ok3 = False  # should have raised
        detail3 = "returned instead of raising"
    except app.HTTPException as e:
        ok3 = e.status_code == 404
        detail3 = "status=%r" % (e.status_code,)
    check("a lab with no guide still 404s (resolver not falsely forgiving)", ok3, detail3)

    n_fail = 0
    for ok_i, name, detail_i in RESULTS:
        print(("PASS " if ok_i else "FAIL ") + name + ("" if ok_i else "  :: " + detail_i))
        n_fail += 0 if ok_i else 1
    print(f"\n{len(RESULTS) - n_fail}/{len(RESULTS)} assertions hold")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
