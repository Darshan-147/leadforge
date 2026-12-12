"""Authenticated AI assistant chat and write-confirmation endpoints."""

import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from core.rate_limiter import user_rate_limit
from core.security import AuthenticatedUser, require_user
from models.requests import ChatRequest, ConfirmationActionRequest
from services.ai_orchestrator import run_chat_turn, stream_chat_turn
from services.ai_tools import cancel_action, execute_confirmed_action

router = APIRouter(tags=["chat"])


@router.post(
    "/api/chat",
    dependencies=[Depends(user_rate_limit("chat", 20, 60))],
)
async def chat(
    request: ChatRequest,
    user: AuthenticatedUser = Depends(require_user),
) -> dict:
    """Process an authenticated user's AI assistant message and return the full reply."""
    history = [{"role": item.role, "content": item.content} for item in request.history]
    return await run_chat_turn(
        user=user,
        message=request.message,
        history=history,
    )


@router.post(
    "/api/chat/stream",
    dependencies=[Depends(user_rate_limit("chat", 20, 60))],
)
async def chat_stream(
    request: ChatRequest,
    user: AuthenticatedUser = Depends(require_user),
) -> StreamingResponse:
    """Stream AI assistant response deltas, tool statuses, and confirmation previews as SSE."""
    history = [{"role": item.role, "content": item.content} for item in request.history]

    async def event_generator() -> AsyncIterator[str]:
        async for event in stream_chat_turn(
            user=user,
            message=request.message,
            history=history,
        ):
            yield f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/api/chat/confirm",
    dependencies=[Depends(user_rate_limit("chat_confirm", 20, 60))],
)
def confirm_chat_action(
    request: ConfirmationActionRequest,
    user: AuthenticatedUser = Depends(require_user),
) -> dict:
    """Execute a pending write operation after explicit user confirmation."""
    return execute_confirmed_action(request.action_id, user)


@router.post(
    "/api/chat/cancel",
    dependencies=[Depends(user_rate_limit("chat_cancel", 30, 60))],
)
def cancel_chat_action(
    request: ConfirmationActionRequest,
    user: AuthenticatedUser = Depends(require_user),
) -> dict:
    """Cancel a pending write operation without modifying any records."""
    return cancel_action(request.action_id, user)
