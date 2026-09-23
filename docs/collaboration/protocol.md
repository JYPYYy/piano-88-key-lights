# Piano project collaboration protocol v1

## Ownership and actual deployment boundary

The executor owns progress/evidence; supervisor reads it. Supervisor owns direction/correction; executor reads it. Supervisor does not fix implementation bugs. Root/opc with sudo is an administrator, never a restricted actor.

ARM root: `/srv/piano-collaboration`. `executor-status.md` and `supervisor-directives.md` are immutable administrator bootstrap snapshots (revision 1), NOT moving latest pointers. Authoritative updates are `executor/000001.md`, `supervisor/000001.md`, then incrementing six-digit revisions. Always use helper `read`, not the bootstrap snapshot, for current status.

Current installation is root-owned 0755 directories / 0444 documents and helper. It is a document/protocol installation, NOT a live two-actor permission deployment. No new account, SSH key, sudo rule, service, port or schedule is installed. Existing Hermes root tools bypass UNIX DAC; merely asking root to use another UID does not isolate the model. Synthetic disjoint-UID permissions tests prove a proposed kernel permission arrangement only, not Hermes/cloud access isolation.

Only blocking integration: provision/connect project-only non-root, no-sudo execution tools for Hermes and a distinct restricted supervisor transport for approved Cursor automation. Do not pass current root/opc SSH credentials into automation. New system identity/authentication changes require the coordinator's concrete approval decision; no shared-server rewrite to bypass this boundary.

## Schema and revisions

Each Markdown file embeds one JSON object: protocol_version, task_id, revision, ack_revision, updated_at (timezone required), milestone, evidence (references with evidence level), blocker, next_action, state and message. The timestamp of bootstrap revision 1 is the authorization baseline; installation-evidence.json carries actual observation time. Unknown task launch state stays unknown; no status file is not proof of no running model task.

A writer reads both latest revisions first, then publishes its own next revision with expected_revision equal to its last observed own revision. ack_revision is the highest peer revision actually read, never a fabricated acknowledgement or future revision. Under an advisory per-actor lock, the helper validates compare-and-swap and ack monotonicity, writes/fyncs a temporary document, atomically hard-links it under a new revision name without replacement, and fsyncs the directory. No mutable latest pointer can regress. Old revisions are never overwritten by this helper. Direct owner access could delete its own files or bypass the protocol; this is not an adversarial append-only audit service.

Helper commands on ARM (read works without privileged actor impersonation):

```bash
/usr/bin/python3.11 -B /srv/piano-collaboration/piano_collaboration.py executor read
/usr/bin/python3.11 -B /srv/piano-collaboration/piano_collaboration.py supervisor read
```

Future authenticated actor-only publishing, NOT currently wired to Hermes/cloud:

```bash
/usr/bin/python3.11 -B /srv/piano-collaboration/piano_collaboration.py executor publish --input /path/to/nonsecret-next.md --expected-revision 1
```

A supervisor uses `supervisor publish` instead. Publishing requires its own directory write permission; until real identities/transports are approved, do not use root to pretend the actor boundary works. Do not store credentials, private messages, raw model/provider configs or private keys in these documents.

## Bounded polling and correction

No scheduler is implemented by this helper. Recommended checkpoints: executor every 5 minutes while actually active and before a milestone/scope transition; supervisor every 15 minutes once Cursor Automation is approved and connected. A file edit does not wake Hermes, and `hermes send`/Telegram outgoing delivery is not proof of inbound execution. Read the existing task identity first; unknown state blocks duplicate launch.

Supervisor checks only significant deliverables, direction, scope drift and over-defensive process. Cite concrete evidence and one requested result, leaving implementation details to executor. One outstanding correction until acknowledged; no new evidence means no repeat correction/revision. Same unresolved blocker twice: summarize once and stop/escalate. The helper rejects exact no-information revisions, stale writes, future/regressing acknowledgements, and writes after completed/stopped; semantic correction deduplication is a role obligation, not a code-enforced guarantee.

WP1 completion is terminal for this task. Never self-start WP2-5. Automation must stop/disable its trigger on completion or blocker escalation through its approved controls; no server cron. Until scheduler behavior is configured and tested, stop behavior is a protocol obligation, not a live-tested scheduler feature.

## Cloud editor configuration needed (names only; no values/secrets here)

Configure an approved ARM network route, pinned SSH host identity, dedicated restricted supervisor authentication in the platform secret store, root path `/srv/piano-collaboration`, task ID `piano-WP1-20260909`, 15-minute schedule, single concurrent run, maximum 2 unchanged blocked observations, and completion/stop handling. Current cloud connection is unconfigured. Do not claim a draft editor is enabled automation. Hermes also needs a project-only non-root tool transport; its existing global root gateway remains unchanged.
