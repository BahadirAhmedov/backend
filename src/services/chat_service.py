from __future__ import annotations

from typing import TYPE_CHECKING

from src.core.exceptions import PermissionError
from src.model.models import Chat, ChatMember, ChatMessage
from src.schema.chat import ChatCreate, ChatUpdate, ChatMessageCreate, ChatMessageUpdate
from src.services.base_service import BaseService

if TYPE_CHECKING:
    from src.repository.chat_repository import ChatMessageRepository
    from src.repository.chat_repository import ChatMemberRepository
    from src.repository.chat_repository import ChatRepository



class ChatService(BaseService[Chat, ChatCreate, ChatUpdate]):
    def __init__(self, chat_repository: ChatRepository):
        super().__init__(chat_repository)
        self._chat_repository = chat_repository

    async def get_chat_by_id(self, chat_id: int) -> Chat | None:
        """Получить чат по ID"""
        return await self._chat_repository.get_by_id(chat_id)

    async def get_chats_paginated(
        self,
        page: int = 1,
        limit: int = 10,
        is_public: bool | None = None,
    ) -> tuple[list[Chat], int]:
        """Получить список чатов с пагинацией (опционально фильтр по публичности)"""
        skip = (page - 1) * limit

        # Если в репозитории нет фильтрации — можно пока игнорировать is_public или добавить метод.
        chats = await self._chat_repository.get_multi(skip=skip, limit=limit, is_public=is_public)
        total = await self._chat_repository.count(is_public=is_public)
        return chats, total

    async def create_chat(self, chat_data: ChatCreate, current_user_id: int) -> Chat:
        """
        Создать новый чат.

        Важно: в модели Chat нет author_id, но права на изменение/удаление
        обычно завязаны на владельца. Рекомендация:
        - либо добавить owner_id в Chat,
        - либо хранить владельца в ChatMember с role='owner'.

        Здесь будем делать "владельца" через ChatMember (роль owner),
        а сам чат просто создаём.
        """
        chat = await self._chat_repository.create(chat_data)

        # Сделать создателя участником/владельцем.
        # Ожидается, что в репозитории есть метод add_member (или аналогичный).
        await self._chat_repository.add_member(chat_id=chat.id, user_id=current_user_id, role="owner")

        return chat

    async def update_chat(
        self,
        chat_id: int,
        chat_data: ChatUpdate,
        current_user_id: int,
    ) -> Chat | None:
        """Обновить чат (только owner/admin)"""
        chat = await self.get_chat_by_id(chat_id)
        if not chat:
            return None

        # Проверяем права через membership
        role = await self._chat_repository.get_member_role(chat_id=chat_id, user_id=current_user_id)
        if role not in ("owner", "admin"):
            raise PermissionError("Only chat owner/admin can update chat")

        return await self._chat_repository.update(chat_id, chat_data)

    async def delete_chat(self, chat_id: int, current_user_id: int) -> bool:
        """Удалить чат (только owner)"""
        chat = await self.get_chat_by_id(chat_id)
        if not chat:
            return False

        role = await self._chat_repository.get_member_role(chat_id=chat_id, user_id=current_user_id)
        if role != "owner":
            raise PermissionError("Only chat owner can delete chat")

        return await self._chat_repository.delete(chat_id)


class ChatMemberService(BaseService[ChatMember, dict, dict]):
    def __init__(
        self,
        chat_member_repository: ChatMemberRepository,
        chat_repository: ChatRepository,
    ):
        super().__init__(chat_member_repository)
        self._chat_member_repository = chat_member_repository
        self._chat_repository = chat_repository

    async def get_members_paginated(
        self,
        chat_id: int,
        page: int = 1,
        limit: int = 50,
    ) -> tuple[list[ChatMember], int]:
        skip = (page - 1) * limit
        items = await self._chat_member_repository.get_members_paginated(chat_id=chat_id, skip=skip, limit=limit)
        total = await self._chat_member_repository.count_members(chat_id=chat_id)
        return items, total

    async def join_chat(self, chat: Chat, user_id: int) -> ChatMember:
        # Если запись уже есть и пользователь вышел — можно "вернуть" его (left_at=None)
        existing = await self._chat_member_repository.get_by_chat_and_user(chat.id, user_id)
        if existing:
            if existing.left_at is None:
                return existing
            existing.left_at = None
            await self._chat_member_repository.uow.session.flush()
            return existing

        return await self._chat_member_repository.add_member(chat_id=chat.id, user_id=user_id, role="member")

    async def leave_chat(self, chat_id: int, user_id: int) -> bool:
        return await self._chat_member_repository.leave(chat_id=chat_id, user_id=user_id)

    async def update_member_role(
        self,
        chat_id: int,
        target_user_id: int,
        new_role: str,
        current_user_id: int,
    ) -> ChatMember | None:
        # права: owner/admin
        role = await self._chat_repository.get_member_role(chat_id=chat_id, user_id=current_user_id)
        if role not in ("owner", "admin"):
            raise PermissionError("Only chat owner/admin can change roles")

        # запретить понижать owner (по желанию)
        target_role = await self._chat_repository.get_member_role(chat_id=chat_id, user_id=target_user_id)
        if target_role == "owner" and role != "owner":
            raise PermissionError("Only chat owner can change owner role")

        return await self._chat_member_repository.set_role(chat_id=chat_id, user_id=target_user_id, role=new_role)

    async def set_last_read(
        self,
        chat_id: int,
        current_user_id: int,
        last_read_message_id: int,
    ) -> ChatMember | None:
        # должен быть участником
        is_member = await self._chat_repository.is_member(chat_id=chat_id, user_id=current_user_id)
        if not is_member:
            raise PermissionError("You are not a member of this chat")

        return await self._chat_member_repository.set_last_read(
            chat_id=chat_id,
            user_id=current_user_id,
            last_read_message_id=last_read_message_id,
        )

class ChatMessageService(BaseService[ChatMessage, ChatMessageCreate, ChatMessageUpdate]):
    def __init__(self, chat_message_repository: ChatMessageRepository, chat_repository: ChatRepository):
        super().__init__(chat_message_repository)
        self._chat_message_repository = chat_message_repository
        self._chat_repository = chat_repository

    async def get_message_by_id(self, message_id: int) -> ChatMessage | None:
        return await self._chat_message_repository.get_by_id(message_id)

    async def get_messages_paginated(self, chat_id: int, page: int = 1, limit: int = 50) -> tuple[list[ChatMessage], int]:
        skip = (page - 1) * limit
        items = await self._chat_message_repository.get_messages_paginated(chat_id=chat_id, skip=skip, limit=limit)
        total = await self._chat_message_repository.count_messages(chat_id=chat_id)
        return items, total

    async def create_message(self, chat_id: int, sender_id: int, data: ChatMessageCreate) -> ChatMessage:
        # create через BaseRepository.create ожидает obj_data; добавим chat_id/sender_id
        payload = data.model_dump(exclude_unset=True)
        payload["chat_id"] = chat_id
        payload["sender_id"] = sender_id
        return await self._chat_message_repository.create(payload)

    async def edit_message(self, message_id: int, data: ChatMessageUpdate, current_user_id: int) -> ChatMessage | None:
        msg = await self.get_message_by_id(message_id)
        if not msg or msg.deleted_at is not None:
            return None

        if msg.sender_id != current_user_id:
            raise PermissionError("Only message author can edit message")

        return await self._chat_message_repository.edit_message(message_id, data.text)

    async def delete_message(self, message_id: int, current_user_id: int) -> bool:
        msg = await self.get_message_by_id(message_id)
        if not msg:
            return False

        if msg.sender_id != current_user_id:
            raise PermissionError("Only message author can delete message")

        return await self._chat_message_repository.soft_delete(message_id)