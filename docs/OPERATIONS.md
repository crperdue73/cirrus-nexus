# AEGIS — Operations Notes

The detail behind the README: how to run, ship, and reason about the system, plus the known drift.
Everything here was measured on a live host; it is not aspirational. **`python3 tools/check_operations_doc.py`
re-measures it from the tree** (50 checks, exit 1 on any drift) — run it before you trust a number below,
and run it after you change the code these notes describe.

---

## Running the server

**Installed, the server runs as a systemd service.**

```bash
systemctl start aegis        # start
systemctl enable aegis       # start at boot
systemctl status aegis       # check
tail -f /var/log/aegis.log   # the server's own output
journalctl -u aegis -f       # start/stop/restart events, NOT the server's output
```

The installer sets `User=aegis`, `WorkingDirectory=/opt/aegis`, and
`ExecStart=python3 /opt/aegis/backend/main.py`.

> **The application log is `/var/log/aegis.log`, and `journalctl` is not a second copy of it.**
> The unit sets `StandardOutput=append:/var/log/aegis.log` and
> `StandardError=append:/var/log/aegis.log`, which tells systemd to write the process's output to
> that file **instead of** the journal. Nothing in `backend/main.py` or `start_server.py` opens
> `/dev/log` or installs a syslog handler, so the journal for `aegis.service` holds only systemd's
> own lines: `Started`, `Stopping`, `Deactivated`, and the CPU/memory accounting.
>
> Measured on a host running this installer (2026-11-09): the journal had **7 lines, all but one
> from systemd itself**, while `/var/log/aegis.log` had 123 — request lines and the backend's
> `[labs]` / `[grader]` / `[lab-verdict]` diagnostics. If you run `journalctl -u aegis -f` after a
> lab fails to load, you will see nothing, because that output went to the file. Use `tail -f`.
> (Proof: `.nexus/proofs/2026-11-09-journald-empty.txt` in the source repository.)
>
> The installer does not install `logrotate` or any rotation for this file, so it grows without
> bound until you rotate it yourself.
>
> If you would rather have the output in the journal, drop the two `StandardOutput=`/`StandardError=`
> lines from `/etc/systemd/system/aegis.service` and run `systemctl daemon-reload`. That is a local
> choice; the shipped installer keeps the file so `python3 start_server.py` users see the same place.

### Running without the service

```bash
cd /opt/aegis
python3 start_server.py          # serves on :8000 (AEGIS_HOST/AEGIS_PORT honoured)
```

What it does, in order:

1. `pkill -f "ttyd.*docker exec"` — clears leftover terminals from previous runs.
2. `pkill -f` on **this tree's own absolute backend path** — stops only a server started from the
   same directory, never one installed at `/opt/aegis` from somewhere else.
3. Starts `backend/main.py` in the foreground-logged background (log: `/tmp/aegis-server.log`), then
   waits up to 15 s for `GET /api` — on `AEGIS_HOST`/`AEGIS_PORT` if you set them, else `127.0.0.1:8000`.
   It also fails fast if the child **exits**, printing the real log instead of an empty one.

> ⚠️ **If the systemd service is running, this script will not take over `:8000`.** It only kills a
> server launched from its own directory, so on an installed host the service keeps the port, the new
> process dies immediately, and the script now reports that failure (exit 1, with the log) instead of
> reporting the old server's answer as success. **Stop the service first:** `systemctl stop aegis`
> (or `nexus` on the pre-install layout).
>
> (Corrected 2026-10-30. This section previously said the kill pattern was `aegis.*main.py` and that
> it therefore matched the service — that was true of a 2026-09-28 build. The pattern was narrowed
> later the same week; the docs were not, so they described a hazard the tree no longer has and
> omitted the one it does have.)

`start_server.py` resolves `backend/` relative to its own location, so it works from any install
directory.

> **Note on unit names:** this repository's installer creates `aegis.service`. A **full host reboot
> still loses any running lab** — student containers are not restored on boot. (Tracked as an open
> lifecycle item.)

---

## Lab definitions and graders are cached — reload after editing

**Two separate caches**, cleared together by `/api/labs/reload`:

| Cache | Holds | Cleared by |
|---|---|---|
| `LABS` (in `main.py`) | the parsed `lab-definitions/**/*.yml` metadata | `/api/labs/reload` |
| `_GRADER_CACHE` (in `main.py`) | imported `grader_*.py` modules | `/api/labs/reload` |

So editing a topology `.yml` **or** a grader `.py` and re-grading **will not pick up your change** until
you reload. Reload without a restart:

```bash
curl -X POST http://localhost:8000/api/labs/reload
# -> {"status":"reloaded","count":2}              (the labs on THIS host)
# -> {"status":"reloaded with skips", ...}         (a definition was refused; see "skipped")
```

*Why this note exists:* verifying a grader fix without reloading looks like the fix did nothing.
Measured 2026-09-28: with the cache warm, an edited grader kept returning the old score until
`/api/labs/reload` was called.

### A restart is not always enough — the `.pyc` case

**Corrected 2026-11-08.** This section used to end "the same edit applied immediately in a fresh
process." Measured, that is usually true but **not always**, and the exception is the one an operator
hits while debugging: Python writes a bytecode cache next to the module (`lab-definitions/__pycache__/`),
and on a later load it will reuse that `.pyc` if the source's **size and mtime (whole seconds)** still
match. Rewrite a grader within the **same second** at the **same byte length** — a one-character fix
such as `THRESHOLD = 2` → `THRESHOLD = 3`, or any scripted rewrite — and the stale `.pyc` wins. Measured
in this tree: same second + same size → old value served; same second + different size → new value.

**How far the staleness reaches — corrected again 2026-11-08 (second measurement).** An earlier revision of
this paragraph said the stale value cleared on "the next second". It does not. Measured with the import
calls `_load_grader` actually makes: after a same-second, same-size rewrite, the **old value is still served
on the following second and after a several-second wait**, in the same process and in a fresh one, and
`importlib.invalidate_caches()` changes nothing. The `.pyc` (header flags `0` = timestamp mode, the source's
mtime second and size) is byte-identical across those reloads — the loader reuses it rather than
revalidating it. The stale value clears when the source's **size** changes, or when its **mtime second**
changes — normally because the next edit happens in a later second, not because time simply passed.
`tools/check_pyc_staleness.py` reproduces every case in this section, including the failure of this
sentence in its previous form.

Because the `.pyc` is **on disk**, a **server restart does not clear it**: measured, a fresh process
started after such an edit still loaded the old value. The cache the reload endpoint clears is the
in-memory `_GRADER_CACHE`; the `.pyc` is a second, persistent layer it does not touch.

If a reload appears not to take effect after a same-second edit, clear the bytecode cache:

```bash
find /opt/aegis/lab-definitions /opt/aegis/backend -name __pycache__ -type d -exec rm -rf {} +
curl -X POST http://localhost:8000/api/labs/reload
```

`__pycache__/` is git-ignored (`.gitignore:20`), so none of this ships in the repo — it is created on the
host at first import. The `aegis.service` unit installs without `PYTHONDONTWRITEBYTECODE`, so the `.pyc`
is written by default (`install.sh:528-533`).

---

## Release bundle (historical — not shipped in this tree)

**The current shipping model is a git clone.** The README quickstart and `docs/SELF-CONTAINED.md`
are the source of truth: a clean host clones this repo and runs `install.sh`. **No `nexus-release.tar.gz`
(or any other bundle tarball) is committed to this tree** — measured live 2026-10-11: `find . -name
'*.tar.gz'` returns nothing outside `.git/`.

The `nexus-release.tar.gz` bundle was the **older** shipping path. It is documented here because the
rebuild command in an earlier revision of this file implied the bundle was live; that is no longer
true. When the bundle *was* the shippable artifact it contained exactly the two shipping labs and the
source that runs them:

```
README.md  install.sh  start_server.py  Dockerfile.frr
backend/main.py  frontend/index.html
assets/                                   (frr-image.pin only — the tarball and installed-image-id.txt never ship)
lab-definitions/srl-demo-unsolved/        (demo-01 + its assets/)
lab-definitions/srl-demo2-unsolved/       (demo-02 + its assets/)
lab-definitions/grader_demo_01_srl.py
lab-definitions/grader_demo_02.py
```

Lessons from that era are kept because `tools/check_bundle_fresh.sh` still exists and will act **only
if a bundle is present** (it no-ops otherwise):

- **`--exclude='clab-*'` (added 2026-10-04):** containerlab writes a live instance directory inside
  the lab's own folder — `lab-definitions/<lab>/clab-<lab>-<session>-<node>/` — holding the switch's
  runtime config, `authorized_keys`, and TLS **private keys**. Because the archive command named the
  lab DIRECTORY rather than individual files, a rebuild done while a session is running swept all of
  it into the artifact (it happened once: the tarball grew +38 KB and carried a `ca.key`). The
  exclusion makes it impossible instead of merely unlikely.
- **`assets/` must be included** if a bundle is ever rebuilt: today the *tracked* contents are
  `frr-image.pin` (which *names* `aegis-frr-image.tar.gz`). An `installed-image-id.txt` may exist on a
  live host but it is git-ignored (`.gitignore`), so it does **not** ship. In the bundle era it also carried the
  ~20.7 MB pinned FRR tarball itself; that tarball does **not** ship in this tree, so a rebuild here
  would need to reproduce it first or fall back to a local `aegis/frr:latest` build.

---

## Node substrates: what ships, and what is pulled

The two shipped labs need three node images. **None ships as a tarball in this tree:**

| image | who needs it | shipped? |
|---|---|---|
| `aegis/frr:latest` | the router in Demo 2 (`demo-02-two-switches-one-router-unsolved`) | ❌ built locally by `install.sh` from `Dockerfile.frr` — the pin's tarball (`aegis-frr-image.tar.gz`) is *not* in this tree |
| `ghcr.io/nokia/srlinux:latest` | the REAL switch in both labs | ❌ pulled at deploy time — **~0.75 GB**, single layer |
| `alpine:latest` | the PCs | ❌ pulled at deploy time (small) |

`install.sh` (Step 7c) pre-pulls the two registry images **before** creating the service, so a blocked
registry fails early with a clear message. On a host with no internet, load them by hand first:

```bash
docker pull ghcr.io/nokia/srlinux:latest alpine:latest
```

---

## Runtime digests come in TWO forms

Every session carries a `runtime_digest`. It is **not** always `sha256:` — there are two schemes, and
both are honest identity:

| form | when | what it is |
|---|---|---|
| `sha256:<layers>` | the lab includes the **AEGIS substrate** (any `aegis/frr` node) | the pinned substrate's content-addressed layer chain |
| `aegis-less:<sha256>` | the lab runs **no AEGIS substrate** | a deterministic hash over each node's `name=layer-chain` pair |

For the shipping two labs: **demo-01 → `aegis-less:`** (no FRR node) and **demo-02 → `sha256:`**
(verified live 2026-10-02: demo-02's digest equals the pin's `layers_sha256`). A lab whose identity
cannot be read off the running containers at all returns `""` — a hard refusal, not a third style.

---

## Stopping a session

What a failed stop actually means, read off `backend/main.py` and `scripts/clab-reaper.sh`:

- **A failed stop leaves the session listed, on purpose.** `stop` tears the lab down *first* and only
  then removes the session and frees its `ttyd` ports (RUN 209, `POST /api/sessions/{id}/stop`). A
  teardown error surfaces as HTTP `500` with "the session is still listed and its containers may still
  be running — press End Lab again." So **press End Lab again**: that is the retry the code is asking
  for. Earlier versions popped the session first and swallowed the error, which reported
  `{"status": "destroyed"}` over containers that were still running.
- **`404` means the session id is unknown**, not that the lab is still up: the route looks up the
  session before touching anything, so a second stop on an already-forgotten id is a `404`. Check
  `GET /api/sessions` to see what is actually live.
- **The stop takes the deploy lock; a concurrent `start` waits on it.** Teardown and port release run
  inside the same lock `start` allocates ports under, so a start cannot grab a port a stop is about to
  free. Grading is deliberately *not* under that lock (a grade takes tens of seconds).
- **Sessions are in memory; the containers are the record.** On startup `reconcile_sessions()` rebuilds
  the session view from the `aegis.session.id` label the deployer stamps on every node, so a restart
  does not orphan a lab that carries its label. A `clab-*` container with **no** label can never be
  matched back to a session — `stop` cannot find it. That is what `scripts/clab-reaper.sh` is for: its
  default `--orphans` mode reaps only labs the running app does not claim, and it refuses to reap
  anything when `/api/sessions` cannot be read (exit 3) or when any `clab-*` container is unlabelled
  (exit 4) — "could not ask" is not "nothing is owned."
- **A leftover `clab-*` runtime directory is swept at startup.** Because the session topology copy is
  written into each lab's own subdirectory (so its `assets/` still resolve), containerlab's
  `clab-<name>/` runtime dir (node configs, TLS certs/keys, `topology-data.json`) lands *inside*
  `lab-definitions/`. A graceful stop removes it via `destroy_lab`'s `containerlab destroy --cleanup`,
  and both `_teardown_failed_start` and the abandoned-session reaper route through `destroy_lab`. The
  one path that leaves it behind is a start whose *process* is killed mid-deploy (crash, watchdog
  SIGKILL, a 50-73s deploy cut short): nothing runs destroy, so the dir persists with a `.key` in it.
  `sweep_orphan_clab_dirs()` runs once at startup and removes only directories that have **no** live
  container under the same name; a running lab's dir, any non-`clab-` dir, and any lab YAML file are
  never touched. (Measured 2026-12-10: /opt/aegis carried one such orphan; witness:
  `tools/check_clab_dir_sweep.py`.)

---

## Concurrent sessions

**More than one session of the SAME lab may run at once, and they are fully isolated** (verified
2026-10-05 with two concurrent Demo 1 (`demo-01-two-pcs-and-a-real-switch-unsolved`) sessions:
distinct container names, non-colliding ttyd ports,
and each grade reading its own session's containers). No policy refuses a duplicate start; the UI
avoids them by accident rather than by rule.

**Where the non-colliding ports actually come from — and when they can collide.** `_allocate_port`
(`backend/main.py`) hands out ports from `TTYD_PORT_BASE`–`TTYD_PORT_MAX` (`8765`–`9765`, inclusive)
by walking a rotating cursor and **skipping** any port it can see in use: every port named in a
registered session's `ttyd` map, plus every key in `TTYD_PROCS` (the port → ttyd-process map). It
**raises `RuntimeError`** when all 1,001 ports are spoken for rather than wrapping onto a live one.
That covers two sessions started by this process. It does **not** cover a port held by a ttyd process
this process no longer tracks — a ttyd started outside the app, or one whose process entry was
dropped. The bind is `0.0.0.0`, so such a port is not free; the cursor would hand it out and the new
`ttyd` would fail to bind. Nothing sweeps `TTYD_PROCS` except the stop path (`stop` pops and
terminates each of the session's ports) and `start_ttyd_process`, which terminates any stale process it
finds on a port it is about to reuse. Treat "non-colliding" as "non-colliding within what this process
tracks", which is why `start_server.py`'s `pkill` of leftover `ttyd` (above) is part of the story.

**What this costs:** every session consumes its lab's full container set (Demo 1 = 3 nodes, Demo 2 = 5), and each
switch is a ~0.75 GB image. Nothing caps it — treat "one session per student per lab" as the
operational convention.

---

## The image pin, after the 2026-10-30 re-pin

`assets/frr-image.pin` used to name a substrate the tree does not contain: `dockerfile_sha256=cce15a86…`
(the `Dockerfile.frr` of commit `2868142`), `layers_sha256=bb7ef23a…`, `tarball=aegis-frr-image.tar.gz`.
The shipped `Dockerfile.frr` has hashed `b3046a70…` since commit `0503bc5` (2026-09-20), which rewrote
the daemon block because the previous `sed` matched nothing on FRR 10.x and silently asserted nothing.

**Dad's call, 2026-10-30: re-pin.** What that means concretely, and what it does not:

- **The pin now names this tree's Dockerfile**: `dockerfile_sha256=b3046a70…`, `dockerfile_commit=0503bc5`.
  The installer's four-line drift warning therefore no longer fires — verified by sourcing the pin in a
  shell and comparing, not by reading it.
- **The image facts are `UNPINNED`, deliberately.** `image_id`, `layers_sha256`, `tarball_sha256` and
  `built` say `UNPINNED` because measuring them needs a Docker daemon and a build. The host I run on has
  no working daemon (`docker info` fails). Writing a plausible digest would be the same class of error as
  the stale pin this replaces, so the file says what is unknown instead of what would look complete.
- **The installer now treats `UNPINNED` as a value it must not use.** Step 7 blanks those placeholders
  before any `-n` test, so nothing compares against the literal string; and if a tarball ever ships
  alongside `dockerfile_sha256=UNPINNED`, the verifier **refuses** rather than passing an empty check.
- **Nothing can take the pinned path today anyway**: no tarball exists in any commit, so a cold clone
  builds from `Dockerfile.frr`. The stale-substrate defence that actually works is the
  `aegis.frr.dockerfile.sha256` label Step 7 stamps into the image and rebuilds on — not this file.
- **The old record is retained** in the same file below a header, dated, because it was true on
  2026-09-19. Two records that disagree and say their dates are honest; one record quietly overwritten
  is not.

Still open, and it needs a machine with Docker: produce the real `image_id` / `layers_sha256` /
`tarball_sha256`, decide whether the tarball ships at all, and drop the `UNPINNED` placeholders.

## Capstone — Net Eng I PBM (curriculum context, not a shipped lab)

The course outline describes a **performance-based measure** (PBM) out of 100 points, **70 = proficient**.

There is **no capstone artifact in this tree that carries its own point breakdown** — the capstone lab
definition was archived out on 2026-10-30. The only in-tree numbers are the ones
`lab-guides/lab-03-lock-it-down.md` states in its own rubric table, and it presents itself as the exact
format of the capstone rather than as the capstone. Summed from that table as shipped:

- **Subnetting — 15 pts** (address scheme, CIDR notation, host ranges)
- **Device Config — 75 pts**, made of five rows: RTR SSH Config 30, RTR Interface Config 15, SW1 SVI 15,
  SW1 Port Security 10, PC Config 5
- **Connectivity — 10 pts** (all seven ping tests pass)

The three figures sum to **100**, and they are **arithmetic over the shipped table** — `tools/check_operations_doc.py`
re-parses that table and fails if this section ever quotes a number the guide does not produce.

> **Corrected 2026-11-14.** The guide's closing table called the capstone "auto-graded (100 pts)" and
> the guide signed off with an internal-looking emoji signature; both are gone, because no grader for
> the capstone exists in this tree. The seven-ping figure above was **re-checked against the guide's
> Part 5 table and is correct** — 7 `ping` rows (5 IPv4, 2 IPv6), plus a `traceroute` that is not one
> of them. It is now enforced by `tools/check_operations_doc.py`, which counts the rows.

> **Corrected 2026-11-05.** This section previously read "Subnetting 27 / Device Config 67 /
> Connectivity 6" and attributed them to the guide as numbers "read directly" from it. The guide says
> no such thing: its rows are 15 / 75 / 10, and no in-tree file ever contained 27, 67 or 6 as a
> capstone sub-score. The prose was a reconstruction that drifted into a citation — the exact failure
> mode this file exists to avoid. Prose describing the sub-tasks ("a /24 into /25 + /28", "RTR, SW1,
> PC-A, PC-B") is kept because the guide does describe those, but the point values now come from the
> table and nothing else.

The **70 = proficient** line is likewise the guide's ("70% = pass"), not a capstone document's. **The capstone
itself is not one of the two labs in this tree and is not auto-graded by either shipping grader.**

---

## Archive

Anything removed from the active lab set is retained for reference, not deployed, in **two separate
places — now only one of them is still in this tree**:

- `lab-definitions-quarantine-2026-09-30/` — **no longer in this tree.** The topologies, guides and
  graders pulled from `lab-definitions/` on 2026-09-30 (46 files) sat in that sibling directory until
  2026-10-30, when the whole directory was archived outside the repository and deleted here. The
  working copy is at `~/.openclaw/workspace-selina/archive/quarantine-aegis-20261030/` on the
  authoring host; its file list is `MANIFEST.txt` (59 lines — the MANIFEST also lists itself and
  subdirectory contents, hence more lines than files). Nothing in this tree references it.
- `10-archive/` — an older, smaller archive: `tier-03-bgp-simplified.yml`, the two FRR configs it
  binds (`10-archive/frr-configs/`), and `topology-audit-2026-06-09.md`.

Only `10-archive/` survives in this tree and it is not read by the loader (the loader globs
`lab-definitions/**/*.yml` only). It is also not a lab pack: `topology-audit-2026-06-09.md` (renamed
from `SUMMARY-for-Dad.md` on 2026-10-30 — the old name read as a live summary when the file is a
2026-06-09 record) is Markdown, and the YAML beside it (`tier-03-bgp-simplified.yml`) lives two
directories away from `lab-definitions/`, so the glob cannot reach either file. Stated as what was
measured in this tree, not as a loader guarantee.

Provenance for the older layout is in [`10-archive/topology-audit-2026-06-09.md`](../10-archive/topology-audit-2026-06-09.md),
a dated 2026-06-09 topology audit. It describes a tree that predates this release (its
`aegis-topologies/` paths do not exist here) — read it as history, not as the shipping tree.
