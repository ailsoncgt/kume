# Kume · Plano completo do backend

**Status:** implementado em 22/12/2026 (ver seção 18) — containers `app`, `worker`, `beat`, `postgres` e `valkey` rodando localmente; 238 testes passando. As perguntas abertas da seção 17 seguem como evolução do produto sobre padrões já implementados.
**Data:** 2026-12-22
**Fonte do contrato:** `kume_endpoints.md`
**Referência de padrão:** `zimbo/zimbo` (Django + DRF + Firebase Admin + Postgres + Valkey + `integrations/` + planos em `.copilot/plans`)
**Documentação consultada:** Open Food Facts API (v3.6 atual, v2 deprecada, rate limits, ODbL), Firebase Auth/Admin SDK, App Store Server Library 4.0.0, Google Play RTDN/Pub/Sub.

---

## 1. Objetivo e escopo

Backend do Kume em Django, modular (monólito modular), servindo **todos** os endpoints de `kume_endpoints.md` **desde a primeira entrega**:

- Conta e perfil (`/users`)
- Configuração, onboarding, categorias e metodologia (`/core`)
- Catálogo, scan, notas, ingredientes, aditivos, alternativas, comparação e busca (`/products`)
- Links públicos e compartilhamento (`/share`)
- Histórico, favoritos e lista de compras (`/history`, `/favorites`, `/shopping-list`)
- Produto não encontrado, pedidos, inscrições, submissões, correções e fila de revisão (`/requests`, `/submissions`, `/gamification/review/*`)
- Notificações e push (`/messenger`)
- Premium, compras nas lojas, webhooks, família, insights e offline (`/premium`, `/products/{id}/family`)
- Gamificação e extrato de pontos (`/gamification`, `/ledger`, `/users/public/{handle}/`)
- Backoffice da equipe (`/admin`)

Fora do escopo desta primeira etapa: app mobile, site público `kume.app` (o backend expõe os dados e o OG image; a página web e os arquivos `.well-known` ficam no host do site, salvo decisão diferente), terraform/deploy em nuvem.

---

## 2. Stack e versões (últimas estáveis em 22/12/2026)

| Componente | Versão | Observação |
| --- | --- | --- |
| Python | **3.15.3** | `python:3.15.3-slim-trixie`; Django 6.1, DRF 3.18 e django-valkey 0.5 declaram suporte a 3.15; wheels cp315 disponíveis para psycopg e Pillow |
| Django | **6.1.4** | suporte a Python 3.12–3.15 e PostgreSQL 15+ |
| Django REST Framework | **3.18.3** | suporte a Django 6.1 |
| PostgreSQL | **19.0** | major estável mais recente (nov/2026); se o provedor gerenciado ainda não tiver 19, 18.7 é fallback drop-in |
| Driver Postgres | **psycopg 3.3.10** (`psycopg[binary]`) | substitui `psycopg2-binary` da Zimbo |
| Valkey | **9.2.2** (`valkey/valkey:9.2.2-alpine`) | cache + broker do Celery; EOL 2031 |
| django-valkey | **0.5.0** | backend de cache/sessão |
| Celery + Kombu | **5.7.0** | broker pelo Valkey via `redis://` (Kombu 5.7 suporta Valkey 7.2+) |
| Firebase Admin SDK | **7.8.0** | validação de ID token, delete de usuário, FCM |
| App Store Server Library | **4.0.0** | biblioteca oficial da Apple (JWS, notificações V2, API) |
| Google Auth / API Python Client | **2.63.7 / 2.204.1** | OIDC do Pub/Sub e Play Developer API (`subscriptionsv2.get`, acknowledge) |
| httpx | **0.28.1** | cliente Open Food Facts (o `firebase-admin 7.8.0` fixa `httpx==0.28.1`) |
| redis (redis-py) | **8.2.1** | cliente exigido pelo transporte `redis://` do Kombu/Celery falando com o Valkey |
| Pillow | **13.0.0** | validação de imagens e geração do OG image |
| drf-spectacular | **0.30.0** | OpenAPI/Swagger |
| django-cors-headers | **4.9.0** | CORS para o site público |
| django-storages + boto3 | **1.14.6 / 1.45.6** | S3 em produção |
| Gunicorn | **27.0.1** | WSGI |
| pytest + pytest-django + pytest-cov | **9.2.0 / 4.14.0 / 7.1.0** | ver seção de testes |
| factory_boy / freezegun / respx | **3.3.3 / 1.5.5 / último estável** | fixtures e mock de HTTP |
| Ruff / mypy | **0.17.8 / 2.5.0** | lint/format e tipagem |
| Gerenciador de dependências | **uv** (`pyproject.toml` + `uv.lock`) | build reproduzível; Zimbo usa `requirements.txt`, aqui evoluímos |

> As versões serão travadas no `uv.lock` e nos pins das imagens Docker. Antes de subir, validar no container que todas as libs têm wheel cp315 (ou compilam) em `linux/amd64` e `linux/arm64`.

---

## 3. Decisões de arquitetura

1. **Monólito modular**: um deployable (`app`), apps Django por domínio, serviços de domínio isolados, `integrations/` para sistemas externos. Sem microserviços agora.
2. **Postgres é a fonte da verdade**; Valkey é efêmero (cache, throttle, locks, broker/result do Celery). Nada durável vive só no cache.
3. **Auth Firebase**: o app autentica no Firebase e envia `Authorization: Bearer <ID token>`. O backend só valida o token; não existe rota por provedor.
4. **Login e signup na mesma sequência** do doc: `GET /users/login/` → `200` entra; `404 USER_NOT_FOUND` vai para cadastro; erro de rede/`5xx` nunca significa "sem conta".
5. **Views finas, services para escrita, selectors para leitura**, serializers para contrato. Regras de negócio não ficam em views nem em `Model.save()`.
6. **Negar por padrão**: DRF com autenticação Firebase e permissão `IsRegisteredUser` como default; rotas públicas declaram `AllowAny` explicitamente.
7. **Idempotência e constraints no banco**: favoritos, pedidos, inscrições, signup, webhooks e pontos têm unicidade/constraint no Postgres, não só checagem em Python.
8. **Erros padronizados** em `{ "code", "detail", ...extras }` com códigos do doc (`UNAUTHENTICATED`, `USER_NOT_FOUND`, `PREMIUM_REQUIRED`, `LEVEL_REQUIRED`, `PRODUCT_NOT_FOUND`, `RATE_LIMITED`) + códigos auxiliares documentados.
9. **Versão por rota**: módulos de API versionados (`api/v1/`); quando um contrato quebrar, cria-se `v2` e a rota antiga permanece. O Kume começa sem sufixo.
10. **IDs**: **todo model do projeto tem PK UUID** (`UUIDField(primary_key=True, default=uuid.uuid7, editable=False)`), herdada de `core.BaseModel` — inclusive tabelas M2M (`through` explícito). Nenhum model de domínio usa `AutoField`/`BigAutoField`; nenhuma FK ou referência guarda inteiro incremental.
11. **Assíncrono com Celery + outbox**: eventos de domínio gravados em `core.OutboxEvent` na mesma transação e despachados para handlers idempotentes (notificações, pontos, badges, invalidar insights, marcar packs offline).
12. **Engine de scoring pura e versionada**: funções sem Django, entradas/saídas em dataclasses, testáveis por tabela; versão da metodologia explícita na resposta.
13. **IA atrás de interface**: `integrations/ai` com protocolo `ProductLabelExtractor`; provider real plugável, fake em dev/testes. IA nunca publica sozinha.
14. **Open Food Facts atrás de uma camada anticorrupção**: `integrations/openfoodfacts` traduz o payload v3.6 para o modelo canônico do Kume; o domínio nunca conhece o JSON do OFF.

---

## 4. Estrutura do projeto e divisão em apps Django

```
kume/
├── manage.py
├── pyproject.toml / uv.lock
├── Dockerfile
├── docker-compose.yml
├── .env.example
├── Makefile
├── kume/                    # projeto: settings/{base,dev,prod,test}.py, urls.py, wsgi.py, asgi.py, celery.py
├── apps na raiz (padrão Zimbo):
│   ├── core/                # shared kernel
│   ├── accounts/            # /users
│   ├── content/             # /core
│   ├── catalog/             # /products (leitura, catálogo, busca)
│   ├── scoring/             # engine de qualidade, for_you, safety, metodologia
│   ├── library/         # /history, /favorites, /shopping-list
│   ├── contributions/       # /requests, /submissions, revisão
│   ├── sharing/             # /share
│   ├── notifications/       # /messenger
│   ├── subscriptions/       # /premium (planos, compras, entitlements, webhooks)
│   ├── family/             # /premium/family, /products/{id}/family
│   ├── insights/            # /premium/insights
│   ├── offline/             # /premium/offline
│   ├── gamification/        # /gamification, /users/public/{handle}
│   ├── ledger/              # /ledger
│   └── backoffice/          # /admin (API da equipe)
├── integrations/            # sem models; clientes/serviços externos
│   ├── firebase/            # auth, messaging
│   ├── openfoodfacts/       # client, mapper
│   ├── appstore/            # App Store Server API + notificações V2
│   ├── googleplay/          # Play Developer API + Pub/Sub OIDC
│   ├── ai/                  # extrator de rótulo (fake + provider)
│   └── storage.py           # S3 presigned / filesystem local
├── tests/                   # testes transversais (contrato de rotas, segurança, matriz de endpoints)
└── .copilot/plans/          # este plano
```

### 4.1 Apps e responsabilidades

| App | Responsabilidade | Modelos principais | Rotas que atende |
| --- | --- | --- | --- |
| `core` | Kernel compartilhado: `BaseModel` (UUIDv7, timestamps), `Country`, `OutboxEvent`, `AdminAuditLog`, exceções/error codes, paginação, cache keys, throttle, health check, storage helpers | `Country`, `OutboxEvent`, `AuditLog` | `/health` |
| `accounts` | Conta, perfil alimentar, configurações, foto, privacidade, deleção, perfil público (handle), `is_staff` | `User`, `UserProfile`, `UserSettings`, `AppleCredential` (se adotado) | `/users/*`, `/users/public/{handle}/` (view compõe com gamificação) |
| `content` | Conteúdo e configuração remota: versão mínima, flags, textos, quiz de onboarding, preview de perfil (estático), árvore de categorias, metodologia publicada | `AppConfig`, `OnboardingQuestion`, `OnboardingOption`, `ProfilePersona`, `Category`, `MethodologyVersion` | `/core/*` |
| `catalog` | Catálogo canônico: produto, barcode, ingredientes, aditivos, alérgenos, imagens, busca local, ingestão OFF, alternativas, comparação | `Product`, `Additive`, `ProductAdditive`, `ProductSlugAlias`, `ProductSourceSnapshot` | `/products/*` (exceto `family`) |
| `scoring` | Engine puro de `quality`, `for_you`, `safety`; serviço de avaliação; publicação de score universal; versão da metodologia | `ProductScore` (ou campos no Product), `Methodology` engine versionada | — (usado pelos demais apps) |
| `library` | Histórico de scans, favoritos, lista de compras | `ScanHistoryItem`, `Favorite`, `ShoppingListItem` | `/history/*`, `/favorites/*`, `/shopping-list/*` |
| `contributions` | Pedidos de produto, inscrições "avise-me", upload de fotos, submissões, extração por IA, correções, fila e decisões de revisão | `ProductRequest`, `RequestSubscription`, `UploadTicket`, `Submission`, `SubmissionPhoto`, `SubmissionExtraction`, `ProductCorrection`, `ReviewAction` | `/requests/*`, `/submissions/*`, `/gamification/review/*` |
| `sharing` | Link canônico, slug/redirect, OG image, eventos de compartilhamento, `.well-known` (se ficar no backend) | `ShareEvent` (slug fica em `catalog.Product`) | `/share/*` |
| `notifications` | Dispositivos FCM, inbox de notificações, leitura, envio push | `Device`, `Notification` | `/messenger/*` |
| `subscriptions` | Planos, mapeamento de SKUs das lojas, assinaturas, validação de compra, restore, webhooks Apple/Google, entitlements | `Plan`, `StoreProduct`, `Subscription`, `PurchaseEvent` | `/premium/plans/`, `/verify/`, `/restore/`, `/entitlements/`, `/webhooks/*` |
| `family` | Perfis de família (subperfis do assinante) e avaliação por membro | `FamilyMember` | `/premium/family/*`, `/products/{id}/family/` |
| `insights` | Agregações da tela Início por período; gancho para narrativa por IA no futuro | `InsightSnapshot` (opcional/cache) | `/premium/insights/` |
| `offline` | Manifesto e releases de pacotes offline (full e delta) | `OfflinePack`, `OfflinePackVersion`, `OfflinePackChange` | `/premium/offline/*` |
| `ledger` | Extrato de pontos append-only, saldo, aprovação/rejeição de lançamentos | `PointAccount`, `LedgerEntry` | `/ledger/history/` |
| `gamification` | Níveis, regras de pontos, badges, liga semanal, elegibilidade de Revisor, perfil público (nível/badges) | `LevelRule`, `PointRule`, `Badge`, `UserBadge`, `LeagueWeek`, `LeagueGroup`, `LeagueMembership` | `/gamification/me/`, `/badges/`, `/league/`, `/rules/` |
| `backoffice` | API da equipe (staff): fila de pedidos, submissões, aprovação/rejeição, edição de produto, sanção | — (usa serviços dos outros apps + `AuditLog`) | `/admin/*` |

**Extensões futuras**: um app `ai` (assistente, recomendações, narrativas) e `embeddings` (pgvector no próprio Postgres) entram depois sem mexer no núcleo; `integrations/ai` já existe desde agora para a leitura de rótulos das submissões.

### 4.2 Regras de dependência (evitar ciclos)

- `core` não depende de nenhum app de domínio.
- `accounts`, `content`, `ledger`, `notifications` dependem só de `core`/`accounts`.
- `catalog` depende de `core`, `content`. Não importa `scoring` nos models; a composição das respostas de produto (`quality`/`for_you`/`safety`) fica nas views/services de leitura que chamam `scoring`.
- `scoring` é puro no engine; os services de `scoring` leem `catalog` e `accounts`. `catalog.views → scoring.services → catalog.models` (sem ciclo de import).
- `library` → `catalog`, `scoring`; `contributions` → `catalog`, `scoring`, `gamification`, `ledger`; `gamification` → `ledger`, `accounts` (estatísticas de contribuição entram por eventos do outbox, não por import de `contributions`).
- `family`, `insights`, `offline`, `sharing` → `subscriptions` (checagem de entitlement), `catalog`, `scoring`, `library`.
- `backoffice` é o topo: pode orquestrar serviços de qualquer app; nenhum app importa `backoffice`.
- Comunicação entre domínios para efeitos colaterais (notificar, pontuar, invalidar, publicar pack) via **outbox + Celery**, com handlers idempotentes.

---

## 5. Autenticação e autorização

### 5.1 Firebase (como na Zimbo, com correções)

- `integrations/firebase/auth.py` inicializa o app **lazy** (não no import), com `credentials.Certificate` a partir de `FIREBASE_SERVICE_ACCOUNT_JSON` (ou `FIREBASE_SERVICE_ACCOUNT_FILE`).
- Validação: `firebase_admin.auth.verify_id_token(token, check_revoked=True, clock_skew_seconds=60)`.
- Cache positivo no Valkey por `sha256(token)` com TTL `FIREBASE_VERIFY_CACHE_TTL` (padrão 60s, limitado ao `exp`) para não chamar o Google a cada request.
- Mapeamento de erros:
  - header ausente/malformado, assinatura inválida, expirado, `aud`/`iss` errados, revogado, usuário desabilitado → **401 `UNAUTHENTICATED`** + header `WWW-Authenticate: Bearer`.
  - falha de rede/certificado do Google → **503 `SERVICE_UNAVAILABLE`** (nunca 401; o app não deve mandar para cadastro).
- Claims disponíveis em `request.auth`: `uid` (`sub`), `email`, `name`, `picture`, `firebase.sign_in_provider`. Guardamos `sign_in_provider` em `User.sign_in_provider` no signup só para métricas; nunca vem no corpo.
- Deleção: `auth.delete_user(uid)` + `revoke_refresh_tokens(uid)`; detalhes na seção 11.1.

### 5.2 Classes DRF

| Classe | O que exige | Usada em |
| --- | --- | --- |
| `FirebaseTokenAuthentication` | Bearer válido; injeta `request.firebase_uid`, `request.auth` (claims) | default |
| `OptionalFirebaseAuthentication` | Sem header → anônimo; header inválido → 401 | `GET /products/barcode/{ean}/` |
| `IsRegisteredUser` | token válido + `User` ativo no Kume (`request.user`) | default das rotas 👤 |
| `IsFirebaseTokenOnly` | token válido, sem exigir conta | `GET /users/login/`, `POST /users/` |
| `HasEntitlement(code)` | `subscriptions` informa entitlement ativo (`family`, `insights`, `offline`, `advanced_filters`); senão 403 `PREMIUM_REQUIRED` | rotas 💎 |
| `HasLevel(minimum)` | nível do `gamification` ≥ mínimo e sem sanção de revisor; senão 403 `LEVEL_REQUIRED` | correções (Colaborador), revisão (Revisor) |
| `IsStaff` | `request.user.is_staff`; senão 403 `STAFF_REQUIRED` | `/admin/*` |
| `AllowAny` | sem token | rotas 🔓 |

`GET /users/login/` usa `IsFirebaseTokenOnly`: a view procura `User` por `firebase_uid`; se não existir → **404 `USER_NOT_FOUND`** (não 401 como na Zimbo). Token inválido continua 401.

### 5.3 Staff e revisores

- `User.is_staff` (banco) libera `/admin/*` e o Django Admin. Revisores de comunidade dependem do nível `Revisor` + flag de sanção.
- Django Admin fica em **`/staff-admin/`** (não `/admin/`, que é a API do backoffice).
- Usuários do app têm senha inutilizável (`set_unusable_password`); staff que usa Django Admin recebe senha via comando `create_staff`.

### 5.4 Webhooks das lojas

- `/premium/webhooks/app-store/`: valida JWS com `SignedDataVerifier` (app-store-server-library, root certs da Apple versionados no repo/deploy), deduplica por `notificationUUID`.
- `/premium/webhooks/google-play/`: valida o OIDC JWT do Pub/Sub (`google.oauth2.id_token.verify_oauth2_token`, `aud`, `iss`, `email` do service account, `email_verified`), deduplica por `messageId`, busca o estado real via `purchases.subscriptionsv2.get`.
- Nenhum dos dois usa Bearer do Firebase; ambos respondem 2xx rápido e processam de forma idempotente (detalhes na seção 12).

### 5.5 O que herdamos da Zimbo e o que corrigimos

| Zimbo | Kume |
| --- | --- |
| `permissions.py` fazia validação do token e lookup do usuário juntos; sem conta retornava `AuthenticationFailed` (401) | Separação autenticação × permissão; `login` sem conta → 404 `USER_NOT_FOUND` |
| `print()` de erros/tokens, `except Exception` genérico | Log estruturado sem token/PII; mapeamento tipado de exceções |
| `firebase_admin.initialize_app` no import | Inicialização lazy via settings/serviço |
| `SECRET_KEY` e `INTERNAL_API_KEY` hardcoded com default | Obrigatórias via env em produção |
| Deleção só apagava o usuário local | Deleta Firebase + revoga Apple + limpa dados/arquivos + cache |
| Sem `check_revoked` | `check_revoked=True` com cache curto no Valkey (configurável) |
| `fcm_django` para devices | Model próprio `Device` + Admin SDK Messaging (mais simples de testar e integrar com inbox) |
| Sem rate limit / idempotência consistentes | Throttles Valkey + constraints + chaves de idempotência |

---

## 6. Convenções da API

- **Base:** gateway `https://apigw.<domínio>/{dev|prod}/kume`. Django recebe as rotas na raiz (`/users/`, `/products/`, …). Suporte a `DJANGO_URL_PREFIX` (como `URL_PREFIX` da Zimbo) caso o gateway encaminhe o prefixo; `USE_X_FORWARDED_HOST`, `SECURE_PROXY_SSL_HEADER`.
- **Rotas:** exatamente como no doc, incluindo barra final ou não (ex.: `/users/profile-photo`, `/messenger/device` sem barra; coleções com barra). kebab-case; corpo snake_case.
- **Versão por rota:** `api/v1/` internamente; URL pública inicial sem sufixo. Quebra de contrato → `/users/v2`, `/ledger/history/v2`. Nunca alterar resposta de rota existente.
- **IDs:** todo model do projeto tem PK **UUID** (UUIDv7, `default=uuid.uuid7`), sem campo incremental do Django. A API expõe `id` como o UUID em formato canônico (string) e as relações usam UUID. As tabelas M2M usam modelos `through` explícitos herdando `core.BaseModel`, então também têm PK UUID.
  - **Produto (decidido):** a PK é UUIDv7 e é o próprio identificador público — **sem `short_id` e sem prefixo**. `id` no JSON = UUID completo (string canônica); `/products/{id}/...`, `/products/compare/?ids=...` e `/share/products/{id}/` usam esse UUID. O link público segue `https://kume.app/p/{slug}-{uuid}` (o `slug` continua mutável com alias/redirect; a parte estável do link é o UUID completo). Endpoints que o doc chamava de `{short_id}` passam a receber o UUID completo.
  - Apps contrib/terceiros (`contenttypes`, `auth` do admin, `sessions`, `admin.LogEntry`) mantêm o schema nativo; `AUTH_USER_MODEL = accounts.User` já é UUID. Modelos próprios de apps de terceiros não entram no projeto.
- **Datas:** UTC, ISO 8601 com `Z` (`2026-12-22T10:00:00Z`).
- **Paginação:** `?page=` (default 20, máx. 50 com `page_size`), envelope:
  ```json
  { "count": 120, "page": 2, "page_size": 20, "total_pages": 6, "next": 3, "previous": 1, "results": [] }
  ```
- **Erros:** envelope único `{ "code": "...", "detail": "...", "errors": {...}?, ...extras }` via exception handler customizado.

| HTTP | code | Quando / extras |
| --- | --- | --- |
| 400 | `VALIDATION_ERROR` | campos inválidos; `errors` por campo |
| 401 | `UNAUTHENTICATED` | Bearer ausente, inválido, expirado ou revogado |
| 403 | `PREMIUM_REQUIRED` | rota/recurso 💎 sem entitlement |
| 403 | `LEVEL_REQUIRED` | nível abaixo do exigido (ex.: correção sem ser Colaborador) |
| 403 | `STAFF_REQUIRED` | `/admin/*` sem `is_staff` (código novo, a validar) |
| 403 | `ACCOUNT_DISABLED` | conta inativa (código novo, a validar) |
| 404 | `USER_NOT_FOUND` | `GET /users/login/` com token válido e sem conta |
| 404 | `PRODUCT_NOT_FOUND` | produto ausente; vem com `queue_status`: `none` \| `queued` \| `in_review` |
| 404 | `NOT_FOUND` | rotas/recursos inexistentes (additive: `ADDITIVE_NOT_FOUND`) |
| 409 | `CONFLICT` | estado impeditivo (ex.: submissão já revisada) |
| 429 | `RATE_LIMITED` | throttle; header `Retry-After` |
| 503 | `SERVICE_UNAVAILABLE` | Firebase/OFF/loja fora; o app não interpreta como "sem conta" |
| 200 | `already_queued` | resposta informativa de `POST /requests/` com o texto do doc |
| 5xx | `INTERNAL_ERROR` | nunca expõe stack/PII |

- **Idempotência:** `POST /users/` (200 se existe), `POST /favorites/`, `POST /requests/` (201 → 200 `already_queued`), `POST /history/` (dedup por `client_scan_id` ou `(barcode, scanned_at)`), webhooks (event id único), tasks (idempotency key).
- **Rate limit (Valkey):** escopos por usuário/IP: anon, cadastro, scan, busca, eventos de share, uploads, offline. "Escanear é grátis e sem limite" = sem limite por plano; há teto anti-abuso configurável. Bucket separado para chamadas ao OFF.
- **Cache:** payload público de produto, `for_you` por `(user, product, profile_version, methodology_version)`, entitlements por usuário, config/onboarding/categorias/metodologia, OG image. Invalidação por versão/evento; nunca cachear decisão de auth além do TTL curto do token.
- **Concorrência:** `select_for_update` em saldo/assentos de liga/família; `get_or_create` + `IntegrityError` para unicidade.
- **Observabilidade:** request id, logs JSON sem segredos, Sentry opcional, `/health` com checagem de Postgres e Valkey.

---

## 7. Modelo de dados (resumo por app)

> **PKs e IDs — regra global:** todo model desta seção herda `core.BaseModel`, com `id = UUIDField(primary_key=True, default=uuid.uuid7, editable=False)` e `created_at`/`updated_at`. Todas as relações M2M usam modelos `through` explícitos (também com PK UUID); não existe tabela intermediária gerada com `id` automático. FKs, `reference_id`, `event_id`/`idempotency_key` e qualquer referência a outro registro usam UUID (ou chave natural quando indicado). `DEFAULT_AUTO_FIELD` fica apenas para silenciar apps contrib/terceiros; nenhum model de domínio usa `AutoField`/`BigAutoField`.

### accounts
- **User** (`AbstractBaseUser`, `PermissionsMixin`, `AUTH_USER_MODEL`): `id` UUIDv7 (PK, definido em `BaseModel`), `firebase_uid` único (username), `email` (lower, nullable, index), `name`, `country` FK, `handle` único case-insensitive, `profile_photo_key`, `language`, `sign_in_provider`, `is_active`, `is_staff`, `is_superuser`, `sanctioned_until`/motivo, timestamps, `deleted_at` (se necessário para saga de deleção).
- **UserProfile** 1:1: `goal` (enum), `restrictions` JSONB (códigos), `allergies` JSONB (códigos), `avoid_additives` JSONB (códigos normalizados `INS 621`), `version` (int, incrementa a cada PUT). Índices GIN se necessário para métricas.
- **UserSettings** 1:1: `language`, `push_enabled`/preferências, `hide_name_in_league` (privacidade da liga), flags de privacidade.
- **AppleCredential** (se opção 2 da pergunta 1 for escolhida): `user` 1:1, `refresh_token` criptografado (chave em env/KMS), `revoked_at`.
- `billing_ids` (derivados do UUID do usuário): `app_account_token` (UUID) e `obfuscated_account_id` para vincular compras das lojas.

### content
- **AppConfig** (singleton ou por plataforma): `min_app_version` iOS/Android, `flags` JSONB, `texts` JSONB, `updated_at`.
- **OnboardingQuestion** / **OnboardingOption**: `code`, `order`, `type` (single/multiple), `text`/i18n, `is_active`, `version`.
- **ProfilePersona**: `code`, `name` (ex.: "O Performance"), `description`, `match_rule` JSONB (regra determinística sobre respostas do quiz).
- **Category**: `id`, `slug`, `name`, `parent` (árvore), `off_category_tags` (mapeamento para tags do OFF), `icon`, `order`, `is_active`.
- **MethodologyVersion**: `version` (ex.: `v1`), `weights` JSONB, `sources` JSONB, `changelog`, `is_active`, `published_at`. Scoring lê a versão ativa; publicar nova versão dispara re-score assíncrono.

### catalog
- **Product**: `id` UUIDv7 (PK = id público), sem `short_id`; `barcode` único (GTIN-14 normalizado), `barcode_display`, `slug` + `ProductSlugAlias`, `name`, `brand`, `quantity`, `categories` M2M, `ingredients_text`, `ingredients` JSONB normalizado (posição, texto, aditivos, destaque), `additives` M2M via `ProductAdditive`, `allergens_present` JSONB, `traces` JSONB, `nutrition` JSONB, `attributes` JSONB (`nutriscore_grade`, `nova_group`, `vegan/vegetarian`, etc.), `image_urls` JSONB, `source_name`, `source_updated_at`, `source_url`, `raw_source` JSONB, `data_version`, `status` (`published` \| `draft` \| `hidden`), `published_at`, timestamps.
- **ProductScore** (ou campos denormalizados em Product): `quality_score` 0–100, `quality_label`, `scoring_version`, `computed_at`.
- **Additive**: `code` canônico (`INS 621`), `aliases` (`E621`, `621`), `name`, `class/function`, `description`, `risk_level`, `sources`, `is_active`.
- **ProductSourceSnapshot**: `product`, `source` (`open_food_facts` \| `kume_submission`), `source_updated_at`, `payload_hash`, `raw_payload` JSONB (auditoria/reprocessamento).
- Índices: `barcode`, `slug`, GIN `search_vector` (FTS `portuguese` + `unaccent`), GIN trigram em `name`/`brand`. Extensões: `pg_trgm`, `unaccent`.

### scoring
- Engine puro (`engine/quality.py`, `for_you.py`, `safety.py`, `rules.py`) com dataclasses de entrada/saída.
- Sem tabela própria obrigatória além do `MethodologyVersion` (content); `ProductScore` pode ficar em `scoring` 1:1 com Product para separar escrita de score do catálogo (recomendado). `for_you`/`safety` não são persistidos: calculados sob demanda e cacheados no Valkey com versionamento.

### library
- **ScanHistoryItem**: `id`, `user`, `barcode`, `product` FK nullable (`SET_NULL`), `source` (enum), `scanned_at`, `client_scan_id` (nullable), `created_at`. Unique `(user, client_scan_id)` quando presente e `(user, barcode, scanned_at)` para dedup do lote offline.
- **Favorite**: `user`, `product`, `created_at`; unique `(user, product)`.
- **ShoppingListItem**: `id`, `user`, `product` nullable, `custom_name` nullable, `quantity`/`note`, `checked`, timestamps; constraint exigindo `product` ou `custom_name`.

### contributions
- **ProductRequest**: `id`, `barcode` único (GTIN-14), `status` (`queued` \| `in_review` \| `fulfilled` \| `rejected`), `demand_count` (denormalizado, atualizado transacionalmente), `fulfilled_product` FK, timestamps.
- **RequestSubscription**: `user`, `request` FK, `created_at`, `notified_at`; unique `(user, request)`.
- **UploadTicket**: `id`, `user`, `barcode`, `kind` (`front` \| `ingredients`), `object_key`, `content_type`, `max_size`, `expires_at`, `consumed_at`.
- **Submission**: `id` UUID (PK), `user`, `barcode`, `status` (`processing` \| `in_review` \| `escalated` \| `approved` \| `rejected`), `photos`, `extracted_data` JSONB, `extraction` 1:1, `product` FK (após aprovação), `reviewed_by`, `reviewed_at`, `decision`, `rejection_reason`, `created_at`.
- **SubmissionPhoto**: `submission`, `kind`, `object_key`, `width/height`, `size`, `content_type`, `checksum`.
- **SubmissionExtraction**: `provider`, `model`, `prompt_version`, `schema_version`, `status`, `raw_response` JSONB, `parsed_data` JSONB, `confidence` JSONB, `latency_ms`, `input_tokens`, `output_tokens`, `cost_estimate`, `error`.
- **ProductCorrection**: `id`, `user`, `product`, `fields` JSONB (`campo: {de, para}`), `evidence_keys`, `note`, `status` (`pending` \| `approved` \| `rejected` \| `escalated`), `reviewed_by`, `reviewed_at`, `resolution_note`.
- **ReviewAction**: auditoria de cada decisão (`submission`/`correction`, `reviewer`, `decision`, `corrections` JSONB, `note`, `created_at`) — também alimenta estatísticas de revisor.
- Regra de barcode único de produto: submissão para barcode já publicado é rejeitada/escalada com orientação para correção.

### sharing
- **ShareEvent**: `id`, `user`, `product`, `channel` (enum), `created_at`. Índice `(product, created_at)`.

### notifications
- **Device**: `user`, `registration_id` único, `type` (`ios` \| `android` \| `web`), `device_id`, `active`, `last_seen_at`, timestamps.
- **Notification**: `id`, `user`, `type`, `title`, `body`, `data` JSONB, `dedup_key` único (opcional), `read_at`, `created_at`; índice `(user, created_at desc)` e `(user, read_at)`.

### subscriptions
- **Plan**: `code`, `name`, `description`, `price`, `currency`, `period` (`monthly` \| `yearly`), `entitlements` JSONB (`family`, `insights`, `offline`, `advanced_filters`), `family_seats`, `is_active`, `order`.
- **StoreProduct**: `plan`, `provider` (`app_store` \| `google_play`), `product_id`, `base_plan_id` (Google), `is_active`; unique `(provider, product_id, base_plan_id)`.
- **Subscription**: `user`, `provider`, `product_id`, `original_transaction_id` (Apple) / `purchase_token` (Google, atual), `status` (`active` \| `grace` \| `billing_retry` \| `on_hold` \| `paused` \| `expired` \| `refunded` \| `revoked` \| `pending`), `expires_at`, `auto_renew`, `environment` (`production` \| `sandbox`), `latest_event_at`, `raw` JSONB, timestamps. Uniques: `(provider, original_transaction_id)` e `(provider, purchase_token)`.
- **PurchaseEvent**: `provider`, `event_id` único (Apple `notificationUUID` / Google `messageId`), `type`, `received_at`, `processed_at`, `payload` JSONB, `status`, `error`.

### family / insights / offline
- **FamilyMember**: `id`, `owner`, `name`, `birthdate?`, `goal`, `restrictions` JSONB, `allergies` JSONB, `avoid_additives` JSONB, `avatar_key?`, timestamps; limite de assentos validado no service conforme plano.
- **InsightSnapshot** (opcional): cache persistido por `(user, period, period_start)`, invalidado por novo scan.
- **OfflinePack**: `id` UUIDv7 (PK), `slug` único (legível, para admin/logs), `name`, `description`, `scope` JSONB, `is_active`, `updated_at`.
- **OfflinePackVersion**: `pack`, `version` (int), `product_count`, `size_bytes`, `checksum_sha256`, `data_key` (S3), `created_at`, `published_at`; unique `(pack, version)`.
- **OfflinePackChange**: `pack`, `version`, `product_id` (UUID), `change` (`upsert` \| `delete`), `payload` JSONB (para deltas) — ou payload completo por release + merge no delta.

### gamification / ledger
- **PointAccount**: `user` 1:1, `balance` (int ≥ 0), `lifetime_approved`, `version` (optimistic lock/audit).
- **LedgerEntry**: `id`, `user`, `amount` (positivo), `kind` (`credit`/`debit`), `source` (enum: `submission_approved`, `submission_rejected`?, `review`, `correction_approved`, `badge`, `league_reward`, `adjustment`, `signup`…), `status` (`pending` \| `approved` \| `rejected`), `reference_type`, `reference_id`, `idempotency_key` único, `metadata` JSONB, `created_at`, `approved_at`, `rejected_at`, `created_by`. Cancelamento = novo lançamento de compensação; nunca editar valor de lançamento aprovado.
- **LevelRule**: `order`, `code`, `name`, `min_points`, `can_review` (bool), `can_suggest_correction` (bool). Nível derivado do total aprovado.
- **PointRule**: `action` único, `points`, `description`, `daily_cap?`, `is_active`.
- **Badge** / **UserBadge**: `code`, `name`, `description`, `icon`, `criteria` JSONB, `active`; progresso calculado dos stats/livro.
- **LeagueWeek** (`start_at`, `end_at`, `status`), **LeagueGroup** (`week`, `tier`, `name`), **LeagueMembership** (`group`, `user`, `points`, `rank`, `zone`); unique `(group, user)`.
- **ReviewerSanction** (ou campos no User): `user`, `reason`, `type`, `created_by`, `created_at`, `active` — bloqueia ações de revisor mesmo que o nível permita.

---

## 8. Scoring (quality, for_you, safety)

### 8.1 Separação
- **`quality`** (universal, 0–100): depende só do produto; nunca do perfil. Calculado na publicação/ingestão e recalculado quando a metodologia muda. `label` proposto: `excellent` / `good` / `regular` / `poor` / `unknown` (a validar). Produtos sem dados mínimos recebem `score: null, label: "unknown"` e não entram em alternativas/ranking de qualidade.
- **`for_you`** (pessoal, %): depende de `UserProfile` ou `FamilyMember` (goal, restrictions, allergies, avoid_additives). Saída `{percent, label, reasons[]}`; `label` proposto: `compatible` / `moderate` / `avoid` (a validar). `reasons` são códigos + texto localizado (ou só códigos; a validar idioma).
- **`safety`**: `{status, alerts[]}`. Alergia é **alerta separado**, nunca média. Proposta de alerta: `{type: "allergy" | "restriction" | "additive", code, severity: "high" | "medium", present_in: "ingredient" | "trace", message}`. Se houver alérgeno do perfil, `safety.status = "alert"` e `for_you.label = "avoid"` com reason de alergia, sem alterar `quality`.

### 8.2 Entradas e metodologia v1 (proposta inicial, calibrável)
- Dados do OFF: `nutriscore_grade`, `nova_group`, `additives_tags`, `allergens_tags`, `traces_tags`, `ingredients_analysis_tags`, `nutriments`, ingredientes.
- Quality v1: base pelo Nutri-Score (A=90, B=75, C=60, D=40, E=20), penalidades por NOVA 4 e por aditivos de risco, bônus/penalidades por fibras/proteína/açúcar/sódio quando disponíveis; tudo em `MethodologyVersion.weights` com precedência documentada. Versão da metodologia sempre na resposta e em `/core/methodology/`.
- for_you v1: regras determinísticas por `goal` (ex.: `muscle_gain` valoriza proteína; `weight_loss` penaliza açúcar/calorias), `restrictions` (ex.: `lactose`, `vegan`, `vegetarian`, `gluten_free`), `avoid_additives` (penaliza/elimina), alergias (alerta + label avoid). Percentual 0–100 com `reasons` explicando cada ponto relevante.
- Tudo configuração versionada + testes de tabela. Os pesos finais, enums e rótulos precisam de validação do produto (pergunta 4).

### 8.3 Consistência
- `for_you` e `safety` não são persistidos como verdade: derivam de `(produto, perfil, metodologia ativa)`; cache no Valkey por `(user_id, product_id, profile_version, methodology_version)`.
- PUT perfil incrementa `profile_version` (e invalida o cache imediatamente) e agenda `warm_user_scores` para histórico/favoritos. Não há dado defasado.
- Nova `MethodologyVersion` publicada agenda `rescore_all_products`; `ProductScore.scoring_version` indica versão.

---

## 9. Open Food Facts — integração e estratégia de catálogo

### 9.1 Fatos da API (docs oficiais, consultadas em 22/12/2026)
- **v3 é a atual (v3.6)**; v2 está deprecada. Endpoint de produto: `GET /api/v3.6/product/{barcode}.json` (com `fields` para limitar o payload e `product_type=food` para evitar redirect a outros servidores).
- **Rate limits:** 15 req/min/IP para leitura de produto; 10 req/min/IP para busca; 503 quando limites globais estouram. Busca full-text não existe na v3 (v2 search é estruturada/deprecada; full-text via Search-a-licious ou `cgi/search.pl` legado).
- **User-Agent obrigatório** no formato `AppName/Version (contato)`. Escritas exigem conta, mas o Kume só lê do OFF nesta fase.
- **Ambientes:** produção `world.openfoodfacts.org`; staging `world.openfoodfacts.net` com Basic Auth `off:off` (recomendado para testes).
- **Licença:** ODbL (base) + DbCL (conteúdos); imagens CC BY-SA. Exibir atribuição "Open Food Facts" e revisar obrigações de share-alike antes de produção.

### 9.2 Arquitetura da integração
- `integrations/openfoodfacts/client.py`: `httpx.Client` com timeout curto, `User-Agent`, retry com backoff+jitter em 429/5xx/timeouts, sem retry em 4xx, limite de tamanho de resposta; **token bucket no Valkey** (ex.: 12/min, margem de segurança) compartilhado por todos os workers; single-flight lock por barcode.
- `mapper.py`: normaliza para DTO canônico (barcode GTIN-14, nome, marca, quantidade, categorias, ingredientes, aditivos `en:e621` → `INS 621`, alérgenos `en:milk` → `milk`, traços, nutrientes, Nutri-Score, NOVA, imagens, `last_modified_t`). Nunca repassa JSON cru para a API.
- `ingest.py` (em `catalog`): cria/atualiza `Product` + snapshot, recalcula `quality` via scoring, não sobrescreve edição da equipe/versão Kume sem regra definida, registra `source {name: "Open Food Facts", updated_at}`.
- **Resolução do scan** (`GET /products/barcode/{ean}/`):
  1. normaliza o barcode (dígitos, GTIN-14; aceita 8/12/13/14);
  2. cache de resposta no Valkey → Postgres;
  3. se não existe e `OFF_ENABLED`: tenta um slot do bucket e lock por barcode; busca, ingere e responde 200;
  4. se o OFF não tem ou não há slot/está fora: enfileira `fetch_off_product` (prioridade alta) e responde **404 `PRODUCT_NOT_FOUND`** com `queue_status` (`none`/`queued`/`in_review` calculado de `ProductRequest`/`Submission`).
- **Escala:** com 15 req/min/IP, busca síncrona no OFF não sustenta produção. Estratégia: importar catálogo do OFF em lote via comando `off_import` (dump JSONL por país, atualização periódica) e usar o fetch online só como complemento para barcodes desconhecidos. Em dev/testes, `off_import` mínimo + fixtures; testes nunca chamam o OFF real.
- **Busca local:** FTS Postgres (`portuguese` + unaccent) + trigram em nome/marca, filtro por categoria (subárvore), ranqueada por relevância e qualidade; fallback ao OFF via flag, com fila e bucket separado (não para typeahead). Escopo geográfico/categorias do catálogo inicial a validar (pergunta 11).

---

## 10. IA — agora e depois

### 10.1 Agora (submissões)
- `integrations/ai/base.py`: protocolo `ProductLabelExtractor.extract(images, *, schema_version, language) -> ExtractionResult` (dados estruturados + confiança por campo + metadados de custo/latência).
- `integrations/ai/fake.py`: extrator determinístico para dev/testes (lê fixtures OU retorna "sem IA configurada" e a submissão vai para revisão manual).
- Provider real: **AWS Bedrock** (`integrations/ai/bedrock.py`, Converse API via boto3, decidido); saída JSON com schema validado (Pydantic/JSON Schema), prompt versionado, imagens via URL assinada curta ou bytes, timeout e retry; nenhum dado sensível além das fotos do rótulo; registrar custo.
- Fluxo: `POST /submissions/` cria submissão `processing` → task Celery `extract_submission` chama o extrator → grava `SubmissionExtraction` → status `in_review` (ou `escalated` se confiança baixa/alérgeno) → fila de revisão.
- Regra dura: IA nunca publica; alérgenos e baixa confiança sempre passam por equipe.

### 10.2 Depois
- App `ai` (assistente nutricional com tools sobre catálogo/scoring/lista, recomendações explicadas, narrativa de insights, busca em linguagem natural) usando o mesmo `integrations/ai`.
- Embeddings/pgvector no Postgres (sem novo banco) para busca semântica e alternativas; outbox já alimenta mudanças de catálogo.
- Guardrails: quotas por plano, rate limit, moderação, logs de custo, feature flags no `content.AppConfig`.

---

## 11. Endpoints — comportamento e decisões

> Detalhamento do que não está explícito no doc; contratos exatos de bodies não especificados ficam listados nas perguntas abertas com proposta padrão.

### 11.1 `/users`
- **`GET /users/login/`** (token only): busca por `firebase_uid`; ausente → 404 `USER_NOT_FOUND`; presente → 200 com usuário, perfil, plano/entitlements, nível, flags e `billing_ids` (para compras). `flags` propostas: `profile_complete`, `reviewer`, `has_pending_submission` etc. a validar.
- **`POST /users/`** (token only): cria em transação (User + Profile + Settings + `local_scans` no histórico) → **201**. Se já existe → **200** com o mesmo payload de login, sem erro (idempotente; corrida tratada por unique + catch de IntegrityError). Nome/e-mail completados do token quando ausentes no corpo (`name`, `email`, `picture`); e-mail Apple relay aceito. `country` = código ISO validado em `Country`. `local_scans` com limite por request, validação de timestamps e dedup; barcodes desconhecidos ficam no histórico e vinculam quando o produto aparecer.
- **`PATCH /users/`**: edita `name` (e `avatar` se aplicável; foto é pelo endpoint próprio). Retorna payload de login.
- **`POST /users/profile-photo`**: multipart `photo` (e/ou base64 como Zimbo); valida magic bytes/tamanho (env), grava objeto novo em prefixo público com nome UUID, apaga antigo best-effort; retorna `profile_photo_url`.
- **`GET/PUT /users/profile/`**: PUT é replace completo; valida códigos contra taxonomias de `scoring`/`catalog`; incrementa `profile_version`; agenda `warm_user_scores`; devolve perfil.
- **`PATCH /users/settings/`**: idioma, preferências de notificação, `hide_name_in_league` etc.
- **`DELETE /users/delete`**: apaga dados locais (cascade + arquivos + cache), usuário no Firebase e revoga token Apple. Ordem saga: valida auth (+ código Apple fresco, se aplicável) → marca `deletion_requested_at`/bloqueia login → revoga Apple (se houver token) → `delete_user` Firebase (falha → 503 e mantém tudo para retry) → transação apaga dados locais e registra job de limpeza de arquivos → 204. Falha na limpeza local após Firebase: job `purge_user_data` idempotente. (Fluxo Apple depende da resposta à pergunta 2.)

### 11.2 `/core`
- `GET /core/config/` público, cacheado; `min_app_version` por plataforma, flags, textos remotos.
- `GET /core/onboarding/questions/` público, cacheado; perguntas/opções ativas ordenadas.
- `POST /core/onboarding/profile-preview/` público, **stateless**, sem gravar nada; aplica regra das `ProfilePersona` às respostas e devolve o perfil (ex.: "O Performance"); cacheável por hash das respostas.
- `GET /core/categories/` público, árvore ativa; `GET /core/methodology/` público, versão ativa com pesos, fontes e changelog.

### 11.3 `/products`
- **`GET /products/barcode/{ean}/`** (opcional auth): sem token → `quality`, ingredientes, alérgenos presentes, `share_url`, `source` (sem `for_you`/`safety`). Com token válido → acrescenta `for_you` e `safety` calculados para o perfil e registra scan no histórico (dedup por janela curta a validar). Header presente e inválido → 401. Não encontrado → 404 `PRODUCT_NOT_FOUND` + `queue_status`.
- **`POST /products/barcode/{ean}/for-you/`** (público): recebe `profile` no corpo, devolve `{for_you, safety}`, sem gravar nada; cache por hash do perfil; mesmo 404 com `queue_status`.
- **`GET /products/{id}/`** (👤): mesmo payload completo por id. **`GET /products/{id}/ingredients/`**: ingredientes normalizados com aditivos marcados.
- **`GET /products/additives/{code}/`** (👤): normaliza código (`INS 621`/`E621`/`621`), detalhe do aditivo; 404 `ADDITIVE_NOT_FOUND`.
- **`GET /products/{id}/alternatives/`** (👤): alternativas melhores = mesmo universo de categoria, `safety` sem alertas para o usuário, `quality` maior; ordenação por `quality` e depois `for_you`. `?filter=` (ex.: `more_protein`, `less_sugar`, `less_sodium`, `fewer_additives`) exige entitlement `advanced_filters`; sem entitlement → 403 `PREMIUM_REQUIRED`. Filtros repetíveis e lista canônica a validar.
- **`GET /products/compare/?ids=a,b`** (👤): 2–4 UUIDs de produto; 400 fora do limite; 404 se algum não existir; inclui notas, nutrientes e diferenças de aditivos/alérgenos.
- **`GET /products/search/?q=&category=&page=`** (👤): busca local FTS+trigram, filtro por categoria (inclui descendentes); paginado.

### 11.4 `/share`
- **`GET /share/products/{id}/`** (público; `id` = UUID completo do produto): payload da página web **sem `for_you`** e sem dados pessoais; inclui qualidade, ingredientes/alérgenos presentes, `share_url`, `source`; 404 `PRODUCT_NOT_FOUND` se oculto/ausente.
- **`GET /share/products/{id}/og-image/`** (público; UUID): PNG gerado com Pillow (nome, marca, score/label, marca Kume), cacheado em storage + Valkey, invalidado por mudança de nome/score; headers de cache e ETag. Retorna a imagem (ou redirect para CDN, a definir).
- **`GET /share/barcode/{ean}/`** (público): 302 para `https://kume.app/p/{slug}-{uuid}` (link canônico); 404 `PRODUCT_NOT_FOUND` se não existe. Slug antigo → alias redireciona para o atual.
- **`POST /share/events/`** (👤): `{product_id, channel}`; canal em allowlist; append-only; throttle. `share_url` é montado com `PUBLIC_SITE_URL` e o UUID completo.
- `.well-known/apple-app-site-association` e `assetlinks.json`: ficam no host `kume.app` (site); se o backend for servir, adicionamos rotas específicas — a confirmar.

### 11.5 Histórico, favoritos, lista
- **`POST /history/`** (👤): lote da fila offline; idempotente (dedup por `client_scan_id` ou `(barcode, scanned_at)`); aceita barcodes ainda sem produto (product null); retorna resumo (aceitos/duplicados/erros). **`GET /history/?page=`** paginado, com produto resumido + `for_you` atual; **`DELETE /history/{id}/`** e **`DELETE /history/`** (limpar tudo).
- **`GET /favorites/`**, **`POST /favorites/`** (`{product_id}`, idempotente — 201 na criação, 200 se já existia), **`DELETE /favorites/{product_id}/`** (idempotente, 204). Lista com produto + `for_you`/`safety` atuais.
- **`GET /shopping-list/`**, **`POST /shopping-list/`**, **`DELETE /shopping-list/{id}/`**: modelo conforme seção 7; campos exatos a validar (pergunta 5).

### 11.6 Pedidos, submissões e revisão
- **`POST /requests/`** (👤): `{barcode}`; 201 na primeira vez (cria `ProductRequest` + inscrição do usuário, `demand_count = 1`); se já enfileirado → 200 `{code: "already_queued", detail: "A equipe já foi informada, em breve iremos adicionar o produto"}`; se o mesmo usuário repetir, não incrementa demanda; produto já existente → regra a validar (proposta: 200/409 informando o produto).
- **`POST /requests/{ean}/subscribe/`**: cria inscrição "avise-me" e conta +1 pedido se nova; idempotente. **`DELETE .../subscribe/`**: cancela (204). Quando o produto é publicado, inscritos recebem notificação e `queue_status` deixa de existir.
- **`POST /submissions/upload-url/`** (👤): gera URLs de upload para frente e ingredientes (S3 presigned PUT em produção; endpoint assinado local em dev/filesystem). Devolve tickets com `object_key`, `upload_url`, `expires_at`, headers exigidos.
- **`POST /submissions/`** (👤): `{barcode, photos: [{kind, object_key}, ...]}`; valida tickets (dono, não consumidos, tipo/tamanho, objeto existe), cria `Submission` em `processing`, agenda extração IA → `in_review`/`escalated`. Barcode já publicado → 409/regra de correção.
- **`GET /submissions/?status=&page=`** (👤): minhas contribuições com status, fotos (URLs assinadas curtas) e decisão.
- **`POST /submissions/corrections/`** (👤 nível ≥ Colaborador; senão 403 `LEVEL_REQUIRED`): `{product_id, fields: {campo: novo_valor}, note?}`; entra na fila de revisão.
- **`GET /gamification/review/queue/`** (🛡️ revisor/equipe): submissões `in_review` (e correções pendentes, se o app quiser), sem as próprias; priorização por antiguidade/confiança.
- **`POST /gamification/review/{submission_id}/`** (🛡️): `{decision: "confirm" | "correct" | "reject", corrections?, note?}`; nunca revisar a própria contribuição; alérgenos ou baixa confiança → `escalated` (equipe decide em `/admin`). `confirm` sem pendência de alérgeno publica via mesmo serviço do admin: produto publicado, pontos aprovados no ledger, inscritos notificados. `reject` rejeita lançamentos pendentes e notifica o autor. Toda decisão em `ReviewAction` + `AuditLog`.

### 11.7 `/messenger`
- **`POST /messenger/device`**: `{registration_id, type, device_id}`; upsert por `registration_id`, transfere posse se outro usuário logou no mesmo aparelho, reativa se desativado; 201. **`POST /messenger/device/disable`**: `{device_id}` desativa dispositivo(s) do usuário; 200 `device_disabled` / 404. Mesmo contrato de request da Zimbo.
- **`GET /messenger/notifications/?page=`**: inbox paginado (mais recentes primeiro), com `read_at` e `data` para deep link.
- **`POST /messenger/notifications/read/`**: marca todas como lidas (ou `ids` específicos) e devolve `{updated: n}`.
- Entrega push via FCM (Admin SDK) em task Celery; token inválido (`UnregisteredError`) desativa o device; inbox é gravado antes do push; dedup por `dedup_key`.

### 11.8 `/premium`
- **`GET /premium/plans/`** (público): planos ativos com preços, período, entitlements e IDs de produto das lojas.
- **`POST /premium/verify/`** (👤): Apple `{provider: "app_store", signed_transaction}` (JWS do StoreKit 2) e Google `{provider: "google_play", purchase_token, product_id, base_plan_id?}`. Valida com a biblioteca oficial/API, confere bundle/package, ambiente, produto ativo no plano, vínculo `appAccountToken`/`obfuscatedExternalAccountId` com o usuário; persiste assinatura; Google: acknowledge se pendente; devolve entitlements.
- **`POST /premium/restore/`** (👤): Apple recebe lista de `signed_transaction` atuais do StoreKit 2 (ou `original_transaction_id` a validar); Google recebe `purchase_token`s do `queryPurchasesAsync`; valida e atualiza vínculos.
- **`GET /premium/entitlements/`**: `{is_premium, plan, starts_at, expires_at, entitlements: {family, insights, offline, advanced_filters}}`; cache por usuário com versão.
- **Webhooks**: Apple valida JWS e trata `SUBSCRIBED`, `DID_RENEW`, `DID_CHANGE_RENEWAL_STATUS`, `DID_FAIL_TO_RENEW`, `GRACE_PERIOD_EXPIRED`, `EXPIRED`, `REFUND`, `REVOKE`, entre outros; Google valida OIDC, decodifica RTDN e consulta `subscriptionsv2.get` (RTDN é sinal, não estado). Idempotência por event id; status ativo em `active`, `grace`, `billing_retry` (política a validar); reconciliador periódico via Celery Beat reconsulta assinaturas ativas.
- **Família**: `GET/POST /premium/family/`, `PATCH/DELETE /premium/family/{id}/` (💎, seats do plano); `GET /products/{id}/family/` (💎) devolve `for_you` e `safety` de cada membro usando o engine.
- **Insights** (`GET /premium/insights/?period=week`, 💎): agregação determinística do histórico no período (nº de scans, qualidade média, distribuição de notas, melhores/piores escolhas, alertas, categorias, série diária) — shape exato a validar; base para narrativa IA futura.
- **Offline** (`GET /premium/offline/manifest/`, `GET /premium/offline/packs/{id}/?since=`, 💎): packs globais versionados (snapshot + deltas em JSONL gzip no storage); `since` = versão local, resposta só com mudanças desde então (ou snapshot completo com header `X-Kume-Pack-Full: true` se versão antiga demais); ETag/checksum; geração assíncrona a cada mudança de catálogo. Conteúdo/formato/escopo a validar (pergunta 5).

### 11.9 `/gamification` e `/ledger`
- **`GET /gamification/me/`**: nível atual, pontos (saldo aprovado), progresso até o próximo nível, aprovados, pendentes, taxa de aprovação (aprovadas / decididas).
- **`GET /ledger/history/?page=`**: extrato paginado, somente lançamentos `approved` (saldo + itens com tipo, pontos, origem, referência, data). 
- **`GET /gamification/badges/`**: catálogo de badges com progresso/desbloqueio por usuário.
- **`GET /gamification/league/`**: semana corrente (início/fim), grupo (~30), posição do usuário, ranking com zonas (promoção/segurança/queda), tier; grupo atribuído no primeiro ponto aprovado da semana ou primeiro acesso; ranking por pontos aprovados na semana, desempate determinístico (ex.: quem atingiu antes).
- **`GET /gamification/rules/`** (público): tabela de pontos, níveis e critérios de badges, cacheada.
- **`GET /users/public/{handle}/`** (público): nome de exibição, avatar, nível, badges conquistadas e desde quando; sem e-mail/país se não desejado; 404 se inativo.
- **`GET /gamification/review/queue/`** e **`POST /gamification/review/{submission_id}/`**: ver 11.6.
- **Ledger**: lançamentos pendentes criados no ato da contribuição (prevendo pontos), aprovados/rejeitados pela decisão; `PointAccount.balance` atualizado com `select_for_update` na mesma transação; `idempotency_key` único impede duplicação; sanção de revisor bloqueia fila/decisões mas não apaga pontos/nível histórico.

### 11.10 `/admin` (staff)
- `GET /admin/requests/?sort=demand` (e filtros/status/paginação): fila ordenada por demanda.
- `GET /admin/submissions/{id}/`: fotos com URLs assinadas, leitura da IA, validações, barcode, autor, histórico.
- `POST /admin/submissions/{id}/approve/` (corpo opcional com correções finais): publica produto (fonte Kume), aprova pontos, notifica inscritos/pedido, registra auditoria; idempotente.
- `POST /admin/submissions/{id}/reject/` (`{reason}`): rejeita, rejeita lançamentos pendentes, notifica autor, auditoria.
- `PATCH /admin/products/{id}/`: edita campos permitidos (nunca o barcode), recalcula qualidade, atualiza slug/alias, invalida caches, regenera OG e agenda atualização dos packs offline; auditoria com antes/depois.
- `POST /admin/users/{id}/sanction/` (`{reason, type: "spam" | "fake_product"}`): suspende privilégio de revisor (flag ativa + registro), auditoria.

---

## 12. Assinaturas, webhooks e entitlements (detalhes)

### 12.1 Vínculo compra ↔ usuário
- **Apple:** o app usa `appAccountToken = billing_ids.app_account_token` (UUID determinístico do usuário, devolvido no login) ao comprar no StoreKit 2. O backend confere `appAccountToken` do JWS transacional contra o usuário autenticado no `/verify/` e usa o mesmo campo para achar o usuário nos webhooks.
- **Google:** o app define `obfuscatedExternalAccountId = billing_ids.obfuscated_account_id` ao iniciar o fluxo de compra; o backend confere em `/verify/` e nos webhooks via `subscriptionsv2.get`.
- `originalTransactionId` (Apple) e `purchaseToken` (Google) são as chaves naturais de assinatura; `purchaseToken` muda em reassinaturas (tratar `linkedPurchaseToken`).

### 12.2 Máquina de estados
- Interno: `pending` → `active` → (`grace`/`billing_retry`/`on_hold`/`paused`) → `expired`/`refunded`/`revoked`.
- Status que liberam entitlement: `active`, `grace` e `billing_retry` (validar política para billing_retry). `on_hold`/`paused`/`expired`/`refunded`/`revoked` não liberam.
- Toda mudança incrementa `entitlement_version` do usuário (invalida cache) e publica evento no outbox (`subscription.changed`).
- Reconciliação: task periódica consulta Apple `Get All Subscription Statuses` / Google `subscriptionsv2.get` para assinaturas ativas, corrigindo webhooks perdidos.

### 12.3 Endpoints webhook
- Apple: `POST /premium/webhooks/app-store/` recebe `{"signedPayload": "..."}`; verifica antes de qualquer efeito; 200 após persistir/enfileirar; 400 para payload inválido; idempotente por `notificationUUID`.
- Google: `POST /premium/webhooks/google-play/` recebe envelope Pub/Sub; valida OIDC (assinatura Google, `aud` configurado, `iss`, `email` do service account, `email_verified`), aceita, enfileira e responde 204; dedup por `messageId`; estado sempre confirmado via API do Play.

---

## 13. Infra local (Docker) e configuração

### 13.1 Serviços no `docker-compose.yml`
- **`app`**: build do `Dockerfile` (Python 3.15.3-slim-trixie, usuário não-root, `uv sync --frozen`), porta 8000, volume do código em dev, entrypoint com migrate + collectstatic + gunicorn/runserver; depende de postgres/valkey saudáveis.
- **`worker`**: mesma imagem, `celery -A kume worker -l INFO --concurrency=2`.
- **`beat`**: mesma imagem, `celery -A kume beat -l INFO`.
- **`postgres`**: `postgres:19.0-alpine`, volume nomeado, healthcheck `pg_isready`, porta `5432:5432`.
- **`valkey`**: `valkey/valkey:9.2.2-alpine`, `--appendonly yes --save 60 1 --maxmemory 256mb --maxmemory-policy allkeys-lru`, healthcheck `valkey-cli ping`, porta `6380:6379` (evita conflito com Redis local).
- Rede `kume-network`, volumes nomeados. Sem MinIO: em dev o storage é filesystem com endpoint local assinado para upload-url; em produção S3 via boto3/presign. (Avaliar S3-compatible local depois, se quiser paridade total.)
- Comandos: `make up`, `make down`, `make logs`, `make migrate`, `make test`, `make shell`, `make makemigrations`.

> **Estado atual:** Docker 27.5.0 + Compose v2.35.1 disponíveis na máquina, mas **nada foi criado/subido** ainda porque o pedido desta etapa é somente o plano. Primeiro passo após aprovação: scaffold + `docker compose up -d --build`.

### 13.2 Variáveis de ambiente (`.env.example`)
Destaques (lista completa vai no `.env.example` do repo):

```dotenv
# Django
DJANGO_SETTINGS_MODULE=kume.settings.dev
DJANGO_SECRET_KEY=change-me
DJANGO_DEBUG=true
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
DJANGO_CSRF_TRUSTED_ORIGINS=http://localhost:8000
DJANGO_URL_PREFIX=
CORS_ALLOWED_ORIGINS=

# Postgres
POSTGRES_DB=kume
POSTGRES_USER=kume
POSTGRES_PASSWORD=kume
POSTGRES_HOST=postgres
POSTGRES_PORT=5432

# Valkey / Celery
VALKEY_HOST=valkey
VALKEY_PORT=6379
VALKEY_DB_CACHE=0
VALKEY_PASSWORD=
VALKEY_KEY_PREFIX=kume
CELERY_BROKER_URL=redis://valkey:6379/1
CELERY_RESULT_BACKEND=redis://valkey:6379/2

# Firebase — cole aqui o JSON da service account (uma linha) ou use o arquivo
FIREBASE_SERVICE_ACCOUNT_JSON=''
# FIREBASE_SERVICE_ACCOUNT_FILE=/run/secrets/firebase.json
FIREBASE_CHECK_REVOKED=true
FIREBASE_VERIFY_CACHE_TTL=60
# FIREBASE_AUTH_EMULATOR_HOST=  # opcional em dev

# Open Food Facts
OFF_ENABLED=true
OFF_API_BASE_URL=https://world.openfoodfacts.org   # staging: https://world.openfoodfacts.net
OFF_API_VERSION=v3.6
OFF_USER_AGENT="Kume/1.0 (dev@kume.app)"
OFF_TIMEOUT_SECONDS=5
OFF_RATE_LIMIT_PER_MINUTE=12
# OFF_BASIC_AUTH_USER=off / OFF_BASIC_AUTH_PASSWORD=off (staging)

# Storage
STORAGE_BACKEND=filesystem       # s3 em produção
AWS_ACCESS_KEY_ID=
AWS_SECRET_ACCESS_KEY=
AWS_S3_REGION_NAME=
AWS_STORAGE_BUCKET_NAME=
AWS_PUBLIC_BUCKET_NAME=
UPLOAD_URL_TTL_SECONDS=600
PROFILE_PHOTO_MAX_SIZE_MB=5
SUBMISSION_PHOTO_MAX_SIZE_MB=10

# URLs públicas
PUBLIC_SITE_URL=https://kume.app

# IA (extração de rótulos)
AI_PROVIDER=fake                 # fake (dev/testes) | bedrock (AWS Bedrock)
AI_API_KEY=
AI_MODEL=                        # ex.: amazon.nova-lite-v1:0 (Bedrock)
AI_AWS_REGION=us-east-1
AI_MAX_TOKENS=1800
AI_TIMEOUT_SECONDS=60

# Apple (App Store + Sign in with Apple)
APPLE_BUNDLE_ID=
APPLE_APP_APPLE_ID=
APPLE_ISSUER_ID=
APPLE_KEY_ID=
APPLE_PRIVATE_KEY=
APPLE_ENVIRONMENT=sandbox
APPLE_SIGNIN_CLIENT_ID=
APPLE_SIGNIN_TEAM_ID=
APPLE_SIGNIN_KEY_ID=
APPLE_SIGNIN_PRIVATE_KEY=

# Google Play
GOOGLE_PLAY_PACKAGE_NAME=
GOOGLE_PLAY_SERVICE_ACCOUNT_JSON=
GOOGLE_PUBSUB_AUDIENCE=
GOOGLE_PUBSUB_SERVICE_ACCOUNT_EMAIL=

# Observabilidade
SENTRY_DSN=
DJANGO_LOG_LEVEL=INFO
```

- `FIREBASE_SERVICE_ACCOUNT_JSON` aceita o JSON completo em uma linha (com `private_key` contendo `\n` escapado) ou `FIREBASE_SERVICE_ACCOUNT_FILE` apontando para um arquivo/segredo Docker. Em produção, usar secret manager/arquivo, não `.env` versionado.
- Settings divididos em `kume/settings/{base,dev,prod,test}.py`; `test.py` usa `CELERY_TASK_ALWAYS_EAGER=True`, cache no DB 15 do Valkey e storage temporário.

### 13.3 Worker/Celery — onde entra e por quê

O request do Django (WSGI, síncrono) faz só o que precisa ser imediato e barato. Tudo que depende de rede externa lenta/instável, **rate limit**, geração pesada de arquivo, **retry**, **agendamento** ou fan-out vai para o worker. O Valkey que já existe serve de broker (DB 1) e result backend (DB 2); o worker é o único processo adicional (o `beat` dispara o que é periódico).

| Caso de uso | Gatilho | Task (fila) | Por que não fazer no request |
| --- | --- | --- | --- |
| Buscar produto no Open Food Facts | scan de barcode que não está no catálogo (quando não há slot no bucket) | `catalog.fetch_off_product` | Limite de 15 req/min/IP do OFF exige fila + rate limit + retry com backoff; não pode prender o request |
| Importar/atualizar catálogo do OFF | comando manual / periódico | `catalog.import_off_dump`, `refresh_stale_products` | Lote grande, respeita rate limit, roda em janela controlada |
| Extração por IA das fotos da submissão | `POST /submissions/` | `contributions.extract_submission` | Chamada lenta/cara a modelo de visão, sujeita a timeout/retry; upload responde na hora |
| Recalcular qualidade do produto | aprovação/edição/publish, nova metodologia | `scoring.rescore_product`, `rescore_all_products` | Re-score em massa de milhares de produtos ao trocar a metodologia; desacopla da resposta |
| Pré-aquecer `for_you` do histórico/favoritos | `PUT /users/profile/` | `scoring.warm_user_scores` | `profile_version` já invalida o cache na hora (leitura recalcula sob demanda); a task só aquece listas grandes |
| Notificações (inbox + push FCM) | produto publicado (avise-me/pedidos), submissão aprovada/rejeitada, pontos/badges, família | `notifications.deliver_notification` | FCM é rede externa, trata token inválido, retry; o inbox é gravado em transação e o push sai depois |
| Webhooks da App Store / Google Play | POST dos webhooks | `subscriptions.process_store_event`, `reconcile_subscriptions` | Responder 2xx rápido para a loja não reenviar; processamento idempotente + reconsulta periódica do estado real |
| Gerar pacotes offline e deltas | mudança em produto/metodologia | `offline.build_pack_release`, `offline.build_pack_delta` | Montar/compactar/enviar arquivo grande ao storage; não pode atrasar publicação do produto |
| OG image do compartilhamento | mudança de nome/score ou primeira geração | `sharing.generate_og_image` | Render com Pillow + upload; cacheado e regenerado fora do request de leitura |
| Badges, liga e estatísticas | pontos aprovados; Beat semanal | `gamification.recompute_badges`, `assign_league_group`, `finalize_league_week` | Regra temporal (semana) e agregação; fechamento/atribuição de grupos não pertencem ao request |
| Insights premium | novo scan / fim de período | `insights.recompute_insights` | Agregação sobre histórico; snapshot em cache/banco |
| Limpeza externa da deleção de conta | `DELETE /users/delete` | `accounts.purge_media`, `retry_external_deletion` | Apagar arquivos no S3 e repetir revogação Apple/Firebase sem bloquear/arriscar a transação local |
| Despacho de eventos e higiene | `on_commit` + Beat | `core.dispatch_outbox`, `cleanup_expired_tickets` | Garante entrega idempotente de eventos de domínio; limpa upload tickets, caches e registros expirados |

**O que NÃO vai para o worker (fica síncrono):** login/signup, leitura de produto existente, cálculo de `quality`/`for_you`/`safety` de um produto no request (engine puro, rápido), favoritos/histórico, pedidos/inscrições, entitlements (cache), CRUD do perfil, validações e respostas de share.

**Por que Celery e não só threads/`on_commit`:** precisamos de retry com backoff, rate limit compartilhado entre processos, tarefas agendadas (Beat), isolamento de falhas e visibilidade das filas. O worker é justificado desde o dia 1 por OFF (limite de taxa), IA, notificações, webhooks das lojas, packs offline e liga semanal. Em dev dá para reduzir containers rodando `worker -B` (Beat embutido); em produção, `worker` e `beat` separados.

---

## 14. Testes

- **Runner:** `pytest` + `pytest-django` + `pytest-cov` (recomendado; alternativa: runner do Django como a Zimbo). Tudo roda dentro do container (`docker compose exec app pytest`).
- **Banco de teste:** Postgres real (JSONB, constraints, FTS, `select_for_update`); Valkey real em DB separado (15) com flush por fixture; Celery eager; storage temporário.
- **Organização:** testes por app (`app/tests/test_*.py`) + `tests/` transversal (matriz de rotas, segurança, contrato OpenAPI).
- **Cobertura obrigatória:**
  - **Unitários puros:** engine de scoring (tabela por regra, limites, alergias, labels, versões), normalização de barcode/GTIN, geração de slug/alias, máquina de estados de assinatura, merge de delta de pack, mapper do OFF, validação do schema de IA, regras de liga/badges/níveis, permissões.
  - **API (cada endpoint):** sucesso, 400 validação, 401 ausente/inválido/expirado/revogado, 403 `PREMIUM_REQUIRED`/`LEVEL_REQUIRED`/`STAFF_REQUIRED`, 404 com códigos e extras (`queue_status`, `USER_NOT_FOUND` vs 401), 429, paginação, idempotência (signup repetido, favorito repetido, pedido repetido, webhook reentregue), auth opcional do barcode (sem token = sem `for_you`; token inválido = 401), share público nunca contém `for_you`, revisão sem autoaprovação, alérgeno escalando para equipe, deleção apagando tudo.
  - **Integrações mockadas no limite HTTP:** `respx` para OFF (200/404/429/503/timeout/payload inválido/redirect); Firebase (verificador e Admin SDK mockados); Apple (verificador oficial mockado + fixtures de payloads); Google (OIDC e Play API mockados); IA (fake extractor). Nenhum teste chama serviço externo real.
  - **Tasks/eventos:** idempotência, retry, outbox (processa uma vez, sobrevive a falha), notificações, re-score em nova metodologia, aprovação de submissão pontuando uma única vez.
  - **Concorrência/constraints:** aprovação simultânea de pontos, assentos de família, favorito duplicado, signup concorrente, liga com empate.
  - **OG image:** MIME, dimensões, tamanho, cache/ETag.
  - **Qualidade:** `ruff check`, `ruff format --check`, `mypy` em `core`/`scoring`/`integrations`, `manage.py check --deploy`, `spectacular --validate`; gate de cobertura ≥ 90% global (100% das regras de scoring e códigos de erro).
- **Matriz de rastreabilidade:** arquivo `tests/ENDPOINT_MATRIX.md` (ou teste parametrizado) listando cada linha de `kume_endpoints.md` → testes correspondentes, para garantir que nenhum endpoint ficou sem cobertura.

---

## 15. Ordem de implementação (tudo entra nesta entrega; fases só organizam a execução)

1. **Fase 0 — Fundação:** scaffold, settings, Docker Compose (app/worker/beat/postgres/valkey), CI, `/health`, error handler, paginação, cache keys, throttle, OpenAPI, Firebase provider + permissões, `core` (BaseModel, Country, outbox, auditoria), factories e base de testes.
2. **Fase 1 — Conta e conteúdo:** `accounts` (`/users/*` exceto foto/storage se ainda não pronto) + `content` (`/core/*`) + fluxo login/signup/deleção (mock Firebase/Apple) + testes.
3. **Fase 2 — Catálogo e scoring:** `catalog` + `integrations/openfoodfacts` + `scoring` + implementação de `MethodologyVersion`/engine + endpoints `/products/*` + `sharing` (share, OG image, eventos) + comando `off_import` + testes.
4. **Fase 3 — Dados do usuário e contribuições:** `library` (`history`, `favorites`, `shopping-list`), `contributions` (`requests`, `submissions`, upload, extração IA fake, correções, revisão), `notifications` (`messenger`).
5. **Fase 4 — Gamificação e backoffice:** `ledger`, `gamification`, `backoffice` (`/admin/*`) + eventos de pontos/liga/badges + sanção.
6. **Fase 5 — Premium:** `subscriptions` (planos, verify/restore, entitlements, webhooks, reconciliador), `family`, `insights`, `offline` (builder de packs/deltas) + testes com bibliotecas das lojas mockadas.
7. **Fase 6 — Endurecimento:** rate limits finais, revisão de segurança/LGPD/ODbL, performance (N+1, índices, cargas), observabilidade, docs de operação, matriz de cobertura 100% dos endpoints.

---

## 16. Riscos e pontos de atenção

- **Rate limit do OFF (15/min/IP):** inviável para scan síncrono em escala; mitigado por catálogo local + import em lote + bucket + fetch assíncrono. Sem import, barcodes desconhecidos podem ficar alguns segundos/minutos até serem ingeridos.
- **Licença ODbL/CC BY-SA do OFF:** exige atribuição e revisão jurídica do banco derivado; imagens precisam de crédito.
- **Apple revocation:** Firebase não guarda token da Apple; o fluxo de deleção precisa do código/autorização do app ou de refresh token armazenado (pergunta 2).
- **Preços/planos:** preços praticados são responsabilidade das lojas; `GET /premium/plans/` precisa refletir os SKUs configurados e pode precisar de tabela por país/moeda.
- **Volume dos packs offline e insights:** definir formato/tamanho para não estourar gateway; usar S3 + gzip/delta e cache.
- **IA:** custo, latência, privacidade das fotos e alucinação em alérgenos; mitigado por schema validado + revisão humana obrigatória.
- **Multi-idioma:** textos de scoring/onboarding/notificações precisam de estratégia (pt-BR primeiro?).
- **Webhooks e concorrência:** lojas reenviam notificações fora de ordem; idempotência + reconciliação periódica são obrigatórias.
- **Deleção de conta:** dados pessoais em vários apps e arquivos; cascata + limpeza assíncrona de storage + auditoria anonimizada.

---

## 17. Decisões fechadas e perguntas abertas / decisões pendentes

### Decisões fechadas
- **IDs:** todos os models do projeto têm PK **UUIDv7** (`UUIDField(primary_key=True, default=uuid.uuid7, editable=False)`), inclusive M2M `through` explícitos, sem `AutoField`/`BigAutoField` de domínio. Na API, `id` = UUID completo em todos os recursos, sem prefixos e **sem `short_id`**. No produto, o UUID da PK é o próprio `id` público; `/products/{id}/...`, `/share/products/{id}/` e `/share/barcode/{ean}/` usam esse UUID; o link compartilhado é `https://kume.app/p/{slug}-{uuid}`. Tabelas contrib/terceiros mantêm schema nativo.
- **Variável do Firebase:** mantido `FIREBASE_SERVICE_ACCOUNT_JSON` (JSON em uma linha) com alternativa `FIREBASE_SERVICE_ACCOUNT_FILE`.
- **Scoring (v1 aprovada e implementada):** `quality` (Nutri-Score + penalidades NOVA/aditivos), `for_you` (objetivo/restrições/alergias/aditivos com `reasons`) e `safety` sempre separado. Alergia presente no produto/traço gera alerta em `safety` e força `for_you.label = "avoid"`, sem alterar `quality`. Enums atuais: goals `muscle_gain`/`weight_loss`/`healthy_eating`; restrictions `lactose`/`gluten_free`/`vegan`/`vegetarian`; quality `excellent`/`good`/`regular`/`poor`/`unknown`; for_you `compatible`/`moderate`/`avoid`; safety `ok`/`warning`/`alert`. Pesos, fontes e versão ficam em `content.MethodologyVersion` (versão ativa sobrepõe os defaults; publicar nova versão exige re-score via task `scoring.tasks.rescore_all_products`) e são expostos em `GET /core/methodology/`.
- **Catálogo inicial:** Brasil. Comando `python manage.py off_import --file <dump.jsonl> --country BR [--limit N] [--dry-run]` importa o dump JSONL do Open Food Facts filtrando `countries_tags` Brasil (aceita `--country all`). Busca local no Postgres por enquanto; fallback OFF/Search-a-licious e refresh automático ficam como evolução opcional.
- **IA:** AWS Bedrock. Implementado `integrations/ai/bedrock.py` via boto3 `bedrock-runtime.converse` (visão) com `AI_PROVIDER=bedrock`, `AI_MODEL`, `AI_AWS_REGION`, `AI_MAX_TOKENS` e credenciais AWS padrão (env/IAM). O default em dev/testes continua `fake`. A saída é normalizada (aditivos `INS`, alérgenos/atributos, confidence) e falhas/baixa confiança/alérgenos escalam a submissão para revisão humana.
- **Idiomas:** pt-BR e inglês. `reasons` do `for_you` e mensagens de `safety` saem em pt-BR (default) ou inglês conforme `UserSettings.language` (`PATCH /users/settings/` com `language: "en"`); no `POST /products/barcode/{ean}/for-you/` anônimo vale `language` no corpo ou `Accept-Language` (fallback pt-BR). Labels/status são códigos estáveis. Textos de notificações, detalhes de erro e conteúdo de onboarding seguem apenas pt-BR por enquanto (i18n completa fica em aberto).

### Perguntas abertas (em aberto)

1. **Revogação Apple no `DELETE /users/delete`:** o Firebase não expõe o token da Apple ao backend. Opções: (a) o app chama `Auth.auth().revokeToken(withAuthorizationCode:)` antes do delete; (b) o app envia um `authorization_code` fresco da Apple no delete e o backend revoga via `/auth/revoke`; (c) o backend guarda o refresh token desde o primeiro login. `DELETE` com corpo é aceitável ou prefere `POST /users/delete`?
2. **Staff × Revisor:** `/admin/*` exige `User.is_staff` (banco) e revisores de comunidade são nível `Revisor` ≥ 500 pontos sem sanção? Revisor `confirm` já publica ou só a equipe publica em `/admin`? Confirmar que "alérgenos sempre vão para a equipe" = qualquer submissão `escalated` ou correção em campos de alérgeno/traços exige ação de staff.
3. **Contratos não detalhados no doc:** shape de `GET /users/login/`/`POST /users/` (`flags`, `billing_ids`), `profile-photo` (multipart/base64), envelope/dedup de `POST /history/` (`client_scan_id`), campos de `/shopping-list/`, `upload-url` e `POST /submissions/`, payload de `review`, `notifications/read` (tudo/ids), `verify/restore`, shape de `insights`, packs offline (formato/escopo/`for_you`), filtros de `alternatives`, canais de `share/events`, campos de `core/config`. Validar as propostas implementadas ou enviar os contratos do app.
4. **Gamificação:** tabela de pontos, níveis e limiares, critérios de badges, regras da liga (tamanho 30, tiers, quantos sobem/descem, fuso/início da semana), efeito exato da sanção (hoje suspende privilégios de revisor).
5. **Premium:** planos/SKUs, preços, limites de família, matriz de entitlements por plano, política de acesso em `grace`/`billing_retry`, origem dos preços de `/premium/plans/`.
6. **Deploy e storage:** destino (AWS? ECS/Lambda?), buckets S3/região/CDN, se `kume.app` (site, `.well-known`, `/p/...`) fica em outro projeto; em dev storage filesystem + upload local assinado (sem MinIO) está ok?
7. **Testes e admin:** confirma pytest-django (em vez do runner do Django) e Django Admin em `/staff-admin/` para conteúdo/config?
8. **Timezones e limites:** fuso padrão para liga/insights (UTC hoje), janela aceitável de `scanned_at`, dedup de scans repetidos, rate limits.
9. **LGPD/legal:** prazo/forma de deleção (hoje imediata), o que pode permanecer anonimizado, revisão da licença ODbL do OFF.

---

## 18. Status da implementação (22/12/2026)

**Entregue e rodando localmente via Docker Compose** (`app`, `worker`, `beat`, `postgres` 19.0, `valkey` 9.2.2; portas host `8001`, `5434`, `6381` para não colidir com containers já ativos na máquina).

- Estrutura criada com 16 apps de domínio (`core`, `accounts`, `content`, `catalog`, `scoring`, `library`, `contributions`, `sharing`, `notifications`, `subscriptions`, `family`, `insights`, `offline`, `gamification`, `ledger`, `backoffice`) + `integrations/` (firebase, openfoodfacts, appstore, googleplay, ai, storage) + `kume/settings/{base,dev,prod,test}.py`.
- **IDs:** todos os models usam PK `UUIDField(default=uuid.uuid7)` herdada de `core.BaseModel`, incluindo M2M `through` explícitos (teste automatizado percorre todos os models e valida). Sem `short_id`/prefixos: `id` da API é o UUID completo e o link público é `https://kume.app/p/{slug}-{uuid}`.
- **Auth Firebase:** `integrations/firebase/auth.py` (lazy, `check_revoked` configurável, cache de verificação no Valkey), `FirebaseTokenAuthentication`, `IsRegisteredUser`, `IsFirebaseTokenOnly`, `HasEntitlement`, `HasReviewerLevel`, `HasCollaboratorLevel`, `IsStaff`; login 404 `USER_NOT_FOUND`, signup 201/200 idempotente, deleção com Firebase + limpeza de mídia. Modo fake para testes.
- **Endpoints:** todos os grupos de `kume_endpoints.md` implementados (users, core, products, share, history, favorites, shopping-list, requests, submissions, review, messenger, premium, family, insights, offline, gamification, ledger, admin). Contratos não detalhados no doc foram implementados com as propostas do plano (ex.: `billing_ids` no login, filtros de alternatives `more_protein`/`less_sugar`/`less_sodium`/`less_calories`/`fewer_additives`, packs offline JSONL gzip com delta por `?since=`).
- **Integrações:** OFF v3.6 com mapper + client httpx (mockado nos testes) e comando `off_import` para dump JSONL com filtro padrão Brasil; IA fake (dev/testes) e **AWS Bedrock** via `integrations/ai/bedrock.py` (Converse API, boto3, normalização de JSON/confidence); App Store Library/Google Play com caminho real preparado e modo fake nos testes; FCM via Admin SDK (fake em dev/testes); storage filesystem local com endpoint de upload assinado local (S3 presign preparado para produção).
- **Scoring v1 + idiomas:** `quality` (Nutri-Score + penalidades NOVA/aditivos), `for_you` e `safety` em engine puro/versionado com `MethodologyVersion` ativa sobrepondo defaults e `/core/methodology/`. `reasons` e mensagens de `safety` em pt-BR e inglês conforme `UserSettings.language` (ou `language`/`Accept-Language` no for-you anônimo).
- **Gamificação/ledger:** níveis default (Novato, Colaborador 100, Revisor 500, Especialista 1500), pontos idempotentes, liga semanal (grupos de 30, ranking por pontos aprovados na semana, zonas), badges, sanção de revisor; `/admin/*` staff auditado (`AuditLog`).
- **Premium:** entitlements `family`, `insights`, `offline`, `advanced_filters`; verify/restore Apple/Google (fake), webhooks idempotentes (Apple `notificationUUID`, Google `messageId` + OIDC), família com seats e avaliação por membro, insights semana/mês, packs offline full/delta.
- **Testes:** 238 testes em `tests/` (pytest-django + Postgres real + Valkey DB 15 + Celery eager), cobrindo auth, todos os endpoints, idempotência, constraints, scoring, tasks, integrações mockadas e matriz de IDs. Cobertura ~91% das linhas; `ruff check .` limpo.
- **Divergências deliberadas em relação à proposta original:**
  - App `library` em vez de `collections` (o nome `collections` sombreava o módulo `collections` da stdlib e quebrava o import do Django).
  - `requirements.txt` pinado em vez de `uv.lock` (instalação direta no Dockerfile; `httpx==0.28.1` fixado pelo `firebase-admin 7.8.0`; `redis==8.2.1` exigido pelo transporte redis do Kombu/Celery).
  - Volume do Postgres 19 montado em `/var/lib/postgresql` (layout 18+), não em `/data`.
  - Host ports `8001/5434/6381` para evitar conflito com containers locais existentes; portas internas da rede Compose seguem `8000/5432/6379`.
  - Sem drf-spectacular nem MinIO nesta primeira entrega; upload local por endpoint assinado em dev, S3 previsto no adapter de storage.
  - Tarefas assíncronas essenciais (extração, push, score, packs, liga, outbox) implementadas; reconciliação periódica real das lojas, refresh automático do OFF e workers de fila de rate limit ficam como evolução sobre os serviços/tasks já criados.
