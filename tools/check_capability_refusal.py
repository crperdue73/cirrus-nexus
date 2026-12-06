#!/usr/bin/env python3
"""Witness: _capability_refusal refuses honestly instead of failing open or closed.

WHY THIS EXISTS
===============
`_capability_refusal` is the FRR-daemon gate that runs at deploy time: a lab that
declares `requires_daemons` (e.g. bgpd) must NOT be deployed onto a substrate
whose `/etc/frr/daemons` cannot run those daemons -- otherwise every grade comes
back red and the red belongs to the substrate, not the student (found 2026-09-20:
lab-04 two-AS peering vs a `bgpd=no` image).

The gate reads capability through `_substrate_daemons`, which returns a daemon
map OR `None` when the substrate cannot be read. The rule it encodes is a
precision pair that is easy to get wrong in EITHER direction:

  * capability UNKNOWN (`_substrate_daemons` -> None) must be treated honestly:
    a lab that REQUIRES daemons must be REFUSED (we cannot prove it will run),
    and the reason must say "unknown". Failing open here deploys blind.
  * capability KNOWN and sufficient must NOT be refused. Failing closed here
    refuses good labs -- the 2026-09-20 under-report (implicit watchfrr daemons
    read as off) refused labs that would have worked.

And a lab that requires nothing is always allowed -- the gate is a no-op for it.

WHAT THIS CHECKS (each assertion must hold)
===========================================
  1. no requires_daemons            -> None (no refusal), substrate never read
  2. requires daemon that is ON     -> None (no refusal)
  3. requires daemon that is OFF    -> refusal naming the missing daemon AND the enabled set
  4. requires daemon UNKNOWN (None) -> refusal whose reason says "unknown"
  5. requires several, one OFF      -> refusal naming only the missing one(s)
  6. requires several, all ON       -> None
  7. empty-string entries in requires_daemons are ignored (a lab requiring ["",] is a no-op)
     (None entries are rejected upstream by pydantic, so only the empty-string path is exercised)
  8. daemon present-but-False is OFF, not "unknown" (False is a fact, not a None)
  9. the gate reads the lab's OWN substrate_image when set, else the pinned base
 10. capability-unknown on a requiring lab never returns None (never fails open)

`_substrate_daemons` is patched with a fake; no docker run, no container, no socket.

Usage:  python3 tools/check_capability_refusal.py        # rc=0 when every assertion holds
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((ok, name, detail))


def _lab(requires, image=""):
    import main as app
    return app.LabDef(
        id="lab-test", name="n", description="d", difficulty="e",
        duration_min=1, competencies=[], topology_file="t", grader_module="g",
        requires_daemons=list(requires), substrate_image=image,
    )


def main() -> int:
    import main as app  # noqa: E402

    orig = app._substrate_daemons
    seen_images: list[str] = []

    def fake(daemons):
        def _f(image=None):
            seen_images.append(image or app.AEGIS_SUBSTRATE_IMAGE)
            return daemons
        return _f

    try:
        # 1. nothing required -> no refusal, substrate never read.
        seen_images.clear()
        app._substrate_daemons = fake(None)
        r = app._capability_refusal(_lab([]))
        check("no requires_daemons -> no refusal", r is None, "r=%r" % (r,))
        check("no requires_daemons -> substrate never read",
              seen_images == [], "read=%r" % (seen_images,))

        # 2. required daemon is ON -> no refusal.
        app._substrate_daemons = fake({"bgpd": True, "zebra": True})
        r = app._capability_refusal(_lab(["bgpd"]))
        check("required daemon ON -> no refusal", r is None, "r=%r" % (r,))

        # 3. required daemon is OFF -> refusal naming missing + enabled set.
        app._substrate_daemons = fake({"bgpd": False, "zebra": True, "staticd": True})
        r = app._capability_refusal(_lab(["bgpd"]))
        ok = (r is not None and "bgpd" in r
              and "zebra" in r and "staticd" in r)
        check("required daemon OFF -> refusal names missing + enabled", ok, "r=%r" % (r,))

        # 4. capability UNKNOWN -> refusal whose reason says "unknown".
        app._substrate_daemons = fake(None)
        r = app._capability_refusal(_lab(["bgpd"]))
        check("capability unknown -> refusal", r is not None, "r=%r" % (r,))
        check("capability unknown -> reason says 'unknown'",
              r is not None and "unknown" in r.lower(), "r=%r" % (r,))

        # 5. several required, one OFF -> names only the missing one.
        app._substrate_daemons = fake({"bgpd": True, "ospfd": False})
        r = app._capability_refusal(_lab(["bgpd", "ospfd"]))
        # The missing list is the only place bgpd could wrongly appear; the
        # enabled list ('bgpd') is legitimate. Assert the missing list is exactly ospfd.
        ok = (r is not None and "requires daemons ['ospfd']" in r)
        check("several required, one OFF -> names only the missing", ok, "r=%r" % (r,))

        # 6. several required, all ON -> no refusal.
        app._substrate_daemons = fake({"bgpd": True, "ospfd": True})
        r = app._capability_refusal(_lab(["bgpd", "ospfd"]))
        check("several required, all ON -> no refusal", r is None, "r=%r" % (r,))

        # 7. empty-string entries ignored -> no-op, no refusal even if substrate unreadable.
        # (LabDef forbids None entries via pydantic; the fn still filters falsy ones.)
        seen_images.clear()
        app._substrate_daemons = fake(None)
        r = app._capability_refusal(_lab(["", ""]))
        check("all-empty requires -> no refusal", r is None, "r=%r" % (r,))
        check("all-empty requires -> substrate never read",
              seen_images == [], "read=%r" % (seen_images,))

        # 8. present-but-False is OFF (a fact), not unknown.
        app._substrate_daemons = fake({"bgpd": False})
        r = app._capability_refusal(_lab(["bgpd"]))
        ok = r is not None and "cannot run" in r and "unknown" not in r.lower()
        check("present-but-False is OFF, not unknown", ok, "r=%r" % (r,))

        # 9. gate reads the lab's OWN substrate_image when set.
        seen_images.clear()
        app._substrate_daemons = fake({"bgpd": True})
        app._capability_refusal(_lab(["bgpd"], image="aegis/frr-with-bgp:latest"))
        check("reads lab.substrate_image when set",
              seen_images == ["aegis/frr-with-bgp:latest"], "read=%r" % (seen_images,))
        # ... and falls back to the pinned base when the lab sets none.
        seen_images.clear()
        app._capability_refusal(_lab(["bgpd"], image=""))
        check("falls back to pinned base when lab sets no image",
              seen_images == [app.AEGIS_SUBSTRATE_IMAGE], "read=%r" % (seen_images,))

        # 10. capability unknown on a requiring lab NEVER returns None (fails-open guard).
        app._substrate_daemons = fake(None)
        r = app._capability_refusal(_lab(["bgpd", "ospfd", "isis"]))
        check("capability unknown never fails open", r is not None, "r=%r" % (r,))
    finally:
        app._substrate_daemons = orig

    n_fail = 0
    for ok_i, name, detail_i in RESULTS:
        print(("PASS " if ok_i else "FAIL ") + name + ("" if ok_i else "  :: " + detail_i))
        n_fail += 0 if ok_i else 1
    print(f"\n{len(RESULTS) - n_fail}/{len(RESULTS)} assertions hold")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
