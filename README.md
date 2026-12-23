# Discord Bot — Multi-Agent Course Assistant

A Discord bot that helps university students and teachers with course questions, admin info, and feedback — using six specialized agents behind a single bot identity.

**Product behavior and invariants:** [`docs/README.md`](docs/README.md)  
**Code vocabulary and tests:** [`CONTEXT.md`](CONTEXT.md)  
**Contributing:** [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`AGENTS.md`](AGENTS.md)

---

## What happens if a reply fails?

I worked on the student feedback command and outgoing message delivery. The dispatcher can retry a temporary send failure without repeating the agent's reasoning. It records a final outcome so observers can distinguish a recovered send from a failed one.

```mermaid
flowchart TD
    A[Send reply] --> B{Result}
    B -->|Delivered| C[Record success]
    B -->|Temporary error| D{Attempts left?}
    D -->|Yes| E[Wait before retry]
    E --> A
    D -->|No| F[Record failure]
    B -->|Permission denied| F
```

The Discord client handles rate limits. The dispatcher deliberately avoids a second retry loop for HTTP 429 responses.

### Reproduce a failed send locally

Run the [delivery tests](tests/unit/adapters/discord/test_retrying_outbound_dispatcher.py) with uv and Python 3.12. Fake channels and a simulated wait let you check recovery without sending any Discord messages.

```sh
uv run --frozen --python 3.12 pytest -v tests/unit/adapters/discord/test_retrying_outbound_dispatcher.py
```

In the first scenario the channel fails once, then accepts the reply. Compare that with a permanent permission failure, where a second attempt would serve no purpose.

## Before you start

Check off everything below before running the bot.

### Accounts and tools

- [ ] **Docker** with Compose v2 — [install guide](https://docs.docker.com/get-docker/)
- [ ] **Python 3.12+** and **[uv](https://docs.astral.sh/uv/)** — only if you run the bot on the host instead of in Docker
- [ ] A **Discord server** where you can invite a dev bot

### Discord application (one-time)

1. Create an application in the [Discord Developer Portal](https://discord.com/developers/applications) and add a bot.
2. Copy the bot token → you will set `DISCORD_TOKEN`.
3. Under **Bot**, enable **Message Content Intent** and **Server Members Intent**.
4. Invite the bot to your server with scopes **`bot`** and **`applications.commands`** (required for slash-command sync). Permissions at least: View Channels, Send Messages, Send Messages in Threads, Read Message History, **Pin Messages**, **Manage Messages**, **Manage Channels**, and **Manage Roles** (Pin Messages + Manage Messages are markers for student vs teacher slash-command visibility; Manage Channels + Manage Roles lock teacher channels). If you invited without those, re-invite with them checked (OAuth2 → URL Generator) — raising the bot role in the list does **not** grant missing permission bits.
5. Optional: enable **Developer Mode** in Discord (Settings → Advanced) to copy channel and role IDs for [manual seeding](#manual-subject-seed-subjectjson).

### Discord server layout

The bot expects **one Discord server per course subject**. On guild join it **creates or discovers** the channels and roles below by exact name (case-insensitive). You can also create them yourself before inviting the bot.

```text
Your course server
├── Channels
│   ├── bienvenida               ← welcome (view for all; staff/bot post)
│   ├── verificaciones           ← students post university email; staff assigns Estudiante
│   ├── bot-estudiantes          ← students @mention the bot here (Estudiante-only)
│   ├── bot-material-docente     ← teachers upload material; /incorporar-material, /actualizar-catedra
│   ├── bot-feedback-docente     ← weekly A5 feedback digests (teacher-only)
│   └── bot-crisis-docente       ← crisis escalations (teacher-only)
└── Roles
    ├── Estudiante               ← student role (bot-estudiantes + student slash commands)
    ├── Docente                  ← teacher role (material + digest + crisis channels)
    └── Ayudante                 ← teaching assistant (same teacher surfaces)
```

| Surface | Discord name | Who uses it |
| ------- | -------------- | ----------- |
| Welcome | `bienvenida` | New members read onboarding; staff/bot may post |
| Verification | `verificaciones` | New members post university email; staff manually assigns `Estudiante` |
| Student public channel | `bot-estudiantes` | Students with `Estudiante` `@mention` the bot for tutoring and admin questions |
| Teacher material channel | `bot-material-docente` | Teachers run `/incorporar-material`, `/actualizar-catedra`, or `@bot incorporar` |
| Teacher digest channel | `bot-feedback-docente` | Bot posts aggregated `/feedback` digests |
| Teacher crisis channel | `bot-crisis-docente` | Bot posts crisis escalations (restricted) |
| Student role | `Estudiante` | Assign after verifying email in `verificaciones` |
| Teacher role | `Docente` | Assign to course staff |
| Assistant role | `Ayudante` | Assign to TAs (same teacher commands as `Docente`) |

**Verification (manual):** new joiners keep only `@everyone` and can see `bienvenida` + `verificaciones`. They post their university email in `verificaciones`; a `Docente` or `Ayudante` checks the roster and assigns `Estudiante`. That unlocks `bot-estudiantes` and student slash commands. The bot does **not** parse emails or auto-assign roles.

**Bot permissions:** the bot role must be able to **view channels**, **send messages**, **read message history**, **pin messages** (student slash-command visibility), **manage messages** (staff slash-command visibility), and (for auto-provision) **manage channels** and **manage roles**. Place the bot role **above** `Estudiante` / `Docente` / `Ayudante` in Server Settings → Roles — Discord does **not** allow a bot to raise its own role; an admin must do that once. If the bot role is lower, provisioning fails with a setup note explaining the hierarchy.

**Automatic provisioning (recommended):** start the bot, then invite it to your server. It creates any missing channels/roles (including `bienvenida` / `verificaciones`), locks `bot-estudiantes` to `Estudiante` (+ staff/bot), locks teacher channels to `Docente` / `Ayudante`, deletes Discord’s default `general` when present, and writes a `subject_registry` row. On every bot restart it re-syncs those overwrites for guilds already in the cache (no re-invite needed). `subject_id` is a slug of the server name (e.g. `Sistemas Multiagente` → `sistemas-multiagente`; a guild-id suffix is added on collision). After provisioning, the bot DMs the **server owner** a welcome message with next steps, and `/ayuda` shows the usage guide inside the server (staff see the teacher commands too).

**Recovering after kick + re-invite:** kicking the bot deletes its managed role and its guild slash commands. After re-inviting: (1) drag the bot’s new role above `Estudiante` / `Docente` / `Ayudante` again, and (2) grant that role **View Channel** on the locked teacher channels (`bot-material-docente`, `bot-feedback-docente`, `bot-crisis-docente`) — their permission overwrites still point at the deleted role. The bot republishes its guild slash commands automatically on the re-invite, retries the surface re-sync on every restart or re-invite, and flags any pending step in the owner welcome DM.

Check registration:

```bash
docker compose exec postgres psql -U user -d discord_bot -c \
  "select subject_id, display_name, guild_id from subject_registry;"
```

If provisioning fails, the bot posts a setup note in `bienvenida` when available (otherwise the system channel or the first text channel). Fix permissions and restart, or use [manual seed](#manual-subject-seed-subjectjson).

### Environment file

```bash
cp .env.example .env
```

Fill in these values (see [`.env.example`](.env.example) for the full list):

| Variable | What to put |
| -------- | ----------- |
| `DISCORD_TOKEN` | Bot token from the Developer Portal |
| `DATABASE_URL` | `postgresql+psycopg://user:password@localhost:5432/discord_bot` (matches Compose Postgres; Compose overrides host to `postgres`) |
| `LITELLM_MODEL_DEFAULT` | Chat model id as listed by your proxy `/v1/models` (e.g. `gpt-4.1-mini` or `openai/gpt-5-mini`) |
| `LITELLM_BASE_URL` | LiteLLM proxy OpenAI-compatible endpoint, e.g. `https://your-litellm-proxy/v1` |
| `LITELLM_API_KEY` | API key for the LiteLLM proxy |
| `LITELLM_EMBEDDING_MODEL` | Embedding model for A2 KB search / material indexing (e.g. `text-embedding-3-small`) |
| `OPENAI_API_KEY` | Optional provider key if your proxy forwards to that provider |
| `LITELLM_MODEL_REVIEW` | Optional; falls back to `LITELLM_MODEL_DEFAULT` |

**LangSmith (optional observability):** tracing is read from the environment by LangGraph/LangSmith — there is no app setting. To send runs to [smith.langchain.com](https://smith.langchain.com):

| Variable | What to put |
| -------- | ----------- |
| `LANGSMITH_TRACING` | `true` to enable (default in `.env.example` is `false` for CI/local) |
| `LANGSMITH_API_KEY` | API key from LangSmith → Settings → API Keys |
| `LANGSMITH_PROJECT` | Project name in LangSmith (e.g. `discord-bot`) |
| `LANGSMITH_HIDE_INPUTS` | Keep `true` — do not upload prompts (privacy invariant) |
| `LANGSMITH_HIDE_OUTPUTS` | Keep `true` — do not upload completions (privacy invariant) |

With hide flags on you see run structure and metadata (`subject_id`, `outcome`, `crisis_level`, …) but not message bodies. Restart after changes: `docker compose up -d --build`.

> **Secrets:** never commit `.env`, `subject.json`, or live credentials. Team-shared dev secrets go through a secure channel, not the repo.

---

## Run the stack

Pick **one** workflow. Both need Postgres and migrations; only the bot process runs on the host in the uv path.

### Option A — Docker (recommended)

```bash
docker compose up -d          # postgres → migrate → bot
docker compose logs -f bot    # follow logs
```

- First run builds images automatically.
- Inside Compose, `DATABASE_URL` points at the `postgres` service. The `localhost` value in `.env` is for the host-based workflow only.

```bash
docker compose up -d --build  # after code or dependency changes
docker compose down           # stop (add -v to drop the DB volume)
```

### Option B — Bot on host (uv)

```bash
uv sync
docker compose up -d postgres   # DB only
uv run discord-bot-migrate
uv run discord-bot
```

Use the `localhost` `DATABASE_URL` from `.env` for this path.

---

## Get your first reply

Starting the bot is **not** enough. It also needs database rows before it can publish answers.

### Step 1 — Register the subject

The bot routes every message to a `subject_id`. Register your Discord server in `subject_registry`.

**Automatic (recommended):** follow [Discord server layout](#discord-server-layout) above — invite the bot while it is running and it provisions channels, roles, and the registry row for you. The server owner gets a welcome DM with next steps; members can run `/ayuda` in the server for the usage guide.

#### Manual subject seed (`subject.json`)

Use this only when auto-provision failed or you already have fixed channel/role IDs.

1. Copy the template (like `.env`):

   ```bash
   cp subject.json.example subject.json
   ```

2. Enable **Developer Mode** in Discord (Settings → Advanced), then right-click your server, channels, and roles → **Copy … ID**.

3. Fill `subject.json` with your IDs. `subject_id` is an arbitrary slug (e.g. `algebra-2026`); schedule fields use UTC (`digest_day`: Monday = `0`).

4. Seed:

   ```bash
   docker compose run --rm seed
   # or on host:
   uv run discord-bot-seed-subject --file subject.json
   ```

`subject.json` is gitignored — never commit live Discord IDs. Seeding is idempotent by `subject_id`.

### Step 2 — Seed course config

The admin specialist (A3) reads **Config Store**. Without these rows, `OutputPolicy` **fails closed**: the bot withholds substantive answers and posts a short notice that course config is not loaded yet.

- `active_evaluables` — required; `[]` is valid
- At least one admin field (e.g. `dates`) for A3 to cite

**Production:** in `bot-material-docente`, teachers run `/actualizar-catedra` with text and/or a `.txt`/`.md`/`.pdf`/`.docx` attachment (PDF must have a text layer; no OCR). A6 proposes a Config draft with a Spanish ephemeral preview; publish only after confirming with the message buttons (no `/confirmar-catedra`). Use `/incorporar-material` (same file types) for pedagogical KB material — use the **same name** as an active evaluable `label` when uploading a consigna so A2 can load it by `source_label`. See [`docs/critical-flows.md`](docs/critical-flows.md).

**Local demo (SQL):** replace `your-subject-id` with your `subject_id`:

```bash
docker compose exec postgres psql -U user -d discord_bot
```

```sql
insert into config_store_fields (subject_id, field_key, value_text, source_version)
values
  ('your-subject-id', 'dates', 'Primer parcial: 2026-08-20.', 'demo-v1'),
  ('your-subject-id', 'active_evaluables', '[]', 'demo-v1')
on conflict (subject_id, field_key) do update
set value_text = excluded.value_text,
    source_version = excluded.source_version;
```

### Step 3 — Test

In the registered student public channel:

```text
@bot ¿cuándo es el parcial?
```

**Expected:** typing indicator, then a cited A3 answer. DMs work when the user maps to exactly one registered subject.

---

## Commands

| Task | Command |
| ---- | ------- |
| Start full stack (Docker) | `docker compose up -d` |
| Rebuild and restart | `docker compose up -d --build` |
| Tail bot logs | `docker compose logs -f bot` |
| Seed subject (manual) | `docker compose run --rm seed` |
| Stop stack | `docker compose down` (add `-v` to drop DB volume) |
| Run bot on host | `uv run discord-bot` |
| Apply migrations (host) | `uv run discord-bot-migrate` |
| Seed subject (host) | `uv run discord-bot-seed-subject --file subject.json` |
| Lint / format / types | `uv run ruff check .` · `uv run ruff format .` · `uv run mypy` |
| Tests | `uv run pytest` (unit only: `uv run pytest -m "not integration"`) |
| Pre-commit | `uv run pre-commit install` · `uv run pre-commit run --all-files` |
| New migration | `uv run alembic -c src/discord_bot/adapters/persistence/alembic.ini revision -m "description"` |

Pre-commit mirrors [CI](.github/workflows/ci.yml). `main` requires PRs and passing checks — see [`CONTRIBUTING.md`](CONTRIBUTING.md).

---

## Architecture

Six logical agents (A1–A6) share one Discord identity. No agent writes to Discord directly — `OutboundDispatcher` is the only writer. `OutputPolicy` and `SafetyClassifier` gate every publishable reply.

**Code layout** under `src/discord_bot/`: `domain` → `application` / `infrastructure` → `graph` → `adapters` → `main` (composition root). Import rules: [`docs/adr/0004-langgraph-and-tool-calling.md`](docs/adr/0004-langgraph-and-tool-calling.md) §3; enforced by `uv run lint-imports`.

| Topic | Doc |
| ----- | --- |
| System boundaries and stores | [`docs/architecture.md`](docs/architecture.md) |
| Agent contracts (A1–A6) | [`docs/agents.md`](docs/agents.md) |
| Turn lifecycle, safety, privacy | [`docs/critical-flows.md`](docs/critical-flows.md) |
| Stack choices | [`docs/adr/0000-team-sync.md`](docs/adr/0000-team-sync.md) |
| Issues | [GitHub Issues](https://github.com/lgonzalezrouco/discord_bot/issues) |

---

## System and graph overview

Visual map of how Discord events reach agents, stores, and the only Discord writer. Product detail lives in [`docs/critical-flows.md`](docs/critical-flows.md). Student turns compile in `src/discord_bot/graph/pipeline/turn_graph.py` and run through the `student_turn` session wrapper (`graph/pipeline/student_turn.py` + `graph/memory/session_turn.py`).

### End-to-end flows

Main idea: Discord adapters resolve subject and surface, run one pipeline, then publish only through `OutboundDispatcher`. No agent writes to Discord directly.

```mermaid
flowchart TB
  In["Discord inbound<br/>@mentions · DMs · slash · teacher cmds · guild join"]

  In --> SMG["StudentMessageGateway<br/>SubjectRouter · InputExtractor · DM path"]
  In --> SCI["SlashCommandIngress<br/>memory · follow-up · feedback · teacher slash"]
  In --> Prov["dynamic subject provisioning<br/>on guild join"]

  SMG -->|public / DM turn| P1["student_turn<br/>turn_graph: safety_monitor ∥ agent_routing<br/>A1 → A2 / A3 / A5"]
  SMG -->|@bot incorporar| P2
  SCI -->|teacher cmds| TCG["TeacherCommandGateway<br/>AuthRoleCheck"]
  SCI -->|/cambiar-materia| P3["control paths<br/>DM subject bind · prefs · memory"]
  TCG --> P2["teacher_ingest<br/>A6 KB or Config draft"]
  Sch["Scheduler"] --> P4["proactive<br/>A4 follow-up · A5 digest"]

  P1 --> Pub["publish node<br/>OutputPolicy → OutboundDispatcher"]
  P2 --> Out["OutboundDispatcher"]
  P3 --> Out
  P4 --> Out
  Pub --> Out

  Out --> DiscordOut["Discord outbound"]
```

DM turns may stop in `DmMessagePath` for subject disambiguation before `student_turn` runs. Teacher slash commands and `@bot incorporar` both reach `teacher_ingest`; only confirmed `/actualizar-catedra` fields become Config Store truth.

Who reads/writes which store (all partitioned by `subject_id` unless noted; memory also by `user_id`):

| Store | Readers | Writers |
| ----- | ------- | ------- |
| `subject_registry` | gateways, scheduler, routing | seed CLI / dynamic guild provisioning |
| KB | A2 | A6 (`/incorporar-material`, `@bot incorporar`) |
| Config | A3, A4, `OutputPolicy` | A6 (confirmed `/actualizar-catedra` only) |
| A6 draft index + checkpoints | A6 confirmation resume | A6 `/actualizar-catedra` (not admin truth) |
| Memory (STM / LTM) | A2, A4, routing | session wrapper / minimal LTM facts |
| DM disambiguation | `DmMessagePath` | `DmMessagePath` (volatile, `user_id` only) |
| Feedback | A5 digests | A5 (`/feedback`) |
| Crisis cases | crisis protocol | `CrisisEscalationProtocol` |

### Student turn LangGraph (`turn_graph`)

Every inbound student message forks into **`safety_monitor`** (`safety_node`) and **`agent_routing`** (`a1_router`) in parallel. They join at `gate`; `SafetyClassifier` does **not** sequentially block routing — crisis levels block substantive specialist publishes at the `publish` node via `OutputPolicy`. Specialists may fan out (e.g. A2 ∥ A3). Unforeseen node crashes route to `fail_closed` (fixed non-LLM try-again line; no STM save).

```mermaid
flowchart TD
  START([START]) --> begin_turn

  begin_turn --> safety_node
  begin_turn --> a1_router

  safety_node --> gate
  a1_router --> gate

  gate -->|ok| assistance
  gate -->|safety unavailable / crash| fail_closed

  assistance -->|Send fan-out| A2[A2 worker]
  assistance -->|Send fan-out| A3[A3 worker]
  assistance -->|Send fan-out| A5[A5 worker]
  assistance -->|no workers / boundary| worker_join

  A2 --> worker_join
  A3 --> worker_join
  A5 --> worker_join

  worker_join -->|handoff once| reroute
  reroute --> a1_router
  worker_join --> crisis_escalation
  worker_join -->|worker hard fail| fail_closed

  crisis_escalation --> publish
  publish --> update_session_state
  update_session_state --> END([END])
  fail_closed --> END
```

**Routing inside `a1_router` (`agent_routing`):**

- New conversation (no `active_specialist` in STM) → **A1** classifies and may decompose into parallel specialist sub-tasks.
- Continuing conversation → route **directly** to `active_specialist`; on `handoff_required`, one reroute through full A1.
- Boundary / rejected code input → preset non-substantive fragment (still policy-gated at `publish`).

### Teacher ingest (`teacher_ingest`)

Explicit teacher commands only (`/incorporar-material`, `/actualizar-catedra`, or `@bot incorporar` in the material channel) — routed by command, not by guessed content type. A6 operator replies go through `OutboundDispatcher` (not student `OutputPolicy`).

```mermaid
flowchart TB
  In["Teacher command<br/>authorized role + surface"]

  In --> Route{command}

  Route -->|/incorporar-material<br/>or @bot incorporar| A6kb["A6 ingest_material"]
  A6kb --> KB["KB Store<br/>versioned material"]
  KB --> Idx["chunk → embed → pgvector<br/>when index configured"]
  A6kb --> Hint["may suggest /actualizar-catedra<br/>if text looks administrative"]
  A6kb --> Out["OutboundDispatcher"]

  Route -->|/actualizar-catedra| A6cfg["A6 confirmation graph"]
  A6cfg --> Out

  Route -->|field confirmation<br/>on draft| A6cfg

  Idx -.-> KB
  Hint --> Out
```

### A6 config confirmation LangGraph

Checkpoint-backed draft (`interrupt` / resume). Only confirmed fields become Config Store truth for A3 / `OutputPolicy`. Draft TTL 24h; stale if published version changed since extract.

```mermaid
flowchart TD
  START([START]) --> extract

  extract -->|draft created| pause
  extract -->|reject / unavailable| END1([END])

  pause -->|"interrupt()<br/>wait teacher confirm"| resume_guard

  resume_guard -->|expired| END2([END])
  resume_guard -->|invalid / nothing to do| pause
  resume_guard -->|fields to confirm| publish

  publish -->|pending fields remain| pause
  publish -->|all done or writer fail terminal| END3([END])
```

### Logical agent graphs

Each agent (A1–A6) is a compiled LangGraph `StateGraph` in `graph/agents/`. A1 runs inside `a1_router`; A2, A3, and A5 are fan-out workers; A4 and A6 run outside `turn_graph`.

```mermaid
flowchart LR
  subgraph A1["A1 Coordinator"]
    A1s([START]) --> hints[heuristic_hints] --> classify[classify_or_decompose] --> boundary[boundary_or_route] --> A1e([END])
  end

  subgraph A2["A2 Tutor"]
    A2s([START]) --> model
    model -->|search_kb| tools --> collect --> model
    model -->|answer| answer --> critique
    critique -->|revise once| revise --> finalize
    critique -->|ok| finalize --> A2e([END])
  end

  subgraph A3["A3 Admin"]
    A3s([START]) --> model3[model]
    model3 -->|tool calls| tools3 --> collect3 --> model3
    model3 -->|final| render3 --> A3e([END])
  end

  subgraph A5["A5 Feedback"]
    A5s([START]) --> norm[normalize] --> class[classify] --> store[store_or_reject] --> A5e([END])
  end
```

- **A1:** router / classifier — heuristic hints, structured decomposition, boundary replies; no tool loop.
- **A2:** bounded ReAct retrieval (≤ **3** `search_kb` rounds, `k=5` each) + one-shot reflection (`critique` → optional `revise`); citations ⊆ retrieved KB.
- **A3:** bounded Config field reads (at most one read per field); deterministic provenance render.
- **A5:** forced axis classification, store write, hate/self-harm escalation paths.

### A4 follow-up (Scheduler)

Compiled LangGraph outside `turn_graph` — linear `eligibility → draft → attach_opt_out → dispatch` per subject tick. Soft DM only; never public fallback.

```mermaid
flowchart TB
  Sch["Scheduler tick"] --> E["eligibility<br/>quiet hours · 2–5 days after session close<br/>follow-up on · dm_contactable<br/>no crisis · no safety_hold · frequency"]
  E -->|skip| Skip([no DMs])
  E -->|one opportunity| Draft["draft soft DM"]
  Draft --> Opt["attach_opt_out<br/>/seguimiento-desactivar"]
  Opt --> OD["OutboundDispatcher → student DM"]
  OD -->|delivery fail| Mark["dm_contactable=false"]
```

### A5 feedback digest (Scheduler or teacher trigger)

Voluntary feedback only (`/feedback` / survey). Digests do not include quizzes, inferred activity, private chats, or crisis content.

```mermaid
flowchart TB
  In["/feedback or survey"] --> A5["A5 classify<br/>cursada · material · asistente"]
  A5 --> Store["Feedback Store<br/>anonymous by default"]

  Sch["weekly schedule<br/>or teacher trigger"] --> Agg["aggregate by period · axis · N"]
  Store --> Agg
  Agg --> Dig["digest channel<br/>OutboundDispatcher"]

  A5 -->|hate / attack| Auth["anonymized notice → teacher digest<br/>flagged hostile; excluded from ordinary quotes"]
  A5 -->|self-harm signal| Crisis["crisis path<br/>safety_monitor / escalation"]
```

Fail closed: if `SafetyClassifier`, `OutputPolicy`, or `OutboundDispatcher` cannot run, do not publish a substantive answer.
