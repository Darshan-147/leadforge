from typing import Literal
from pydantic import BaseModel, Field, HttpUrl


class ScanRequest(BaseModel):
    url: HttpUrl


class StatusRequest(BaseModel):
    status: str = Field(pattern="^(new|reviewed|qualified|disqualified)$")


class DiscoverRequest(BaseModel):
    industry: str = Field(min_length=2, max_length=100)
    location: str = Field(default="", max_length=100)
    keywords: str = Field(default="", max_length=100)
    country: str = Field(default="IN", pattern="^[A-Z]{2}$")
    limit: int = Field(default=10, ge=1, le=20)


class ChatMessageItem(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    history: list[ChatMessageItem] = Field(default_factory=list, max_length=20)


class ConfirmationActionRequest(BaseModel):
    action_id: str = Field(min_length=1, max_length=128)
