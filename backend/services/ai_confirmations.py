"""User-bound, single-use, TTL-enforced pending confirmation store for AI write actions."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Any, Literal
from uuid import uuid4

from fastapi import HTTPException, status

from core.config import settings

OperationType = Literal[
    "create_lead",
    "update_lead",
    "delete_lead",
    "bulk_delete_leads",
]


@dataclass
class PendingConfirmation:
    """Represents a single pending write operation awaiting explicit user confirmation."""

    action_id: str
    user_id: str
    operation: OperationType
    payload: dict[str, Any]
    preview: dict[str, Any]
    expected_state: dict[str, Any]
    created_at: datetime
    expires_at: datetime
    consumed: bool = False
    cancelled: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_public_dict(self) -> dict[str, Any]:
        """Return a safe, UI-ready representation without internal secrets."""
        return {
            "action_id": self.action_id,
            "operation": self.operation,
            "preview": self.preview,
            "expires_at": self.expires_at.isoformat(),
            "reversible": self.operation not in {"delete_lead", "bulk_delete_leads"},
        }


_CONFIRMATIONS: dict[str, PendingConfirmation] = {}
_CONFIRMATION_LOCK = Lock()


def _prune_expired_locked(now: datetime) -> None:
    """Remove expired or long-finished confirmations to keep memory bounded."""
    stale_ids = [
        action_id
        for action_id, item in _CONFIRMATIONS.items()
        if item.expires_at <= now or item.consumed or item.cancelled
    ]
    for action_id in stale_ids:
        # Keep consumed/cancelled entries briefly? No, removing immediately prevents replay
        # while expired entries are cleaned up. Actually, keeping consumed/cancelled for
        # 5 minutes lets us return a specific "already used/cancelled" error on replay.
        item = _CONFIRMATIONS[action_id]
        if now - item.expires_at > timedelta(minutes=10):
            _CONFIRMATIONS.pop(action_id, None)


def create_pending_confirmation(
    user_id: str,
    operation: OperationType,
    payload: dict[str, Any],
    preview: dict[str, Any],
    expected_state: dict[str, Any] | None = None,
    ttl_seconds: int | None = None,
) -> PendingConfirmation:
    """Create and store a new user-bound pending confirmation."""
    now = datetime.now(timezone.utc)
    ttl = (
        ttl_seconds if ttl_seconds is not None else settings.ai_confirmation_ttl_seconds
    )
    confirmation = PendingConfirmation(
        action_id=str(uuid4()),
        user_id=user_id,
        operation=operation,
        payload=dict(payload),
        preview=dict(preview),
        expected_state=dict(expected_state or {}),
        created_at=now,
        expires_at=now + timedelta(seconds=max(30, ttl)),
    )
    with _CONFIRMATION_LOCK:
        _prune_expired_locked(now)
        _CONFIRMATIONS[confirmation.action_id] = confirmation
    return confirmation


def consume_pending_confirmation(
    action_id: str,
    user_id: str,
) -> PendingConfirmation:
    """Validate ownership, expiry, and single-use status, then mark as consumed."""
    now = datetime.now(timezone.utc)
    with _CONFIRMATION_LOCK:
        item = _CONFIRMATIONS.get(action_id)
        if item is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Confirmation request was not found or has already expired.",
            )
        if item.user_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to confirm this action.",
            )
        if item.cancelled:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This action was already cancelled.",
            )
        if item.consumed:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This confirmation has already been used.",
            )
        if item.expires_at <= now:
            raise HTTPException(
                status_code=status.HTTP_410_GONE,
                detail="This confirmation has expired. Please ask the assistant to prepare the action again.",
            )
        item.consumed = True
        return item


def cancel_pending_confirmation(
    action_id: str,
    user_id: str,
) -> PendingConfirmation:
    """Mark a pending confirmation as cancelled by its owner."""
    now = datetime.now(timezone.utc)
    with _CONFIRMATION_LOCK:
        item = _CONFIRMATIONS.get(action_id)
        if item is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Confirmation request was not found or has already expired.",
            )
        if item.user_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to cancel this action.",
            )
        if item.consumed:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This action has already been executed and cannot be cancelled.",
            )
        if item.expires_at <= now:
            item.cancelled = True
            return item
        item.cancelled = True
        return item


def clear_confirmations_for_testing() -> None:
    """Reset the in-memory confirmation store (for unit tests only)."""
    with _CONFIRMATION_LOCK:
        _CONFIRMATIONS.clear()
