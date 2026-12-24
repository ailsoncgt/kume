# Kume · Lista de endpoints

Este documento segue o padrão do app da Zimbo (`zimbo-app/src/api`):

- **Gateway e serviço:** `https://apigw.<domínio>/{dev|prod}/kume`, como a Zimbo usa `apigw.zimbo.africa/{dev|prod}/zimbo`.
- **Autenticação:**
  - Fica com o **Firebase Auth**.
  - O app faz o login pelo SDK do Firebase e envia `Authorization: Bearer <Firebase ID token>`.
  - O backend valida o token com o Firebase Admin SDK e não tem rota por tipo de login.
- **Rotas:**
  - Agrupadas por domínio: `/users`, `/products`, `/gamification`, `/messenger`, `/core`.
  - Nomes em kebab-case e corpo em snake_case.
  - Coleções terminam com `/`.
  - Paginação por `?page=`.
- **Versão por rota:** quando um contrato muda, a rota ganha um sufixo (`/users/v3`, `/ledger/history/v2`) e a versão antiga continua servindo os apps antigos. O Kume começa sem sufixo.

Marcas usadas nas tabelas:

- 🔓 sem token
- 👤 com Bearer
- 💎 Premium
- 🛡️ Revisor ou equipe

## Decisões que orientam a API

1. **Um signup só, para qualquer método.**
   - Apple, Google, Facebook e e-mail são resolvidos no app pelo Firebase Auth (`signInWithCredential`, ou e-mail com senha ou link).
   - Para o backend tudo chega igual: um Bearer válido.
   - Não existem `/auth/apple`, `/auth/google` etc.
2. **Login e cadastro na mesma sequência** (o mesmo fluxo de login e signupV3 do app da Zimbo):
   1. O app autentica no Firebase.
   2. O app chama `GET /users/login/`.
   3. Se a resposta for `200`, a conta existe e o app entra.
   4. Se for `404`, o token é válido mas não há conta no Kume, e o app segue para `POST /users/`, reaproveitando o mesmo token.
   5. Sem rede, timeout ou `5xx` **não** significa "sem conta": o app mostra o erro e não manda para o cadastro.
3. **O código de barras é a identidade do produto.** Nada duplica: se o produto já existe ou já está na fila, a resposta diz isso.
4. **Duas notas.**
   - `quality` (0–100) é universal.
   - `for_you` (%) é pessoal e nunca sai em rota pública.
5. **Alergia é alerta, não média.** `safety.alerts[]` vem sempre separado das notas.
6. **Escanear é grátis e sem limite.** Os recursos Premium respondem `403` com `code: "PREMIUM_REQUIRED"`.
7. **Antes da conta.**
   - O onboarding e o primeiro scan funcionam sem conta.
   - As respostas do quiz e os scans ficam no aparelho e vão no corpo do `POST /users/` quando a pessoa cria a conta (tela 10A).

---

## 1. Usuário e conta · `/users`

| Método | Rota | Acesso | O que faz |
| --- | --- | --- | --- |
| GET | `/users/login/` | 👤 | Devolve o usuário do token: perfil, plano, nível e flags. `404` quando o token é válido e ainda não há conta |
| POST | `/users/` | 👤 | **Signup único**, para qualquer método de login. O corpo está logo abaixo |
| PATCH | `/users/` | 👤 | Edita nome e avatar |
| POST | `/users/profile-photo` | 👤 | Envia a foto de perfil |
| GET | `/users/profile/` | 👤 | Objetivo, restrições, alergias e aditivos a evitar |
| PUT | `/users/profile/` | 👤 | Edita as restrições (tela 23) e recalcula o `for_you` do histórico e dos favoritos |
| PATCH | `/users/settings/` | 👤 | Idioma, notificações e privacidade (ex.: ocultar o nome na liga) |
| DELETE | `/users/delete` | 👤 | Exclui a conta e os dados. A Apple exige essa opção dentro do app |

Corpo do `POST /users/`:

```json
{
  "name": "Ana",
  "email": "ana@email.com",
  "country": "BR",
  "profile": {
    "goal": "muscle_gain",
    "restrictions": ["lactose"],
    "allergies": ["milk"],
    "avoid_additives": ["INS 621", "INS 211"]
  },
  "local_scans": [
    { "barcode": "7891234567890", "scanned_at": "2026-12-22T10:00:00Z" }
  ]
}
```

- O nome e o e-mail vêm do Firebase (`displayName`, `email`) quando o provedor os fornece. A Apple só envia o nome no 1º login, e o e-mail pode ser o relay `@privaterelay.appleid.com`. Nesses casos o app completa os campos.
- O método de login (Apple, Google, Facebook ou e-mail) **não** vai no corpo. Se precisar dele para métricas, o backend lê o método no claim `firebase.sign_in_provider` do token.
- Chamar a rota de novo com uma conta que já existe devolve `200` com o usuário, sem erro. Isso segue o comportamento do `signupV3` da Zimbo, que chama a criação de novo quando a sessão já existe.

## 2. Onboarding e configuração · `/core`

| Método | Rota | Acesso | O que faz |
| --- | --- | --- | --- |
| GET | `/core/config/` | 🔓 | Versão mínima do app, flags e textos remotos |
| GET | `/core/onboarding/questions/` | 🔓 | Perguntas do quiz |
| POST | `/core/onboarding/profile-preview/` | 🔓 | Recebe as respostas do quiz e devolve o perfil gerado (ex.: "O Performance") para a tela de Revelação, antes da conta. Nada é gravado |
| GET | `/core/categories/` | 🔓 | Árvore de categorias. Aceita `?language=pt-BR|en` ou `Accept-Language` (padrão `pt-BR`); `name` volta localizado (fallback para o nome canônico em inglês) |
| GET | `/core/methodology/` | 🔓 | "Como calculamos": pesos, fontes e versão do algoritmo |

## 3. Produtos · `/products`

| Método | Rota | Acesso | O que faz |
| --- | --- | --- | --- |
| GET | `/products/barcode/{ean}/` | 🔓/👤 | Rota principal do scan. **Sem token** devolve `quality`, ingredientes e alérgenos presentes. **Com token** acrescenta `for_you`, `safety` do perfil e registra o scan no histórico. Se o produto não existe: `404 PRODUCT_NOT_FOUND` com `queue_status` (`none`, `queued` ou `in_review`) |
| POST | `/products/barcode/{ean}/for-you/` | 🔓 | Para quem ainda não tem conta: recebe o `profile` no corpo e devolve `for_you` e `safety`, sem gravar nada |
| GET | `/products/{id}/` | 👤 | Mesmo payload, por id (histórico, busca ou link compartilhado) |
| GET | `/products/{id}/ingredients/` | 👤 | Ingredientes com os aditivos marcados |
| GET | `/products/additives/{code}/` | 👤 | Detalhe do aditivo (tela 14) |
| GET | `/products/{id}/alternatives/` | 👤 | Trocas melhores. Os filtros avançados (`?filter=more_protein`) são 💎 |
| GET | `/products/compare/?ids=a,b` | 👤 | Comparação lado a lado (tela 16) |
| GET | `/products/search/?q=&category=&page=` | 👤 | Busca por nome, marca ou categoria |

Resposta resumida:

```json
{
  "id": "prd_7f3k9",
  "barcode": "7891234567890",
  "name": "Club Social Integral",
  "brand": "Club Social",
  "quantity": "144 g",
  "quality": { "score": 48, "label": "regular" },
  "for_you": { "percent": 86, "label": "compatible", "reasons": ["..."] },
  "safety": { "status": "ok", "alerts": [] },
  "share_url": "https://kume.app/p/club-social-integral-7f3k9",
  "source": { "name": "Open Food Facts", "updated_at": "2026-12-01" }
}
```

## 4. Link único e compartilhamento · `/share`

Cada produto tem um link fixo e público: **`https://kume.app/p/{slug}-{short_id}`**.

- O `short_id` nunca muda.
- O `slug` só ajuda a leitura e o SEO. Se o nome do produto mudar, o link antigo redireciona para o novo.
- O link mostra só a Qualidade. O "Para você" é calculado quando quem abre o link tem o app e uma conta.

| Método | Rota | Acesso | O que faz |
| --- | --- | --- | --- |
| GET | `/share/products/{short_id}/` | 🔓 | Dados públicos da página web (tela 13B), sem `for_you` |
| GET | `/share/products/{short_id}/og-image/` | 🔓 | Imagem de pré-visualização para WhatsApp e redes sociais |
| GET | `/share/barcode/{ean}/` | 🔓 | Redireciona para o link canônico |
| POST | `/share/events/` | 👤 | Registra o compartilhamento (`product_id` e `channel`) para métricas |

Universal Links (iOS) e App Links (Android) são servidos pelo site, em `kume.app/.well-known/apple-app-site-association` e `kume.app/.well-known/assetlinks.json`. Com o app instalado, o link abre direto no Resultado.

## 5. Histórico, favoritos e lista · `/history`, `/favorites`, `/shopping-list`

| Método | Rota | Acesso | O que faz |
| --- | --- | --- | --- |
| POST | `/history/` | 👤 | Envia scans em lote (fila do modo offline): `barcode`, `source` e `scanned_at` |
| GET | `/history/?page=` | 👤 | Histórico (tela 21) |
| DELETE | `/history/{id}/` | 👤 | Remove um item |
| DELETE | `/history/` | 👤 | Limpa o histórico |
| GET | `/favorites/` | 👤 | Favoritos |
| POST | `/favorites/` | 👤 | Favorita (`product_id`). Idempotente |
| DELETE | `/favorites/{product_id}/` | 👤 | Desfavorita |
| GET | `/shopping-list/` | 👤 | Lista de compras |
| POST | `/shopping-list/` | 👤 | Adiciona um item |
| DELETE | `/shopping-list/{id}/` | 👤 | Remove um item |

## 6. Produto não encontrado · `/requests` e `/submissions`

| Método | Rota | Acesso | O que faz |
| --- | --- | --- | --- |
| POST | `/requests/` | 👤 | Pede o cadastro de um `barcode`. É idempotente pelo código: `201` na primeira vez, `200 already_queued` depois, com a mensagem "A equipe já foi informada, em breve iremos adicionar o produto" |
| POST | `/requests/{ean}/subscribe/` | 👤 | "Avise-me" quando o produto ganhar nota (conta como +1 pedido) |
| DELETE | `/requests/{ean}/subscribe/` | 👤 | Cancela o aviso |
| POST | `/submissions/upload-url/` | 👤 | Gera a URL de upload das fotos (frente e ingredientes) |
| POST | `/submissions/` | 👤 | Envia o cadastro (`barcode` e as fotos). A IA lê os dados e o cadastro entra em revisão |
| GET | `/submissions/?status=&page=` | 👤 | Minhas contribuições (tela 34) |
| POST | `/submissions/corrections/` | 👤 | Sugere a correção de um dado (a partir do nível Colaborador) |

## 7. Notificações · `/messenger`

Mesmo contrato da Zimbo.

| Método | Rota | Acesso | O que faz |
| --- | --- | --- | --- |
| POST | `/messenger/device` | 👤 | Registra o push: `registration_id`, `type` (`ios`, `android` ou `web`) e `device_id` |
| POST | `/messenger/device/disable` | 👤 | Desativa o dispositivo (logout) |
| GET | `/messenger/notifications/?page=` | 👤 | Caixa de notificações |
| POST | `/messenger/notifications/read/` | 👤 | Marca como lidas |

## 8. Premium · `/premium`

| Método | Rota | Acesso | O que faz |
| --- | --- | --- | --- |
| GET | `/premium/plans/` | 🔓 | Planos e preços (paywall, tela 25) |
| POST | `/premium/verify/` | 👤 | Valida a compra da App Store ou do Google Play |
| POST | `/premium/restore/` | 👤 | Restaura compras |
| GET | `/premium/entitlements/` | 👤 | O que a conta libera: `family`, `insights`, `offline`, `advanced_filters` |
| POST | `/premium/webhooks/app-store/` | 🛡️ | Notificações da App Store (renovação, cancelamento, reembolso) |
| POST | `/premium/webhooks/google-play/` | 🛡️ | Notificações do Google Play |
| GET | `/premium/family/` | 💎 | Perfis da família (tela 27) |
| POST | `/premium/family/` | 💎 | Adiciona uma pessoa (tela 28) |
| PATCH | `/premium/family/{id}/` | 💎 | Edita um perfil |
| DELETE | `/premium/family/{id}/` | 💎 | Remove um perfil |
| GET | `/products/{id}/family/` | 💎 | `for_you` e `safety` de cada membro (tela 29) |
| GET | `/premium/insights/?period=week` | 💎 | Insights da tela Início (tela 30) |
| GET | `/premium/offline/manifest/` | 💎 | Pacotes offline disponíveis |
| GET | `/premium/offline/packs/{id}/?since=` | 💎 | Baixa um pacote, ou só a diferença desde a versão local |

## 9. Gamificação · `/gamification`

Segue os nomes da Zimbo (`/gamification/...`, `/users/ranking`, `/ledger/...`).

| Método | Rota | Acesso | O que faz |
| --- | --- | --- | --- |
| GET | `/gamification/me/` | 👤 | Nível, pontos, progresso, aprovados, pendentes e taxa de aprovação (tela 33) |
| GET | `/ledger/history/?page=` | 👤 | Extrato de pontos. Só entram itens aprovados (tela 35) |
| GET | `/gamification/badges/` | 👤 | Catálogo de badges com o progresso da pessoa |
| GET | `/gamification/league/` | 👤 | Liga semanal: posição, ranking (~30), zonas e fim (tela 38) |
| GET | `/gamification/rules/` | 🔓 | Tabela de pontos e níveis (tela 40) |
| GET | `/users/public/{handle}/` | 🔓 | Perfil público com nível e badges |
| GET | `/gamification/review/queue/` | 🛡️ | Cadastros para validar (tela 39, nível Revisor ou mais) |
| POST | `/gamification/review/{submission_id}/` | 🛡️ | Decisão: `confirm`, `correct` ou `reject`. Alérgenos sempre vão para a equipe |

## 10. Backoffice da equipe · `/admin`

| Método | Rota | O que faz |
| --- | --- | --- |
| GET | `/admin/requests/?sort=demand` | Fila ordenada por pedidos |
| GET | `/admin/submissions/{id}/` | Cadastro com fotos, leitura da IA e validações |
| POST | `/admin/submissions/{id}/approve/` | Publica o produto, dá os pontos e avisa quem pediu |
| POST | `/admin/submissions/{id}/reject/` | Recusa com o motivo |
| PATCH | `/admin/products/{id}/` | Edita o produto e recalcula as notas |
| POST | `/admin/users/{id}/sanction/` | Spam ou produto falso: remove o nível de Revisor |

## Erros padrão

| HTTP | `code` | Quando |
| --- | --- | --- |
| 401 | `UNAUTHENTICATED` | Bearer ausente, inválido ou expirado. O app renova o token com `getIdToken(true)` |
| 404 | `USER_NOT_FOUND` | `GET /users/login/` com token válido e sem conta no Kume. O app vai para o cadastro |
| 403 | `PREMIUM_REQUIRED` | Recurso Premium sem assinatura |
| 403 | `LEVEL_REQUIRED` | Ação acima do nível da pessoa |
| 404 | `PRODUCT_NOT_FOUND` | Código ainda sem cadastro (vem com `queue_status`) |
| 200 | `already_queued` | O produto já está na fila (informativo, não é falha) |
| 429 | `RATE_LIMITED` | Excesso de chamadas (os scans não têm limite de plano) |

## Notas do Firebase Auth

- **Provedores:** Apple, Google, Facebook e e-mail são ativados no console do Firebase. O app usa os botões oficiais de cada um e troca a credencial por um usuário Firebase.
- **Mesmo e-mail em outro provedor:** com "uma conta por e-mail" ativado, o Firebase responde `auth/account-exists-with-different-credential`. O app pede para a pessoa entrar pelo provedor original e liga o novo com `linkWithCredential`. Tudo isso acontece no app, sem rota no backend.
- **Exclusão de conta:** `DELETE /users/delete` apaga os dados no Kume e o usuário no Firebase, pelo Admin SDK. A revogação do token da Apple também acontece aqui.
