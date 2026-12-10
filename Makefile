# One command per thing. Everything runs on the deterministic mock model by default (no API key).
UV    ?= $(shell command -v uv 2>/dev/null || echo /opt/homebrew/bin/uv)
CASE  ?= knife_clear
JOB   ?= latest
MODEL ?= mock
export MODEL

.PHONY: help demo audit eval replay approve view queue test context demo-all ui clean

help:
	@echo "make demo CASE=knife_clear|alcohol_empty_bottle|injection   run one job, write a receipt"
	@echo "make audit JOB=<job_id>|latest [CASEFILE=demo/cases/x.json]  re-check a receipt: integrity, score, lane, writes"
	@echo "make approve JOB=<job_id>|latest [ACTION=open_case|takedown|no_action]   resolve a queued job"
	@echo "make view JOB=<job_id>|latest     render a receipt as a timeline"
	@echo "make queue                        list pending human-queue jobs"
	@echo "make eval [MODEL=mock|openai|anthropic|ollama]   golden-set gate (fails < 0.85 precision)"
	@echo "make replay [DRIFT=1] [NOVELTY=0] 500-listing replay with the action-rate alarm"
	@echo "make context CASE=...             context-assembly token budget per agent"
	@echo "make demo-all                     the 90-second script (demo/run_demo.sh)"
	@echo "make test                         unit tests"
	@echo "make ui                           browser view on http://127.0.0.1:8766"

demo:
	$(UV) run python -m harness.cli demo $(CASE) $(if $(FULL),--full,)

audit:
	$(UV) run python -m harness.cli audit $(JOB) $(if $(CASEFILE),--case $(CASEFILE),) $(if $(JSON),--json,)

approve:
	$(UV) run python -m harness.cli approve $(JOB) $(if $(ACTION),--action $(ACTION),) $(if $(BY),--by $(BY),)

view:
	$(UV) run python -m harness.cli view $(JOB)

queue:
	$(UV) run python -m harness.cli queue

eval:
	$(UV) run python -m eval.run_eval --model $(MODEL)

replay:
	$(UV) run python -m eval.replay $(if $(DRIFT),--drift,) $(if $(filter 0,$(NOVELTY)),--no-novelty,)

context:
	$(UV) run python -m context.assemble demo/cases/$(CASE).json

demo-all:
	bash demo/run_demo.sh

test:
	$(UV) run pytest -q

ui:
	$(UV) run python ui/server.py

clean:
	rm -f receipts/*.json human/queue.jsonl
