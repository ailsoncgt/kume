# Kume · Plano de implementação — Perfis v1

**Status:** implementado (backend + migrações + 50 novos testes + E2E/Postman). Decisões e defaults assumidos registrados na seção 12.
**Fonte:** documento “Kume · Cálculo do perfil alimentar (Perfis v1)” + `kume_endpoints.md` + estado atual do backend.
**Escopo:** classificar a pessoa nos 6 perfis motivacionais (Protetor, Seletivo, Performance, Investigador, Transformador, Consciente), de forma determinística, explicável, versionada e compatível com o que já existe (`/core/onboarding/profile-preview/`, `/core/onboarding/questions/`, `/core/methodology/`, `/users/`, `/users/profile/`, scoring e outbox).

---

## 1. Resumo executivo

- O **perfil motivacional** passa a ser um domínio próprio (`profiles`), com **engine puro** `perfis-v1` (sem Django, testável por tabela), **catálogo de textos/opções versionado** (`perfis-v1`) e um estado persistido por usuário (`ProfileIdentity`).
- O cálculo usa **unidades inteiras** (1 ponto = 420 unidades), com pesos por pergunta, desempate por P1 e ordem fixa dos perfis, traço secundário em ≥ 25%, composição pelo método do maior resto, regra de **pouco sinal** (< 3 pontos → O Consciente incompleto) e override explícito `chosen_profile` (“Não é você?”).
- O **perfil não altera** qualidade, `for_you`, alertas de segurança nem o que a pessoa pode comer. O que muda é **identidade, textos, destaques, missão, plano e ordem do scan**.
- As respostas do quiz passam a ser **guardadas** (versão + answers + resultado) para recalcular quando a pessoa editar o perfil, refizer o quiz ou quando sair uma versão nova (`perfis-v2`).
- O `for_you` continua usando os campos do perfil alimentar; a adaptação do `for_you` para consumir diretamente `goals`, `priorities` e `restrictions` tipadas fica como **fase seguinte** (regras próprias), sem bloquear a entrega dos Perfis v1.
- `POST /core/onboarding/profile-preview/` passa a devolver o contrato completo do documento; `POST /users/` e `PUT /users/profile/` aceitam `answers` + `chosen_profile` e recalculam no servidor; o app nunca envia resultado pronto.
- Entrada inválida → `400` com `code: "INVALID_ANSWER"`.

---

## 2. Como encaixa no que já existe

| Peça atual | Situação hoje | O que muda |
| --- | --- | --- |
| `content.ProfilePersona` | Modelo com regras genéricas (`matches`), usado pelo preview | **Substituído** pela engine `perfis-v1` (código + catálogo versionado). Modelo/tabela podem ser removidos (banco de dev vazio) ou mantidos sem uso; recomendação: remover. |
| `content.OnboardingQuestion` | Perguntas do quiz em banco | `/core/onboarding/questions/` passa a servir as **5 perguntas fixas versionadas** do catálogo `perfis-v1` (ids `goals`, `behavior`, `priorities`, `restrictions`, `context`). Tabela antiga deixa de ser usada (remover). |
| `content.views.ProfilePreviewView` | Regra `_persona_score` simples e fallback “O Equilíbrio” com chaves `goal/restrictions/allergies/avoid_additives` | Vira view fina que valida `answers`/`chosen_profile`, chama `profiles.services.preview()` e devolve o payload completo de Perfis v1. |
| `accounts.UserProfile` | `goal` (1), `restrictions` (lista), `allergies` (lista), `avoid_additives` (lista), `version` | Ganha campos do quiz (`goals`, `priorities`, `behavior`, `context`, `intolerances`, `preferences`) e `answers`; campos antigos ficam como **compatibilidade/deprecação** (ver §4 e §8). |
| `accounts.services.build_user_payload` / login | Devolve `profile`, `plan`, `level`, `flags`, `billing_ids` | Acrescenta `identity` (resumo do Perfil v1) e `profile` com respostas salvas. |
| `POST /users/` | Cria User + `UserProfile` + `local_scans` | Aceita `answers` e `chosen_profile`; recalcula e persiste a identidade. Sem `answers`, mantém caminho legado (identity nula). |
| `PUT /users/profile/` | Recebe `goal/restrictions/allergies/avoid_additives` | Passa a aceitar `answers` + `chosen_profile` (e, opcionalmente, `chosen_profile` sozinho para trocar/voltar perfil); recalcula, persiste e emite eventos. Campos legados continuam aceitos. |
| `scoring.engine` (`for_you`/`safety`) | Usa `goal`, `restrictions`, `allergies`, `avoid_additives` | **Não muda** nesta entrega. A engine de perfil não toca em `quality`, `for_you` nem `safety`. Fase 2 adapta o `for_you` às novas respostas (ver §8). |
| `family.FamilyMember` | `goal/restrictions/allergies/avoid_additives` | Sem mudança nesta entrega (continua alimentando o scoring dos membros e o recurso “Perfis da família”). |
| `core.OutboxEvent` | Já existe | Recebe `profile.switched` (from, to, percent_from, percent_to) e `profile.primary_changed`. |
| `GET /core/methodology/` | Metodologia de qualidade (`v1`) | Ganha seção `profiles` (versão `perfis-v1`, pesos, opções, textos, regras) para a tela 24 “Como calculamos”; campos atuais preservados. |
| Testes/Postman/E2E | Cobertura de perfis antigos | Atualizar testes de `content`/`users`, criar suíte `perfis-v1` com os 16 casos, atualizar exemplos do Postman e `scripts/e2e_smoke.py`. |

---

## 3. Arquitetura proposta

### Novo app Django `profiles`

```
profiles/
├── engine.py        # puro, sem imports Django: inputs validados -> resultado perfis-v1
├── catalog.py       # versão "perfis-v1": perfis, perguntas/opções, pesos, textos, missões, planos
├── validators.py    # validação/normalização de answers + chosen_profile (erros INVALID_ANSWER)
├── models.py        # ProfileIdentity (1:1 User)
├── services.py      # preview, persistir, recalcular, trocar perfil, payloads
├── tasks.py         # recálculo em lote para nova versão (Celery)
├── admin.py
└── tests/           # engine (16 casos), validação, serviços, API
```

- **Engine puro** (`engine.py`): recebe `answers` canônicas (dict), `chosen_profile` e um catálogo/versão; devolve o resultado estruturado. Nenhum import de Django/model/HTTP — tudo testável com os 16 casos.
- **Catálogo** (`catalog.py`): única fonte de verdade para pesos, mapeamentos, ordem dos perfis, textos PT-BR (e EN, ver §9), missões, plano, destaques. `PROFILES_VERSION = "perfis-v1"`. Mudou peso, texto de regra ou opção do quiz → nova versão + casos de teste atualizados.
- **Serviços**: únicos autorizados a tocar ORM/transações/outbox; `accounts` e `content` chamam `profiles.services` (import local para evitar ciclo).
- **Dependências**: `profiles` → `core` (BaseModel, outbox, exceptions) e `accounts.User` via `settings.AUTH_USER_MODEL` (FK apenas). `accounts`/`content` → `profiles.services` em runtime. `scoring` não depende de `profiles` nesta entrega.

---

## 4. Modelo de dados

### 4.1 `profiles.ProfileIdentity` (novo, 1:1 com usuário)

| Campo | Tipo | Função |
| --- | --- | --- |
| `id` | UUIDv7 (BaseModel) | PK padrão do projeto |
| `user` | OneToOne `AUTH_USER_MODEL`, CASCADE, `related_name="profile_identity"` | Dono |
| `version` | CharField(20), default `"perfis-v1"` | Versão da regra usada no último cálculo |
| `answers` | JSONField(default=dict) | Respostas canônicas validadas (P1–P5; preserva `null`/ausente para puladas) |
| `chosen_profile` | CharField(20), blank, default `""` | Override manual (“Não é você?”); vazio = sem override |
| `result` | JSONField(default=dict) | Snapshot completo do resultado calculado (primary, secondary, composition, reasons, highlights, message, mission, plan, confidence, share, status etc.) |
| `computed_at` | DateTimeField | Último cálculo |
| timestamps | BaseModel | `created_at`/`updated_at` |

- Índice único em `user`. Sem histórico de cada cálculo nesta v1 (o snapshot atual + `answers` bastam para auditoria; eventos de troca ficam no outbox). Se precisar de trilha completa depois, adicionar tabela de snapshots sem quebrar o contrato.
- `on_delete=CASCADE`: `DELETE /users/delete` continua apagando tudo do usuário.

### 4.2 `accounts.UserProfile` — evolução compatível

Campos novos (todos opcionais para migração suave):

| Campo | Tipo | Observação |
| --- | --- | --- |
| `goals` | JSONField(default=list) | P1 (lista de ids válidos) |
| `priorities` | JSONField(default=list) | P3 |
| `behavior` | CharField(30), blank | P2 |
| `context` | CharField(30), blank | P5 |
| `intolerances` | JSONField(default=list) | P4 intolerâncias |
| `preferences` | JSONField(default=list) | P4 preferências |
| `restrictions_none` | BooleanField(default=False) | “Não tenho restrições” (conta como P4 respondida) |
| `answers` | JSONField(default=dict) | Cópia canônica das respostas do quiz (fonte para recálculo) |
| `quiz_version` | CharField(20), blank | Versão das respostas (ex.: `perfis-v1`) |

- **Campos legados preservados** (`goal`, `restrictions`, `allergies`, `avoid_additives`) para não quebrar scoring/for_you atual e apps antigos. Regra de convivência:
  - Ao receber `answers` novas, derivar os campos legados de forma determinística: `allergies` = `restrictions.allergies`; `restrictions` = união de `intolerances` + `preferences` (mais `lactose`/`vegan` etc. no vocabulário do engine atual); `goal` = primeiro goal mapeado para o vocabulário atual (`muscle_gain`, `weight_loss`, `healthy_eating`) quando houver; `avoid_additives` mantido se enviado explicitamente (campo extra legado) ou herdado.
  - Se o cliente enviar apenas o payload legado (sem `answers`), comportamento atual é mantido e `ProfileIdentity` fica ausente/não recalculada.
  - Quando o app migrar 100%, os campos legados podem ser removidos numa versão futura.

### 4.3 Eventos (outbox)

- `profile.switched`: `{user_id, from_profile, to, percent_from, percent_to, calculated_primary, version}` — emitido a cada troca real de `chosen_profile` (inclui voltar ao calculado, com `to` = perfil calculado). Sinal de calibração (metas da seção 8).
- `profile.primary_changed`: `{user_id, from, to, calculated_primary, had_chosen_profile, version}` — emitido quando o principal calculado muda após edição de respostas (sem `chosen_profile`), para o app avisar “Seu perfil agora é O X”.
- `profile.recalculated`: `{user_id, version, primary, secondary, status}` — útil para recálculo em lote por nova versão.

---

## 5. Regras `perfis-v1` (engine pura)

### 5.1 Perfis e ordem de desempate

Ordem fixa: `protector` → `selective` → `performance` → `investigator` → `transformer` → `conscious`.

Cada perfil no catálogo tem: `id`, nome localizado, foco, cor, destaque padrão, prioridades padrão do plano, frases da mensagem principal, frase de traço secundário, missão + `metric`/`metric_label`, variações de missão do Seletivo.

### 5.2 Entradas e pontos (1 ponto = 420 unidades)

| Pergunta (campo) | Tipo | Total | Distribuição |
| --- | --- | --- | --- |
| P1 `goals` | múltipla (7 opções) | 6 pts = 2520 u | dividido igualmente entre os marcados: `lose_weight`→transformer; `muscle_gain`→performance; `blood_pressure`, `diabetes`, `find_fast`→selective; `less_ultra_processed`→conscious; `new_habits`→transformer |
| P2 `behavior` | única (5 opções) | 3 pts = 1260 u | `price`→conscious; `ingredients`→investigator; `trusted_brands`→conscious; `impulse`→transformer; `nutritionist`→perfil que lidera a P1 (empate: ordem fixa; sem objetivos → transformer) |
| P3 `priorities` | múltipla (6 opções) | 2 pts = 840 u | dividido igualmente: `protein`→performance; `added_sugar`, `sodium`→conscious; `additives`, `processing`→investigator; `calories`→transformer |
| P4 `restrictions` | objeto tipado ou `{none:true}` | +1 pt por item, até 2 pts (840 u cada) | tudo para `selective`; `none:true` = 0 pts e conta como respondida |
| P5 `context` | única (4 opções) | `family_kids`/`someone_restricted` = 12 pts (5040 u); `partner` = 2 pts (840 u); `just_me` = 0 | tudo para `protector` |

- Pergunta pulada (`null`/ausente) = 0 pts e não conta em `confidence`.
- **Unidades inteiras**: `6 pts / n` vira `2520 // n` unidades? O documento garante que 2520 é divisível por 1..7 e 840 por 1..6 (2520/7=360; 840/6=140), então a divisão inteira é exata e não há arredondamento.
- **P4**: contar itens únicos de `allergies` + `intolerances` + `preferences` (limite de 2 para pontuar; lista completa continua indo para alertas). `none:true` → 0 itens.

### 5.3 Ranking, principal, secundário e composição

1. Somar unidades por perfil.
2. Ordenar: unidades ↓; empate → mais unidades vindas de P1 (goals) ↓; empate → ordem fixa dos perfis.
3. `calculated_primary` = 1º do ranking (calculado, independente de escolha).
4. **Pouco sinal**: se total de unidades < 3 pts (1260 u) → resultado incompleto (`status: "incomplete"`, `primary: "conscious"`, `show_composition: false`, sem secundário, ver §5.6).
5. Com `chosen_profile` válido e diferente do calculado → `primary = chosen_profile`, `primary_source = "chosen"`; caso contrário `primary = calculated_primary`, `primary_source = "calculated"`.
6. **Secundário**: com escolha manual, primeiro perfil do ranking calculado diferente do escolhido com ≥ 25% do total; sem escolha, 2º do ranking se ≥ 25% do total. Comparação exata em unidades: `unidades_secundario * 4 >= total_unidades`. Sem secundário → `null`.
7. **Composição**: todos os 6 perfis, ordenados pelo ranking; `percent` inteiro pelo método do maior resto (piso de cada %, distribui +1 pelos maiores restos; empate de resto pela ordem do ranking); soma 100. `points` na API = `round(unidades / 420, 2)`.
8. `reasons`: uma entrada por contribuição com pontos > 0, na ordem P1 → P2 → P3 → P4 → P5 e ordem canônica das opções dentro de cada pergunta; `{question, answer, profile, points}`; P4 agregada em uma linha `{question:"restrictions", answer:"<n>", profile:"selective", points:<min(n,2)>}` (ver decisão §11).

### 5.4 Destaques (3 chips)

- **Temas que não podem se repetir**: açúcar (`added_sugar`/`diabetes`), sódio (`sodium`/`blood_pressure`), processamento (`processing`/`less_ultra_processed`).
- **Slot 1 (`main`)**: resposta que mais deu pontos ao principal; empate: P1 (objetivo) > P5 (para quem) > P2 (como escolhe) > P3 (prioridade); empate dentro da mesma categoria pela ordem canônica da pergunta. Se o principal não recebeu pontos de nenhuma resposta (escolhido ou incompleto) → destaque padrão do perfil.
- **Slot 2 (`priority`)**: 1ª prioridade (P3) ligada ao principal (ordem canônica), pulando tema já usado; se não houver, 1ª prioridade marcada (ordem canônica), pulando tema já usado; se não houver prioridade ou todas conflitarem → reserva.
- **Slot 3 (`secondary`)**: se houver traço secundário → `"+ <nome do perfil secundário>"` (`source: secondary:<id>`); senão → reserva.
- **Reserva** (para qualquer slot vazio, pulando repetidos/tema já usado): 1) objetivos ligados ao principal; 2) outros objetivos; 3) prioridades; 4) como escolhe; 5) para quem; 6) destaque padrão do perfil. `impulse` e `just_me` não geram destaque. Se ainda faltar, repetir o destaque padrão apenas se não houver outro (evitar chips duplicados).
- Textos de destaque conforme tabela do documento (P1, P2, P3, P5 e padrões por perfil).
- `source` segue o padrão do exemplo: `goals:muscle_gain`, `behavior:ingredients`, `priorities:protein`, `context:family_kids`, `secondary:investigator`, `default:performance`.

### 5.5 Mensagem, missão, plano, confiança e share

- **Mensagem**: 2 frases fixas do principal + frase de traço secundário (quando existir). Incompleto → frase específica de análise incompleta.
- **Missão**: tabela por perfil (`text`, `metric`, `metric_label`). **Seletivo**: se `find_fast` não foi marcado e há `blood_pressure` e/ou `diabetes` → variações do documento; senão missão padrão. Demais perfis: fixas.
- **Plano** (lista de cards `{type, title, text}`):
  1. `highlight`: até 3 prioridades da P3 (ligadas ao principal primeiro; ordem canônica); sem P3 → prioridades padrão do perfil do documento. Título/texto localizados conforme catálogo.
  2. `alert`: itens da P4 (se >3: “leite, ovo e mais 2”); omitido quando não há restrições/itens.
  3. `resource`: recurso do perfil (Protetor: Perfis da família; Seletivo: Filtro do que combina; Performance: Proteína comparada; Investigador: Aditivos explicados; Transformador: Uma troca por semana; Consciente: Nível de processamento) — **regra de exibição a confirmar** (§11).
  4. `swaps`: objetivo que mais deu pontos ao principal (senão 1º objetivo marcado) → título “Trocas para o seu objetivo” + texto com o label do objetivo; sem objetivos, omitir (ou fallback a definir).
- **Confiança**: `answered` = quantas das 5 perguntas foram respondidas (`none:true` conta); `total: 5`; `label` localizado.
- **Share**: `{name, secondary (nome ou null), highlights (textos dos chips), mascot}` — nunca inclui restrições, objetivos de saúde, composição, motivos ou indicadores.

### 5.6 Estado incompleto (< 3 pontos)

- `status: "incomplete"`, `primary: "conscious"`, `primary_source: "calculated"`, `calculated_primary: "conscious"`, `secondary: null`, `show_composition: false`.
- `composition`: 6 perfis com pontos/percentuais calculados (ou zeros se total = 0) — app esconde via `show_composition`.
- `message`: frase de análise incompleta do documento.
- `highlights`: destaque padrão “Equilíbrio” (forma exata — só 1 chip ou 3 slots — confirmar §11).
- `mission`/`plan`/`share`: definir catálogo do estado incompleto (proposta: missão do Consciente, plano convidando a completar o quiz, share com “Consciente”/“Equilíbrio”).

---

## 6. API — contratos e encaixe nas rotas atuais

### 6.1 `POST /core/onboarding/profile-preview/` 🔓

Request:
```json
{
  "answers": {
    "goals": ["muscle_gain"],
    "behavior": "ingredients",
    "priorities": ["protein", "additives"],
    "restrictions": { "allergies": ["milk"], "intolerances": ["gluten"], "preferences": [] },
    "context": "just_me"
  },
  "chosen_profile": null,
  "language": "pt-BR"
}
```
- `answers` obrigatório; perguntas ausentes/null = puladas. `chosen_profile` opcional (`null` ou id válido). `language` OU header `Accept-Language` (`pt-BR` default; `en` suportado — ver §9).
- Resposta 200: payload completo do documento (`version`, `status`, `primary`, `primary_source`, `calculated_primary`, `secondary`, `composition`, `show_composition`, `reasons`, `highlights`, `message`, `mission`, `plan`, `confidence`, `share`), com textos no idioma escolhido.
- Nada é gravado. Cacheável por hash canônico de `(answers, chosen_profile, language, versão)` no Valkey (opcional; TTL curto).

### 6.2 `POST /users/` 👤

- Corpo ganha `answers` (mesmo formato) e `chosen_profile` (opcional), ao lado dos campos atuais.
- Backend valida, recalcula e persiste `ProfileIdentity` + campos do `UserProfile` na mesma transação do signup. `local_scans` continua igual.
- Resposta (201/200) inclui `identity` (resultado resumido ou completo — ver §11) e `profile`.
- Sem `answers` (apps antigos): cria conta com o perfil legado atual e `identity: null`.

### 6.3 `GET /users/login/` e `GET /users/profile/` 👤

- `GET /users/login/`: acrescenta `identity` resumido (`version`, `status`, `primary`, `primary_source`, `calculated_primary`, `secondary`, `show_composition`, `highlight_texts`, `confidence`) — ou completo; decisão §11.
- `GET /users/profile/`: devolve o perfil alimentar atual + `identity` completo (quando existir) + `answers` + `chosen_profile`.
- Mantém campos legados para compatibilidade.

### 6.4 `PUT /users/profile/` 👤

- Aceita:
  ```json
  {
    "answers": { "...": "..." },
    "chosen_profile": null,
    "language": "pt-BR"
  }
  ```
  - `answers` presente → valida, substitui respostas, recalcula identidade, incrementa `version`, atualiza campos legados derivados, dispara `warm_user_scores` (for_you de histórico/favoritos) e emite eventos.
  - Só `chosen_profile` presente (sem `answers`) → aplica/limpa override usando as respostas guardadas (troca de perfil no “Não é você?” / “Voltar ao perfil calculado”); recalcula textos/destaques/plano sem mudar composição/motivos.
  - Payload legado antigo (sem `answers`) → comportamento atual preservado; se existir `ProfileIdentity`, ela é mantida (ou marcada desatualizada? ver §8).
- Resposta: `identity` completo + `profile` + flags `primary_changed` (bool) e `profile_switched` (bool) para o app saber se deve avisar na próxima abertura.
- “Refazer o quiz”: envia `answers` novas + `chosen_profile: null`; limpa override.

### 6.5 `GET /core/onboarding/questions/` 🔓

- Resposta passa a ser gerada do catálogo `perfis-v1` (localizada), com as 5 perguntas (`id`: `goals`, `behavior`, `priorities`, `restrictions`, `context`), tipos (`multiple`, `single`, `restrictions`), textos e opções na ordem canônica.
- Inclui `"version": "perfis-v1"`. Estrutura compatível com o app novo; o formato antigo de perguntas (q_goal etc.) deixa de ser usado.

### 6.6 `GET /core/methodology/` 🔓

- Mantém os campos atuais de qualidade (`version`, `weights`, `sources`, `changelog`, `updated_at`).
- Acrescenta `"profiles"`: `{version: "perfis-v1", profiles: [...], questions: [...], weights, thresholds: {secondary_percent: 25, min_points: 3}, tiebreak_order, rules: {highlights, messages, missions, plan}}` — insumo da tela 24 “Como calculamos”.
- Payload cacheado; pode ficar grande, mas é público e estável por versão.

### 6.7 Erros de validação

- Qualquer opção inválida (goal, behavior, priority, context, chave/valor de restrictions, chosen_profile) ou formato inválido → **400** `{ "code": "INVALID_ANSWER", "detail": "...", "errors": {...} }` (novo código de domínio; não usar `VALIDATION_ERROR` neste endpoint).
- Regras de P4:
  - `{"none": true}` sozinho → válido, respondida, 0 pontos.
  - `none: true` junto de listas não vazias → inválido.
  - `none: false` sem itens / objeto vazio → inválido (ou tratado como pulado — decisão §11).
  - Listas devem conter códigos canônicos válidos; duplicatas entre listas: invalidar (proposta) ou deduplicar.
  - `[]` em pergunta de múltipla escolha (presente e vazia) → tratar como pulada (proposta) — confirmar.

---

## 7. Persistência, recálculo e versionamento

- **Fonte de verdade**: `ProfileIdentity.answers` + `chosen_profile` + versão; `result` é snapshot para leitura rápida e auditoria.
- **Recalcular quando**:
  1. `POST /users/` com `answers` → calcula e grava.
  2. `PUT /users/profile/` com `answers` novas → recalcula; se `calculated_primary` mudar e não houver `chosen_profile`, emite `profile.primary_changed`, retorna `primary_changed: true` e agenda `warm_user_scores` (for_you). Se `chosen_profile` mudar → emite `profile.switched` com percentuais de origem/destino (do ranking calculado).
  3. Refazer quiz (`answers` novas + `chosen_profile: null`) → recalcula do zero, limpa override.
  4. Nova versão (`perfis-v2`): task Celery `profiles.tasks.recalculate_all_profiles` percorre `ProfileIdentity` com versão anterior, recalcula com `answers` guardadas, atualiza snapshot/versão; para quem não tem `chosen_profile`, se o principal mudar, emite `profile.primary_changed` (o app avisa na próxima abertura). Idempotente e paginada; retorno com contadores.
- **Chosen profile + lista de perfis**: `chosen_profile` só aceita ids dos 6 perfis da versão atual; escolha manual não altera `composition`, `reasons`, `for_you` nem alertas.
- **Migração**: sem dados em produção; em ambiente com dados, `ProfileIdentity` nasce nulo e é preenchida no primeiro quiz/edição; remover `ProfilePersona`/`OnboardingQuestion` via migration (com backup lógico se necessário).

---

## 8. Relação com o scoring atual (`for_you` / `safety`) e fases

O documento é explícito em dois pontos:
- **Identidade não muda** qualidade (0–100), `for_you` (%), alertas de segurança nem permissões alimentares; só nome, destaques, mensagem, missão, ordem do scan, dicas e recurso do plano.
- **Respostas mudam o `for_you`**: ele é calculado direto dos objetivos, prioridades e restrições (e alertas vêm da P4).

### Fase 1 — Perfis v1 (esta entrega)
- Engine `perfis-v1` + persistência + endpoints + catálogo + textos + eventos.
- `UserProfile` ganha os campos novos e deriva os legados para o scoring atual continuar funcionando sem regressão:
  - `allergies` = P4 allergies;
  - `restrictions` = P4 intolerances + preferences (mapa para o vocabulário atual: `lactose`, `gluten_free`, `vegan`, `vegetarian`…);
  - `goal` = primeiro objetivo compatível com o scoring atual (`muscle_gain`, `weight_loss`, `healthy_eating`), quando houver;
  - `avoid_additives` legado permanece opcional (não faz parte do quiz v1).
- O `scoring.engine` **não é alterado** nesta fase (zero risco de regressão em qualidade/notas).

### Fase 2 — `for_you v2` (próxima definição, fora do escopo deste plano)
- Criar metodologia de `for_you` que consuma diretamente `goals` (múltiplos), `priorities`, `restrictions` tipadas (allergies → alerta alto/for_you; intolerances → alerta médio; preferences → compatibilidade) e comportamento/contexto quando fizer sentido.
- Exige definição de pesos próprios (ex.: prioridade `added_sugar` → penalizar açúcar; `sodium` → sódio; `protein` → bônus proteína; objetivos `blood_pressure`/`diabetes` → regras específicas) e versão nova da metodologia (`scoring v2`), com re-score do histórico/favoritos.
- `safety` passa a distinguir **alergia (vermelho/alto)** e **intolerância (amarelo/médio)** e `preferences` (ex.: vegano) deixa de ser alerta de segurança para virar compatibilidade.

---

## 9. Idiomas (pt-BR e en)

- Contrato e engine retornam códigos estáveis (`performance`, `ingredients`, `protein` etc.); textos de exibição vêm do catálogo localizado:
  - nomes/focos dos perfis, perguntas/opções, labels de restrições, destaques, mensagens, frases de traço, missões (incluindo variações do Seletivo), títulos/textos dos cards do plano, `confidence.label`.
- Idioma: `language` no corpo ou `Accept-Language` (preview anônimo); `UserSettings.language` no logado; fallback `pt-BR`.
- `version` continua `perfis-v1`; tradução é catálogo por idioma. Inglês precisa de revisão de copy (documento só traz PT-BR) — ver §11.
- Versão/`perfis-v1` aparece no `share`, na confiança e em `/core/methodology/`.

---

## 10. Testes

1. **Engine — 16 casos do documento**: portar a tabela `CASES` (idealmente o arquivo `kume_perfil_v1.ts` como fixture dourada) para `profiles/tests/test_engine.py`, validando `primary`, `secondary`, `status`, `composition` (pontos e percentuais), `highlights`, `reasons` principais, missão (variações do Seletivo), mensagem e `share`.
2. **Unitários de borda**: unidades inteiras (2520/7, 840/6), empate P1 (caso 13), ordem fixa dos perfis, limiar 25% (exato e logo abaixo), maior resto (arredondamento e empate), P4 `none`, >2 restrições, >3 itens no card de alerta, `nutritionist` sem objetivos → Transformer, `nutritionist` com P1 empatada, incompletos (casos 14/15), `chosen_profile` (caso 16), `chosen_profile` igual ao calculado, tema duplicado (açúcar/sódio/processamento), fallback de destaques.
3. **Validação**: cada campo com opção inválida → 400 `INVALID_ANSWER`; `none` + listas; listas vazias; `chosen_profile` inválido; payload sem `answers`; idioma inválido → fallback.
4. **API**: preview (anônimo, sem gravar), signup com `answers`/`chosen_profile`, login/perfil com `identity`, `PUT /users/profile/` (novas respostas, só `chosen_profile`, legado), questions, methodology, eventos/outbox, flags `primary_changed`/`profile_switched`, idioma en.
5. **Recálculo/versionamento**: task `recalculate_all_profiles` com `answers` guardadas; idempotência; chosen_profile preservado; mudança de principal só gera aviso sem override.
6. **Regressão**: suíte atual (238 testes) continua verde; scoring atual inalterado; `scripts/e2e_smoke.py` e collection Postman atualizados com os novos payloads/exemplos de perfil.

---

## 11. Decisões e pontos a validar

1. **Copy em inglês**: o documento só traz textos PT-BR. Podemos traduzir como rascunho e vocês revisam, ou vocês enviam a copy EN (perfis, mensagens, missões, destaques, plano, perguntas)?
2. **Card “Recurso do perfil (sem restrição)”**: confirmar que ele só aparece quando a pessoa **não tem restrições na P4** (foi o que explica o “—” da Ana, que tem leite/glúten). E qual o título/texto exato de cada recurso e se “Perfis da família” no plano gratuito deve indicar bloqueio Premium.
3. **Estado incompleto (casos 14/15)**: confirmar formato exato de `composition` (6 itens zerados/calculados?), `highlights` (só `Equilíbrio` ou 3 chips?), `mission`, `plan`, `share` e se `chosen_profile` é ignorado quando total < 3 pontos.
4. **P4 `reasons`**: o exemplo mostra `{"answer": "2", "points": 2}`. Confirmar se `answer` é a contagem limitada a 2 ou o total real de itens (ex.: 4 restrições → `"2"` ou `"4"`?).
5. **Catálogo P4**: lista canônica de códigos por tipo (alergias, intolerâncias, preferências), labels PT/EN e mapeamento para códigos do OFF (`milk`, `gluten`, `egg`/`eggs`, `peanut`/`peanuts`, `vegan`…). `preferences` aceita só `vegan` ou também vegetariano etc.? Duplicata entre listas: invalidar ou deduplicar? `none:false`/objeto vazio/`[]` contam como pulada ou inválido?
6. **Ordem de múltipla escolha**: pontos/destaques/reasons seguem a ordem canônica das opções (proposta) ou a ordem enviada pelo app? Empate dentro da mesma categoria (ex.: `blood_pressure` + `diabetes`, `added_sugar` + `sodium`) resolvido pela ordem canônica?
7. **“Nutricionista” → perfil que lidera a P1**: confirmar desempate por pontos de P1 e depois ordem fixa; sem objetivos → Transformer (dado).
8. **`chosen_profile` igual ao `calculated_primary`**: tratar como `primary_source: "calculated"` e não emitir `profile.switched` (proposta) ou sempre `"chosen"`?
9. **Compatibilidade legada**: manter `UserProfile` antigo + derivar campos para o scoring atual (proposta) e adiar `for_you v2`; o app ainda envia o perfil antigo ou já vai enviar `answers`? `avoid_additives` continua existindo fora do quiz?
10. **Formato no login/signup**: `identity` completo ou resumo no `GET /users/login/`/`POST /users/` (e `GET /users/profile/` completo)? Nome do campo (`identity`) ok?
11. **Aviso “Seu perfil agora é O X”**: basta `primary_changed: true` no retorno do `PUT` + evento, ou o backend deve guardar um aviso pendente para o app consultar no próximo login?
12. **Subtítulos/textos dos cards do plano**: o documento dá um exemplo (Ana) e as prioridades padrão por perfil, mas não o texto completo de todos os cards (highlight/alert/resource/swaps). Podemos enviar o `kume_perfil_v1.ts` (ou a tabela de textos) para replicar exatamente, ou validar nossa proposta de templates?
13. **Cards `highlight`**: regra “até 3 prioridades da P3, as ligadas ao principal primeiro” — confirmar ordenação das demais prioridades (ordem canônica da P3) e o título/texto por perfil (ex.: “Proteína em destaque”).
14. **Escolha de perfil sem reenviar respostas**: confirmar que `PUT /users/profile/` com apenas `{"chosen_profile": "..."} ` (ou `null`) é suficiente para “Não é você?”/“Voltar ao perfil calculado”.

---

## 12. Decisões assumidas na implementação

- **Cadastro completo:** `POST /users/` aceita `answers` + `chosen_profile` e já valida, calcula e persiste `ProfileIdentity` + campos derivados; `avoid_additives` legado continua opcional (top-level ou dentro de `profile`). Sem `answers`, mantém o fluxo legado e `identity: null`.
- **Estado incompleto (< 3 pts):** `primary = conscious`, `primary_source = calculated`, `secondary = null`, `show_composition = false`, `highlights = [Equilíbrio]`, `plan = []`, missão do Consciente, `share` do Consciente; `chosen_profile` é ignorado e não é armazenado.
- **`chosen_profile` igual ao calculado:** `primary_source = calculated`, não é armazenado como override e não dispara `profile.switched`. Voltar ao calculado limpando um override existente é uma troca real (evento emitido).
- **P4 `reasons`:** linha única agregada com `answer = str(min(itens, 2))` e `points = min(itens, 2)`. Duplicatas do mesmo código entre grupos: vence o grupo mais seguro (`allergies` > `intolerances` > `preferences`). `{}`/listas vazias = pulada; `{"none": false}` sem itens e `none: true` + itens = `400 INVALID_ANSWER`.
- **`none: true`:** conta como P4 respondida (0 pts), sem card de alerta e com card de recurso.
- **Card de recurso:** exibido quando não há itens de restrição na P4; textos por perfil definidos no catálogo (copy EN é rascunho revisável).
- **Cards do plano:** `highlight` usa até 3 prioridades da P3 (ligadas ao principal primeiro, depois ordem canônica), com fallback nas prioridades padrão do perfil; `alert` resume >3 itens como “primeiro, segundo e mais N”; `swaps` usa o objetivo ligado ao principal ou o primeiro objetivo marcado (sem objetivos, omite). `resource` só sem restrições.
- **Destaques:** temas açúcar/sódio/processamento não repetem; `impulse` e `just_me` não geram destaque; se a reserva esgotar, o app recebe menos de 3 chips em vez de duplicar texto.
- **Scoring (fase 1 ampliada):** o `for_you`/`safety` consome diretamente `goals`, `priorities`, `intolerances` e `preferences` quando presentes (ignorando os espelhos legados `goal`/`restrictions` para não contar em dobro). Alergias = alerta alto; intolerâncias = alerta médio (baixo em traços); preferências não viram alerta de segurança e entram na compatibilidade; conflito de restrição força `for_you.label = "avoid"`. Payloads antigos continuam funcionando.
- **Eventos:** `profile.switched` (`from_profile`, `to`, `percent_from`, `percent_to`, `calculated_primary`, `version`), `profile.primary_changed` (`from`, `to`, `calculated_primary`, `had_chosen_profile`, `version`), `profile.recalculated` (`version`, `from_version`, `primary`, `secondary`, `status`).
- **Recálculo em lote:** `profiles.tasks.recalculate_all_profiles` processa apenas versões anteriores por padrão (`force=True` recalcula todas), preserva `chosen_profile` e emite `profile.primary_changed`/`profile.recalculated`.
- **Postman:** requests de signup/preview/PUT e descrições foram atualizados; novos exemplos “(Perfis v1)” foram adicionados ao lado dos antigos (o MCP mínimo do Postman não expõe update/delete de response).
