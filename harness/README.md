# Harness bindings

Everything agent-harness-specific in this repo lives in this
folder, so the spec, the docs, and the skills stay generic:
any coding agent — Muse, Cursor, Claude Code, Codex, or
another harness — reads the same spec, docs, and `SKILL.md`
files and substitutes its own tools for the generic
capabilities those files name (read a file, write a file,
edit a file, run a shell command, present a file, offer
tappable next actions). No generic file names one harness's
tools or assumes one harness as the default agent.

## Contents

- `connector-setup.md` — consuming the harness connector:
  the tool contract, caller registration, and the token
  discipline. The connector's CLI client is `connector/`.
- `connectors.md` — the connector and skill-discovery
  bindings the coding skills point at: which connectors a
  Muse-side agent finds, and how it finds more.

## Registering with the registry

A harness's runtime bindings — how it receives
deliveries, what author label its content renders under,
which broker profile and watch targets its host uses —
are not configuration of the harness's own. They are
registrations: data rows in the one registry store
(`pipeline/registry/var/registry.json`, untracked),
resolved fail-closed by exact id. The canonical
mechanism is contract 01's "Harness, broker, and
watch-target registrations" section in
`contracts/01-caller-routing-registry.md`; the tracked
fictional seed, with the row shapes, is
`contracts/fixtures/harness-bindings.example.json`
(schema: `contracts/schemas/harness-binding.schema.json`).
Lookup is file/CLI only — there is no HTTP discovery
endpoint — and an unregistered id resolves to nothing:
the consumer refuses cleanly, and no tracked code
carries a platform default to fall back to.

An agentic platform registers a `harnesses` row: its
`id`, `kind: agent-platform`, the `author_label` and
`role: agent` its authored content renders under, and
a `send_transport` — `cli` with the `argv` of its chat
client, or `webhook` with a `url`. A transport's
`credential_env` names the environment variable
carrying the credential; the value itself is never
stored.

A dumb machine — a cron script, a webhook, a plain
host — registers the same way, with
`kind: dumb-machine` and `role: machine`: a `webhook`
or `stdout` send transport (`stdout` needs no chat
daemon at all; the machine consumes delivery records
directly), plus the rows its host needs — a `brokers`
row naming its credential/egress profile
(`unix-socket-proxy`, `env-passthru`, or an explicit
`direct` when it has no socket proxy) and a
`watch_targets` row carrying its host probe paths. It
has no capability table; the registration is the whole
binding.

## The Muse binding

The Muse binding below is one example `agent-platform`
binding. Its registry registration is a `harnesses` row
of the fixture's `example-agent` shape — a `cli`
transport carrying the client's send argv — and the
table is the tool half of that same binding: where a
generic file names a capability, a Muse agent uses:

| Generic capability | Muse tool |
| --- | --- |
| Read a file | `muse.read` |
| Write a new file | `muse.write` |
| Edit a file in place | `muse.edit` |
| Run a shell command | `muse.exec` |
| Present a file in chat | an attachment line: `![<name>](sandbox://workspace/<path>)` |
| Offer tappable next actions | `muse.create_options` |
| Find a connector | `muse.connector_search` |
| Find a skill | `muse.skill_search` |

Beside it, the fixture's `cron-hook` is the
dumb-machine example: no tool table at all, just a
`harnesses` row — `kind: dumb-machine`,
`role: machine`, a `webhook` transport at its delivery
URL. That row is its entire binding.

Another harness's tool table is a table of the same
shape, kept with that harness's own configuration, not
in this repo's generic files. Its runtime bindings, by
contrast, are registrations in the registry store,
exactly as above — never literals in tracked code.
