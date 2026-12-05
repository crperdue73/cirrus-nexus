#!/usr/bin/env python3
"""Witness: _parse_topology_nodes must return EVERY node a lab declares, or the deploy poll lies.

WHY THIS EXISTS
===============
`deploy_lab` calls `_parse_topology_nodes(lab.topology_file)` to learn the node set it must bring up,
then polls `docker inspect` until `len(containers) == len(node_names)`. If the parser silently drops a
node (a YAML shape it does not understand, a nested form, a hyphenated key it skips), the poll waits
for FEWER nodes than the topology has -- so a half-built lab reaches `running` while a declared node
never existed, and a student is told a lab is ready that is missing hardware. Nothing else in the
checker suite exercises this: `deploy_lab` is stubbed in check_partial_deploy, and the graders read the
topology themselves with their own key access.

WHAT THIS CHECKS
================
Two layers:

  A. CONTRACT on the real function (`backend.main._parse_topology_nodes`):
       1. returns every node key of a topology, in YAML order (a topology with 5 nodes -> all 5);
       2. a file that does not exist raises FileNotFoundError (never a silent empty list, which would
          make the deploy poll wait for zero nodes and pass a lab with nothing up);
       3. a topology with no `topology.nodes` yields [] (nothing to bring up is a real, empty answer,
          distinct from "could not read it");

  B. SHIPPED TOPOLOGIES (the real lab files under lab-definitions/):
       4. every shipped `.yml` topology parses, and the parsed node set equals the topology's own
          `metadata.gradeable_nodes` -- a parser regression that drops a node, or a topology that
          declares a gradeable node it does not define, both fail here.

The empty answer vs the raise is the precision pair: a missing FILE is an error (assertion 2), a
present but node-less file is [] (assertion 3). Collapsing the two is how a broken start becomes a
green deploy.

Usage:  python3 tools/check_topology_nodes.py        # rc=0 when every assertion holds
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((ok, name, detail))


def main() -> int:
    import tempfile

    import yaml

    import main as app  # noqa: E402

    # --- A. Contract on the real function, against temp topologies in LABS_DIR's shape ---
    # _parse_topology_nodes resolves against app.LABS_DIR, so point it at a temp dir for the
    # synthetic cases and restore before reading the shipped files.
    orig_labs_dir = app.LABS_DIR
    tmp = Path(tempfile.mkdtemp(prefix="aegis-topo-"))
    try:
        app.LABS_DIR = tmp

        # 1. every node is returned -- same set, same count, no truncation and no invention.
        #    (yaml.safe_dump sorts keys, so assert the SET, not a hand-written order: order is
        #    dict-iteration incidental, while a dropped or duplicated node is the real defect.)
        (tmp / "five.yml").write_text(yaml.safe_dump({
            "name": "t-five",
            "topology": {"nodes": {"pc-z": {}, "r1": {}, "sw-aa": {}, "pc-a": {}, "hub0": {}}},
        }))
        got = app._parse_topology_nodes("five.yml")
        want = {"pc-z", "r1", "sw-aa", "pc-a", "hub0"}
        check("parses every node (no truncation, no invention)",
              set(got) == want and len(got) == len(want), "got=%r want=%r" % (got, sorted(want)))

        # 2. missing file raises FileNotFoundError (not silent []).
        raised = None
        try:
            app._parse_topology_nodes("does-not-exist.yml")
        except FileNotFoundError:
            raised = "FileNotFoundError"
        except Exception as e:  # noqa: BLE001
            raised = type(e).__name__
        check("missing topology file raises FileNotFoundError", raised == "FileNotFoundError",
              "raised=%r" % raised)

        # 3. present but node-less topology -> [] (a real empty answer, not an error).
        (tmp / "empty.yml").write_text(yaml.safe_dump({"name": "t-empty", "topology": {"nodes": {}}}))
        got_empty = app._parse_topology_nodes("empty.yml")
        check("node-less topology yields []", got_empty == [], "got=%r" % (got_empty,))
    finally:
        app.LABS_DIR = orig_labs_dir

    # --- B. Shipped topologies: parsed nodes == declared gradeable_nodes ---
    shipped = sorted(p for p in (ROOT / "lab-definitions").rglob("*.yml")
                     if "._clean_" not in p.name)
    if not shipped:
        check("found shipped lab topologies to check", False, "no *.yml under lab-definitions/")
    for topo_path in shipped:
        rel = str(topo_path.relative_to(ROOT / "lab-definitions"))
        try:
            parsed = app._parse_topology_nodes(rel)
        except Exception as e:  # noqa: BLE001
            check("%s parses" % rel, False, "raised %s: %s" % (type(e).__name__, e))
            continue
        data = yaml.safe_load(topo_path.read_text())
        declared = list((data.get("topology", {}) or {}).get("nodes", {}) or {})
        gradeable = list(((data.get("metadata", {}) or {}).get("gradeable_nodes", [])) or [])
        ok = parsed == declared and (not gradeable or set(parsed) == set(gradeable))
        check("%s: parsed == declared nodes%s" % (
                  rel, "" if not gradeable else " == gradeable_nodes"),
              ok,
              "parsed=%r declared=%r gradeable=%r" % (parsed, declared, gradeable))

    n_fail = 0
    for ok_i, name, detail_i in RESULTS:
        print(("PASS " if ok_i else "FAIL ") + name + ("" if ok_i else "  :: " + detail_i))
        n_fail += 0 if ok_i else 1
    print(f"\n{len(RESULTS) - n_fail}/{len(RESULTS)} assertions hold")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
