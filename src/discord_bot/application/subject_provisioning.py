"""Dynamic subject provisioning from Discord guild infrastructure."""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import time

from discord_bot.domain.help_content import resync_blocked_section, welcome_dm_body
from discord_bot.domain.models import (
    AssistanceMode,
    GuildId,
    SubjectDisplayName,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.guild_provisioning import GuildProvisioningGateway
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatchDelivered,
    OutboundDispatcher,
    OutboundDispatchRequest,
    PublishTarget,
)
from discord_bot.domain.ports.subject_registry import SubjectRegistrationWriter, SubjectRegistry
from discord_bot.domain.subject import (
    GuildProvisioningBlocked,
    GuildSubjectInfrastructure,
    SubjectProvisioningAlreadyExists,
    SubjectProvisioningCreated,
    SubjectProvisioningResult,
    SubjectRegistration,
)

LOGGER = logging.getLogger(__name__)

DEFAULT_COURSE_TIMEZONE = "America/Argentina/Buenos_Aires"
DEFAULT_QUIET_HOURS_START = time(2, 0)
DEFAULT_QUIET_HOURS_END = time(10, 0)
DEFAULT_DIGEST_DAY = 0
DEFAULT_DIGEST_HOUR = 14


@dataclass(frozen=True, slots=True)
class SubjectProvisioningService:
    """Create subject registrations from dynamically provisioned guilds."""

    subject_registry: SubjectRegistry
    subject_registration_writer: SubjectRegistrationWriter
    guild_provisioning_gateway: GuildProvisioningGateway
    outbound_dispatcher: OutboundDispatcher

    async def provision_guild(self, *, guild_id: GuildId) -> SubjectProvisioningResult:
        """Provision one guild idempotently and persist a subject registration."""
        existing_subject = await self.subject_registry.subject_for_guild(guild_id)
        if existing_subject is not None:
            registration = await self.subject_registry.registration_for_subject(existing_subject)
            if registration is not None:
                # Re-sync Discord roles/channel overwrites without rewriting subject_id.
                synced = await self.guild_provisioning_gateway.provision_guild(guild_id)
                resync_blocked_reason: str | None = None
                if isinstance(synced, GuildProvisioningBlocked):
                    resync_blocked_reason = synced.reason
                    LOGGER.warning(
                        "discord surface sync blocked for guild %s: %s",
                        guild_id,
                        synced.reason,
                    )
                return SubjectProvisioningAlreadyExists(
                    registration=registration,
                    resync_blocked_reason=resync_blocked_reason,
                )

        provisioned = await self.guild_provisioning_gateway.provision_guild(guild_id)
        if isinstance(provisioned, GuildProvisioningBlocked):
            return provisioned

        registration = await self._registration_from_infrastructure(provisioned)
        await self.subject_registration_writer.upsert_registration(registration)
        return SubjectProvisioningCreated(registration=registration)

    async def on_guild_joined(self, guild_id: str, owner_user_id: str | None = None) -> None:
        """Provision on join; DM the owner on success, post a setup note when blocked."""
        result = await self.provision_guild(guild_id=GuildId(guild_id))
        if isinstance(result, GuildProvisioningBlocked):
            if result.setup_channel_id is None:
                return
            await self.outbound_dispatcher.dispatch(
                OutboundDispatchRequest(
                    body=result.body,
                    assistance_mode=AssistanceMode.NORMAL,
                    publish_target=PublishTarget.channel(str(result.setup_channel_id)),
                    subject_id=None,
                    user_id=UserId("guild-setup"),
                )
            )
            return
        await self._dispatch_owner_welcome(
            registration=result.registration,
            owner_user_id=owner_user_id,
            resync_blocked_reason=(
                result.resync_blocked_reason
                if isinstance(result, SubjectProvisioningAlreadyExists)
                else None
            ),
        )

    async def _dispatch_owner_welcome(
        self,
        *,
        registration: SubjectRegistration,
        owner_user_id: str | None,
        resync_blocked_reason: str | None = None,
    ) -> None:
        if owner_user_id is None:
            LOGGER.warning(
                "guild %s joined without an owner id; skipping welcome DM",
                registration.guild_id,
            )
            return
        body = welcome_dm_body(
            guild_name=str(registration.display_name),
            student_channel_id=str(registration.student_public_channel_id),
            teacher_material_channel_id=str(registration.teacher_material_channel_id),
        )
        if resync_blocked_reason is not None:
            warning = resync_blocked_section(
                resync_blocked_reason,
                teacher_material_channel_id=str(registration.teacher_material_channel_id),
                teacher_digest_channel_id=str(registration.teacher_digest_channel_id),
                teacher_crisis_channel_id=str(registration.teacher_crisis_channel_id),
            )
            body = f"{body}\n\n{warning}"
        result = await self.outbound_dispatcher.dispatch(
            OutboundDispatchRequest(
                body=body,
                assistance_mode=AssistanceMode.NORMAL,
                publish_target=PublishTarget.dm(),
                subject_id=registration.subject_id,
                user_id=UserId(owner_user_id),
            )
        )
        if not isinstance(result, OutboundDispatchDelivered):
            LOGGER.warning(
                "welcome DM to guild owner failed for subject %s",
                registration.subject_id,
            )

    async def sync_guild_surfaces(self, guild_id: str) -> None:
        """Re-sync Discord roles/channel overwrites without posting setup notes.

        Safe to call on bot startup for guilds already in the cache: blocked outcomes
        are returned quietly (no outbound message), so reconnect loops do not spam.
        """
        await self.provision_guild(guild_id=GuildId(guild_id))

    async def _registration_from_infrastructure(
        self,
        infrastructure: GuildSubjectInfrastructure,
    ) -> SubjectRegistration:
        subject_id = await self._available_subject_id(
            base=_slugify(infrastructure.guild_name),
            guild_id=infrastructure.guild_id,
        )
        return SubjectRegistration(
            subject_id=subject_id,
            display_name=SubjectDisplayName(infrastructure.guild_name.strip()),
            guild_id=infrastructure.guild_id,
            student_public_channel_id=infrastructure.student_public_channel_id,
            teacher_material_channel_id=infrastructure.teacher_material_channel_id,
            teacher_digest_channel_id=infrastructure.teacher_digest_channel_id,
            teacher_crisis_channel_id=infrastructure.teacher_crisis_channel_id,
            student_role_id=infrastructure.student_role_id,
            teacher_role_id=infrastructure.teacher_role_id,
            assistant_role_id=infrastructure.assistant_role_id,
            course_timezone=DEFAULT_COURSE_TIMEZONE,
            quiet_hours_start=DEFAULT_QUIET_HOURS_START,
            quiet_hours_end=DEFAULT_QUIET_HOURS_END,
            digest_day=DEFAULT_DIGEST_DAY,
            digest_hour=DEFAULT_DIGEST_HOUR,
        )

    async def _available_subject_id(self, *, base: str, guild_id: GuildId) -> SubjectId:
        subject_id = SubjectId(base or f"guild-{guild_id}")
        existing = await self.subject_registry.registration_for_subject(subject_id)
        if existing is None or existing.guild_id == guild_id:
            return subject_id
        suffix = str(guild_id)[-6:] or str(guild_id)
        return SubjectId(f"{subject_id}-{suffix}")


def _slugify(value: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    normalized = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower())
    return normalized.strip("-")
