from __future__ import annotations



from pydantic import BaseModel, ConfigDict, Field

from datetime import datetime

class ChatCreate(BaseModel):
    """Схема для создания чата"""
    title: str
    is_public: bool


class ChatFull(ChatCreate):
    """Полная схема чата"""
    id: int
    created_at: datetime | None = None
    updated_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class ChatUpdate(BaseModel):
    """Схема для обновления чата"""
    title: str
    is_public: bool


class ChatListItem(BaseModel):
    """Элемент списка чатов (легковесная схема)"""
    id: int
    title: str | None = None
    is_public: bool
    created_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)

class ChatListResponse(BaseModel):
    """Ответ для списка чатов с пагинацией"""
    items: list[ChatListItem]
    total: int
    page: int
    limit: int
    total_pages: int

class ChatMemberListItem(BaseModel):
    id: int
    chat_id: int
    user_id: int
    role: str
    joined_at: datetime
    left_at: datetime | None = None
    last_read_message_id: int | None = None

    model_config = ConfigDict(from_attributes=True)


class ChatMemberListResponse(BaseModel):
    items: list[ChatMemberListItem]
    total: int
    page: int
    limit: int
    total_pages: int


class ChatMemberRoleUpdate(BaseModel):
    role: str = Field(..., min_length=1, max_length=20)


class ChatReadUpdate(BaseModel):
    last_read_message_id: int = Field(..., ge=1)


class UserShort(BaseModel):
    id: int
    first_name: str
    middle_name: str
    last_name: str | None = None

    model_config = ConfigDict(from_attributes=True)


class ChatMessageCreate(BaseModel):
    text: str = Field(..., min_length=1)
    client_id: str | None = Field(None, max_length=64)
    reply_to_id: int | None = Field(None, ge=1)


class ChatMessageUpdate(BaseModel):
    text: str = Field(..., min_length=1)


class ChatMessageFull(BaseModel):
    id: int
    chat_id: int
    sender_id: int
    client_id: str | None = None
    text: str
    reply_to_id: int | None = None

    edited_at: datetime | None = None
    deleted_at: datetime | None = None

    created_at: datetime
    updated_at: datetime

    # удобное поле для фронта (можно убрать если не нужно)
    # sender: UserShort | None = None

    model_config = ConfigDict(from_attributes=True)


class ChatMessageListResponse(BaseModel):
    items: list[ChatMessageFull]
    total: int
    page: int
    limit: int
    total_pages: int


