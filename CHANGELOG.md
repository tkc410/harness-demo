# Changelog

## 0.3.0 — 2026-12-11

- **Receipt integrity.** Every receipt now carries an `integrity` block: a SHA-256 over all its
  other fields (`harness/receipts.py`, `receipt@1.1.0`). Receipts are written atomically (temp
  file + `os.replace`), so a job that dies mid-write no longer leaves a truncated JSON file behind.
- **`harness audit` / `make audit JOB=...`.** Re-checks a receipt from the document alone:
  the digest, both verdicts against `schemas/verdict.json`, the score recomputed from its own
  components, the lane that score produces, every write against an in-scope `allow`, the mounted
  surface, the per-principal caps and the ledger. `pass` / `fail` / `skip` per check, exit 1 on a
  failed check, `--json` for a pipeline, `--case` to re-check the listing hash. A tampered field
  fails even when the digest is recomputed over the edit.
- **Human queue survives a torn line.** A crash mid-append used to take down `make queue`,
  `make approve` and the browser view's job list with a `JSONDecodeError`; unreadable lines are now
  skipped and reported by `make queue`, and a new entry is never glued onto a half-written one.
  `approve latest` picks the job queued most recently (`queued_at`), not the insertion order.
- **Config that cannot work is refused.** `ActionRateAlarm` now validates `baseline`, `factor`,
  `window` and `min_samples` (a `min_samples` above the window meant the alarm could never fire and
  nothing said so), and `novelty_from_precedents` refuses a zero saturation instead of dividing by it.
- **The sweeps refuse to lie.** `eval.replay -n 0` and `--drift-from` past the end of the run are
  usage errors instead of a green run that replayed nothing; `eval.run_eval` on an empty golden set
  exits 2 with a message instead of a `ZeroDivisionError`.
- **Browser view:** a `Content-Length` header that is not a number answers 400 instead of closing the
  socket with no response.
- 86 unit tests (was 47).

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
