#!/usr/bin/env bash
# End-to-end proof for demo-01 (Two PCs and a Real Switch, SR Linux).
# Drives the LIVE AEGIS API: start -> configure to passing state -> grade all nodes.
# Prints PASS/FAIL per grade. Cleans up (stops the session) unless KEEP=1.
# Usage: ./tools/e2e_demo01.sh [base_url]
set -u
BASE="${1:-http://127.0.0.1:8000}"
LAB="demo-01-two-pcs-and-a-real-switch-unsolved"

say() { printf '%s\n' "$*"; }

say "== 1. start =="
START=$(curl -s -X POST "$BASE/api/sessions/start?lab_id=$LAB&student_name=e2e")
echo "$START" | python3 -c 'import sys,json;d=json.load(sys.stdin);print("session_id:",d.get("session_id"),"status:",d.get("status"),"nodes:",list((d.get("nodes") or {}).keys()))' || { echo "START FAILED:"; echo "$START" | head -c 800; exit 1; }
SID=$(echo "$START" | python3 -c 'import sys,json;print(json.load(sys.stdin)["session_id"])')
NODES=$(echo "$START" | python3 -c 'import sys,json;print(" ".join((json.load(sys.stdin).get("nodes") or {}).keys()))')
say "sid=$SID nodes=$NODES"

# containerlab names containers clab-<lab>-<node>. Resolve via docker ps.
cname() { docker ps --format '{{.Names}}' | grep -E "clab-.*-$1\$" | head -1; }

say "== 2. configure to PASSING state (solve the lab) =="
pca=$(cname pc-a); pcb=$(cname pc-b)
say "pc-a container: ${pca:-NONE}  pc-b: ${pcb:-NONE}"
docker exec "$pca" sh -c 'ip addr add 10.0.1.1/24 dev eth1 2>/dev/null; ip link set eth1 up' && say "pc-a configured"
docker exec "$pcb" sh -c 'ip addr add 10.0.1.2/24 dev eth1 2>/dev/null; ip link set eth1 up' && say "pc-b configured"
# sw1 IRB ships in startup-config (10.0.1.254/24). Give it a moment to converge.
sleep 5

say "== 3. grade every gradeable node =="
RC=0
for n in pc-a pc-b sw1; do
  G=$(curl -s -X POST "$BASE/api/sessions/$SID/submit?node=$n")
  echo "$G" | python3 -c '
import sys,json
d=json.load(sys.stdin)
g=d.get("grade") or {}
p=g.get("passed")
print(("PASS" if p else "FAIL"), d.get("node"), "-", " | ".join((g.get("feedback") or [])[:2]))
sys.exit(0 if p else 1)
' || RC=1
done

say "== 4. cleanup =="
if [ "${KEEP:-0}" = "1" ]; then say "KEEP=1 -> leaving session $SID running"; else
  curl -s -X POST "$BASE/api/sessions/$SID/stop" >/dev/null && say "stopped $SID"
fi

say "RESULT: $([ $RC -eq 0 ] && echo CLEAN || echo NOT-CLEAN)"
exit $RC
