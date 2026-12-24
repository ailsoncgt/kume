COMPOSE=docker compose

up:
	$(COMPOSE) up -d --build

down:
	$(COMPOSE) down

build:
	$(COMPOSE) build

ps:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs -f --tail=200

test:
	$(COMPOSE) exec app pytest

migrate:
	$(COMPOSE) exec app python manage.py migrate

makemigrations:
	$(COMPOSE) exec app python manage.py makemigrations

shell:
	$(COMPOSE) exec app python manage.py shell

bash:
	$(COMPOSE) exec app sh

health:
	curl -s http://localhost:8001/health
