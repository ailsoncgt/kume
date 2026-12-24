# Kume Backend — instruções do projeto

Backend Django do Kume (app de scan de produtos alimentícios). Leia `README.md`, `kume_endpoints.md` e os planos em `.copilot/plans/` antes de mudanças maiores.

## Stack e ambiente

- Python 3.15, Django 6.1.4 + DRF, PostgreSQL 19, Valkey 9.2 (cache/broker), Celery worker/beat, Firebase Admin, Open Food Facts v3.6, App Store/Google Play, Bedrock, Pillow.
- Tudo roda em Docker Compose; o código é montado em `/app`. **Não rode Python/Django no host.**
- Hosts: API `http://localhost:8001` (`app` :8000), Postgres `5434`, Valkey `6381`. Serviços: `app`, `worker`, `beat`, `postgres`, `valkey`.
- Comandos principais:
  - Testes: `docker compose exec -T app pytest -q`
  - Cobertura: `docker compose exec -T app pytest -q --cov=. --cov-report=term-missing`
  - Lint: `docker compose exec -T app ruff check .`
  - Migrações: `docker compose exec -T app python manage.py makemigrations` / `migrate`
  - Health: `curl -s http://localhost:8001/health`
  - E2E (destrutivo, Firebase real): `docker compose exec -T app python scripts/e2e_smoke.py`
- `app` recarrega código automaticamente (runserver); mudanças em `.env` exigem `docker compose up -d --force-recreate app worker beat`. `worker`/`beat` precisam de restart manual após mudanças em tasks/serviços.
- Testes usam `kume.settings.test`: Firebase fake, lojas fake, Celery eager, OFF desligado, Valkey DB 15, PostgreSQL real em transação.

## Estrutura

Apps na raiz: `core` (BaseModel UUIDv7, erros, outbox, paginação), `accounts` (User, perfil, settings, Firebase), `profiles` (Perfis v1), `content` (config, categorias, metodologia, `/core/*`), `catalog` (produtos, aditivos, OFF, busca, alternativas), `scoring` (quality/for_you/safety), `library` (histórico/favoritos/lista), `contributions`, `sharing`, `notifications`, `subscriptions`, `family`, `insights`, `offline`, `gamification`, `ledger`, `backoffice`, `integrations`.

## Convenções essenciais

- **IDs:** PK UUIDv7 (`core.models.BaseModel`); API sempre usa UUID completo, sem `short_id`/prefixos. Share link: `https://kume.app/p/{slug}-{uuid}`.
- **Erros:** envelope `{code, detail, ...extras}` via `core.exceptions`. `VALIDATION_ERROR` (`errors` por campo) e `INVALID_ANSWER` (quiz Perfis v1). Códigos: `UNAUTHENTICATED`, `USER_NOT_FOUND`, `PRODUCT_NOT_FOUND`+`queue_status`, `PREMIUM_REQUIRED`, `LEVEL_REQUIRED`, `STAFF_REQUIRED`, `RATE_LIMITED`.
- **Camadas:** views finas; regra de negócio/transações em `services.py`; engines puras sem Django quando aplicável (`scoring/engine.py`, `profiles/engine.py`); `transaction.atomic` para escritas multi-etapa; `core.services.emit_event` para outbox; `core.tasks.enqueue` para Celery.
- **Paginação:** `{count, page, page_size, total_pages, next, previous, results}`.
- **Auth:** Bearer Firebase ID token; login 404 `USER_NOT_FOUND` se não há conta; signup `POST /users/` idempotente (201 cria / 200 existente); claims do token preenchem nome/e-mail. Testes usam `FIREBASE_AUTH_FAKE=true`.
- **Idiomas:** pt-BR padrão e inglês para `for_you.reasons`, `safety` e todo o contrato Perfis v1. Idioma vem de `UserSettings.language` (logado), `language` no corpo ou `Accept-Language` (anônimo). Códigos/labels são estáveis; textos de exibição ficam no catálogo.
- **Compatibilidade:** campos legados de `UserProfile` (`goal`, `restrictions`, `allergies`, `avoid_additives`) continuam aceitos. Não quebre contrato sem versão explícita. Evite imports circulares (imports locais quando necessário).
- **`library`** é o nome do app de favoritos/histórico/lista (evita conflito com `collections` da stdlib). Use `requirements.txt` (não uv).

## Perfis v1 e scoring

- Versão `perfis-v1`; catálogo único em `profiles/catalog.py`. 6 perfis em ordem fixa: `protector`, `selective`, `performance`, `investigator`, `transformer`, `conscious`.
- 1 pt = 420 unidades; P1=6 pts, P2=3, P3=2, P4=+1/item (cap 2), P5=0/2/12. <3 pts => `incomplete`/`conscious`, `show_composition: false`, destaque `Equilíbrio`, plano vazio, override ignorado. Secundário >=25%; desempate P1 ↓ depois ordem fixa; composição por maior resto.
- `chosen_profile` difere do calculado => `primary_source: "chosen"`; igual => `"calculated"`, sem override/evento. Eventos: `profile.switched`, `profile.primary_changed`, `profile.recalculated`, `user.profile_updated`.
- Restrições P4: `allergies` > `intolerances` > `preferences` em conflito; códigos internos em inglês; `{"none": true}` sozinho é válido e conta como respondida; `reasons` P4 agregado com `min(itens, 2)`.
- Persistência: `profiles.ProfileIdentity` (versão, answers canônicas, chosen_profile, snapshot result); `UserProfile` espelha campos novos + legados derivados. Cadastro com `answers` define perfil completo; `PUT /users/profile/` aceita `answers`+`chosen_profile`, só `chosen_profile`, ou legado, com flags `primary_changed`/`profile_switched`.
- Recálculo em lote: `profiles.tasks.recalculate_all_profiles` (versões anteriores; `force=True` opcional).
- Scoring: perfil motivacional não muda qualidade/`for_you`/`safety`; scoring usa campos tipados do quiz (`goals`, `priorities`, `intolerances`, `preferences`) sem contar em dobro espelhos legados. Alergias = alerta alto (traços médio), intolerâncias = médio/baixo em traços, preferências entram em compatibilidade e não em segurança; conflito de restrição força `for_you.label = "avoid"`. Preserve textos e regressões dos testes.

## Banco, testes e entrega

- Models herdam `BaseModel`; JSONFields com default adequado; FK de dados do usuário `CASCADE`; admin registrado quando aplicável.
- Migrações sempre pelo container. Em dev é permitido resetar banco/migrações para manter histórico limpo, mas é **destrutivo**: avise/confirme antes de dropar schema, apagar migrações ou rodar `flush`; nunca em produção. Gere e rode `migrate`; após E2E/testes destrutivos limpe banco de dev e `media/`.
- Testes em `tests/`; use `tests/helpers.py` e fixtures de `tests/conftest.py`. Cubra caminho feliz, erros/validação, auth, eventos/tasks e idiomas. Gates: `pytest -q` (297 testes, ~91% cobertura) e `ruff check .` dentro do container.
- Storage em `integrations/storage.py`: `filesystem` em dev/testes e `s3` em produção (buckets privado/público, presigned URLs, task role). Produção usa `Dockerfile.prod`, `gunicorn.conf.py`, `entrypoint.prod.sh` e `kume.settings.prod`; Sentry opcional via `SENTRY_DSN`.
- Mudou endpoint/contrato? Atualize `scripts/e2e_smoke.py` e a collection Postman **Kume API - Backend** (workspace *Lucas Zacarias's Workspace*), preservando exemplos existentes quando não for possível atualizar/remover. Atualize README/planos quando a decisão for relevante.
- E2E usa Firebase real e banco de dev: só rodar com containers saudáveis e banco limpo; limpar depois.

## Segurança e git

- `.env` e `kume-dev-firebase-adminsdk-*.json` têm credenciais reais de dev e são ignorados pelo git. **Nunca** imprima, logue, copie ou commite segredos; prefira `.env.example`/README. Redija saídas sensíveis.
- Não faça commit/push, `git reset --hard`, `git clean -fd` ou `docker compose down -v` sem pedido/confirmação. Não sobrescreva mudanças do usuário.
- Prioridade de segurança alimentar: alergias/restrições nunca perdem prioridade para preferências ou estética.
