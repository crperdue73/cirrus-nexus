# Security policy

AEGIS is a classroom lab bench: it deploys real routers and switches on one host and grades students'
configurations. This file says how to report a problem, and what this project already knows about
itself so you don't spend a weekend rediscovering it.

## Reporting a vulnerability

**Do not open a public issue for a vulnerability.** No proof-of-concept, no exploit output, no
affected-host details in a public thread.

Contact the maintainer privately, [@crperdue73](https://github.com/crperdue73), through GitHub
(reach out via his profile / a private channel) rather than posting the details publicly. There is
**no security mailing list, no PGP key, and no bug bounty** for this project, and this policy makes
no promise about response times — say what you found, how to reproduce it, and what you think the
impact is, and you'll get a straight answer.

## The threat model, stated up front

AEGIS is designed for **one trusted host on a classroom's own network**. It is *not* designed to be
exposed to the internet, and several of its properties would be vulnerabilities in a different threat
model. These are **known design boundaries, not undisclosed flaws** — reports about them will be
answered as such:

- **The API is unauthenticated.** `backend/main.py` binds to `0.0.0.0:8000` by default
  (`AEGIS_HOST` / `AEGIS_PORT` override that), there is no auth layer on any route, and
  `/docs`, `/redoc`, and `/openapi.json` are served to anyone who can reach the port. Every route —
  including `start`, `stop`, and `/api/sessions/{id}/submit` — is open to the network.
- **The in-browser terminals are unauthenticated.** Each node's terminal is a `ttyd` process on a
  port in the range `8765`–`9765` (see `TTYD_PORT_BASE` / `TTYD_PORT_MAX` in `backend/main.py`),
  bound to the same interfaces, with no per-session secret. Anyone who can reach that port can type
  into that device.
- **Labs run containers as the service user.** A student has root inside a lab node by design — that
  is the point of a lab. The isolation boundary between a student's lab and the host is the
  container, not the shell.
- **There is no multi-tenancy.** Sessions are keyed by student name, not by an authenticated
  identity; one student can act on another's session if they know its id.

If you need a deployment that faces untrusted networks, put it behind something that authenticates —
a reverse proxy with auth, a VPN, or a firewall that restricts `8000` and `8765–9765` to the lab
subnet. That is a deployment decision this project does not make for you.

## What *is* in scope

Problems that break the design above rather than restating it. Examples:

- A lab grader that **passes with zero student work** — this repo has a documented history of
  pre-solved labs, and `tools/lint_lab_pack.py` exists to catch it. A grader that can be fooled into a
  wrong *pass* is a correctness bug we care about.
- A grading path that returns a verdict (`pass` / `fail`) when the node could not actually be
  examined. The invariant is that the system must **refuse** instead — see
  [`docs/GRADING-MODEL.md`](docs/GRADING-MODEL.md).
- A lab definition or grader that escapes its container, writes outside the lab directory, or reads
  host files.
- A secret or credential committed to this repository.
- Bugs in `install.sh` that would let a hostile or corrupted artifact into the host it installs on.

## What this project checks today

CI (`.github/workflows/ci.yml`) runs four checks on every push and pull request: the backend
byte-compiles, `install.sh` is valid shell, the tree is self-contained (a bare clone is installable,
every shipped grader byte-compiles, no absolute developer paths), and a grep for obvious committed
secrets. 55 further claim checkers — `tools/check_prerequisites.py` (the README's Prerequisites
against `install.sh`), `tools/check_install_narrative.py` (the README's account of what `install.sh`
installs, builds, pre-pulls and registers, against `install.sh`), `tools/check_lab_assets.py` (the
README's per-lab startup-config copy-and-verify promise, against `install.sh` and the shipped
topologies), `tools/check_repo_metadata.py` (the
published repo metadata against the tree) and `tools/check_operations_doc.py` (the operational
claims in `docs/OPERATIONS.md` — unit shape, start_server behaviour, digest schemes, stop
semantics, the image pin, the archived labs — against the files that implement them), and
`tools/check_api_doc.py` (the route table in `docs/API.md` — the headline count, every row's method,
path and parameters, and the no-request-bodies claim — against the OpenAPI document the app serves),
`tools/check_api_exposure.py` (the `docs/API.md` claims the OpenAPI document cannot carry — the ttyd port
range and its allocator's refusal, the bind address and the `/docs` pages, the `graded`/`error`/`refused`
sub-status vocabulary, and the terminal URL the response hands back),
`tools/check_ci_doc.py` (the number of CI checks that `README.md`, `CONTRIBUTING.md` and this file
each state, and where each checker runs, against `.github/workflows/ci.yml` and the checker files present),
`tools/check_self_contained_doc.py` (the boundary claims in `docs/SELF-CONTAINED.md` against what
`tools/check_self_contained.py` actually checks), `tools/check_pyc_staleness.py` (the `__pycache__`
claims in `docs/OPERATIONS.md` — that a stale grader survives a restart, and that a source size change or
an mtime-second change is what clears it — executed rather than read), `tools/check_canary_pack.py`
(the canary list and verdicts in `tools/canaries/lab-pack/README.txt` — the pack's own description of
itself — against the canary files present and the verdicts their names assert), `tools/check_release_notes.py`
(the release-notes claims withdrawn on 2026-11-10 — that a withdrawn limitation is not stated as current),
`tools/check_grading_doc.py`
(the lab-verdict rules in `docs/GRADING-MODEL.md` and `docs/ADDING-A-LAB.md` against the code that
decides them), `tools/check_grader_refusals.py` (that a node the grader cannot examine is refused
rather than reported as a failed configuration, and that a running node is still graded — executed
against both shipped graders under a fake `docker`), `tools/check_lab_instructions.py` (each shipped
lab's `metadata.instructions` against that lab's own `startup-config` files — a lab that says a node
"arrives pre-configured" must ship the file that configures it, the file must commit, and every address
the instructions promise must be in it) and `tools/check_architecture_doc.py` (the canary-pack row in
`docs/architecture.md` against the pack on disk — its file and distinct-verdict counts, that every
verdict the linter can emit has a canary, and that the row does not claim a one-file-per-verdict
mapping the pack has never had) and `tools/check_readme_badges.py` (the badge block at the top of
`README.md` — the status badge against the newest tag in this tree, the "draft, unpublished" release-notes
badge against the draft file and the tag list, the Python floor, containerlab, FastAPI, the CI workflow
path and the license) and `tools/check_adding_a_lab_doc.py` (the grader contract in
`docs/ADDING-A-LAB.md` — a shipped grader exports `grade` and `grade_all`, `grade()` returns exactly
the result keys the doc names including the three-state `status`, and the loader's skip rules and
grader lookup directories match `backend/main.py`), `tools/check_deploy_sync.py` (the tree the running
unit serves against this repo — every deployment-relevant file and all of `lab-definitions/`, so a fix
that exists in the tree but was never installed fails loudly instead of passing as "shipped"),
`tools/check_substrate_pin.py` (the substrate layer-chain digest the grader accepts — `assets/installed-image-id.txt`
— against the image docker actually has loaded under `aegis/frr:latest`, hashed the same byte-for-byte
way `install.sh` and `backend/main.py` hash it, so a rebuild that missed the install record is caught
before a session starts and refuses to grade), `tools/check_switch_refusals.py` (the demo-02 irb0 and
demo-03 VLAN switch paths under a fake `docker`: a stopped or absent switch is refused with `status:
"refused"` while a running-but-wrong one is still a real verdict and a running-correct one still passes,
so a regression that turns every non-pass into a refusal, or lets a dead switch be scored red, fails),
`tools/check_ghost_reap_classification.py` (the ghost-reaper's per-session split: a session with no
live container is DROPPED, one with some containers still up but a registry node gone is marked
degraded with exactly the dead node(s) pruned, and a fully-live lab is left alone — the split
`grade_config` relies on to refuse a half-dead lab as a system fault instead of scoring the student),
`tools/check_clab_mgmt_subnet.py` (a stale shared `clab` docker network on a subnet other than the lab's pinned `mgmt.ipv4-subnet` is removed before deploy so containerlab recreates it on the pinned subnet; a matching or absent network is left untouched, and a failed removal refuses the deploy rather than silently deploying onto the wrong subnet),
`tools/check_list_sessions_snapshot.py` (GET /api/sessions snapshots `SESSIONS` before iterating, so a ghost/abandon-reaper pop in the background thread cannot raise `dictionary changed size during iteration` and 500 the request — a concurrency fault measured live 2026-12-12: a plain iteration raised while a worker thread churned the registry),
`tools/check_lab_guide_commands.py` (a lab guide's copy-paste `sr_cli` block is a block that commits: `commit now` present, `vlan-tagging true` before any `single-tagged` sub-interface, no `vlan encap untagged false` — SR Linux rejects the literal `false` as a parse error — and the block is the same set of `set` lines `tools/e2e_labs.py` measured live, so the answer key cannot drift from the config that was proven),
`tools/check_missing_node_refusal.py` (a node absent from the session registry — the state the ghost reaper leaves behind when it `pop()`s a dead node — is refused by all four graders with `status: "refused"` and "not a verdict about your configuration" instead of `passed: False` plus "not found in session", so RUN 250's uncomputable-verdict rule actually reaches that path; `grader_demo_02.grade_all` names the refused nodes in its summary like the other three already did; a node the lab does not define at all is refused the same way; a clean fail is still a `False` verdict), `tools/check_refused_lab_verdict.py` (a refused node must not become a lab verdict: all four shipped graders' `grade_all()` return `passed: False` on a gone lab, and `_lab_verdict_passed` read only that bool — so "nobody looked" arrived as "your config is wrong" and the session stayed `running` with no distinguishing fact. One refused node now makes the verdict `None`, the session stays `running` with the system-fault note, and a clean pass/fail keep their verdicts — the same three-state rule the docs state for coverage shortfalls),,
`tools/check_degraded_status_survives_grade.py` (a grade in a DEGRADED session must not settle it: grading pc-a in a session marked degraded with degraded_nodes ['sw1'] used to overwrite status with "submitted" while degraded_nodes still named the broken switch — the guard now keeps "degraded" and preserves degraded_nodes, while a clean session still becomes submitted on a passing lab and running on a failing one),
`tools/check_ping_retry.py` (the graders' `_ping_from` retries a miss before calling it a failed ping — the 2026-12-09 grade-too-soon race; a pass stays one ping and a never-answering target is still unreachable), `tools/check_one_grade_per_submit.py` (one submit graded the requested node twice — grade_config's node grade then grade_all's full sweep re-grading it; `known` passes the already-computed result into grade_all, cutting a demo-03 submit from 10 settle cycles/20s to 6/12 while every other declared node is still graded and older grade_all(session)-only graders still work), `tools/check_isolation_settle.py` (the opposite direction of the same race: a must-not-reach probe's miss is its PASS, so one miss during the grade-too-soon window was a false isolation verdict — `_ping_isolated` settles, ISO_ATTEMPTS bounded tries, any answer fails the isolation, first-try answer stays immediate), and `tools/check_route_settle.py` (the same grade-too-soon race on demo-02's routing-table read: `_route_ok` ran `ip route` once, so a table that had not finished settling read as "no route" and failed a correct configuration; an unreadable table is now retried with a bounded settle, while a READ table with a wrong mask or no such route stays an immediate verdict and a stopped node is refused without sleeping), and `tools/check_srl_read_settle.py` (the same grade-too-soon race on the SR Linux switch reads: demo-01's and demo-02's `_srl_irb_ok` / `_srl_bridge_ok`, demo-03's `_srl_vlans_ok` / `_srl_vlan_mac_isolation_ok` and demo-04's `_sr_json` / `_trunk_ok` ran `sr_cli` once, so a switch that had not finished applying its IRB read as "10.0.1.254 not found on irb0.0"; an empty/unreadable answer is now retried with a bounded settle, while a READ answer missing the address or a bridge port stays an immediate verdict, an irb0.0-down answer is immediate, and a stopped switch is refused without sleeping), `tools/check_container_kind_settle.py` (the same race on the graders' `_container_kind` node-kind inspect: `docker inspect` ran once and returned "" on any exception, and "" is also what an answered container with no kind label returns, so a timed-out inspect became the verdict "not a real SR Linux switch (clab-node-kind=absent)"; an unreadable inspect is now retried with a bounded settle and returns None so the switch check refuses with "could not read the node kind", while an ANSWERED empty label or "No such object" stays an immediate ""), `tools/check_digest_once.py` (the session record's live-digest fields each ran the same resolver: `runtime_digest_live` and `runtime_digest_matches` were built from two separate `_resolve_runtime_digest_once` calls, doubling the docker reads on a polled endpoint — measured 1213ms for one 3-node session — and letting a substrate swap between the two calls report a live digest and a match verdict that disagree; the resolver now runs once per session and both fields read that one value, `tools/check_image_read_memo.py` (the session list pays the sum of every session's resolve and one resolve re-inspects the same image for every node that runs it — measured 2026-12-25: 2 sessions up = 1310ms for `GET /api/sessions`, 17 docker calls for a 5-node lab and 15 for a 3-node one, for only 3 distinct images; image-level reads (tags, substrate label, layer chain, RepoDigests) are now memoized per request keyed on image id, one read per distinct image shared by every node and session in that response, while container->image reads are still taken fresh and unscoped paths read docker as before)), `tools/check_iface_missing_settle.py` (the same race on the graders' `_iface_missing` link guard: `ip link show` ran once and its `rc != 0 or not out` fallback folded "the link is gone" together with "the read timed out", so a timed-out read became the refusal "eth1 does not exist on this node — its link is gone"; an unreadable link read is now retried with a bounded settle and returns None so the caller refuses with "could not read" instead, while an ANSWERED "does not exist" stays an immediate refusal and a stopped node is refused without sleeping), `tools/check_node_ip_settle.py` (the same grade-too-soon race on the graders' `_node_ip_ok` address read: one `ip addr` read whose exec timed out or came back empty printed as "expected 10.0.1.1/24 on eth1 — could not read eth1"; an unreadable read is now retried with a bounded settle and refused as "not a verdict" if it stays unreadable, while a read wrong mask or absent address is still an immediate verdict and a stopped node is refused without sleeping), `tools/check_ip_forward_settle.py` (the same grade-too-soon race on demo-02's r1 `ip_forward` read: `_ip_forward_ok` ran one `cat` and turned an exec timeout (rc != 0, no output) into "IP forwarding OFF"; an unreadable read is now retried with a bounded settle and refused as "not a verdict" if it stays unreadable, while a read of 0 is still an immediate verdict and a stopped node is refused without sleeping), and `tools/check_e2e_teardown_guarantee.py` (the e2e driver spends the one stop it owes the box: a killed or failing `tools/e2e_labs.py` run — a timeout mid-start, an exception during config or grade — still stops the session it holds, via a `finally` plus a SIGTERM/SIGINT handler that clears the held-session slot so the stop is not spent twice; KEEP=1 is respected by the `finally`; measured 2026-12-20: a SIGTERMed all-labs run leaked 3 sessions and 16 clab containers)
`tools/check_abandoned_session_reap.py` (the abandoned-session TTL classifier: a live lab whose client
vanished mid-start and never POSTed /stop is reclaimed once inactive past the TTL, keyed off
`last_active_at` so an actively-graded session with an old `created_at` is never reaped — the leak the
container-liveness reaper cannot see because the containers are still up),
`tools/check_ttyd_port_allocator.py` (the ttyd port allocator: a port held by a live ttyd process or
claimed in a session's map is never reissued, the counter wraps to base past the top, and a full range
refuses with an error naming it — the RUN 212 bug where a bare rolling counter handed out a socket two
sessions then fought over),
`tools/check_runtime_digest.py` (the runtime substrate identity a grade is cited against: a substrate
node in the installer pin set is cited by its layer-chain digest, a lab with no substrate gets a
deterministic `aegis-less:` identity, and a foreign, ambiguous or unreadable substrate is refused `""`
so a grade is never cited against an image the installer did not verify),
`tools/check_stop_refusal.py` (the End-Lab teardown: a failed `containerlab destroy`, or a failed
name-based `docker rm` when the lab definition is gone, returns HTTP 500 with the session still
registered so End Lab stays retryable, and a successful stop is the only path that reports `destroyed`
and pops the session — the RUN 209 bug that reported a clean stop with containers left running),
`tools/check_partial_deploy.py` (the start failure path: a deploy that raises partway, an unresolved
digest, or a ttyd that fails to bind registers no session and calls destroy to reap the containers
deploy_lab already created, a capability refusal is a 409 with no session, and a healthy start still
registers — the 2026-10-01 bug where a failed start abandoned running containers with no session)
`tools/check_topology_nodes.py` (the node set `deploy_lab` polls for: the shipped topologies and synthetic
topologies all yield every declared node with no truncation, a missing file raises rather than returning
a silent empty list, a node-less file yields `[]`, and every shipped topology's parsed nodes equal its
`gradeable_nodes` — so a parser regression cannot let the deploy poll wait for fewer nodes than exist
and pass a half-built lab as ready)
`tools/check_ttyd_liveness.py` (the ttyd map every read surface advertises: a ttyd whose process
provably ended is dropped so a dead terminal is never advertised, but an entry that cannot be judged —
an unknown port or a non-dict value — is left alone, so a reachable terminal is never hidden; the
precision pair behind the RUN 66 dead-terminal report)
`tools/check_capability_refusal.py` (the FRR-daemon gate at deploy time: a lab requiring a daemon the
substrate does not enable, or whose capability cannot be read at all, is refused with a reason — never
deployed blind — while a lab whose daemons are all present is never refused and a lab that requires
nothing is a no-op; the fail-open/fail-closed precision pair behind the 2026-09-20 lab-04 vs `bgpd=no`
red-grades)
`tools/check_substrate_daemons.py` (the read side of that gate: `_substrate_daemons` parses
`/etc/frr/daemons` from a throwaway container — `yes`→True, `no`→False, comments/blank/`_options` lines
are not daemons, a docker error or a daemon-less file yields `None` (never `{}`), and zebra/staticd/mgmtd
are forced on so a minimal file can't under-report capability — so the capability gate is reading an
honest map)
`tools/check_srlinux_startup_apply.py` (the SR Linux startup-config apply: `_apply_srlinux_startup_config`
re-applies the config via `sr_cli` because containerlab's apply fails silently on this host, and `sr_cli`
exits 0 even on error — so the string heuristic is the only dead-switch signal; the checker pins that an
apply error is never called "applied", a clean commit is never flagged, the config's own candidate/commit
lines are stripped, and success logs to stderr not stdout, and it returns True/False)
`tools/check_deploy_collects_cfg_failures.py` (the wiring: `deploy_lab` appends exactly the nodes whose
startup-config apply returned False to the `failed_startup_configs` it returns; a non-srlinux node is
never named because the loop skips it before applying)
`tools/check_start_degraded_config.py` (`start_lab` registers a session `status="degraded"` with the
failed switches in `degraded_nodes` and a reconfigure hint, instead of a clean `running` lab whose
switch boots with its ports down; the session is still registered and not torn down — a failed config
is not a failed start)
`tools/check_session_degraded_serialized.py` (the read side of that record: `GET /api/sessions` and
`GET /api/sessions/{id}` carry `degraded_nodes` alongside `status`, so the live-sessions panel can name
the misconfigured switch instead of only colouring the row; a clean session carries an empty list)
`tools/check_missing_guide_surface.py` (a lab that serves but ships no guide is named in the
`missing_guide` list of `GET /api/labs`, and `POST /api/labs/reload` reports "reloaded with warnings"
when one is missing and a clean "reloaded" when every served lab has a guide — the stderr warning the
unit cannot surface, made visible to an operator)
`tools/check_demo_three_guide_served.py` (demo-03's guide file resolves to a real file and
`GET /api/labs/{demo-03}/guide` serves non-empty markdown instead of a 404, while a lab that genuinely
has no guide still 404s — the guide the recovered .md brings back)
— are written and verified but **not yet in the workflow**:
this repo's automation token is refused on workflow paths (re-measured 2026-11-03, re-confirmed
2026-11-05), so adding them takes
a human with `workflow` scope — a step that invokes a checker needs nothing else; the *write* to the
workflow file is the whole blocker (see
[`CONTRIBUTING.md`](CONTRIBUTING.md#before-you-push)). Beyond those, there is **no dependency scanning,
no SAST, and no fuzzing**. Don't assume those exist, and none of the checks run the installer: a cold
`./install.sh` on a disposable host is the only proof the steps execute.

## Supported versions

There is one line of development, `main`. This is an early release (`v0.2.0`, published 2026-10-25 —
see the README's *Release status*), so fixes land on `main` and nowhere else.
Older commits do not get backported patches. `v0.1.0` is superseded and receives nothing.

## Disclosure

There is no formal disclosure timeline. If a report is valid, the fix and the credit for it go into
`CHANGELOG.md` when it lands, unless you ask not to be credited.
