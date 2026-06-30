# Test fakes

In-memory implementations of `domain/ports/` for unit and behavior tests.

- Implement the port contract from `discord_bot.domain.ports` — no SDK or adapter imports.
- Reuse shared fixtures from `tests/conftest.py` where possible.
- Later slices add fakes here (or module-local fakes) before wiring real adapters.
