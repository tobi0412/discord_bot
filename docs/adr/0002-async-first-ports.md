# Async-first ports and pipelines

The Discord gateway (discord.py) and LLM calls (LiteLLM `acompletion`) are natively async, while all ports and pipelines were written synchronously before any live edge existed. We decided to convert every port protocol, agent, pipeline, fake, and test to `async def` before wiring the live gateway, rather than bridging a sync core with `asyncio.to_thread`. One event loop end to end avoids a permanent thread-bridge layer, and makes the documented parallel `safety_monitor` + `agent_routing` fork a plain `asyncio.gather` instead of a thread pool.

## Considered Options

- **Sync core + thread bridge:** keep ports sync, gateway offloads each turn with `asyncio.to_thread`. Rejected: the bridge never goes away, concurrency inside a turn needs threads, and every future adapter (LLM, Discord writes, Postgres) would wrap async SDKs in sync facades.
- **Async-first (chosen):** mechanical migration now, while the surface is small (8 ports, 2 pipelines, ~10 fakes); cost grows with every slice shipped on sync signatures.

## Consequences

- Tests run under `pytest-asyncio` (or anyio); fakes implement `async def` methods.
- SQLAlchemy store adapters use `async_sessionmaker` / short-lived `AsyncSession`s
  (`adapters/persistence/session_scope.py`); Alembic migrations stay sync.
