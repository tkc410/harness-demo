# Changelog

## 0.2.0 — 2026-12-10

- Browser view (`make ui`): job timeline, mounted-tool matrix, decider vs verifier, scoring scale,
  approve halted jobs, golden-set gate and drift-replay chart.
- `harness/approval.py`: one approve path shared by the CLI and the browser view.
- Replay summary records the rolling takedown rate every 5 jobs.

All notable changes to this project are documented here. Versions follow semver.

## 0.1.0 (2026-12-10)

First release.

### Added
- Seven agents (supervisor, policy analyst, evidence collector, precedent finder, decider,
  verifier, actor) on an in-process async bus. Every message carries `job_id`, `principal`,
  `step` and `budget_remaining`.
- Principals per agent (`principals/*.yaml`), injected at spawn. Mounted tool surfaces: tools
  outside the principal are never registered with the agent.
- Runtime `policy_check(principal, tool, args, ctx)` with allow / deny / require_human, a
  write allowlist, write scope limited to the job's listing, per-principal call caps and a
  job-wide tool budget.
- Scoring engine (`config/lanes.yaml`) with auto / human / halt lanes. Verifier disagreement
  and schema failure halt the job.
- Independent verifier with its own prompt, its own policy lookup, evidence-only context and a
  configurable model (`VERIFIER_MODEL`).
- Receipts per job (`receipts/<job_id>.json`) with a one-line summary.
- Human queue (`human/queue.jsonl`, append-only) and `make approve JOB=...`.
- Context assembler with per-section token budgets and PII masking.
- Rich trace viewer (`make view JOB=...`).
- Golden set of 60 synthetic cases and a precision gate (`make eval`, fails below 0.85).
- 500-listing replay with an action-rate alarm that disables the auto lane
  (`make replay`, `make replay DRIFT=1`, `make replay DRIFT=1 NOVELTY=0`).
- Deterministic mock model (default). Optional stdlib-only HTTP adapters for OpenAI,
  Anthropic and Ollama.
- 41 unit tests.
