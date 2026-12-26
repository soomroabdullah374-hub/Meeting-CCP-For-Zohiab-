COMPOSE = docker compose
JITSI = cd jitsi/docker-jitsi-meet && docker compose -f docker-compose.yml -f whiteboard.yml
export DOCKER_BUILDKIT = 1

.PHONY: env jitsi build up down logs check-keys test test-python test-js lint

env:            ## Create .env. Optional: make env HOST=lan.example.com LAN_IP=192.168.1.20
	@./scripts/make-env.sh "$(HOST)" $(LAN_IP)

jitsi:          ## Fetch, configure and start Jitsi
	./jitsi/setup.sh
	$(JITSI) up -d

build:          ## Build every image, the runner's three included
	$(COMPOSE) --profile images build

up:             ## Start the panel (after make jitsi and make build)
	$(COMPOSE) up -d

down:           ## Stop the panel and Jitsi
	-$(COMPOSE) down
	-$(JITSI) down

logs:
	$(COMPOSE) logs -f --tail 100

check-keys:     ## Try each API key in .env with one small real request
	docker run --rm --user "$$(id -u):$$(id -g)" --env-file .env -v "$$PWD:/repo" ccp-agent python /repo/spikes/check_keys.py

test: test-python test-js

test-python:    ## One suite for each part; they don't depend on each other
	cd common && python -m pytest -q
	cd panel/backend && python -m pytest -q
	cd runner && python -m pytest -q
	cd egress && python -m pytest -q
	cd agent && python -m pytest -q

test-js:
	cd agent/botpage && npm run typecheck && npm test && npm run build && npm run scan
	cd panel/frontend && npm run typecheck && npm test && npm run build

lint:
	ruff check . && ruff format --check .
