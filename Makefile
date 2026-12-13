# kittysense dev commands. Config comes from .env (copy .env.example + stack/.env.example).
SHELL := /bin/bash
ENV_FILE ?= .env
COMPOSE  := docker compose -f stack/docker-compose.yml --env-file $(ENV_FILE)
PROFILES ?=
PROFILE_FLAGS := $(foreach p,$(PROFILES),--profile $(p))
PYTHON   ?= python3
SCENARIO ?= cat_arrives
RATE     ?= 10
MODE     ?= compact
DURATION ?= 300

.PHONY: help env passwd up up-all down logs ps smoke sim test test-py

help:
	@echo "make up [PROFILES='ha influx grafana']  start mosquitto (+ optional profiles)"
	@echo "make down                               stop everything (all profiles)"
	@echo "make smoke                              broker auth + contract topic smoke test"
	@echo "make sim SCENARIO=.. RATE=.. MODE=.. DURATION=..   run simulator/ against the broker"
	@echo "make test                               pytest simulator/ eval/ (skips if absent)"
	@echo "make passwd                             regenerate mosquitto passwd from .env"

env:
	@test -f $(ENV_FILE) || { echo "missing $(ENV_FILE): cp .env.example .env and append stack/.env.example"; exit 1; }

stack/mosquitto/config/passwd: | env
	stack/scripts/gen-passwd.sh

passwd: env
	stack/scripts/gen-passwd.sh

up: env stack/mosquitto/config/passwd
	@for p in $(PROFILES); do \
	  case $$p in ha) test -d ha || { echo "ha/ not present yet (ticket C)"; exit 1; };; \
	  grafana) test -d grafana/provisioning || { echo "grafana/provisioning not present yet (ticket D)"; exit 1; };; esac; \
	done
	$(COMPOSE) $(PROFILE_FLAGS) up -d --wait

up-all:
	$(MAKE) up PROFILES="ha influx grafana"

down:
	$(COMPOSE) --profile ha --profile influx --profile grafana down

logs:
	$(COMPOSE) $(PROFILE_FLAGS) logs -f

ps:
	$(COMPOSE) --profile ha --profile influx --profile grafana ps

smoke: env
	stack/scripts/smoke-test.sh

sim: env
	@test -d simulator || { echo "simulator/ not present yet (ticket A)"; exit 1; }
	set -a; source $(ENV_FILE); set +a; \
	  $(PYTHON) -m simulator --scenario $(SCENARIO) --rate $(RATE) --mode $(MODE) --duration $(DURATION)

test: test-py

test-py:
	@dirs=""; for d in simulator eval; do \
	  if [ -d $$d ] && find $$d \( -name 'test_*.py' -o -name '*_test.py' \) | grep -q .; then dirs="$$dirs $$d"; fi; \
	done; \
	if [ -z "$$dirs" ]; then echo "no tests found in simulator/ or eval/ - skipping"; else $(PYTHON) -m pytest -q $$dirs; fi
