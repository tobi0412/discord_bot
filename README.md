# Discord Bot — Multi-Agent Course Assistant

A Discord bot that helps university students and teachers with course questions, admin info, and feedback — using six specialized agents behind a single bot identity.

**Product behavior and invariants:** [`docs/README.md`](docs/README.md)  
**Code vocabulary and tests:** [`CONTEXT.md`](CONTEXT.md)  
**Contributing:** [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`AGENTS.md`](AGENTS.md)

---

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
4. Invite the bot to your server (`bot` scope) with at least: View Channels, Send Messages, Send Messages in Threads, Read Message History.
5. Optional: enable **Developer Mode** in Discord (Settings → Advanced) to copy channel and role IDs for manual seeding.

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
| `LANGSMITH_*` | Tracing off by default; set `LANGSMITH_API_KEY` / `LANGSMITH_PROJECT` only if you enable tracing |

> **Secrets:** never commit `.env` or live credentials. Team-shared dev secrets go through a secure channel, not the repo.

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

**Automatic (recommended):** invite the bot to your server. On guild join it creates or discovers channels and roles by name:

| Surface | Discord name |
| ------- | -------------- |
| Student public channel | `bot-estudiantes` |
| Teacher material channel | `bot-material-docente` |
| Teacher digest channel | `bot-feedback-docente` |
| Teacher crisis channel | `bot-crisis-docente` |
| Student / teacher / assistant roles | `Estudiante` / `Docente` / `Ayudante` |

`subject_id` is a slug of the guild name (with a guild-id suffix on collision). If setup fails because of permissions, fix the bot role and restart — or use manual seed below.

**Manual fallback:** edit [`subject.json`](subject.json) with your Discord IDs, then:

```bash
docker compose run --rm seed
# or on host:
uv run discord-bot-seed-subject --file subject.json
```

Seeding is idempotent by `subject_id`. Schedule fields (`quiet_hours_*`, `digest_day`, `digest_hour`) are stored in UTC (`digest_day`: Monday = `0`).

### Step 2 — Seed course config

The admin specialist (A3) reads **Config Store**. Without these rows, `OutputPolicy` **fails closed** and the bot publishes nothing:

- `active_evaluables` — required; `[]` is valid
- At least one admin field (e.g. `dates`) for A3 to cite

**Production:** in `bot-material-docente`, teachers run `/actualizar-catedra` with text and/or a `.txt`/`.md`/`.pdf`/`.docx` attachment (PDF must have a text layer; no OCR). A6 proposes a Config draft from that content; publish only after `/confirmar-catedra`. Use `/incorporar-material` (same file types) for pedagogical KB material — see [`docs/critical-flows.md`](docs/critical-flows.md).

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

Visual map of how Discord events reach agents, stores, and the only Discord writer. Product detail lives in [`docs/critical-flows.md`](docs/critical-flows.md); the student-turn graph is compiled in `src/discord_bot/graph/pipeline/turn_graph.py`.

### End-to-end flows

Main idea: prepare the turn in the gateway, run one of the pipelines, then publish only through `OutboundDispatcher`.

```mermaid
flowchart TB
  In["Discord inbound<br/>mention · slash · DM · teacher cmds"]

  In --> G1["1. AuthRoleCheck"]
  G1 --> G2["2. SubjectRouter"]
  G2 --> G3["3. InputExtractor"]

  G3 --> P1["student_turn<br/>A1 → A2 / A3 / A5<br/>+ SafetyClassifier · crisis"]
  G3 --> P2["teacher_ingest<br/>A6 → KB or Config draft"]
  G3 --> P3["control paths<br/>/cambiar-materia · memory cmds"]
  Sch["Scheduler"] --> P4["proactive<br/>A4 follow-up · A5 digest"]

  P1 --> Gate["OutputPolicy<br/>privacy · pedagogical limits"]
  Gate --> Out["OutboundDispatcher"]
  P2 --> Out
  P3 --> Out
  P4 --> Out

  Out --> DiscordOut["Discord outbound"]
```

Who reads/writes which store (all partitioned by `subject_id`; memory also by `user_id`):

| Store | Readers | Writers |
| ----- | ------- | ------- |
| KB | A2 | A6 (`/incorporar-material`) |
| Config | A3, A4, `OutputPolicy` | A6 (confirmed `/actualizar-catedra`) |
| Memory | A2, A4 | session / LTM facts (minimal) |
| Feedback | A5 digests | A5 (`/feedback`) |
| Crisis cases | crisis protocol | `CrisisEscalationProtocol` |

### Student turn LangGraph (`turn_graph`)

Inbound student messages fork into **safety** and **agent routing** in parallel. Specialists may fan out (e.g. A2 ∥ A3). Every publishable fragment still goes through `OutputPolicy` → `OutboundDispatcher`. Hard failures converge on `fail_closed` (fixed non-LLM try-again line; no substantive answer).

```mermaid
flowchart TD
  START([START]) --> begin_turn

  begin_turn --> safety_node
  begin_turn --> a1_router

  safety_node --> gate
  a1_router --> gate

  gate -->|ok| assistance
  gate -->|SafetyClassifier / crash| fail_closed

  assistance -->|Send fan-out| A2[A2 Tutor]
  assistance -->|Send fan-out| A3[A3 Admin]
  assistance -->|Send fan-out| A5[A5 Feedback]
  assistance -->|no workers / boundary| worker_join

  A2 --> worker_join
  A3 --> worker_join
  A5 --> worker_join

  worker_join -->|direct handoff once| reroute
  reroute --> a1_router
  worker_join --> crisis_escalation
  worker_join -->|worker hard fail| fail_closed

  crisis_escalation --> publish
  publish --> update_session_state
  update_session_state --> END([END])
  fail_closed --> END
```

**Routing inside `a1_router`:**

- New conversation (no `active_specialist` in STM) → **A1** classifies and may decompose into parallel specialist sub-tasks.
- Continuing conversation → route **directly** to `active_specialist`; on `handoff_required`, one reroute through full A1.
- Boundary / rejected code input → preset non-substantive fragment (still policy-gated).

### Teacher ingest (`teacher_ingest`)

Teacher-material channel only. Routed by command, not by guessing content type. A6 replies go through `OutboundDispatcher` (not student `OutputPolicy`).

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

### Specialist subgraphs (inside `turn_graph` workers)

A2 and A3 are compiled StateGraphs invoked from the fan-out workers. A1 / A5 are agents in the same turn, not separate top-level graphs.

```mermaid
flowchart LR
  subgraph A2["A2 Tutor"]
    A2s([START]) --> search_kb --> tutor_answer --> A2e([END])
  end

  subgraph A3["A3 Admin"]
    A3s([START]) --> model
    model -->|tool calls| tools --> collect --> model
    model -->|final| render --> A3e([END])
  end
```

- **A2:** one vector search (`k=5`) over the subject KB index, then a structured tutor answer (citations from KB Store).
- **A3:** tool-calling loop over Config Store fields; answers only published admin truth + human referral when needed.

### A4 follow-up (Scheduler)

Not a LangGraph — scheduled cycle per subject. Soft DM only; never public fallback.

```mermaid
flowchart TB
  Sch["Scheduler tick"] --> QH{quiet hours?}
  QH -->|yes| Skip([no DMs])
  QH -->|no| Opp["list LTM opportunities<br/>2–5 days after session close"]

  Opp --> Pred{"eligible?<br/>follow-up on · dm_contactable<br/>no crisis · no safety_hold<br/>frequency OK · one useful opp"}
  Pred -->|no| Skip
  Pred -->|yes| Draft["draft soft DM<br/>+ /seguimiento desactivar"]
  Draft --> OD["OutboundDispatcher → student DM"]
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

  A5 -->|hate / attack| Auth["escalate to authority<br/>not stored as ordinary feedback"]
  A5 -->|self-harm signal| Crisis["crisis path<br/>safety_monitor / escalation"]
```

Fail closed: if `SafetyClassifier`, `OutputPolicy`, or `OutboundDispatcher` cannot run, do not publish a substantive answer.
