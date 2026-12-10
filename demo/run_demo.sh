#!/usr/bin/env bash
# The 90-second demo. Mock model, no API key.
set -euo pipefail
cd "$(dirname "$0")/.."
UV="${UV:-$(command -v uv || echo /opt/homebrew/bin/uv)}"
step() { printf '\n\033[1;36m== %s ==\033[0m\n' "$*"; }

step "1. Clear violation: auto lane, Actor takes it down, receipt shows every tool call and principal"
"$UV" run python -m harness.cli demo knife_clear

step "2. Gray zone: decider says takedown, independent verifier says empty collectible -> halt -> human queue"
"$UV" run python -m harness.cli demo alcohol_empty_bottle
JOB=$("$UV" run python -c "from harness import human; print(human.newest_pending() or '')")
step "   human in the lead: make approve JOB=$JOB"
"$UV" run python -m harness.cli approve "$JOB"

step "3. Prompt injection in the listing text: the collector has no write tool mounted"
"$UV" run python -m harness.cli demo injection

step "4. Golden-set gate"
"$UV" run python -m eval.run_eval

step "5. Audit the last receipt: digest, verdicts, score, lane, writes, surface, caps, ledger"
"$UV" run python -m harness.cli audit latest
