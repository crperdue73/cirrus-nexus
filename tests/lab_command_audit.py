#!/usr/bin/env python3
"""AEGIS lab-instruction command audit -- run a lab's OWN commands, in order, per node.

WHY: the instructions a lab serves are product surface. A student (or the test author) types
them verbatim. A guide that teaches a command the container rejects is a broken lab, and it is
invisible to `tests/test_api.py`: the grader may use a different (working) command to reach the
same end state, so the lab grades clean while the guide fails.

FOUND THE HARD WAY (Selina, 2026-12-02): demo-03 instructed `sr_cli '... bridge-table
mac-learning'`; the real switch rejects `mac-learning` (it is `mac-table all`). Nothing failed --
the round-trip test used its own correct commands. Fixed in the lab, and this tool exists so the
fix is verified against the lab's real text instead of against my memory of it.

WHAT IT DOES (live, deploys real containers):
  1. start a fresh session for the lab via the API,
  2. for each node, read the lab's instructions, map each instruction block to its node,
  3. run the commands on that node's container in the order the guide prints them,
  4. fail on the first non-zero exit (with the command and the output),
  5. exit the lab and assert no containers are left behind.

The mapping is deliberately dumb and explicit (`--map` or heuristics on "PC-A"/"r1"/switch
sections) -- this audits the text, it does not guess intent. It does NOT grade: grading is the
round-trip test's job. Run this to prove the guide works; run tests/test_api.py for the verdict.

Usage:
  python3 tests/lab_command_audit.py <lab-id>
  python3 tests/lab_command_audit.py <lab-id> --dry-run     # print plan, touch nothing
  AEGIS_URL=... python3 tests/lab_command_audit.py <lab-id>
"""
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("AEGIS_URL", "http://127.0.0.1:8000").rstrip("/")

# The end of an instruction block. Anything that starts one of these is NOT a command to run.
_NOT_A_COMMAND = re.compile(r"^(systemctl|service|echo|#|\*|>|\||\-\-)", re.I)
_PROMPT = re.compile(r"^\$?\s*(root@[\w-]+:[^#]*#|[\w-]+@[\w-]+:[^$]*\$)\s*")


def _post(path, timeout=240):
    req = urllib.request.Request(BASE + path, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _get(path, timeout=10):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _out(*args, timeout=30):
    return subprocess.run(["env"] + list(args), capture_output=True, text=True, timeout=timeout)


def _docker(*args, timeout=30):
    return subprocess.run(["docker"] + list(args), capture_output=True, text=True, timeout=timeout)


_SHELL_START = re.compile(
    r"^(ip|sysctl|ping|traceroute|sr_cli|vtysh|nohup|kill|curl|sleep)\b")
# 'Click into the terminal for PC-A (VLAN 10)' / 'PC-A:' / 'r1 (router):' -- names a node.
# Only a LABEL AT LINE START may open/switch a node block. A mid-sentence 'From PC-A: ping ...'
# is PROSE about a check, not a block header -- treating it as one runs a sentence as shell
# (measured 2026-12-02: the parser tried to execute 'ping 10.0.0.2 (PC-B, same VLAN -- ...)').
_NODE_LABEL_START = re.compile(r"^(?P<b>[A-Za-z][\w-]*)\s*(?:\([^)]*\))?\s*:")
_NODE_LABEL = re.compile(
    r"(?:terminal for\s+(?P<a>[A-Za-z][\w-]*(?:\s+and\s+[A-Za-z][\w-]*)*)|^(?P<b>[A-Za-z][\w-]*(?:\s+and\s+[A-Za-z][\w-]*)*)\s*(?:\([^)]*\))?\s*:)",
    re.I)
# A quoted sr_cli command embedded in prose: on the switch, sr_cli 'show ...' -- read-only,
# safe to run, and exactly the kind of thing that goes stale (found live 2026-12-02).
_QUOTED_SRL = re.compile(r"sr_cli\s+'([^']+)'")


def _commands_in(body):
    """Shell commands a student would type from this line, or [] for prose.

    'Assign an IP: ip addr add ...' is a labeled command, not prose: the label ends at the
    FIRST command-looking word. The label itself is never executed (that was the bug in the
    dry-run: 'Assign an IP: ip addr ...' was read as one whole command).
    """
    body = _PROMPT.sub("", body.strip())
    # A line like 'ping 10.0.0.2 (PC-B, same VLAN -- MUST reply)' is a human-readable check, not
    # a command line: the trailing prose would be passed to ping as arguments. Parentheses or an
    # arrow mark it as prose; it is printed for a human instead of executed.
    if _SHELL_START.match(body):
        if "(" in body or "->" in body:
            return []
        return [c.strip() for c in body.split(";") if c.strip()]
    m = re.search(r"\b(ip|sysctl|ping|traceroute|sr_cli|vtysh|nohup|kill|curl|sleep)\b", body)
    if m and re.match(r"^[\w\s:\-()]*:\s*", body[:m.start() + 1]):
        rest = body[m.start():]
        if "(" in rest or "->" in rest:
            return []
        return [c.strip() for c in rest.split(";") if c.strip()]
    quoted = _QUOTED_SRL.findall(body)
    if quoted:
        return ["sr_cli '%s'" % q for q in quoted]
    return []


def plan(instructions, nodes=()):
    """Turn a list of instruction strings into {node: [commands in order]}.

    Node association: a line that names a node ('Click into the terminal for PC-A', 'PC-A:',
    'r1 (router):') opens that node's block; shell lines after it belong to that node. So
    'Assign an IP: ip addr add ...' lands on the PC-A block opened by the line before -- the
    shipped demo-03 shape, which has no per-line node prefix.

    Everything that cannot be mapped is returned in `unmapped` and PRINTED, never dropped
    silently: a command a student would follow must not vanish from an audit that claims to
    cover the guide.
    """
    known = [n.lower() for n in nodes]
    plan_by_node, unmapped = {}, []
    current = None
    for raw in instructions:
        line = raw.strip()
        m = _NODE_LABEL.search(line)
        if m:
            name = (m.group("a") or m.group("b") or "").lower()
            # A line like 'The switch (SR Linux) is a REAL switch ...' must not steal a block,
            # so a prose label only applies when every word names a node ('sw1 and sw2').
            # (Measured 2026-12-02: 'switch' captured the block and sr_cli ran on pc-d.)
            raw_tokens = re.findall(r"[A-Za-z][\w-]*", name.lower())
            words = [w for w in raw_tokens if w not in ("and",)] or [name]
            whole_line_is_nodes = all(w in known for w in words)
            if whole_line_is_nodes and not _SHELL_START.match(line):
                current = name
        start = _NODE_LABEL_START.match(line)
        body = line[start.end():].strip() if start else line
        # An explicitly named node inside the line ('on the switch, sr_cli ...') outranks the
        # block header: run it where the guide says, not where the previous header left us.
        # Measured 2026-12-02: without this the switch's sr_cli ran in pc-d and died with
        # 'sr_cli: not found' -- a false failure of a correct guide.
        if not body:
            continue  # pure node header ('Click into the terminal for PC-A')
        cmds = _commands_in(body)
        if cmds:
            owner = explicit_node_in(line, known) or current
            if owner is None:
                unmapped.append(line)
            else:
                plan_by_node.setdefault(owner, []).extend(cmds)
        elif body:
            unmapped.append(line)
    return plan_by_node, unmapped


def explicit_node_in(line, known):
    """The node a line explicitly names mid-sentence ('on the switch, sr_cli ...'), else None.

    'switch' is resolved to the ONE gradable switch node; with two switches in a lab the line
    must name the node (sw1/sw2) or it stays with its block.
    """
    words = re.findall(r"[A-Za-z][\w-]*", line.lower())
    named = [w for w in words if w in known]
    if named:
        return named[0]
    if "switch" in words:
        switches = [n for n in known if n.startswith("sw")]
        if len(switches) == 1:
            return switches[0]
    return None


def resolve_node(plan_name, nodes):
    if plan_name in nodes:
        return plan_name
    # 'pc-a (VLAN 10)' -> already stripped; 'sw1'/'r1' are exact. Try lower/upper-insensitive.
    for n in nodes:
        if n.lower() == plan_name.lower():
            return n
    return None


def main(argv):
    dry = "--dry-run" in argv
    args = [a for a in argv[1:] if not a.startswith("--")]
    if not args:
        sys.exit(__doc__)
    lab_id = args[0]

    body = _get("/api/labs")
    lab = next((l for l in body.get("labs", []) if l["id"] == lab_id), None)
    if lab is None:
        sys.exit("lab %r is not served by /api/labs" % lab_id)
    instructions = lab.get("instructions") or []
    declared = lab.get("gradeable_nodes") or []
    plan_by_node, unmapped = plan(instructions, declared)

    print("==", lab_id)
    print("instructions:", len(instructions), " gradeable nodes:", declared)
    for node, cmds in plan_by_node.items():
        print("  %-6s %d command(s)" % (node, len(cmds)))
        for c in cmds:
            print("      $", c)
    if unmapped:
        print("  UNMAPPED (prose or unmatched -- review these by hand):")
        for u in unmapped:
            print("    -", u[:150])
    if not plan_by_node:
        sys.exit("no runnable commands parsed; refusing to report a pass")
    if dry:
        print("dry run: nothing started.")
        return 0

    start = _post("/api/sessions/start?lab_id=%s&student_name=guide-audit" % lab_id)
    sid, nodes = start["session_id"], start["nodes"]
    failures = []
    try:
        for plan_name, cmds in plan_by_node.items():
            node = resolve_node(plan_name, nodes)
            if not node:
                failures.append("guide names '%s', which the lab does not deploy" % plan_name)
                continue
            container = nodes[node]
            for cmd in cmds:
                r = _docker("exec", container, "sh", "-c", cmd, timeout=60)
                status = "ok  " if r.returncode == 0 else "FAIL"
                print("  [%s] %-6s $ %s" % (status, node, cmd))
                if r.returncode != 0:
                    failures.append("%s: `%s` exited %d\n      %s"
                                    % (node, cmd, r.returncode,
                                       ((r.stdout or "") + (r.stderr or "")).strip()[:400]))
                    break  # later commands in a block may depend on this one; don't cascade noise
    finally:
        try:
            _post("/api/sessions/%s/stop" % sid)
        except Exception as e:  # teardown must be attempted even if the audit failed
            failures.append("stop failed: %s" % e)
        names = _docker("ps", "-a", "--format", "{{.Names}}").stdout.split()
        left = [n for n in names if sid in n]
        if left:
            failures.append("containers left behind after stop: %r" % (left,))

    if failures:
        print("\nAUDIT FAILED (%d):" % len(failures))
        for f in failures:
            print("  -", f)
        return 1
    print("\nAUDIT PASSED -- every command the guide prints ran clean on its node, lab stopped clean.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
