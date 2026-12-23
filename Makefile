.PHONY: test lint type datagen mcp api web demo eval eval-evolution eval-visual eval-classify eval-extract openapi check-oss

export PYTHONPATH := $(CURDIR)/src:$(CURDIR)
SPLIT ?= dev
MODE ?= team
CASE ?= data/v2/dev/dev-001
REPEAT ?= 1
EXECUTE ?= 0
AGENT ?= payment_reviewer

lint:
	uv run ruff check src tests datagen evals scripts flows

type:
	uv run mypy src/loanreview/schemas src/loanreview/rules src/loanreview/policy

test: lint type
	uv run pytest -q

datagen: data

mcp:
	uv run python -m loanreview.mcp_server

api-legacy:
	uv run uvicorn loanreview.api.app:app --host 127.0.0.1 --port 8000

api:
	uv run uvicorn loanreview.web.app:create_app --factory --host 127.0.0.1 --port 8000 --workers 1

web:
	cd web && npm run dev

demo:
	uv run python -m loanreview.devtools.demo

eval:
ifeq ($(MODE),swarm)
	uv run python -m evals.swarm_runner --split $(SPLIT) --all-dev
else ifeq ($(MODE),pipeline)
	uv run python -m evals.runner --split $(SPLIT) --mode $(MODE)
else
	uv run python -m evals.run --split $(SPLIT) --mode $(MODE) --repeat $(REPEAT) $(if $(filter 1,$(EXECUTE)),--execute,) $(if $(CASES),--cases "$(CASES)",)
endif

eval-evolution:
	uv run python -m evals.evolution

eval-visual:
	uv run python -m evals.visual

eval-classify:
	uv run python -m evals.runner --split $(SPLIT) --only classify

eval-extract:
	uv run python -m evals.runner --split $(SPLIT) --only extract

openapi:
	uv run python scripts/export_openapi.py
	cd web && npm run gen:api

check-oss:
	uv run python scripts/check_oss.py

.PHONY: data build-skill lint-skills check-skill trace mcp-check install install-skills install-mcp

data:
	uv run python -m datagen.generate --split dev --out data
	uv run python -m datagen.generate --split evolution --out data
	uv run python -m datagen.build --out data/v2

data-v2:
	uv run python -m datagen.build --out data/v2

build-skill:
	uv run python scripts/build_swarm_skill.py

lint-skills:
	uv run python scripts/check_skills.py

check-skill:
	uv run python scripts/build_swarm_skill.py --check
	uv run python scripts/check_skills.py

trace:
	uv run python scripts/trace.py --out docs/requirements-trace.md

mcp-check:
	uv run python -m loanreview.mcp_server --check

install: check-skill mcp-check install-skills install-mcp

install-skills:
	uv run python scripts/install_skills.py $(if $(DESTINATION),--destination "$(DESTINATION)",)

install-mcp:
	uv run python scripts/print_mcp_config.py

.PHONY: smoke-agent eval-rules run
run:
	uv run python -m loanreview.harness.run_case --spawn-mcp --case-dir "$(CASE)"

smoke-agent:
	uv run python scripts/agent_service_smoke.py $(if $(OUT),--out "$(OUT)",)

eval-rules:
	uv run python -m evals.run_rules_only --truth-mode --split $(SPLIT)

eval-rules-legacy:
	uv run python -m evals.runner --split dev --mode pipeline

.PHONY: data-v2 eval-rules-legacy eval-agent eval-tool-choice accept-baseline acceptance workswarm-check experience count-loc package
eval-agent:
	uv run python -m evals.run_agent --agent "$(AGENT)" $(if $(CASES),--cases "$(CASES)",) $(if $(filter 1,$(EXECUTE)),--execute,)

eval-tool-choice:
	uv run python -m evals.tool_choice $(if $(filter 1,$(EXECUTE)),--execute,)

accept-baseline:
	uv run python -m evals.report --accept "$(REPORT)" --reviewer "$(REVIEWER)" --sha256 "$(SHA256)"

acceptance:
	uv run python scripts/offline_acceptance.py --out "$(OUT)"

workswarm-check:
	uv run python scripts/probe_workswarm.py $(if $(OUT),--out "$(OUT)",)

experience:
	uv run python -m loanreview.harness.experience_cli $(ARGS)

count-loc:
	uv run python scripts/count_loc.py $(if $(OUT),--out "$(OUT)",)

package:
	uv run python scripts/package_delivery.py --out "$(OUT)"

.PHONY: eval-final
eval-final:
	uv run python -m evals.final $(ARGS)

.PHONY: pull-evolutions flow-smoke
pull-evolutions:
	uv run python scripts/pull_evolutions.py --source "$(SOURCE)" $(ARGS)

flow-smoke:
	uv run python scripts/flow_smoke.py --with-human $(if $(OUT),--out "$(OUT)",)

.PHONY: eval-evolution-agents compare-orchestration
eval-evolution-agents:
	uv run python -m evals.evolution_agents $(if $(filter 1,$(EXECUTE)),--execute,) $(if $(OUT),--out-dir "$(OUT)",)

compare-orchestration:
	uv run python -m evals.compare_orchestration --team-report "$(TEAM_REPORT)" --flow-report "$(FLOW_REPORT)" --output "$(if $(OUT),$(OUT),evals/reports/orchestration-comparison.json)"
