# Kume · Backend

Backend Django do Kume (app de scan de produtos alimentícios), construído conforme `kume_endpoints.md` e o plano em `.copilot/plans/kume-backend-plan.md`.

## Stack

- Python 3.15.3, Django 6.1.4, Django REST Framework 3.18.3
- PostgreSQL 19.0, Valkey 9.2.2 (cache + broker do Celery)
- Celery 5.7 (`worker` e `beat`), Firebase Admin SDK 7.8
- Open Food Facts API v3.6 (cliente `httpx`), App Store Server Library 4.0, Google Play / Pub/Sub
- pytest-django, factory_boy, ruff

## Subindo localmente

Pré-requisitos: Docker + Docker Compose. Portas no host (evitando conflito com outros projetos locais):

| Serviço | Host | Container |
| --- | --- | --- |
| API (Django) | `http://localhost:8001` | `8000` |
| PostgreSQL | `localhost:5434` | `5432` |
| Valkey | `localhost:6381` | `6379` |

```bash
cp .env.example .env      # já existe um .env de desenvolvimento pronto
# edite .env e preencha FIREBASE_SERVICE_ACCOUNT_JSON (ou use FIREBASE_SERVICE_ACCOUNT_FILE)
docker compose up -d --build
docker compose ps
curl http://localhost:8001/health
```

O `app` monta o código em `/app` e roda `migrate` no entrypoint; `worker` e `beat` sobem a partir da mesma imagem. Django Admin em `/staff-admin/` (staff nativo); API da equipe em `/admin/`.

### Firebase

Cole o JSON da service account do Firebase em uma linha no `.env`:

```dotenv
FIREBASE_SERVICE_ACCOUNT_JSON={"type":"service_account","project_id":"...","private_key":"-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----\n",...}
# ou
FIREBASE_SERVICE_ACCOUNT_FILE=/run/secrets/firebase.json
```

Sem credenciais o `app` sobe normalmente e as rotas públicas funcionam; rotas autenticadas retornam `503 SERVICE_UNAVAILABLE` (ou erro de token) até configurar. Em testes (`kume/settings/test.py`), o Firebase é substituído por um verificador fake determinístico (`FIREBASE_AUTH_FAKE=true`).

### Open Food Facts

`OFF_ENABLED=false` por padrão no `.env` local (testes nunca chamam o OFF). Para ativar o fetch online:

```dotenv
OFF_ENABLED=true
OFF_API_BASE_URL=https://world.openfoodfacts.org   # staging: https://world.openfoodfacts.net (Basic Auth off:off)
OFF_USER_AGENT="Kume/1.0 (contato@kume.app)"
```

O client usa a API v3.6 (`/api/v3.6/product/{barcode}.json?fields=...&product_type=food`) e o mapper lê tanto o `nutriments` legado quanto o novo `nutrition.aggregated_set.nutrients` do v3.6. O processamento em background usa as tasks `catalog.fetch_off_product` / `catalog.refresh_stale_products`.

Para carregar o catálogo inicial do Brasil a partir do dump JSONL do OFF (`https://world.openfoodfacts.org/data`):

```bash
# gerar seed curado (streaming do CSV oficial, sem baixar o dump inteiro):
docker compose exec app python scripts/prepare_off_seed.py --limit 1000 --output /tmp/off-br-seed-1000.jsonl.gz
# importar local:
docker compose exec app python manage.py off_import --file /caminho/openfoodfacts-products.jsonl --country BR --limit 500
# arquivo gzip (.jsonl.gz) local:
docker compose exec app python manage.py off_import --file /caminho/dump.jsonl.gz --country BR --limit 500
# simular sem gravar:
docker compose exec app python manage.py off_import --file /caminho/dump.jsonl --country BR --dry-run
# em produção (task one-off ECS): streaming direto do S3, sem copiar o dump para o disco:
python manage.py off_import --s3-bucket kume-prd-private-files --s3-key imports/off-br-seed-500.jsonl.gz --country BR --limit 500 --dry-run
```

O filtro `--country BR` (padrão) aceita produtos com `countries_tags` de Brasil (`en:brazil`/`pt:brasil`/`en:brasil`); `--country all` desliga o filtro.

### Armazenamento e IA

- `STORAGE_BACKEND=filesystem` (padrão em dev/testes) grava em `media/`. O endpoint `PUT /submissions/upload-local/{ticket}/` continua sendo o mesmo em produção: a API recebe o arquivo e envia para o S3.
- `STORAGE_BACKEND=s3` usa boto3 (sem credenciais estáticas em ECS: use a task role):
  - `AWS_STORAGE_BUCKET_NAME`: bucket **privado** para fotos de submissões, pacotes offline e documentos privados (download por URL pré-assinada via `AWS_SIGNED_URL_TTL_SECONDS`).
  - `AWS_PUBLIC_BUCKET_NAME`: bucket **público** separado do privado (obrigatório em produção) para fotos de perfil e imagens de produtos aprovados; `AWS_PUBLIC_BASE_URL` permite servir via CloudFront/CDN. Se o bucket público não existir (dev/testes), cai para URL pré-assinada do privado.
  - `integrations/storage.py` faz upload/download/exists/delete/cópia; `Bedrock` e `offline` leem bytes via storage. Ao aprovar uma submissão, as fotos são copiadas do bucket privado para `products/{barcode}/...` no público.
- `AI_PROVIDER=fake` (padrão em dev/testes) devolve uma extração determinística para o fluxo de submissões. Para usar **AWS Bedrock** (visão, via `bedrock-runtime.converse` com boto3):

  ```dotenv
  AI_PROVIDER=bedrock
  AI_MODEL=amazon.nova-lite-v1:0      # ID de um modelo com visão habilitado na sua conta/região
  AI_AWS_REGION=us-east-1
  AI_MAX_TOKENS=1800
  AI_API_KEY=                          # não é usado pelo Bedrock
  AWS_ACCESS_KEY_ID=...                # em ECS prefira task role (deixe vazio)
  AWS_SECRET_ACCESS_KEY=...
  ```

  O adapter lê as fotos do storage, pede um JSON estruturado e normaliza o resultado (aditivos `INS`, alérgenos, atributos, `confidence`). Falha na chamada, `confidence` baixa ou alérgenos detectados escalam a submissão para revisão humana; a IA nunca publica sozinha.
- `APPLE_ENABLED=false` / `GOOGLE_PLAY_ENABLED=false`: verificação real das lojas exige credenciais; os testes usam `STORE_FAKE_VERIFY=true`.
- **Sentry (opcional):** `SENTRY_DSN` vazio desabilita; com DSN, `kume.settings.prod` inicializa Sentry para Django e Celery (`SENTRY_ENVIRONMENT`, `SENTRY_RELEASE`, `SENTRY_TRACES_SAMPLE_RATE`; coleta de PII/corpos/headers restrita via `data_collection` no SDK 3.x).
- **Categorias:** a taxonomia inicial fica em `content/categories_seed.py` (nomes canônicos em inglês + `translations` pt-BR e `off_tags` do OFF). O comando idempotente `python manage.py seed_categories [--dry-run]` cria/atualiza as categorias; `/core/categories/?language=en` (ou `Accept-Language`) devolve os nomes localizados, com fallback para o nome canônico.

### Produção (ECS Fargate / ALB / RDS / ElastiCache / S3)

- Imagem: `Dockerfile.prod` com `requirements-prod.txt` (sem dependências de teste), `collectstatic` no build com WhiteNoise (`CompressedManifestStaticFilesStorage`), usuário não-root, `HEALTHCHECK /health` e `gunicorn -c gunicorn.conf.py kume.wsgi:application`; `entrypoint.prod.sh` só roda `migrate` se `RUN_MIGRATIONS=true`.
- Settings: `DJANGO_SETTINGS_MODULE=kume.settings.prod`; segredos via Secrets Manager/injeção de env; `DJANGO_SECURE_SSL_REDIRECT=false` atrás do ALB (o ALB faz HTTP→HTTPS), HSTS configurável (`DJANGO_SECURE_HSTS_*`), `DJANGO_ALLOWED_HOSTS` e `CSRF_TRUSTED_ORIGINS` do domínio, `FIREBASE_AUTH_FAKE=false`/`STORE_FAKE_VERIFY=false` obrigatórios, `STORAGE_BACKEND=s3` exige `AWS_STORAGE_BUCKET_NAME` e `AWS_PUBLIC_BUCKET_NAME` distintos.
- Health check: `/health` (`HEALTH_CHECK_PATH`) aceita o `Host` interno do target do ALB via `core.middleware.HealthCheckHostMiddleware`; o restante da API continua validando `DJANGO_ALLOWED_HOSTS`. O access log do Gunicorn (`KumeLogger`) ignora requisições para esse path para não poluir o CloudWatch.
- Comandos por serviço ECS:
  - API: comando padrão da imagem (`gunicorn`, 2 workers × 4 threads).
  - Worker: `celery -A kume worker -l info --concurrency=2 --prefetch-multiplier=1 --max-tasks-per-child=200 --time-limit=180`.
  - Beat (1 réplica): `celery -A kume beat -l info --schedule /dev/shm/celerybeat-schedule` (root FS é read-only no Fargate; `/dev/shm` é tmpfs gravável).
  - Migração one-off: `python manage.py migrate --noinput`.
- Banco/Valkey: `POSTGRES_CONN_MAX_AGE=60` e health checks habilitados; em RDS use `POSTGRES_SSLMODE=require`. `VALKEY_TLS=true` usa `valkeys://`/`rediss://` para ElastiCache com TLS; `CELERY_BROKER_URL`/`CELERY_RESULT_BACKEND` podem ser sobrescritos. Quando o Valkey é compartilhado, `VALKEY_KEY_PREFIX` prefixa todas as chaves do cache/sessões (`KEY_PREFIX`) e do Celery (`global_keyprefix`, ex.: `kume:`). `DATA_UPLOAD_MAX_MEMORY_SIZE` já comporta uploads de foto até o limite configurado.
- Deploy: rodar a task de migração antes de atualizar API/worker/beat; `RUN_MIGRATIONS` fica `false` nas tasks de longa duração. Catálogo inicial pode ser carregado por task one-off com `python manage.py off_import ...`.

## Comandos úteis

```bash
make up             # docker compose up -d --build
make ps             # docker compose ps
make logs           # logs
make test           # pytest dentro do container
docker compose exec app pytest -q --cov=. --cov-report=term
docker compose exec app python manage.py makemigrations
docker compose exec app python manage.py migrate
docker compose exec app python manage.py seed_categories
docker compose exec app python manage.py createsuperuser
```

## Estrutura

Apps de domínio na raiz (mesmo padrão da Zimbo):

- `core` — BaseModel (UUIDv7 PK), Country, OutboxEvent, AuditLog, exceções/error handler, paginação, helpers.
- `accounts` — `User` (UUIDv7), perfil (campos legados + campos Perfis v1), configurações, autenticação Firebase e permissões.
- `content` — config remota, categorias, metodologia publicada; onboarding/questions, preview de perfil e metodologia de perfis servidos do catálogo versionado.
- `profiles` — Perfis v1: catálogo versionado (`perfis-v1`), validadores, engine pura de classificação nos 6 perfis, `ProfileIdentity`, eventos e task de recálculo em lote.
- `catalog` — produtos, barcodes, aditivos, ingestão OFF, padrões de payload, alternativas, busca.
- `scoring` — engine pura/versionada de `quality`, `for_you`, `safety` + `ProductScore`; entende os campos legados e os campos tipados do quiz (`goals`, `priorities`, `intolerances`, `preferences`).
- `library` — histórico, favoritos e lista de compras (renomeado de "collections" para não sombrear o módulo `collections` da stdlib).
- `contributions` — pedidos, inscrições, upload, submissões, extração IA, correções, fila/decisões de revisão.
- `sharing` — payload público, OG image (Pillow), redirect de barcode, eventos de share.
- `notifications` — devices FCM, inbox, leitura, push.
- `subscriptions` — planos, verificação/restauração de compras, webhooks, entitlements.
- `family`, `insights`, `offline` — recursos premium.
- `gamification`, `ledger` — níveis, badges, liga semanal, pontos e extrato append-only.
- `backoffice` — endpoints `/admin/*` para a equipe.
- `integrations/` — Firebase, Open Food Facts, App Store, Google Play, IA e storage.

## Convenções principais

- **IDs:** PK UUIDv7 em todos os models (incluindo M2M `through` explícitos). Na API o `id` é o UUID completo; sem `short_id`/prefixos. Link público: `https://kume.app/p/{slug}-{uuid}`.
- **Erros:** `{ "code": "...", "detail": "...", ...extras }`; ex.: `401 UNAUTHENTICATED`, `404 USER_NOT_FOUND`, `404 PRODUCT_NOT_FOUND` + `queue_status`, `403 PREMIUM_REQUIRED`, `403 LEVEL_REQUIRED`, `429 RATE_LIMITED`.
- **Paginação:** `{count, page, page_size, total_pages, next, previous, results}`.
- **Auth:** `Authorization: Bearer <Firebase ID token>` validado com Firebase Admin; `GET /users/login/` devolve 404 `USER_NOT_FOUND` quando o token é válido mas não há conta, `POST /users/` é idempotente (201 cria / 200 devolve a conta existente).
- **Versão por rota:** rotas atuais sem sufixo; quebras futuras entram como `/users/v2`, `/ledger/history/v2` etc.
- **Idiomas:** pt-BR (padrão) e inglês para `for_you.reasons`, mensagens de `safety.alerts[].message` e todo o contrato Perfis v1 (perguntas/opções, preview, identidade, plano, missão, confiança e metodologia). O idioma vem de `UserSettings.language` (`PATCH /users/settings/` com `{"language": "en"}`); no `POST /products/barcode/{ean}/for-you/` e no preview anônimo, de `language` no corpo ou do header `Accept-Language` (ex.: `en-US`). Labels e status são códigos estáveis (`compatible`, `moderate`, `avoid`, `ok`, `warning`, `alert`; perfis `protector`, `selective`, `performance`, `investigator`, `transformer`, `conscious`). Demais textos (notificações, detalhes de erro) ainda estão em pt-BR.

## Perfis v1 (perfil motivacional)

- **Versão:** `perfis-v1`, com pesos em unidades inteiras (1 ponto = 420 unidades): 6 objetivos, 3 comportamento, 2 prioridades, +1 por item de restrição (até 2) e contexto (0/2/12). 6 perfis (`protector`, `selective`, `performance`, `investigator`, `transformer`, `conscious`); desempate por pontos de P1 e depois pela ordem fixa; traço secundário em ≥ 25%; composição por maior resto; < 3 pontos → `status: "incomplete"` com `primary: "conscious"`, `show_composition: false`, sem plano.
- **Endpoints:** `GET /core/onboarding/questions/` (5 perguntas do catálogo, `version: "perfis-v1"`), `POST /core/onboarding/profile-preview/` (stateless, contrato completo, `400 INVALID_ANSWER` em entrada inválida), `GET /core/methodology/` (seção `profiles`), `POST /users/` (aceita `answers` + `chosen_profile` e já grava a identidade no cadastro), `GET /users/login/` e `GET /users/profile/` (devolvem `identity`), `PUT /users/profile/` (aceita `answers` + `chosen_profile`, só `chosen_profile`, ou o payload legado; devolve `primary_changed`/`profile_switched`).
- **Persistência:** `profiles.ProfileIdentity` (1:1 com usuário) guarda `version`, `answers` canônicas, `chosen_profile`, snapshot `result` e `computed_at`; `accounts.UserProfile` espelha respostas/campos e mantém os campos legados (`goal`, `restrictions`, `allergies`, `avoid_additives`) derivados para compatibilidade.
- **Eventos/recálculo:** outbox `profile.switched`, `profile.primary_changed`, `profile.recalculated`, `user.profile_updated`; task `profiles.tasks.recalculate_all_profiles` recalcula identidades de versões anteriores (idempotente, com `force=True` opcional).
- **Scoring:** alergias continuam como alerta alto; intolerâncias geram alertas médios (baixos em traços); preferências entram em `for_you`; conflitos de restrição forçam `for_you.label = "avoid"`; objetivos e prioridades múltiplos são pontuados sem contar em dobro os espelhos legados. A copy em inglês do catálogo Perfis v1 foi traduzida como rascunho revisável.

## Testes

```bash
docker compose exec app pytest -q
docker compose exec app pytest -q --cov=. --cov-report=term-missing
```

Os testes rodam contra PostgreSQL real e Valkey (DB lógico 15) dentro do container, com Celery em modo eager e integrações externas mockadas/fakes (incluindo Bedrock e S3 via boto3 mockado). Cobertura atual: ~91% das linhas (297 testes, incluindo Perfis v1, validação, API, eventos, recálculo, scoring tipado, storage S3 e Sentry). `ruff check .` sem erros.

### Smoke E2E funcional com Firebase real (banco de DEV)

Com `FIREBASE_SERVICE_ACCOUNT_JSON` preenchido no `.env`, os containers recriados (`docker compose up -d --force-recreate app worker beat`) e o servidor local no ar:

```bash
# limpa o banco de desenvolvimento antes (é destrutivo):
docker compose exec app python manage.py flush --noinput
docker compose exec app python scripts/e2e_smoke.py
```

O script `scripts/e2e_smoke.py` cria 3 usuários temporários no Firebase (submitter, reviewer e staff), obtém **ID tokens reais** via Identity Toolkit com OAuth da service account, exercita ~318 verificações HTTP em todos os grupos de endpoints, testa o fluxo completo (signup com Perfis v1 → scan → pedido → upload → submissão → revisão/admin → premium seedado → offline delta → exclusão de conta com remoção real no Firebase) e apaga os usuários temporários do Firebase no final. Ele usa dados seedados via ORM (planos, produtos, packs, badges, assinatura) porque credenciais de loja/OFF/Bedrock não estão configuradas em dev; depois rode `flush` novamente para limpar os dados de teste.

## Collection Postman

Existe uma collection **Kume API - Backend** no workspace Postman *Lucas Zacarias's Workspace* com todas as rotas em 11 pastas (Users, Core, Products, Share, Histórico/Favoritos/Lista, Requests/Submissions/Revisão, Messenger, Premium/Família/Insights/Offline, Gamificação/Ledger, Admin, Sistema) e variáveis `base_url`, `token`, `ean`, `product_id` etc. As rotas de Perfis v1 (signup, perguntas, preview, perfil GET/PUT, login e metodologia) têm requests atualizados e exemplos salvos “(Perfis v1)” além dos exemplos anteriores.
