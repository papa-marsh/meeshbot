"""Database utilities for GroupMe integration."""

from datetime import UTC, datetime, timedelta
from typing import Any, TypedDict, cast

from oxyde.queries.aggregates import Count

from meeshbot.integrations.groupme.attachments import merge_attachments, serialize_attachments
from meeshbot.integrations.groupme.image_analysis import dispatch_image_analysis
from meeshbot.integrations.groupme.secrets import ADMIN_USER_IDS, BOTS_BY_GROUP, PUBLIC_GROUPS
from meeshbot.integrations.groupme.types import GroupMeWebhookPayload, Message
from meeshbot.models import GroupMeGroup, GroupMeMessage, GroupMeUser
from meeshbot.utils.dates import local_now


def get_bot_id(group_id: str, raise_if_missing: bool = False) -> str | None:
    bot_id = BOTS_BY_GROUP.get(group_id)

    if bot_id is None and raise_if_missing:
        raise ValueError(f"Bot ID lookup failed for group ID {group_id}")

    return bot_id


def is_admin_user(user_id: str) -> bool:
    return user_id in ADMIN_USER_IDS


def is_public_group(group_id: str) -> bool:
    return group_id in PUBLIC_GROUPS


async def sync_message_to_db(message: GroupMeWebhookPayload) -> None:
    """Persist a GroupMe message to the database."""
    created_at = datetime.fromtimestamp(message.created_at, tz=UTC)

    await GroupMeGroup.objects.get_or_create(
        id=message.group_id,
        defaults={
            "name": message.group_id,
            "created_at": created_at,
        },
    )

    await GroupMeUser.objects.get_or_create(
        id=message.user_id,
        defaults={
            "name": message.name,
            "image_url": message.avatar_url,
        },
    )

    await GroupMeMessage.objects.get_or_create(
        id=message.id,
        defaults={
            "group_id": message.group_id,
            "sender_id": message.user_id,
            "text": message.text,
            "system": message.system,
            "attachments": serialize_attachments(message.attachments),
            "timestamp": created_at,
        },
    )

    await dispatch_image_analysis(message.id)


async def upsert_user(user_id: str, name: str, image_url: str | None) -> None:
    """Create or update a GroupMeUser by ID."""
    user, created = await GroupMeUser.objects.get_or_create(
        id=user_id,
        defaults={"name": name, "image_url": image_url},
    )
    if not created:
        user.name = name
        user.image_url = image_url
        await user.save()


async def upsert_message(group_id: str, message: Message) -> None:
    """Create or update a GroupMeMessage from a GroupMe API Message object."""
    timestamp = datetime.fromtimestamp(message.created_at, tz=UTC)
    attachments = serialize_attachments(message.attachments)

    while True:
        existing, created = await GroupMeMessage.objects.get_or_create(
            id=message.id,
            defaults={
                "group_id": group_id,
                "sender_id": message.user_id,
                "text": message.text,
                "system": message.system,
                "attachments": attachments,
                "timestamp": timestamp,
            },
        )
        if created:
            break
        updated = await GroupMeMessage.objects.filter(
            id=message.id, attachments=existing.attachments
        ).update(
            text=message.text,
            system=message.system,
            attachments=merge_attachments(attachments, existing.attachments),
            timestamp=timestamp,
        )
        if updated:
            break

    await dispatch_image_analysis(message.id)


async def get_message_history(
    max_days: int,
    max_count: int,
    group_id: str | None = None,
) -> list[GroupMeMessage]:
    since_timestamp = local_now() - timedelta(days=max_days)

    filters: dict[str, Any] = {"timestamp__gte": since_timestamp}
    if group_id is not None:
        filters["group_id"] = group_id

    message_qs = GroupMeMessage.objects.filter(**filters).limit(max_count).order_by("-timestamp")

    return await message_qs.all()


class _MessageCountFilters(TypedDict, total=False):
    sender_id__isnull: bool
    group_id: str


class _MessageCountRow(TypedDict):
    sender_id: str
    count: int


class MessageCount(TypedDict):
    name: str
    count: int


async def get_message_counts(group_id: str | None = None) -> list[MessageCount]:
    """Return message counts per sender, sorted descending.

    If group_id is provided, counts are scoped to that group.
    Messages with no sender (sender_id is NULL) are excluded.
    """
    filters: _MessageCountFilters = {"sender_id__isnull": False}
    if group_id is not None:
        filters["group_id"] = group_id

    rows = cast(
        list[_MessageCountRow],
        await GroupMeMessage.objects.filter(**filters)
        .values("sender_id")
        .annotate(count=Count("id"))
        .group_by("sender_id")
        .order_by("-count")  # ty: ignore[invalid-argument-type]
        .all(),
    )

    if not rows:
        return []

    sender_ids = [row["sender_id"] for row in rows]
    users = await GroupMeUser.objects.filter(id__in=sender_ids).all()
    name_by_id = {user.id: user.name for user in users}

    return [
        {"name": name_by_id.get(row["sender_id"], row["sender_id"]), "count": row["count"]}
        for row in rows
    ]
