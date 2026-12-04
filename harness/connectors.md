# Connectors — the Muse binding

The coding skills (`skills/coding_plan/`,
`skills/coding_implementation/`, `skills/coding_compaction/`)
work against external services through whatever connectors
the agent's harness provides. This file is the Muse-side
binding those skills point at; another harness substitutes
its own service integrations for the same roles.

Whichever harness is running, it first registers in
the pipeline registry: its identity, author label, and
send transport are data rows in the registry store,
resolved fail-closed by exact id. The canonical
mechanism is contract 01's registration section
(`contracts/01-caller-routing-registry.md`); the
tracked fictional seed is
`contracts/fixtures/harness-bindings.example.json`. An
agentic platform registers as an `agent-platform`
harness and discovers connectors as below; a dumb
machine registers a `webhook` or CLI send transport
instead and consumes delivery records directly, with
no connector discovery at all.

- The GitHub connector for reading and working with
  repositories, files, issues and pull requests when the
  codebase lives on GitHub.
- Use `muse.connector_search` to find other connectors and
  `muse.skill_search` to find related skills.
- If nothing here fits, look on the web for a maintained API
  or MCP server and set it up with the harness's
  custom-connector setup skill, or build a custom connector.
