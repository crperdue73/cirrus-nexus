#!/usr/bin/env python3
"""Check that a lab guide's copy-paste SR Linux command block is a block that actually commits.

WHY THIS EXISTS
===============
2026-12-18: the demo-04 guide told the student to type

    set / interface ethernet-1/5 subinterface 10 vlan encap untagged false

which SR Linux rejects outright (the CLI parses the literal `false` as a stray
token: "Parsing error: Unknown token 'false'"). It also left out

    set / interface ethernet-1/5 vlan-tagging true

without which the second sub-interface cannot be committed at all ("interface
ethernet-1/5 only allowed 1 subinterface when not vlan-tagged"). A student
copying the guide got two parse errors and a commit refusal; the grader then
scored them 0 with no hint why.

The guide's command block is the ANSWER KEY. Nothing in the tree could tell
"this block is a transcription of a working config" from "this block was typed
by someone who never ran it". `tools/e2e_labs.py` commits a *separate* command
list, so the guide and the driver could drift apart silently — and did.

WHAT THIS CHECKS
================
For each shipped lab that teaches a switch config (a lab whose guide carries an
`enter candidate` block):

  1. the block is FENCED and reachable: we can find it between the first
     ``` fence after "enter candidate" and its closing fence;
  2. it contains `commit now` (a block that never commits applies nothing);
  3. it contains no CLI command the SR Linux parser rejects. Today that means
     `vlan encap untagged false` — checked by the literal, because the failure is
     a parse error on the word `false`;
  4. a tagged sub-interface (`vlan encap single-tagged`) is only ever committed
     under a port that enables `vlan-tagging true` on the same port in the same
     block (the 2026-12-18 refusal);
  5. if `tools/e2e_labs.py` has a spec for the lab, the guide's `set ...` lines
     and the driver's `set ...` lines agree as a SET (same lines, any order) —
     the driver is the thing that was measured live, so the guide must be the
     same answer.

Exit 0 = every checked claim holds; 1 = one is false; 2 = could not run.
"""

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LABS = "lab-definitions"
E2E = os.path.join(ROOT, "tools", "e2e_labs.py")

FORBIDDEN = [
    ("vlan encap untagged false",
     "SR Linux rejects the literal `false` here — 'untagged false' is YANG/JSON-leaf "
     "vocabulary, not CLI. Drop the line; `single-tagged vlan-id <N>` is the whole statement."),
]

failures = []


def fail(msg):
    failures.append(msg)
    print("FAIL  " + msg)


def check(name, ok, detail=""):
    if ok:
        print("PASS  " + name)
    else:
        fail(name + ((" :: " + detail) if detail else ""))


def guide_files():
    out = []
    if not os.path.isdir(os.path.join(ROOT, LABS)):
        return out
    for lab in sorted(os.listdir(os.path.join(ROOT, LABS))):
        d = os.path.join(ROOT, LABS, lab)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if fn.endswith(".md"):
                out.append((lab, os.path.join(d, fn)))
    return out


def candidate_block(text):
    """The sr_cli block a student copies: lines between the fence after `enter candidate`
    and the closing fence. None when the guide teaches no switch config."""
    idx = text.find("enter candidate")
    if idx < 0:
        return None
    start = text.rfind("```", 0, idx)
    if start < 0:
        return None
    nl = text.find("\n", start)
    end = text.find("```", nl)
    if nl < 0 or end < 0:
        return None
    return text[nl:end]


def sets_of(block):
    return {ln.strip() for ln in block.splitlines() if ln.strip().startswith("set ")}


def e2e_sets_for(lab):
    """The `set ...` lines the live driver commits for a lab, or None when unknown.

    Parsed off the source rather than imported: importing tools/e2e_labs.py runs
    nothing at import time, but the LABS table there holds lists of strings and we
    only need the switch lines. A structural regex would silently return None the
    first time the indentation changed (it did, once) — so the block is sliced by
    brace depth instead.
    """
    if not os.path.exists(E2E):
        return None
    with open(E2E, encoding="utf-8", errors="replace") as fh:
        src = fh.read()
    key = '"%s":' % lab
    i = src.find(key)
    if i < 0:
        return None
    j = src.find("{", i)
    if j < 0:
        return None
    depth = 0
    end = j
    for k in range(j, len(src)):
        ch = src[k]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = k
                break
    body = src[j:end]
    sw = body.find('"switches"')
    if sw < 0:
        return set()
    return {ln.strip().strip('",').strip() for ln in body[sw:].splitlines()
            if ln.strip().startswith('"set ')}


def lab_slug(lab):
    """The lab id, which lives in the YAML/topology — NOT the directory name.

    Whoever reads `lab-definitions/srl-demo4-trunk/` gets the dir; the id the API
    and the e2e driver key on is `demo-04-trunk-and-vlan-carriage-unsolved`.
    The two are different strings and getting that wrong made this check quietly
    return None (no driver spec) instead of comparing against the driver.
    """
    d = os.path.join(ROOT, LABS, lab)
    for fn in sorted(os.listdir(d)):
        if fn.endswith((".yml", ".yaml")):
            with open(os.path.join(d, fn), encoding="utf-8", errors="replace") as fh:
                # `id:` is indented under metadata: (2 spaces) — anchor on the line,
                # not on column 0.
                mm = re.search(r"^\s+id:\s*(\S+)", fh.read(), re.M)
            if mm:
                return mm.group(1).strip('"\'')
    return lab


def main():
    guards = 0
    for lab, path in guide_files():
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        block = candidate_block(text)
        if block is None:
            continue
        guards += 1
        name = os.path.relpath(path, ROOT)

        check(f"{name}: block commits", "commit now" in block)
        for bad, why in FORBIDDEN:
            check(f"{name}: no `{bad}`", bad not in block, why)

        sets = sets_of(block)
        tagged = [s for s in sets if "single-tagged" in s]
        if tagged:
            parents = set()
            for s in tagged:
                mm = re.search(r"set / interface (\S+) subinterface", s)
                if mm:
                    parents.add(mm.group(1))
            for p in sorted(parents):
                ok = f"set / interface {p} vlan-tagging true" in sets
                check(f"{name}: {p} enables vlan-tagging before tagged subifs", ok,
                      "SR Linux refuses a second sub-interface on a port that is not vlan-tagged")

        e2e = e2e_sets_for(lab_slug(lab))
        if e2e is not None and e2e:
            check(f"{name}: guide block == e2e driver's committed set", sets == e2e,
                  "guide-only: %r / driver-only: %r" % (sorted(sets - e2e), sorted(e2e - sets)))

    if guards == 0:
        print("lab guide commands: no lab guide teaches a switch config — nothing to check")
        return 0
    print("\n%d guide block(s) checked; %d failure(s)" % (guards, len(failures)))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
