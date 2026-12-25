# Contributing

Thanks for helping with AEGIS. This is a small, honest codebase — a few ground rules keep it that way.

## The one rule that matters

**Everything in this repo must be true.** No invented benchmarks, no "supports X" when it doesn't,
no screenshot of a build that isn't here. If you can't point at the code or a live measurement, don't
write the claim.

## Before you push

Run the same checks CI runs (`.github/workflows/ci.yml` — four of them), plus the 55 claim
checkers that are written and verified but **not yet in the workflow** (the lines marked `— local only`; see below):

```bash
python3 -m py_compile backend/main.py     # 1. backend compiles                     — in CI
bash -n install.sh                        # 2. installer is valid shell            — in CI
python3 tools/check_self_contained.py     # 3. a bare clone is installable         — in CI
python3 tools/check_self_contained_doc.py # 4. docs/SELF-CONTAINED.md vs the tool    — local only
python3 tools/check_repo_metadata.py      # 5. published repo metadata vs the tree  — local only
python3 tools/check_prerequisites.py      # 6. README's Prerequisites vs install.sh — local only
python3 tools/check_install_narrative.py  # 7. README's account of install.sh       — local only
python3 tools/check_lab_assets.py         # 8. per-lab startup-configs: copied+found — local only
python3 tools/check_operations_doc.py     # 9. OPERATIONS.md's claims vs the tree    — local only
python3 tools/check_api_doc.py            # 10. docs/API.md's route table vs the app   — local only
python3 tools/check_api_exposure.py       # 11. docs/API.md's non-route claims vs the app — local only
python3 tools/check_ci_doc.py             # 12. the docs' count of CI steps vs ci.yml — local only
python3 tools/check_pyc_staleness.py      # 13. the pycache claims in OPERATIONS.md     — local only
python3 tools/check_release_notes.py      # 14. release notes vs. withdrawn limitations  — local only
python3 tools/check_canary_pack.py        # 15. canary pack's README.txt vs the pack    — local only
python3 tools/check_grading_doc.py        # 16. the lab-verdict rules in GRADING-MODEL.md   — local only
#     and ADDING-A-LAB.md vs _lab_verdict_passed
python3 tools/check_grader_refusals.py    # 17. a stopped switch refuses; a running one still grades — local only
python3 tools/check_lab_instructions.py   # 18. a lab's instructions vs its own startup-configs — local only
python3 tools/check_architecture_doc.py       # 19. the architecture doc's canary-pack row vs the pack on disk — local only
python3 tools/check_readme_badges.py          # 20. the README's badge block vs the tags, draft notes and code — local only
python3 tools/check_adding_a_lab_doc.py       # 21. ADDING-A-LAB.md's grader contract vs the source and shipped graders — local only
python3 tools/check_deploy_sync.py            # 22. the tree the service actually serves vs this repo — local only
python3 tools/check_substrate_pin.py          # 23. the substrate digest the grader accepts vs the image docker has loaded — local only
python3 tools/check_switch_refusals.py        # 24. demo-02/demo-03/demo-04 stopped-or-absent switch refuses; a running one still grades — local only
python3 tools/check_ghost_reap_classification.py  # 25. ghost-reaper tells a dropped, a degraded and a healthy lab apart — local only
python3 tools/check_ttyd_port_allocator.py    # 26. ttyd port allocator never reissues a live port; refuses on exhaustion — local only
python3 tools/check_runtime_digest.py         # 27. runtime substrate digest: cites the pinned image, refuses foreign/ambiguous/unreadable — local only
python3 tools/check_stop_refusal.py           # 28. a failed teardown refuses (500, session kept) instead of reporting "destroyed" — local only
python3 tools/check_partial_deploy.py         # 29. a start that fails after deploy registers no session and reaps the partial deploy — local only
python3 tools/check_topology_nodes.py         # 30. _parse_topology_nodes returns every declared node; a missing file raises; shipped topologies match gradeable_nodes — local only
python3 tools/check_ttyd_liveness.py          # 31. a provably-dead ttyd is dropped from the advertised map; an unknown/judgement-free entry is kept — local only
python3 tools/check_capability_refusal.py     # 32. the FRR-daemon gate refuses a lab on a substrate missing a required daemon or with unknown capability, and never refuses a sufficient one — local only
python3 tools/check_substrate_daemons.py      # 33. _substrate_daemons parses /etc/frr/daemons honestly: yes->True/no->False, comments and _options skipped, docker error/no-daemons -> None (never {}), implicit zebra/staticd/mgmtd forced on — local only
python3 tools/check_srlinux_startup_apply.py  # 34. _apply_srlinux_startup_config classifies apply success/error correctly despite exit 0 (Parsing error/failed -> errors), strips the config's own candidate/commit, logs to stderr, returns bool — local only
python3 tools/check_deploy_collects_cfg_failures.py  # 35. deploy_lab collects exactly the nodes whose startup-config apply returned False into failed_startup_configs (non-srlinux nodes never named) — local only
python3 tools/check_start_degraded_config.py  # 36. a start whose switch startup-config failed registers status=degraded with degraded_nodes named (not clean running), still registered, destroy not called — local only
python3 tools/check_session_degraded_serialized.py  # 37. GET /api/sessions and GET /api/sessions/{id} carry degraded_nodes alongside status so the panel can name the failed switch; a clean session carries an empty list — local only
python3 tools/check_missing_guide_surface.py  # 38. a served lab with no guide is named in GET /api/labs missing_guide; /api/labs/reload reports 'reloaded with warnings' when one is missing, clean 'reloaded' when all have guides — local only
python3 tools/check_demo_three_guide_served.py  # 39. demo-03's guide resolves to a real file and GET /api/labs/{demo-03}/guide serves non-empty markdown (no 404); a guideless lab still 404s — local only
python3 tools/check_abandoned_session_reap.py  # 40. _classify_abandoned reclaims a live lab whose client vanished (inactive past TTL, keyed off last_active_at) and never reclaims a session being graded; last_active_at overrides created_at — local only
python3 tools/check_clab_mgmt_subnet.py  # 41. a stale shared `clab` docker network on a different subnet is removed before deploy so containerlab recreates it on the lab's pinned mgmt subnet (matching/absent net left alone; rm failure refuses rather than deploying onto the wrong subnet) — local only
python3 tools/check_list_sessions_snapshot.py  # 42. GET /api/sessions snapshots SESSIONS before iterating, so a reaper pop in the background thread cannot raise 'dictionary changed size during iteration' (500) mid-request — local only
python3 tools/check_lab_guide_commands.py     # 43. a lab guide's copy-paste sr_cli block commits: vlan-tagging before tagged subifs, no `vlan encap untagged false` (CLI parse error), and the block equals the set the e2e driver measured live — local only
python3 tools/check_refused_lab_verdict.py    # 44. a refused node makes the lab verdict uncomputable (None, session stays running) instead of a False that reads as "your config is wrong"; clean pass/fail keep their verdicts — local only
python3 tools/check_missing_node_refusal.py   # 45. a node absent from the session registry is refused (status:"refused", "not a verdict about your configuration") in all four graders, a node the lab does not define is refused the same way, and the lab verdict turns None instead of False — local only
python3 tools/check_degraded_status_survives_grade.py  # 46. grading a node in a DEGRADED session must not erase the degraded verdict (status stays "degraded", degraded_nodes preserved, the node result is still returned); clean sessions still go submitted/running — local only
python3 tools/check_e2e_teardown_guarantee.py  # 47. a killed or failing e2e_labs.py run still stops the session it holds (finally + SIGTERM/SIGINT handler, slot cleared so no double stop, KEEP=1 respected) — local only
python3 tools/check_ping_retry.py            # 48. the graders' _ping_from retries a failed ping (bounded, short settle) so a grade-too-soon miss is not a false fail: miss-then-answer is reachable, a pass is one ping with no settle, a never-answering target is still unreachable after PING_ATTEMPTS
python3 tools/check_isolation_settle.py      # 49. the graders' must-not-reach (isolation) probes are settled too: a miss is re-probed ISO_ATTEMPTS times before it reads as isolated, so a late answer during the grade-too-soon window is NOT a false PASS; always-miss is still isolated, a first-try answer is not, and no extra sleep on the happy path — local only
python3 tools/check_one_grade_per_submit.py   # 50. ONE submit grades each node once: grade_config hands the result it just computed to grade_all via `known`, so the requested node is not graded a second time (measured: one demo-03 pc-a submit = 6 node-grades / 10 settle cycles / 20s of sleep before, 6 cycles / 12s after); older grade_all(session)-only graders still called the old way, and the other declared nodes are still graded — local only
python3 tools/check_route_settle.py            # 51. demo-02's `_route_ok` retries a routing table that has not settled (ROUTE_SETTLE_ATTEMPTS bounded reads, short settle) so an empty/not-yet-populated table is not read as "no route"; a READ table with a wrong mask or no such route is still a fast verdict (no retry, no sleep), a stopped node is refused without sleeping, and a correct table is one read — docker stubbed, local only
python3 tools/check_srl_read_settle.py         # 52. the SR Linux switch reads (demo-01 `_srl_irb_ok` / `_srl_bridge_ok`, demo-02 `_srl_irb_ok` / `_srl_bridge_ok`, demo-03 `_srl_vlans_ok` / `_srl_vlan_mac_isolation_ok`, demo-04 `_sr_json` / `_trunk_ok`) retry an UNREADABLE answer (SRL_READ_ATTEMPTS bounded reads, short settle) so a switch that has not finished applying its IRB is not read as "10.0.1.254 not found on irb0.0"; a READ answer missing the address/port stays an immediate verdict (no retry, no sleep), an irb0.0-down answer is immediate, a stopped switch is refused without sleeping, and a correct read is one look — docker stubbed, local only
python3 tools/check_ip_forward_settle.py       # 53. demo-02's `_ip_forward_ok` retries an UNREADABLE ip_forward read (IP_FORWARD_ATTEMPTS bounded reads, short settle) so an exec that timed out is not printed as "IP forwarding OFF"; a read of 0 is still an immediate verdict (no retry, no sleep), an unreadable read every time is a REFUSAL (status refused, not passed=False), a stopped node is refused without sleeping, and a 1 on the first read is one read — docker stubbed, local only
python3 tools/check_node_ip_settle.py          # 54. the graders' `_node_ip_ok` (demo-01/02/03/04) retries an UNREADABLE `ip addr` read (NODE_IP_ATTEMPTS bounded reads, short settle) so an exec that timed out or came back empty is not printed as "expected 10.0.1.1/24 on eth1 — could not read eth1"; a READ address with the wrong mask or absent stays an immediate verdict (no retry, no sleep), an unreadable read every time is a REFUSAL (status refused, not passed=False), a stopped node is refused without sleeping, and a right address on the first read is one read — docker stubbed, local only
python3 tools/check_iface_missing_settle.py    # 55. the graders' `_iface_missing` (demo-01/02/03/04) retries an UNREADABLE `ip link show` (LINK_READ_ATTEMPTS bounded reads, short settle) so a timed-out read is not answered as "eth1 does not exist on this node — its link is gone" (a "restart the lab" refusal built from no answer); an ANSWERED "does not exist" is still an immediate refusal with no retry and no sleep, a link that is seen is one read, a read that never becomes readable is None so the caller refuses with "could not read" instead of claiming the link is gone, a stopped node is refused while settling without burning every attempt, and demo-02's `_route_ok` follows the same three-state link check — docker stubbed, local only
python3 tools/check_container_kind_settle.py     # 56. the graders' `_container_kind` (demo-01/02/03/04) retries an UNREADABLE `docker inspect` (KIND_INSPECT_ATTEMPTS bounded inspects, short settle) so a timed-out inspect is not answered as "not a real SR Linux switch (clab-node-kind=absent)"; an ANSWERED empty label or "No such object" is still an immediate "", a read kind is one inspect, a read that never becomes readable is None so the switch check refuses with "could not read the node kind" instead of claiming the node is not a real switch, and an answered non-SRL kind still fails — docker stubbed, local only
python3 tools/check_digest_once.py              # 57. a session record resolves its live digest ONCE, not twice (`GET /api/sessions` and `GET /api/sessions/{id}` ran `_resolve_runtime_digest_once` separately for `runtime_digest_live` and `runtime_digest_matches` — measured 1213ms for one 3-node session, every docker read doubled, and a substrate swap between the two calls could make live and matches contradict each other in one response); one resolve per session feeds both fields, a differing pinned digest is still matches False with the live value beside it, and two sessions cost two calls not four — resolver stubbed, local only
python3 tools/check_image_read_memo.py       # 58. a session record memoizes IMAGE-level docker reads per request (`GET /api/sessions` with 2 sessions up measured 1310ms — the list pays the sum of each session's resolve, and inside one resolve the same image is inspected again for every node that runs it: 5-node demo-02 = 17 docker calls, 3-node demo-01 = 15, for only 3 distinct images). Tags / substrate-label / RootFS.Layers / RepoDigests reads are now memoized per image inside a contextvar scope opened only by the two session read endpoints (one read per distinct image per request, shared across nodes and sessions); the container->image read is NOT memoized (a substituted container must still change runtime_digest_live), unscoped code paths (start/grade/destroy) still read docker every time, and an answered empty read stays empty — docker stubbed, local only
# 19. no obvious secrets committed — CI greps the tree for token/key patterns    — in CI
```

**Live API regression suite.** The checkers above inspect the tree/source. `tests/test_api.py` hits a
**running** AEGIS the way a caller does (the API contract: `/api/labs` shape, guide surfacing, reload
status) and is the check for the failures that regress silently in production. Start the service, then:

```bash
AEGIS_URL=http://127.0.0.1:8000 python3 tests/test_api.py                 # light, ~0.1s
AEGIS_URL=http://127.0.0.1:8000 AEGIS_ROUNDTRIP=1 python3 tests/test_api.py  # heavy: real start/grade/stop + restart recovery (minutes)
```

It is stdlib-only (no pytest). The heavy cases need docker + containerlab and are opt-in via
`AEGIS_ROUNDTRIP=1` so a bare `git clone` without containers still runs the light suite.

**CI does not run steps 4–22 yet.** Adding them means a `ci.yml` change, and this repo's automation token
has no `workflow` scope — GitHub answers `404` to a write under `.github/workflows/` with this token
(re-measured 2026-11-03; re-confirmed 2026-11-05, `x-oauth-scopes` = `delete:packages, repo,
write:discussion, write:packages`), so it takes a human with that scope (see *Changing CI*). Run the local-only steps by
hand until a job has them.

The step list and the file write are two different obstacles, and it is worth not conflating them: a
step that runs `python3 tools/<checker>.py` needs nothing from the token *once the file can be written*.
The write is the whole blocker. So the intended diff — steps 5 and 6 added as invocations, plus a
`python-version` floor of `3.10` — sits parked, applies cleanly to `main`, and has not been pushed:

```bash
git apply .nexus/WORKFLOW-PATCH-2026-11-05-2000.patch   # then review, commit, push with a `workflow` token
```

`.nexus/` is git-ignored, so that file exists only in a working copy that was made here. The patch is
re-generated, not stored, and the commands in the block above are the thing to trust; the token refusal
itself was measured, not assumed.

Steps 4–11 are the claim checkers, and they are the fragile ones: each audits English prose in
`README.md` against the code or the record it describes, so the sentence and the fact can drift apart
while the tree still builds. Each one exits 2 if its target paragraph is gone, rather than passing
silently.

Step 6 reads the README's **Prerequisites** block, which makes claims that are *negative* — the
installer does **not** check the Python version, does **not** add an Ubuntu Docker repository, does
**not** pin a base image by digest. A note like that is the most fragile claim in the repo, because the
day someone fixes the hazard, the README starts warning about something that no longer exists and
nothing notices. `check_prerequisites.py` runs one targeted search per claim, in both directions, and
fails on either drift. It reads the installer and the tree; it does not install anything.

Step 5 checks the record of what github.com *says* about this repo (description, topics, license — none
of which are files here) against the tree it describes. See the README's *Repository metadata* section.

Step 7 (`check_install_narrative.py`) checks the paragraph that follows Prerequisites: the one-sentence account of what `install.sh`
does — which deps it pip-installs, where the app is copied, which image it builds and which it
pre-pulls, which systemd unit it registers. Every verb there is a claim about a shell script that
changes without the README; the checker looks for each step in `install.sh` and compares the names
(install directory, image tag, unit name) against the prose. Nothing checked that sentence before.

Step 8 (`check_lab_assets.py`) checks the paragraph after that one — the per-lab startup-config promise. It verifies that
`install.sh` defines **and calls** a function copying each `lab-definitions/<lab>/assets/` into the
installed tree, that the sweep really reads `startup-config:` out of the *installed* topologies and
warns by path when one is missing, and that every `startup-config:` a shipped topology names is a
relative path under that lab's own `assets/` and exists in this tree. That last part matters because
this failure already happened twice here: a per-lab `assets/` folder that is untracked, or that the
installer never copied, serves **zero** labs while every local run looks healthy. Like the others, it
does not run the installer.

`check_self_contained.py` (step 3) is the important one: it fails if a required file is missing, a
lab's `startup-config` or `grader` doesn't resolve, a shipped grader fails to byte-compile, or a
developer's absolute path leaked into source. It runs *inside* a clone, so **it only ever checks the
files that are present** — it cannot notice a required file you never added, and it will not catch a
file you deleted before committing. It also resolves its root from its own path, so it checks the
checkout it lives in, not the one you are standing in.

The secrets grep is a shell command in CI, not a script — but the same grep runs fine by hand, and here it is:

```bash
grep -rInE 'gho_[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|BEGIN [A-Z ]*PRIVATE KEY' \
  --include='*.py' --include='*.sh' --include='*.yml' --include='*.json' \
  --include='*.html' --include='*.md' .
```

No output is the pass. Measured on a clean tree, this command prints nothing and exits 1. Two limits
you should know before you rely on it:

First, **the suffix list is a sample, not the whole of CI.** These six suffixes (`*.py *.sh *.yml
*.json *.html *.md`) are exactly the ones the CI step reads — CI is not wider here — and that is the
limit worth knowing: the scan is a **suffix allow-list**, so a credential in a `*.cfg`, `*.txt`,
`*.env`, or an extension-less file (a `Dockerfile`, a bare config) is invisible to it, and so is a file
you have not staged (seed a fake token into a `.cfg` at the repo root and this command reports
nothing — measured). For a whole-tree answer with no suffix filter:

```bash
git grep -nE 'gho_[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|BEGIN [A-Z ]*PRIVATE KEY'
```

Use `grep` (not only `git grep`) for the pre-commit check specifically: `git grep` reads only tracked
files, so it misses a secret in a file you have not staged yet — which is exactly when a secret gets
committed. The two commands answer different questions: the `grep` form is "is my working tree clean
right now, in the suffixes we ship most of", the `git grep` form is "is the whole tracked tree clean,
no suffix filter". Zero output from each is the pass.

Step 12 checks the *counts of CI steps* that this file, `README.md` and `SECURITY.md` all state — "four
checks in CI", "13 claim checkers", "steps 4–16" — against `.github/workflows/ci.yml` and
against the checker files that actually exist. It exists because those counts are prose about a file in
the tree, edited by hand every time one is added, and on the day it was written one of them was already
wrong. It reads the workflow; it does not run it, and it says nothing about whether CI passed.

Step 10 checks `docs/API.md` against the route table the app actually serves. The page opens by
claiming a route count, prints a summary table, and offers a recipe to re-derive every row from
`main.app.openapi()` — and until this tool existed, nothing ran that recipe. `check_api_doc.py` runs
the same call at import time and compares: the headline count, one row per operation and no phantom
rows, each row's method and path, each row's parameters against the document's parameters (names,
location, requiredness), and the "no route takes a request body" claim. It fails in both directions:
a route added to `backend/main.py` and left out of the page fails, and so does a row for a route that
no longer exists.

The status codes in the page's `404`/`409`/`422`/`500` table, the ttyd port range and the
`/docs`/`/redoc` exposure notes are **not** covered by this tool, and it prints them as out of scope
rather than counting them as passes — they are claims about handler bodies and environment, and the
OpenAPI document does not carry them. Read them by hand.

The four checks CI actually enforces are the ones marked `— in CI` in the block above: the byte-compile,
the shell lint, `check_self_contained.py` and the secrets grep. CI does not run `check_operations_doc.py`,
even though it is numbered 9 — the numbering is this page's, and `ci.yml` has its own. On **one**
interpreter, the newest `3.x` the runner offers, because `ci.yml` asks for `python-version: "3.x"`. The 3.10 floor the README states is
therefore not exercised by CI (see *Changing CI* below for why the matrix that would fix this is not in
place). Four further tools exist for lab authors and maintainers, and are **not** part of CI:

```bash
python3 -m pip install -r requirements.txt   # pyyaml is already declared there; CI installs no deps
python3 tools/lint_lab_pack.py               # flags a lab that ships PRE-SOLVED (the answer key)
bash tools/check_bundle_fresh.sh             # served bundle vs. source (no-ops if no bundle present)
python3 tools/plan_status.py                 # counts the backlog in docs/GITHUB-PLAN.md
```

`lint_lab_pack.py` guards the one failure that has bitten this repo before — a lab whose grader
passes with **zero** student work because the expected values were baked into the topology. It is
not wired into CI (CI installs no dependencies, and CI cannot be changed from a token without
`workflow` scope), so **run it by hand when you add or edit a lab.** Both are also listed in the
pull-request checklist.

Two things in that list are worth knowing before you read a green run as agreement:

- **`check_bundle_fresh.sh` is not a checker on your clone.** It compares a built
  `frontend/nexus-release.tar.gz` against the source and, when there is no bundle, prints
  `no bundle present … nothing to check` and **exits 0**. The bundle is git-ignored (`*.tar.gz` in
  `.gitignore`; `git ls-files '*.tar.gz'` is empty), so on a fresh clone — and in CI — it always takes
  that branch. It is a staleness guard for whoever has a bundle on disk, not a pass/fail check on your
  change.
- **Only `lint_lab_pack.py` needs `pyyaml`.** The other three (`check_bundle_fresh.sh`,
  `check_self_contained.py`, `plan_status.py`) run on the standard library alone — `check_self_contained.py`
  is also a CI check, and runs there with nothing installed. Without `pyyaml`,
  `lint_lab_pack.py` prints `UNAVAILABLE: PyYAML is not installed, so no lab was examined (this is not a
  pass)` and exits **2** — deliberately not 0, so a missing dependency cannot read as a clean lab pack.
  `check_self_contained.py` and `plan_status.py` are unaffected and still exit 0 (or 1 / 2 for their own
  reasons); measured on a host without `pyyaml`.

So of the tools on this page, `lint_lab_pack.py` and `check_self_contained.py` are the two that can fail
your change; the bundle guard only speaks when a bundle is present, and `plan_status.py` only reports.

`pyyaml` is declared in `requirements.txt` alongside the backend's own deps, so no separate install
step is needed. If it is missing anyway, the tool exits **2** and says so — that is "could not run",
not a clean pass.

## Where to develop (the clone is not the tree that gets served)

`install.sh` **copies** the project into `/opt/aegis` (see step 2) and the systemd unit runs *that* copy:
`WorkingDirectory=/opt/aegis`, `ExecStart=/usr/bin/python3 /opt/aegis/backend/main.py`, `User=aegis`
(Step 8). So the two trees answer different questions:

- **The clone is where you edit.** Your fork/clone is the source of truth for a change; that is the copy
you commit from and the copy `tools/check_self_contained.py` inspects (it resolves its root from its own
path, so run it in the checkout you mean to test).
- **`/opt/aegis` is what actually serves students** once installed. An edit made there is invisible to
git and is overwritten the next time the installer runs — it is a deployment target, not a workspace.
- **`install.sh` copies the checkout it lives in.** `SCRIPT_DIR` is the installer's own directory, so
running `sudo ./install.sh` (or `./install.sh` as root — see the note below) from `<clone>` installs
`<clone>`. It copies `backend/`, `frontend/`,
`lab-definitions/` (plus each lab's `assets/`), `assets/`, `Dockerfile.frr`, `README.md`, and
`start_server.py` — not the repo root wholesale. Docs, tools and tests stay in the clone only.

To test a change against the real service, re-run `sudo ./install.sh` from the clone and
`systemctl restart aegis`. **`sudo` and root are not interchangeable here:** `install.sh` gates on
`$EUID` (so either passes) but grants the `docker`/`clab_admins` groups to `$SUDO_USER`, which is set
only on the `sudo` path. Installing as root from a normal account without `sudo` skips that step, and
the backend then cannot `docker inspect`. For a quick foreground run without touching the service, see
[`docs/OPERATIONS.md`](docs/OPERATIONS.md) → *Running without the service* — and read the warning there
first: `start_server.py` runs `pkill -f "aegis.*main.py"`, which **matches the systemd service**, so stop
the service before you use it.

## Reading the maintainer's backlog

[`docs/GITHUB-PLAN.md`](docs/GITHUB-PLAN.md) is the maintainer's dated worklog, not product
documentation — it is written to the history of the work, not to a reader trying to install or run
AEGIS (see the README, *About `.nexus/`*, for how to read it). If you do open it, the checkboxes are
countable without scrolling the file:

```bash
python3 tools/plan_status.py          # ticked / open counts + the open titles
python3 tools/plan_status.py --json   # same, machine-readable
```

It counts top-level `- [ ]` / `- [x]` lines between `## Backlog` and the next `## ` heading, skips
fenced examples, and reports indented sub-checkboxes separately so a partly-checked entry does not
read as finished or as not-started. It is not a CI step and its exit code is always `0` (missing plan
file → `2`): a tick means the maintainer ticked it, and it says nothing about whether the project is
ready. That call is the maintainer's, per *Commits* above.

It finds the worklog by name — the newest `docs/GITHUB-PLAN*.md` — so a fork that renames it still
counts, and `--plan PATH` points it at a specific file. What it will not do is invent a count from a
tree that has no worklog: that is exit `2` naming the pattern it looked for, not `0` with zero items.
If both this file and the worklog are dropped from a fork, drop the two references above with them —
nothing else in the repo depends on either.

## Adding or editing a lab

The full contract — file layout, the metadata schema, the load-time validation the
loader refuses by name, and the grader interface — is in
[`docs/ADDING-A-LAB.md`](docs/ADDING-A-LAB.md). The short version:

- A lab is a YAML topology plus a grader. Ship both.
- **Where they go:** the loader scans `lab-definitions/*.yml` **and one level of
  subdirectories** (`lab-definitions/*/*.yml`), so the shipped labs keep the topology,
  the student guide, and `assets/` together in a folder — e.g.
  `lab-definitions/srl-demo-unsolved/` holding `demo-01-two-pcs-and-a-real-switch-unsolved.yml`,
  its `.md` guide, and `assets/sw1.cfg`. Graders are **not** nested: both shipped graders
  sit flat at `lab-definitions/grader_demo_01_srl.py` and `lab-definitions/grader_demo_02.py`,
  and the lab's YAML names its grader as a bare module name (`grader: grader_demo_01_srl`).
- A file is skipped — never loaded as a lab — if its name starts with `.` or contains
  `.bak`, `.stale`, or `.orig`.
- Lab definitions are cached in memory — after editing, `POST /api/labs/reload` (see
  [`docs/OPERATIONS.md`](docs/OPERATIONS.md)).
- Don't commit `*.bak*`, `clab-*/`, `._clean_*`, secrets, or bundled images/tarballs.

## Grading philosophy

A grade is a verdict **only if the node was actually examined.** If the system can't make a truthful
statement (node down, substrate changed, no grader), it must **refuse** — never pass, never silently
fail. Keep that invariant.

## What `lint_lab_pack.py` answers

If you run it (see above), read the output as **green means "no pre-solved lab was detected"**, not
"this lab is correct". It flags exactly one class of failure: a lab whose expected values are already
present in the topology, so the grader would pass with zero student work. Exit status is `0` when nothing
was flagged and `1` when at least one lab was — its final line is the verdict, not the per-lab rows.

Exit **2** means the run could not complete: PyYAML missing, or at least one lab it could not classify
at all (an `ERROR` row — an unparseable topology, or a grader that raised on import; the reason is
printed on the row). Treat that as no result at all, and do not check the box on the checklist. A red
flag outranks it: a tree with both a `SOLVED` lab and an `ERROR` exits **1**.

Rows marked `NO-EXPECTED` and `NO-GRADER` are different: they describe a lab (no address map to read,
or no grader module by that name) and do not by themselves make the run incomplete, so they exit 0.
That is a real limit, stated rather than hidden: a pack made only of `NO-EXPECTED` labs reports
`labs scanned: N, SOLVED: 0` with exit 0 having read no expectation at all. `NO-EXPECTED` prints a
`NOT CHECKED` line saying so; `NO-GRADER` prints nothing beyond its row. Neither is a pass
anywhere on this page.

## Commits

One change per commit, message says *what* and *why*. Never write "complete" or "finished" about the
project in a commit or doc — release readiness is the maintainer's call, not the code's.

## How a change gets in

This project has no mailing list, no CLA, and no bot that will re-run CI for you. The path is a fork and
a pull request:

1. **Fork** `crperdue73/cirrus-nexus` on GitHub and push your branch to your fork — not to this repo.
   Direct pushes to `main` here are the maintainer's, not a contributor's.
2. **Branch** off `main` with one change on it. `main` is the only active branch; `legacy-orphan-tree`
   is preserved history from the old public tree and is not the place for new work.
3. **Run the checks** in *Before you push* above (the four CI ones are mandatory; run the
   claim checkers too if you touched the README's Prerequisites, its account of what `install.sh` does,
   the lab assets, `docs/OPERATIONS.md`, `docs/API.md`, `docs/GRADING-MODEL.md` or
   `docs/ADDING-A-LAB.md`, the repo metadata, or any count of CI steps),
   in your clone (see *Where to develop*). Paste the real output into the PR's
   *How it was verified* section — a summary is not evidence. For the secrets grep (step 17), zero
   output is the result.
4. **Open the pull request** using
   [`.github/PULL_REQUEST_TEMPLATE.md`](.github/PULL_REQUEST_TEMPLATE.md). CI runs on the PR.
5. **Expect a conversation, not an auto-merge.** Small, honest, single-purpose changes land fastest;
   a PR that changes behaviour *and* rewrites the README is hard to check and will usually be split.

### Changing CI

`.github/workflows/ci.yml` is not editable by this repo's automation token. It holds
`delete:packages, repo, write:discussion, write:packages` — `workflow` is absent — and the refusal is
**per workflow path, not per file type**: measured 2026-11-03, the same token creates a root-level
`*.yml` on a scratch branch (`201`) and gets `404` for every write under `.github/workflows/` on that
same branch. `git push` of a workflow change is refused outright:
*refusing to allow a Personal Access Token to create or update workflow … without `workflow` scope*.
A workflow change therefore has to be applied by a human whose token has `workflow` scope, or through
a PR from a fork. Any proposed workflow diff is reviewed like any other change, with the same rule: it
is not "done" until a run shows it doing what the diff says — check the newest run's job list at
`/actions`, not the badge alone.

If your change is a **new lab**, it is much more likely to be reviewable if it says up front which node
the grader examines, what the exact expected output is, and how you confirmed the lab does **not** pass
before the student does anything.

## Reporting instead of fixing

A precise bug report is as useful as a patch. Use the issue templates (`.github/ISSUE_TEMPLATE/`):
`bug_report.md` asks for the commit, host OS, Docker and containerlab versions, and the exact
`POST /api/sessions/{id}/submit` response, because a grading problem is only diagnosable if we can see
whether it was a pass, a fail, or a **refusal**. `lab_request.md` is for proposing a new lab: it asks
for the topology, the gradeable outcomes, the substrate check, and the file layout per
[`docs/ADDING-A-LAB.md`](docs/ADDING-A-LAB.md). Its checklist treats `lint_lab_pack.py` exit **2** as
*no result* — that exit means PyYAML was missing or a lab could not be classified at all, so no
truthful verdict can be ticked (same rule as *What `lint_lab_pack.py` answers* above). Neither template claims anything about
the substrate that this tree does not contain: the pinned containerlab `0.75.0` lives in `install.sh`
(with the reason in the comment above the pin), and the templates just ask a reporter for their
version.

Two things that will be closed as working-as-intended, not bugs: OSPF/BGP/EVPN/VPN being *missing* (the
shipped substrate disables those daemons on purpose), and a lab refusing to grade (a refusal is the
grading model working — see [`docs/GRADING-MODEL.md`](docs/GRADING-MODEL.md)).

## Security

Do not open a public issue for a vulnerability. Read [`SECURITY.md`](SECURITY.md) first — it carries the
reporting route (**contact the maintainer privately**, [@crperdue73](https://github.com/crperdue73),
no public proof-of-concept), the threat model, what is in scope, and what this project checks today.
Note the threat model before you dig: this runs on a single trusted host with no authentication on the
API or the terminals, so "the API has no auth" is a known design boundary, not an undisclosed flaw.
