"""Unit tests for bounded outbound send retry and delivery observability."""

from __future__ import annotations

import logging

import pytest
from tests.unit.adapters.discord.test_outbound_dispatcher import (
    FakeDiscordClient,
    FakeInteraction,
    FakeTextChannel,
    FakeUser,
    _discord_forbidden,
    _discord_http_error,
    _registration,
)

from discord_bot.adapters.discord.retrying_outbound_dispatcher import RetryingOutboundDispatcher
from discord_bot.domain.models import (
    AssistanceMode,
    DiscordSurface,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.outbound_delivery_observer import OutboundDeliveryObserver
from discord_bot.domain.ports.outbound_delivery_retry import OutboundDeliveryRetryPolicy
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDeliveryOptions,
    OutboundDispatchDelivered,
    OutboundDispatchFailed,
    OutboundDispatchRequest,
    OutboundDispatchResult,
    OutboundDispatchUnavailable,
    OutboundEditTarget,
    PublishTarget,
)
from discord_bot.infrastructure.in_memory_subject_registry import InMemorySubjectRegistry
from discord_bot.infrastructure.logging_outbound_delivery_observer import (
    LoggingOutboundDeliveryObserver,
)
from discord_bot.infrastructure.outbound_delivery_retry import BoundedOutboundDeliveryRetryPolicy


class FlakyTextChannel:
    def __init__(
        self,
        *,
        fail_times: int = 0,
        send_error: Exception | None = None,
    ) -> None:
        self.sent: list[str] = []
        self._fail_times = fail_times
        self._send_error = send_error
        self._attempts = 0

    async def send(self, content: str) -> object:
        self._attempts += 1
        if self._attempts <= self._fail_times and self._send_error is not None:
            raise self._send_error
        self.sent.append(content)
        return object()


class FakeOutboundDeliveryObserver(OutboundDeliveryObserver):
    def __init__(self) -> None:
        self.records: list[tuple[OutboundDispatchRequest, OutboundDispatchResult, int]] = []

    def record_final_outcome(
        self,
        request: OutboundDispatchRequest,
        result: OutboundDispatchResult,
        *,
        attempts: int,
    ) -> None:
        self.records.append((request, result, attempts))


class FakeSleeper:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


async def test_transient_send_failure_succeeds_on_second_attempt() -> None:
    channel = FlakyTextChannel(fail_times=1, send_error=_discord_http_error())
    client = FakeDiscordClient()
    client.channels[1001] = channel
    observer = FakeOutboundDeliveryObserver()
    sleeper = FakeSleeper()
    request = _surface_request(body="Retry me")
    dispatcher = _retrying_dispatcher(
        client=client,
        observer=observer,
        sleeper=sleeper,
    )

    result = await dispatcher.dispatch(request)

    assert result == OutboundDispatchDelivered()
    assert channel.sent == ["Retry me"]
    assert observer.records == [(request, OutboundDispatchDelivered(), 2)]
    assert sleeper.delays == [0.5]


async def test_permanent_send_failure_is_not_retried() -> None:
    channel = FakeTextChannel(send_error=_discord_forbidden())
    client = FakeDiscordClient()
    client.channels[1001] = channel
    observer = FakeOutboundDeliveryObserver()
    sleeper = FakeSleeper()
    request = _surface_request()
    dispatcher = _retrying_dispatcher(
        client=client,
        observer=observer,
        sleeper=sleeper,
    )

    result = await dispatcher.dispatch(request)

    assert result == OutboundDispatchFailed(reason="discord_permission_denied")
    assert len(channel.sent) == 0
    assert observer.records == [
        (request, OutboundDispatchFailed(reason="discord_permission_denied"), 1)
    ]
    assert sleeper.delays == []


async def test_rate_limit_is_not_retried_at_dispatcher() -> None:
    """429 is handled by discord.py; this layer must not double-retry it."""
    channel = FlakyTextChannel(
        fail_times=1,
        send_error=_discord_http_error(status=429, reason="Too Many Requests"),
    )
    client = FakeDiscordClient()
    client.channels[1001] = channel
    observer = FakeOutboundDeliveryObserver()
    sleeper = FakeSleeper()
    request = _surface_request(body="Rate limited")
    dispatcher = _retrying_dispatcher(
        client=client,
        observer=observer,
        sleeper=sleeper,
    )

    result = await dispatcher.dispatch(request)

    assert result == OutboundDispatchFailed(reason="discord_http_error")
    assert channel.sent == []
    assert observer.records == [(request, OutboundDispatchFailed(reason="discord_http_error"), 1)]
    assert sleeper.delays == []


async def test_transient_send_failure_exhausts_max_attempts() -> None:
    channel = FakeTextChannel(send_error=_discord_http_error())
    client = FakeDiscordClient()
    client.channels[1001] = channel
    observer = FakeOutboundDeliveryObserver()
    sleeper = FakeSleeper()
    request = _surface_request(body="Still failing")
    dispatcher = _retrying_dispatcher(
        client=client,
        observer=observer,
        sleeper=sleeper,
    )

    result = await dispatcher.dispatch(request)

    assert result == OutboundDispatchFailed(reason="discord_http_error")
    assert len(channel.sent) == 0
    assert observer.records == [(request, OutboundDispatchFailed(reason="discord_http_error"), 3)]
    assert sleeper.delays == [0.5, 1.0]


async def test_not_ready_client_is_unavailable_without_retry() -> None:
    client = FakeDiscordClient(ready=False)
    observer = FakeOutboundDeliveryObserver()
    sleeper = FakeSleeper()
    request = _surface_request()
    dispatcher = _retrying_dispatcher(
        client=client,
        observer=observer,
        sleeper=sleeper,
    )

    result = await dispatcher.dispatch(request)

    assert result == OutboundDispatchUnavailable()
    assert observer.records == [(request, OutboundDispatchUnavailable(), 0)]
    assert sleeper.delays == []


async def test_observer_emits_exactly_one_final_event_on_success() -> None:
    channel = FakeTextChannel()
    client = FakeDiscordClient()
    client.channels[1001] = channel
    observer = FakeOutboundDeliveryObserver()
    request = _surface_request(body="Once")
    dispatcher = _retrying_dispatcher(client=client, observer=observer)

    result = await dispatcher.dispatch(request)

    assert result == OutboundDispatchDelivered()
    assert len(observer.records) == 1
    assert observer.records[0][2] == 1


async def test_dm_transient_send_failure_succeeds_on_retry() -> None:
    dm_channel = FlakyTextChannel(fail_times=1, send_error=_discord_http_error())
    user = FakeUser(dm_channel)
    client = FakeDiscordClient()
    client.users[42] = user
    observer = FakeOutboundDeliveryObserver()
    request = _dm_request(body="DM retry")
    dispatcher = _retrying_dispatcher(client=client, observer=observer)

    result = await dispatcher.dispatch(request)

    assert result == OutboundDispatchDelivered()
    assert dm_channel.sent == ["DM retry"]
    assert observer.records[0][2] == 2


async def test_fetch_http_error_is_not_retried() -> None:
    client = FakeDiscordClient()
    client.fetch_channel_error = _discord_http_error()
    observer = FakeOutboundDeliveryObserver()
    sleeper = FakeSleeper()
    request = _surface_request()
    dispatcher = _retrying_dispatcher(
        client=client,
        observer=observer,
        sleeper=sleeper,
    )

    result = await dispatcher.dispatch(request)

    assert result == OutboundDispatchFailed(reason="discord_http_error")
    assert client.fetch_channel_calls == [1001]
    assert observer.records[0][2] == 0
    assert sleeper.delays == []


async def test_edit_target_transient_failure_succeeds_on_retry() -> None:
    interaction = FakeInteraction(fail_times=1, edit_error=_discord_http_error())
    client = FakeDiscordClient()
    client.interactions[5001] = interaction
    observer = FakeOutboundDeliveryObserver()
    sleeper = FakeSleeper()
    request = _surface_request(
        body="Edited after retry",
        delivery_options=OutboundDeliveryOptions(
            edit_target=OutboundEditTarget(interaction_id="5001"),
        ),
    )
    dispatcher = _retrying_dispatcher(
        client=client,
        observer=observer,
        sleeper=sleeper,
    )

    result = await dispatcher.dispatch(request)

    assert result == OutboundDispatchDelivered()
    assert interaction.response.edit_calls == [
        {"content": "Edited after retry", "embed": None},
    ]
    assert observer.records == [(request, OutboundDispatchDelivered(), 2)]
    assert sleeper.delays == [0.5]


def test_logging_observer_records_final_outcome(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    observer = LoggingOutboundDeliveryObserver()
    request = _surface_request(body="Logged")

    observer.record_final_outcome(request, OutboundDispatchDelivered(), attempts=2)

    assert "outbound_delivery" in caplog.text
    assert "attempts=2" in caplog.text


def _retrying_dispatcher(
    *,
    client: FakeDiscordClient,
    observer: OutboundDeliveryObserver | None = None,
    sleeper: FakeSleeper | None = None,
    retry_policy: OutboundDeliveryRetryPolicy | None = None,
) -> RetryingOutboundDispatcher:
    return RetryingOutboundDispatcher(
        client=client,
        subject_registry=InMemorySubjectRegistry(
            registrations={SubjectId("math"): _registration(subject_id=SubjectId("math"))},
        ),
        retry_policy=retry_policy or BoundedOutboundDeliveryRetryPolicy(),
        delivery_observer=observer or FakeOutboundDeliveryObserver(),
        sleeper=(sleeper or FakeSleeper()),
    )


def _surface_request(
    *,
    body: str = "Hola desde A2",
    delivery_options: OutboundDeliveryOptions | None = None,
) -> OutboundDispatchRequest:
    return OutboundDispatchRequest(
        body=body,
        assistance_mode=AssistanceMode.NORMAL,
        publish_target=PublishTarget.surface(DiscordSurface.STUDENT_PUBLIC),
        subject_id=SubjectId("math"),
        user_id=UserId("42"),
        delivery_options=delivery_options,
    )


def _dm_request(
    *,
    body: str = "Hola por DM",
) -> OutboundDispatchRequest:
    return OutboundDispatchRequest(
        body=body,
        assistance_mode=AssistanceMode.NORMAL,
        publish_target=PublishTarget.dm(),
        subject_id=SubjectId("math"),
        user_id=UserId("42"),
    )
