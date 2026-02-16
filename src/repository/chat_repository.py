from __future__ import annotations

from sqlalchemy import func, select

from src.core.uow import IUnitOfWork
from src.repository.base_repository import BaseRepository
from src.schema.chat import ChatCreate, ChatUpdate, ChatMessageCreate, ChatMessageUpdate
from src.model.models import Chat, ChatMember, ChatMessage

from datetime import datetime, timezone

# class ChatRepository(BaseRepository[Chat, ChatCreate, ChatUpdate]):
#     def __init__(self, uow: IUnitOfWork) -> None:
#         super().__init__(uow)
#         self._model = Chat
#
#     # Дополнительные методы, если нужны
#     # async def get_by_author_id(self, author_id: int) -> list[Project]:
#     #     result = await self.uow.session.execute(select(Project).where(Project.author_id == author_id))
#     #     return list(result.scalars().all())


class ChatRepository(BaseRepository[Chat, ChatCreate, ChatUpdate]):
    def __init__(self, uow: IUnitOfWork) -> None:
        super().__init__(uow)
        self._model = Chat

    async def get_multi(
        self,
        skip: int = 0,
        limit: int = 100,
        is_public: bool | None = None,
    ) -> list[Chat]:
        """
        Получить список чатов с пагинацией и опциональным фильтром по публичности.

        Повторяет интерфейс BaseRepository.get_multi, но расширяет фильтрацией.
        """
        stmt = select(Chat)
        if is_public is not None:
            stmt = stmt.where(Chat.is_public == is_public)

        result = await self.uow.session.execute(stmt.offset(skip).limit(limit))
        return list(result.scalars().all())

    async def count(self, is_public: bool | None = None) -> int:
        """Подсчитать чаты с учетом фильтра по публичности."""
        stmt = select(func.count()).select_from(Chat)
        if is_public is not None:
            stmt = stmt.where(Chat.is_public == is_public)

        result = await self.uow.session.execute(stmt)
        return int(result.scalar_one())

    # --- Membership helpers (нужны для сервисного слоя прав/владельца) ---

    async def add_member(self, chat_id: int, user_id: int, role: str = "member") -> ChatMember:
        """
        Добавить пользователя в чат (если нужна идемпотентность — используй get_or_create).
        """
        member = ChatMember(chat_id=chat_id, user_id=user_id, role=role)
        self.uow.session.add(member)
        await self.uow.session.flush()
        return member

    async def get_member_role(self, chat_id: int, user_id: int) -> str | None:
        """Получить роль пользователя в чате (None если не состоит)."""
        stmt = select(ChatMember.role).where(
            ChatMember.chat_id == chat_id,
            ChatMember.user_id == user_id,
            ChatMember.left_at.is_(None),
        )
        result = await self.uow.session.execute(stmt)
        return result.scalar_one_or_none()

    async def is_member(self, chat_id: int, user_id: int) -> bool:
        """Проверка состоит ли пользователь в чате (и не вышел)."""
        stmt = select(func.count()).select_from(ChatMember).where(
            ChatMember.chat_id == chat_id,
            ChatMember.user_id == user_id,
            ChatMember.left_at.is_(None),
        )
        result = await self.uow.session.execute(stmt)
        return int(result.scalar_one()) > 0

    async def get_members_count(self, chat_id: int) -> int:
        """Количество участников чата (без вышедших)."""
        stmt = select(func.count()).select_from(ChatMember).where(
            ChatMember.chat_id == chat_id,
            ChatMember.left_at.is_(None),
        )
        result = await self.uow.session.execute(stmt)
        return int(result.scalar_one())

class ChatMemberRepository(BaseRepository[ChatMember, dict, dict]):
    def __init__(self, uow: IUnitOfWork) -> None:
        super().__init__(uow)
        self._model = ChatMember

    async def get_by_chat_and_user(self, chat_id: int, user_id: int) -> ChatMember | None:
        stmt = select(ChatMember).where(ChatMember.chat_id == chat_id, ChatMember.user_id == user_id)
        res = await self.uow.session.execute(stmt)
        return res.scalars().first()

    async def get_members_paginated(self, chat_id: int, skip: int, limit: int) -> list[ChatMember]:
        stmt = (
            select(ChatMember)
            .where(ChatMember.chat_id == chat_id, ChatMember.left_at.is_(None))
            .order_by(ChatMember.joined_at.asc())
            .offset(skip)
            .limit(limit)
        )
        res = await self.uow.session.execute(stmt)
        return list(res.scalars().all())

    async def count_members(self, chat_id: int) -> int:
        stmt = select(func.count()).select_from(ChatMember).where(
            ChatMember.chat_id == chat_id,
            ChatMember.left_at.is_(None),
        )
        res = await self.uow.session.execute(stmt)
        return int(res.scalar_one())

    async def add_member(self, chat_id: int, user_id: int, role: str = "member") -> ChatMember:
        member = ChatMember(chat_id=chat_id, user_id=user_id, role=role)
        self.uow.session.add(member)
        await self.uow.session.flush()
        return member

    async def leave(self, chat_id: int, user_id: int) -> bool:
        member = await self.get_by_chat_and_user(chat_id, user_id)
        if not member:
            return False
        if member.left_at is not None:
            return True  # уже вышел

        member.left_at = datetime.now(timezone.utc)
        await self.uow.session.flush()
        return True

    async def set_role(self, chat_id: int, user_id: int, role: str) -> ChatMember | None:
        member = await self.get_by_chat_and_user(chat_id, user_id)
        if not member or member.left_at is not None:
            return None
        member.role = role
        await self.uow.session.flush()
        return member

    async def set_last_read(self, chat_id: int, user_id: int, last_read_message_id: int) -> ChatMember | None:
        member = await self.get_by_chat_and_user(chat_id, user_id)
        if not member or member.left_at is not None:
            return None
        member.last_read_message_id = last_read_message_id
        await self.uow.session.flush()
        return member


class ChatMessageRepository(BaseRepository[ChatMessage, ChatMessageCreate, ChatMessageUpdate]):
    def __init__(self, uow: IUnitOfWork) -> None:
        super().__init__(uow)
        self._model = ChatMessage

    async def get_messages_paginated(self, chat_id: int, skip: int, limit: int) -> list[ChatMessage]:
        stmt = (
            select(ChatMessage)
            .where(ChatMessage.chat_id == chat_id, ChatMessage.deleted_at.is_(None))
            .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
            .offset(skip)
            .limit(limit)
        )
        res = await self.uow.session.execute(stmt)
        return list(res.scalars().all())

    async def count_messages(self, chat_id: int) -> int:
        stmt = select(func.count()).select_from(ChatMessage).where(
            ChatMessage.chat_id == chat_id,
            ChatMessage.deleted_at.is_(None),
        )
        res = await self.uow.session.execute(stmt)
        return int(res.scalar_one())

    async def soft_delete(self, message_id: int) -> bool:
        msg = await self.get_by_id(message_id)
        if not msg:
            return False
        if msg.deleted_at is not None:
            return True

        msg.deleted_at = datetime.now(timezone.utc)
        await self.uow.session.flush()
        return True

    async def edit_message(self, message_id: int, new_text: str) -> ChatMessage | None:
        msg = await self.get_by_id(message_id)
        if not msg or msg.deleted_at is not None:
            return None

        msg.text = new_text
        msg.edited_at = datetime.now(timezone.utc)
        await self.uow.session.flush()
        return msg

    async def get_by_sender_client_id(self, sender_id: int, client_id: str) -> ChatMessage | None:
        stmt = select(ChatMessage).where(ChatMessage.sender_id == sender_id, ChatMessage.client_id == client_id)
        res = await self.uow.session.execute(stmt)
        return res.scalars().first()
