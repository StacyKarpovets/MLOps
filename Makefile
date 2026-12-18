SHELL := /bin/bash
COMPOSE ?= docker compose
CONFIG ?= baseline
SPLIT ?= eval
REPEAT ?= 2
LEVELS ?= 1,4,8
REQUESTS ?= 30
WARMUP ?= 2
JUDGE ?= openai
FILES ?= artifacts/eval/latest-baseline-eval.json artifacts/eval/latest-candidate-eval.json
LOAD_FILES ?= artifacts/load/final-cloudru/baseline-load.json artifacts/load/final-cloudru/candidate-load.json
JUDGE_MAX ?= 30
JUDGE_MODEL ?= $(shell v=$$(sed -n 's/^JUDGE_MODEL=//p' .env 2>/dev/null | tail -1); printf '%s' "$${v:-Qwen/Qwen3.6-35B-A3B}")
STAMP_COMMIT ?= $(shell git rev-parse --short HEAD)
DELAY ?= 0
CONCURRENCY ?=
LEVELS_TO_RUN = $(if $(CONCURRENCY),$(CONCURRENCY),$(LEVELS))

.PHONY: help ensure-env up health seed test eval load load-ci compare down clean logs ps demo demo-traces fault-retry-trace trace-metrics reload release-check restart-demo restart-dialogue-demo rollback-demo judge-review recompute verify

help:
	@echo "make up                          build and start all services (data preserved)"
	@echo "make health                      check app, dependencies and LLM configuration separately"
	@echo "make seed                        index the supplied corpus (idempotent)"
	@echo "make test                        run automated tests without paid LLM calls"
	@echo "make eval CONFIG=baseline        run the real-model evaluation (REPEAT=2 by default)"
	@echo "make eval CONFIG=candidate"
	@echo "make compare SPLIT=eval          baseline vs candidate report"
	@echo "make release-check               compact access/confirmation/memory/retry suite"
	@echo "make restart-demo                real docker compose restart + memory check"
	@echo "make restart-dialogue-demo       real docker compose restart + Postgres dialogue check"
	@echo "make judge-review FILES=...      re-run judge over saved answers"
	@echo "make recompute                   rebuild metrics from saved eval answers"
	@echo "make fault-retry-trace           regenerate reproducible mock 429 retry trace"
	@echo "make trace-metrics               summarize per-LLM-call latency/tokens/retries from saved traces"
	@echo "make load CONFIG=candidate LEVELS=1,4,8 REQUESTS=30"
	@echo "make load-ci                     add bootstrap CIs to saved load artifacts"
	@echo "make demo                        live end-to-end demonstration"
	@echo "make down                        stop services, keep volumes"
	@echo "make clean                       remove only this project's volumes and generated data"

up: ensure-env
	$(COMPOSE) up -d --build
	@echo "waiting for the app health endpoint..."
	@for i in $$(seq 1 60); do \
		if curl -sf http://127.0.0.1:8000/health >/dev/null; then echo "app is up"; exit 0; fi; \
		sleep 2; \
	done; echo "app did not become healthy; see make logs"; exit 1

ensure-env:
	@test -f .env || cp .env.example .env
	@if ! grep -Eq '^SERVICE_TOKEN=[^ ]{16,}$$' .env || grep -q 'change-me' .env; then \
		grep -v '^SERVICE_TOKEN=' .env > .env.tmp; \
		printf 'SERVICE_TOKEN=%s\n' "$$(openssl rand -hex 24)" >> .env.tmp; \
		mv .env.tmp .env; echo "generated SERVICE_TOKEN in .env"; \
	fi

health:
	@echo "== application and dependencies =="
	@curl -s http://127.0.0.1:8000/health | python3 -m json.tool
	@echo "== domain service =="
	@curl -s http://127.0.0.1:8081/health | python3 -m json.tool
	@echo "== trace viewer =="
	@echo "built-in: http://127.0.0.1:8000/traces"
	@echo "jaeger:   http://127.0.0.1:16686"

seed:
	$(COMPOSE) exec -T app python scripts/seed.py

test:
	$(COMPOSE) exec -T app python -m pytest -q

eval:
	@export CODE_VERSION=$$(git rev-parse --short HEAD 2>/dev/null || echo unknown); \
	$(COMPOSE) exec -T -e CODE_VERSION=$$CODE_VERSION -e JUDGE_MODEL=$(JUDGE_MODEL) app python scripts/eval.py --config $(CONFIG) --split $(SPLIT) --repeat $(REPEAT) --judge $(JUDGE) --judge-max $(JUDGE_MAX) --delay $(DELAY)

compare:
	$(COMPOSE) exec -T app python scripts/compare.py --split $(SPLIT)

load-ci:
	@export CODE_VERSION=$$(git rev-parse --short HEAD 2>/dev/null || echo unknown); \
	$(COMPOSE) exec -T -e CODE_VERSION=$$CODE_VERSION app python scripts/load_ci.py $(LOAD_FILES)

load:
	@export CODE_VERSION=$$(git rev-parse --short HEAD 2>/dev/null || echo unknown); \
	$(COMPOSE) exec -T -e CODE_VERSION=$$CODE_VERSION app python scripts/load.py --config $(CONFIG) --levels $(LEVELS_TO_RUN) --requests $(REQUESTS) --warmup $(WARMUP)

demo:
	$(COMPOSE) exec -T app python scripts/demo.py --config $(CONFIG)

fault-retry-trace:
	$(COMPOSE) exec -T app python scripts/fault_retry_demo.py

trace-metrics:
	python3 scripts/trace_metrics.py

demo-traces:
	@$(COMPOSE) exec -T app sh -c 'CONFIG_PATH=config/lowstep.yaml uvicorn nimbusdesk.api:app --host 127.0.0.1 --port 8002 >/tmp/lowstep-demo.log 2>&1 & pid=$$!; trap "kill $$pid 2>/dev/null || true" EXIT; for i in $$(seq 1 30); do curl -sf http://127.0.0.1:8002/health >/dev/null && break; sleep 0.5; done; python scripts/demo_traces.py --config $(CONFIG) --limit-base-url http://127.0.0.1:8002'

reload:
	@curl -s -X POST http://127.0.0.1:8000/admin/reload -H "X-Service-Token: $${SERVICE_TOKEN}" | python3 -m json.tool

down:
	$(COMPOSE) down

clean:
	$(COMPOSE) down -v
	rm -rf artifacts/eval artifacts/load artifacts/*.sqlite3 artifacts/*.json artifacts/test-traces
	rm -f traces/*.jsonl
	@echo "removed project volumes and generated evaluation/load/trace data"

restart-demo:
	python3 scripts/restart_demo.py

restart-dialogue-demo:
	@export CODE_VERSION=$$(git rev-parse --short HEAD 2>/dev/null || echo unknown); \
	CODE_VERSION=$$CODE_VERSION python3 scripts/restart_dialogue_demo.py

rollback-demo:
	@export CODE_VERSION=$$(git rev-parse --short HEAD 2>/dev/null || echo unknown); \
	CODE_VERSION=$$CODE_VERSION python3 scripts/rollback_demo.py

judge-review:
	$(COMPOSE) exec -T -e JUDGE_MODEL=$(JUDGE_MODEL) app python scripts/judge_review.py $(FILES)
	@export CODE_VERSION=$$(git rev-parse --short HEAD 2>/dev/null || echo unknown); \
	$(COMPOSE) exec -T -e CODE_VERSION=$$CODE_VERSION -e STAMP_COMMIT=$(STAMP_COMMIT) app python scripts/recompute_eval.py $(FILES)

recompute:
	@export CODE_VERSION=$$(git rev-parse --short HEAD 2>/dev/null || echo unknown); \
	$(COMPOSE) exec -T -e CODE_VERSION=$$CODE_VERSION -e STAMP_COMMIT=$(STAMP_COMMIT) app python scripts/recompute_eval.py

verify:
	python3 tools/validate_data.py
	docker compose config >/dev/null
	$(COMPOSE) exec -T app python -m pytest -q
	$(COMPOSE) exec -T app python -m pytest -q tests/test_release_smoke.py

release-check:
	$(COMPOSE) exec -T app python -m pytest -q tests/test_release_smoke.py

logs:
	$(COMPOSE) logs -f --tail=100

ps:
	$(COMPOSE) ps
