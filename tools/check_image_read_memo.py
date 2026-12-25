#!/usr/bin/env python3
"""Witness: repeated IMAGE-level docker reads collapse to ONE per image per request.

WHY THIS EXISTS
===============
RUN 267 stopped the session record resolving the same session's digest twice.
The next cost was measured live 2026-12-25 (dept-dragon-tech) with TWO sessions
up (demo-01: 3 nodes, demo-02: 5 nodes):

    GET /api/sessions                1310 ms  (count=2)
    GET /api/sessions/6b5b2d69        678 ms  (one 5-node record)
    GET /api/sessions/8294aebb        625 ms  (one 3-node record)

The list pays the SUM of every session's resolve, and inside ONE resolve the
same image is read again for every node that runs it. Counted on the real
containers, 5-node demo-02 = 17 docker calls, 3-node demo-01 = 15, for only
THREE distinct images (alpine, aegis/srlinux, aegis/frr):

    per node:  `docker inspect C --format {{.Image}}`         (container->image)
               + `docker image inspect ID` RepoTags
               + `docker image inspect ID` substrate label
               + for a substrate node: container inspect again, and
                 `docker image inspect ID` RepoDigests + RootFS.Layers

The tags / label / layer-chain / RepoDigests reads are properties of an IMAGE
ID, which cannot change while one request runs. RUN 268 memoizes them per
request (contextvar scope opened only by the two session read endpoints), so
every node and every session in one response share ONE read per distinct image.
The node-level read (container -> image id) is deliberately NOT memoized across
requests: a container substitution between polls is exactly what
`runtime_digest_live` exists to detect.

WHAT THIS CHECKS  (docker is stubbed; no real container or image)
=================================================================
  1. SCOPE: with no scope open, _image_tags / _is_aegis_substrate /
     _image_layers_sha each go straight to docker every time (no cross-request
     caching, and start/grade/destroy paths are unchanged).
  2. IN SCOPE: the same read for the same image is done ONCE, and a second
     call returns the same answer without another docker call.
  3. IN SCOPE: two DIFFERENT images are each read once (the memo is per image,
     not "remember the first answer").
  4. CONTROL: an ANSWERED empty/failed read stays its answer ("" / set() /
     empty layers) -- the memo must not turn a real miss into an old value.
  5. SCOPE ENDS: after the with-block, a new read goes to docker again.
  6. list_sessions opens the scope: with two sessions whose nodes share images,
     the number of image-level docker calls is bounded by the number of DISTINCT
     images, not by the number of nodes.
  7. get_session opens the scope too.
  8. CONTROL: the container->image read is NOT memoized across calls inside one
     scope (a swapped container must still change what is reported).

Usage:  python3 tools/check_image_read_memo.py    # rc=0 when every claim holds
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((bool(ok), name, detail))


class _R:
    def __init__(self, rc=0, out=""):
        self.returncode, self.stdout, self.stderr = rc, out, ""


# One shared fake docker table: container -> image id, image id -> properties.
IMAGES = {
    "sha256:aaa": {"tags": ["alpine:latest"], "label": "", "layers": "sha256:l1 sha256:l2 ",
                   "repo": ""},
    "sha256:bbb": {"tags": ["aegis/srlinux:latest"], "label": "", "layers": "sha256:s1 sha256:s2 ",
                   "repo": ""},
    "sha256:ccc": {"tags": ["aegis/frr:latest"], "label": "deadbeef",
                   "layers": "sha256:f1 sha256:f2 ", "repo": "aegis/frr@sha256:9999"},
}
CONTAINERS = {
    "clab-x-s1-pc-a": "sha256:aaa",
    "clab-x-s1-pc-b": "sha256:aaa",
    "clab-x-s1-sw1": "sha256:bbb",
    "clab-x-s2-pc-a": "sha256:aaa",
    "clab-x-s2-pc-b": "sha256:aaa",
    "clab-x-s2-r1": "sha256:ccc",
}

CALLS: list[str] = []


def fake_run(cmd, *a, **kw):
    CALLS.append(" ".join(cmd))
    if cmd[:2] == ["docker", "inspect"] and "--format" in cmd and "{{.Image}}" in cmd:
        name = cmd[2]
        # also accept `docker inspect --format {{.Image}} NAME` ordering
        if name.startswith("--format"):
            name = cmd[-1]
        img = CONTAINERS.get(name)
        return _R(0, img + "\n") if img else _R(1, "")
    if cmd[:3] == ["docker", "image", "inspect"]:
        img = cmd[3]
        fmt = cmd[-1]
        prop = IMAGES.get(img)
        if prop is None:
            return _R(1, "")
        if "RepoTags" in fmt:
            import json as _j
            return _R(0, _j.dumps(prop["tags"]) + "\n")
        if "Labels" in fmt:
            return _R(0, (prop["label"] or "<no value>") + "\n")
        if "RootFS.Layers" in fmt:
            return _R(0, prop["layers"])
        if "RepoDigests" in fmt:
            return _R(0, (prop["repo"] or "<no value>") + "\n")
    if cmd[:2] == ["docker", "ps"]:
        return _R(0, "")
    return _R(1, "")


def _count(prefix: str) -> int:
    return sum(1 for c in CALLS if c.startswith(prefix))


def run() -> None:
    import importlib
    main = importlib.import_module("main")

    real_run = main.subprocess.run
    main.subprocess.run = fake_run
    try:
        # 1. SCOPE: no scope => reads go to docker each time
        CALLS.clear()
        main._image_tags("sha256:aaa")
        main._image_tags("sha256:aaa")
        check("unscoped: the same image read goes to docker every time",
              _count("docker image inspect") == 2,
              f"calls={_count('docker image inspect')}")
        CALLS.clear()
        main._is_aegis_substrate("sha256:ccc")
        main._is_aegis_substrate("sha256:ccc")
        check("unscoped: the label read goes to docker every time",
              _count("docker image inspect") == 2,
              f"calls={_count('docker image inspect')}")

        # 2. IN SCOPE: one read per image
        with main._image_read_scope():
            CALLS.clear()
            a = main._image_tags("sha256:aaa")
            b = main._image_tags("sha256:aaa")
            c = main._image_tags("sha256:aaa")
            check("in scope: three tags reads of one image = ONE docker read",
                  _count("docker image inspect") == 1,
                  f"calls={_count('docker image inspect')}")
            check("in scope: all three calls return the same tags",
                  a == b == c == {"alpine:latest"}, f"{a} {b} {c}")

            CALLS.clear()
            main._image_layers_sha("sha256:bbb")
            main._image_layers_sha("sha256:bbb")
            check("in scope: the layer-chain read is done once per image",
                  _count("docker image inspect") == 1,
                  f"calls={_count('docker image inspect')}")

            CALLS.clear()
            main._is_aegis_substrate("sha256:ccc")
            main._is_aegis_substrate("sha256:ccc")
            check("in scope: the substrate-label read is done once per image",
                  _count("docker image inspect") == 1,
                  f"calls={_count('docker image inspect')}")

            # 3. memo is per image, not "first answer wins"
            CALLS.clear()
            t1 = main._image_tags("sha256:aaa")
            t2 = main._image_tags("sha256:bbb")
            # (sha256:bbb's tags were already read earlier in THIS scope, so the
            # fresh read is the one for sha256:aaa -> exactly one new docker call)
            check("in scope: a second distinct image is its own read",
                  _count("docker image inspect") == 1,
                  f"calls={_count('docker image inspect')}")
            check("in scope: each image returns ITS OWN tags",
                  t1 == {"alpine:latest"} and t2 == {"aegis/srlinux:latest"},
                  f"{t1} {t2}")

            # 4. CONTROL: an answered empty read stays empty (not an old value)
            CALLS.clear()
            e1 = main._image_tags("sha256:ddd")   # unknown -> rc=1 -> set()
            e2 = main._image_tags("sha256:ddd")
            check("control: an unreadable image answers empty both times",
                  e1 == set() and e2 == set(), f"{e1} {e2}")
            check("control: and it did not borrow another image's answer",
                  e2 != {"alpine:latest"}, f"{e2}")

        # 5. SCOPE ENDS: after the with-block the read goes back to docker
        CALLS.clear()
        main._image_tags("sha256:aaa")
        check("scope ends: a read after the scope goes to docker again",
              _count("docker image inspect") == 1,
              f"calls={_count('docker image inspect')}")

        # 6/7. list_sessions and get_session open the scope and use it
        import time as _t
        main.SESSIONS.clear()
        for sid, lab in (("abc", "x"), ("def", "x")):
            main.SESSIONS[sid] = {
                "lab_id": lab, "student_name": "witness", "status": "running",
                "created_at": 0,
                "nodes": {k.split("-")[-1]: k for k in CONTAINERS
                          if f"-{sid}-" in k},
                "ttyd": {}, "runtime_digest": "", "degraded_nodes": [],
            }
        # the witness table names containers clab-x-s1-*; map the two sessions
        # onto those names via two SESSIONS entries that share images
        main.SESSIONS.clear()
        main.SESSIONS["s1"] = {
            "lab_id": "", "student_name": "w", "status": "running", "created_at": 0,
            "nodes": {"pc-a": "clab-x-s1-pc-a", "pc-b": "clab-x-s1-pc-b",
                      "sw1": "clab-x-s1-sw1"},
            "ttyd": {}, "runtime_digest": "", "degraded_nodes": [],
        }
        main.SESSIONS["s2"] = {
            "lab_id": "", "student_name": "w", "status": "running", "created_at": 0,
            "nodes": {"pc-a": "clab-x-s2-pc-a", "pc-b": "clab-x-s2-pc-b",
                      "r1": "clab-x-s2-r1"},
            "ttyd": {}, "runtime_digest": "", "degraded_nodes": [],
        }
        CALLS.clear()
        main.list_sessions(None)
        # containers -> image ids: 6 node reads (not memoized). Image-level reads:
        # 3 distinct images x (tags + label + layers/repodigest path) <= 3 x 3.
        img_reads = _count("docker image inspect")
        node_reads = sum(1 for c in CALLS
                         if c.startswith("docker inspect") and "{{.Image}}" in c)
        check("list_sessions: opens the scope (image reads bounded by distinct images)",
              img_reads <= 9, f"image_calls={img_reads}")
        # a node->image read happens per resolve pass: 3 nodes for the substrate
        # probe + 3 again in _aegis_less_identity for the substrate-less session.
        check("list_sessions: node->image reads still happen per pass (not memoized)",
              node_reads >= 6, f"node_calls={node_reads}")

        CALLS.clear()
        main.get_session("s1")
        img_reads = _count("docker image inspect")
        node_reads = sum(1 for c in CALLS
                         if c.startswith("docker inspect") and "{{.Image}}" in c)
        check("get_session: opens the scope (image reads bounded by distinct images)",
              img_reads <= 6, f"image_calls={img_reads}")
        check("get_session: node->image reads still happen per pass (not memoized)",
              node_reads >= 3, f"node_calls={node_reads}")

        # 8. CONTROL: container->image is NOT memoized inside one scope
        with main._image_read_scope():
            i1 = main._container_image("clab-x-s1-pc-a")
            CONTAINERS["clab-x-s1-pc-a"] = "sha256:bbb"   # swapped mid-scope
            i2 = main._container_image("clab-x-s1-pc-a")
            CONTAINERS["clab-x-s1-pc-a"] = "sha256:aaa"
        check("control: a swapped container still reports its new image id",
              i1 == "sha256:aaa" and i2 == "sha256:bbb", f"{i1} -> {i2}")
    finally:
        main.subprocess.run = real_run
        main.SESSIONS.clear()


def main_() -> int:
    run()
    bad = 0
    for ok, name, detail in RESULTS:
        print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))
        bad += 0 if ok else 1
    print(f"\n{len(RESULTS) - bad}/{len(RESULTS)} passed")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main_())
