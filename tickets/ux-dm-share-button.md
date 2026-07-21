# UX Ticket — Discoverable DM→public transfer (share button)

**Impact:** MEDIUM · **Effort:** M · **Status:** deferred from former UX-3 §3.4

Sharing a DM fragment publicly still requires the undocumented magic prefix
`publicar: <texto>`
([dm_message_path.py](../src/discord_bot/adapters/discord/dm_message_path.py),
[`DmTransferHandler`](../src/discord_bot/graph/publishing/dm_transfer.py)).
Unguessable, easy to mistype, and a weaker fit for “traced transfer of a *specific*
fragment” than binding one bot message.

`/ayuda` documentation of `publicar:` lives on `feat/ayuda-command-welcome-dm` — not a
substitute for this ticket, but complementary discoverability when that branch lands.

## Conventions & invariants

- **Only `OutboundDispatcher` writes to channels/DMs.** Public transfer still goes through
  `OutboundDispatcher` + `OutputPolicy` with `traced_transfer`.
- Fail-closed, DM-privacy, and subject-isolation invariants are unchanged.
- `domain/` must not import `discord`. Rich shapes stay on `OutboundDeliveryOptions`
  (select menus already exist; this ticket needs **buttons** on that surface).
- Never transfer anything the student didn’t explicitly pick.
- Keep the `publicar:` text path as fallback.
- Run `uv run lint-imports`, `uv run mypy`, `uv run pytest` before done.

## Change

1. Attach a **"Compartir en el canal"** button to eligible bot DM fragments (tutoring
   replies that are safe to transfer — not crisis support, not pre-subject routing prompts).
2. Bind the button to that **exact fragment** (store or opaque id; do not stuff the full
   body into Discord `custom_id` limits).
3. On click → ephemeral **confirm** → run existing `DmTransferHandler` / traced transfer.
4. Generalize `OutboundDeliveryOptions.components` (today select-only) to carry button rows,
   mapped in the adapter; add a component handler (mirror `memory_confirm_buttons` /
   `crisis_thread_buttons` confirm idiom).

## Acceptance criteria

- Eligible DM fragments show a share button.
- Click → confirm → exact fragment published publicly via the traced path and
  `OutputPolicy`.
- Cancel is a no-op; no public publish without confirm.
- `publicar:` text path still works.
- Tests cover fragment binding, confirm, cancel, and unauthorized clicks.

## Out of scope

- Replacing or removing `publicar:`.
- `/ayuda` copy (other branch).
- Attachments on transfer (dispatcher still rejects attachments).
