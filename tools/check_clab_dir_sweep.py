#!/usr/bin/env python3
"""Witness: the startup sweep reaps orphaned containerlab runtime dirs and never
touches the dir of a lab that is still running.

WHY THIS EXISTS
===============
containerlab writes `clab-<name>/` (node configs, TLS certs/keys,
topology-data.json) next to the topology file. `_prepare_topology` writes the
session copy INTO each lab's own subdirectory so the lab's `assets/` still
resolve relatively -- which means every run of a subdirectory lab
(e.g. lab-definitions/srl-demo3-vlan/) leaves `clab-aegis-demo-03-vlan-<sid>/`
INSIDE the product source tree.

A graceful stop is fine: `destroy_lab` passes `--cleanup`, which removes it, and
both `_teardown_failed_start` and the abandoned-session reaper route through
`destroy_lab`. The gap is a start whose PROCESS is killed mid-deploy (server
crash, watchdog SIGKILL, a 50-73s deploy cut short): the dir is written but
nothing ever runs destroy, so it persists forever -- with a `.key` in it.
Measured 2026-12-10: /opt/aegis carried an orphan
clab-aegis-demo-03-vlan-238f287b/ from a run with no matching container.

`sweep_orphan_clab_dirs()` runs at startup and removes ONLY such orphans.

WHAT THIS CHECKS (each assertion must hold)
===========================================
  1. an orphan clab dir (no live container) is removed
  2. a clab dir whose lab HAS live containers is preserved
  3. a non-clab directory is never touched
  4. a non-directory lab entry (a YAML file) is never touched
  5. the return value names exactly the removed dirs (relative to LABS_DIR)
  6. with nothing orphaned, it removes nothing and returns []

Pure: builds a throwaway LABS_DIR in a temp dir and stubs _running_clab_containers.
No docker, no container, no sleeping.

Usage:  python3 tools/check_clab_dir_sweep.py   # rc=0 when every assertion holds
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

import main  # noqa: E402

_ok = 0
_fail = 0


def claim(cond, name, detail=""):
    global _ok, _fail
    if cond:
        _ok += 1
        print(f"  PASS {name}" + (f" -- {detail}" if detail else ""))
    else:
        _fail += 1
        print(f"  FAIL {name}" + (f" -- {detail}" if detail else ""))


def touch_dir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    (p / "sw1").mkdir(parents=True, exist_ok=True)
    (p / "sw1" / "sw1.key").write_text("secret")
    return p


def run():
    tmp = Path(tempfile.mkdtemp(prefix="clab-sweep-"))
    labsub = tmp / "srl-demo3-vlan"
    labsub.mkdir()

    # 1 & 2 & 3 & 4: build candidates
    orphan = touch_dir(labsub / "clab-aegis-demo-03-vlan-deadbeef")
    live = touch_dir(labsub / "clab-aegis-demo-03-vlan-cafe1234")
    plain = touch_dir(labsub / "assets")          # a normal lab asset dir
    yaml_file = labsub / "demo.yml"
    yaml_file.write_text("name: x\n")

    # live container for the `live` dir only
    live_containers = [
        ("clab-aegis-demo-03-vlan-cafe1234-pc-a", "sid", "lab"),
        ("clab-aegis-demo-03-vlan-cafe1234-sw1", "sid", "lab"),
    ]

    saved_labs = main.LABS_DIR
    saved_live = main._running_clab_containers
    try:
        main.LABS_DIR = tmp
        main._running_clab_containers = lambda: live_containers

        removed = main.sweep_orphan_clab_dirs()

        claim(not orphan.exists(), "1 orphan clab dir (no live container) removed",
              f"exists={orphan.exists()}")
        claim(live.exists(), "2 live lab clab dir preserved", f"exists={live.exists()}")
        claim(plain.exists(), "3 non-clab dir untouched", f"exists={plain.exists()}")
        claim(yaml_file.exists(), "4 non-directory lab entry untouched",
              f"exists={yaml_file.exists()}")
        claim(removed == ["srl-demo3-vlan/clab-aegis-demo-03-vlan-deadbeef"],
              "5 returns exactly the removed dir (relative)", f"removed={removed}")

        # 6: nothing left to orphan -> second run removes nothing
        removed2 = main.sweep_orphan_clab_dirs()
        claim(removed2 == [], "6 second run with nothing orphaned returns []",
              f"removed={removed2}")
    finally:
        main.LABS_DIR = saved_labs
        main._running_clab_containers = saved_live

    return tmp


def main_checks():
    run()


if __name__ == "__main__":
    main_checks()
    print(f"\n{_ok} passed, {_fail} failed")
    sys.exit(0 if _fail == 0 else 1)
