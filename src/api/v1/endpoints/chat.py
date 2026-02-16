from fastapi import APIRouter, Depends, HTTPException, Query

from fastapi import WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse

from src.schema.chat import(
    ChatCreate,
    ChatFull,
    ChatListItem,
    ChatListResponse,
    ChatUpdate,
    ChatMemberListItem,
    ChatMemberListResponse,
    ChatMemberRoleUpdate,
    ChatReadUpdate,
    ChatMessageCreate,
    ChatMessageFull,
    ChatMessageListResponse,
    ChatMessageUpdate,
)

from src.core.container import get_chat_service, get_chat_member_service, get_chat_message_service
from src.core.dependencies import get_current_user, setup_audit
from src.services.chat_service import ChatService, ChatMemberService, ChatMessageService
from src.repository.chat_repository import ChatRepository
from src.repository.chat_repository import ChatMessageRepository
from src.repository.chat_repository import ChatMemberRepository

from src.model.models import User
from src.core.uow import SqlAlchemyUoW
from sqlalchemy.exc import IntegrityError

import asyncio
from collections import defaultdict
from typing import DefaultDict

chat_router = APIRouter(prefix="/chat", tags=["chat"])

async def _ensure_can_read_chat(chat_service: ChatService, chat_id: int, user_id: int) -> None:
    chat = await chat_service.get_chat_by_id(chat_id)
    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found")

    if not chat.is_public:
        is_member = await chat_service._chat_repository.is_member(chat_id=chat_id, user_id=user_id)  # noqa: SLF001
        if not is_member:
            raise HTTPException(status_code=403, detail="You are not a member of this chat")


async def _ensure_can_write_chat(chat_service: ChatService, chat_id: int, user_id: int) -> None:
    chat = await chat_service.get_chat_by_id(chat_id)
    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found")

    if chat.is_public:
        return

    is_member = await chat_service._chat_repository.is_member(chat_id=chat_id, user_id=user_id)  # noqa: SLF001
    if not is_member:
        raise HTTPException(status_code=403, detail="You are not a member of this chat")


html = """
<!DOCTYPE html>
<html>
  <head>
    <title>Websocket Demo</title>
    <!-- Bootstrap CSS -->
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.0.2/dist/css/bootstrap.min.css" rel="stylesheet"
      integrity="sha384-EVSTQN3/azprG1Anm3QDgpJLIm9Nao0Yz1ztcQTwFspd3yD65VohhpuuCOmLASjC"
      crossorigin="anonymous">
  </head>

  <body>
    <div class="container mt-3">
      <h1>FastAPI WebSocket Chat</h1>

      <div class="row g-2 align-items-center mt-2">
        <div class="col-auto">
          <label class="col-form-label">Chat ID</label>
        </div>
        <div class="col-auto">
          <input type="number" class="form-control" id="chatId" value="1" min="1" />
        </div>
        <div class="col-auto">
          <button class="btn btn-outline-secondary" type="button" onclick="joinChat()">Join</button>
        </div>
      </div>

      <div class="mt-2">
        <small class="text-muted">
          Status: <span id="status">disconnected</span>
        </small>
      </div>

      <hr />

      <form action="" onsubmit="sendMessage(event)">
        <input type="text" class="form-control" id="messageText" autocomplete="off" placeholder="Type a message..." />
        <button class="btn btn-outline-primary mt-2">Send</button>
      </form>

      <ul id="messages" class="mt-4"></ul>
    </div>

    <script>
      // ---- UI helpers ----
      function setStatus(text) {
        document.querySelector("#status").textContent = text;
      }

      function logLine(text, cls) {
        const messages = document.getElementById("messages");
        const li = document.createElement("li");
        if (cls) li.className = cls;
        li.appendChild(document.createTextNode(text));
        messages.appendChild(li);
      }

      function safeJsonParse(text) {
        try { return JSON.parse(text); } catch (e) { return null; }
      }

      // ---- config ----
      // ВАЖНО: адрес WS должен совпадать с твоим backend endpoint: @chat_router.websocket("/ws")
      const wsUrl = `ws://${location.host}/v1/chat/ws`;

      // sender_id для теста (пока без auth в WS)
      const senderId = 1;

      let currentChatId = Number(document.getElementById("chatId").value || 1);

      // ---- WS ----
      const ws = new WebSocket(wsUrl);

      ws.onopen = function () {
        setStatus("connected");
        logLine("WS connected", "text-success");

        // auto-join after connect
        joinChat();
      };

      ws.onclose = function () {
        setStatus("disconnected");
        logLine("WS disconnected", "text-danger");
      };

      ws.onerror = function () {
        logLine("WS error", "text-danger");
      };

      ws.onmessage = function (event) {
        const data = safeJsonParse(event.data);
        if (!data) {
          logLine(event.data);
          return;
        }

        const type = data.type;

        if (type === "chat.joined") {
          logLine(`Joined chat ${data.chat_id}`, "text-muted");
          return;
        }

        if (type === "message.ack") {
          logLine(`ACK: client_id=${data.client_id} -> message_id=${data.message_id}`, "text-muted");
          return;
        }

        if (type === "message.new") {
          const m = data.message;
          logLine(`#${m.id} [sender:${m.sender_id}] ${m.text}`);
          return;
        }

        if (type === "error") {
          logLine(`ERROR: ${data.code || "unknown"}`, "text-danger");
          return;
        }

        logLine(`Unknown event: ${JSON.stringify(data)}`, "text-warning");
      };

      // ---- actions ----
      function joinChat() {
        currentChatId = Number(document.getElementById("chatId").value || 1);

        if (ws.readyState !== WebSocket.OPEN) {
          logLine("WS not open yet", "text-warning");
          return;
        }

        ws.send(JSON.stringify({
          type: "chat.join",
          chat_id: currentChatId
        }));
      }

      function sendMessage(event) {
        event.preventDefault();

        const input = document.getElementById("messageText");
        const text = (input.value || "").trim();
        if (!text) return;

        if (ws.readyState !== WebSocket.OPEN) {
          logLine("WS not open", "text-warning");
          return;
        }

        const clientId = (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + "-" + Math.random());

        ws.send(JSON.stringify({
          type: "message.send",
          chat_id: currentChatId,
          client_id: clientId,
          text: text,
          sender_id: senderId
        }));

        input.value = "";
      }
    </script>
  </body>
</html>
"""

class ConnectionManager:
    def __init__(self):
        # chat_id -> list[WebSocket]
        self.active_connections: dict[int, list[WebSocket]] = defaultdict(list)

    async def connect(self, websocket: WebSocket):
        await websocket.accept()

    def join(self, chat_id: int, websocket: WebSocket):
        if websocket not in self.active_connections[chat_id]:
            self.active_connections[chat_id].append(websocket)

    def disconnect(self, websocket: WebSocket):
        # удалить сокет из всех чатов
        for chat_id in list(self.active_connections.keys()):
            conns = self.active_connections[chat_id]
            if websocket in conns:
                conns.remove(websocket)
            if not conns:
                del self.active_connections[chat_id]

    async def send_personal_json(self, payload: dict, websocket: WebSocket):
        await websocket.send_json(payload)

    async def broadcast_json(self, chat_id: int, payload: dict):
        for connection in list(self.active_connections.get(chat_id, [])):
            try:
                await connection.send_json(payload)
            except Exception:
                # если клиент умер — подчистим
                self.disconnect(connection)


manager = ConnectionManager()

@chat_router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)

    try:
        while True:
            msg = await websocket.receive_json()
            msg_type = msg.get("type")

            if msg_type == "chat.join":
                chat_id = int(msg["chat_id"])
                manager.join(chat_id, websocket)
                await manager.send_personal_json({"type": "chat.joined", "chat_id": chat_id}, websocket)
                continue

            if msg_type == "message.send":
                chat_id = int(msg["chat_id"])
                text = (msg.get("text") or "").strip()
                client_id = msg.get("client_id")
                reply_to_id = msg.get("reply_to_id")

                # для тестов возьмём sender_id из payload или поставим 1
                sender_id = int(msg.get("sender_id") or 1)

                if not text:
                    await manager.send_personal_json({"type": "error", "code": "empty_text"}, websocket)
                    continue

                async with SqlAlchemyUoW() as uow:
                    chat_repo = ChatRepository(uow)
                    msg_repo = ChatMessageRepository(uow)

                    chat = await chat_repo.get_by_id(chat_id)
                    if not chat:
                        await manager.send_personal_json({"type": "error", "code": "chat_not_found"}, websocket)
                        continue

                    created = await msg_repo.create(
                        {
                            "chat_id": chat_id,
                            "sender_id": sender_id,
                            "client_id": client_id,
                            "text": text,
                            "reply_to_id": reply_to_id,
                        }
                    )

                    # КЛЮЧЕВО: commit, иначе часто "не сохраняется"
                    await uow.session.commit()
                    await uow.session.refresh(created)

                # ack отправителю
                if client_id:
                    await manager.send_personal_json(
                        {"type": "message.ack", "chat_id": chat_id, "client_id": client_id, "message_id": created.id},
                        websocket,
                    )

                # broadcast всем, кто в этом chat_id
                await manager.broadcast_json(
                    chat_id,
                    {
                        "type": "message.new",
                        "chat_id": chat_id,
                        "message": {
                            "id": created.id,
                            "chat_id": created.chat_id,
                            "sender_id": created.sender_id,
                            "client_id": created.client_id,
                            "text": created.text,
                            "created_at": created.created_at.isoformat(),
                        },
                    },
                )
                continue

            await manager.send_personal_json({"type": "error", "code": "unknown_type"}, websocket)

    except WebSocketDisconnect:
        manager.disconnect(websocket)



@chat_router.get("/", include_in_schema=False)
async def demo_page():
    return HTMLResponse(html)



@chat_router.get("/{chat_id}", response_model=ChatFull)
async def fetch_chat(
    chat_id: int,
    chat_service: ChatService = Depends(get_chat_service),
    _current_user: User = Depends(get_current_user),
) -> ChatFull:
    """Получить чат по ID"""
    chat = await chat_service.get_chat_by_id(chat_id)
    if not chat:
        raise HTTPException(status_code=404, detail="There is no chat with that id!")

    return ChatFull.model_validate(chat)


@chat_router.get("/", response_model=ChatListResponse)
async def fetch_chats(
    page: int = Query(1, ge=1, description="Номер страницы"),
    limit: int = Query(10, ge=1, le=100, description="Количество чатов на странице"),
    # Если захочешь фильтровать: public_only / project_id — добавишь параметрами
    is_public: bool | None = Query(None, description="Фильтр: только публичные/приватные"),
    chat_service: ChatService = Depends(get_chat_service),
    _current_user: User = Depends(get_current_user),
) -> ChatListResponse:
    """Получить список чатов с пагинацией"""
    chats, total = await chat_service.get_chats_paginated(page=page, limit=limit, is_public=is_public)
    chats_list = [ChatListItem.model_validate(chat) for chat in chats]

    total_pages = (total + limit - 1) // limit if total > 0 else 0

    return ChatListResponse(
        items=chats_list,
        total=total,
        page=page,
        limit=limit,
        total_pages=total_pages,
    )


@chat_router.post("/", response_model=ChatFull)
async def create_chat(
    chat_data: ChatCreate,
    chat_service: ChatService = Depends(get_chat_service),
    current_user: User = Depends(get_current_user),
    _audit=Depends(setup_audit),
) -> ChatFull:
    """Создать новый чат"""
    chat = await chat_service.create_chat(chat_data, current_user.id)
    return ChatFull.model_validate(chat)


@chat_router.put("/{chat_id}", response_model=ChatFull)
async def update_chat(
    chat_id: int,
    chat_data: ChatUpdate = Depends(ChatUpdate),
    chat_service: ChatService = Depends(get_chat_service),
    current_user: User = Depends(get_current_user),
    _audit=Depends(setup_audit),
) -> ChatFull:
    """Обновить чат (только владелец/админ может обновлять)"""

    def _get_chat_or_raise_not_found() -> None:
        if not chat:
            raise HTTPException(status_code=404, detail="Chat not found")

    try:
        chat = await chat_service.update_chat(chat_id, chat_data, current_user.id)
        _get_chat_or_raise_not_found()
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to update chat: {e!s}") from e
    else:
        return ChatFull.model_validate(chat)


@chat_router.delete("/{chat_id}")
async def delete_chat(
    chat_id: int,
    chat_service: ChatService = Depends(get_chat_service),
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    """Удалить чат (только владелец/админ может удалять)"""

    def _check_success_or_raise_not_found() -> None:
        if not success:
            raise HTTPException(status_code=404, detail="Chat not found")

    try:
        success = await chat_service.delete_chat(chat_id, current_user.id)
        _check_success_or_raise_not_found()
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    else:
        return {"message": "Chat deleted successfully"}


@chat_router.get("/{chat_id}/members", response_model=ChatMemberListResponse)
async def fetch_chat_members(
    chat_id: int,
    page: int = Query(1, ge=1, description="Номер страницы"),
    limit: int = Query(50, ge=1, le=200, description="Количество участников на странице"),
    chat_service: ChatService = Depends(get_chat_service),
    chat_member_service: ChatMemberService = Depends(get_chat_member_service),
    current_user: User = Depends(get_current_user),
) -> ChatMemberListResponse:
    """Получить участников чата (с пагинацией)"""
    chat = await chat_service.get_chat_by_id(chat_id)
    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found")

    # Разрешаем смотреть участников, если:
    # - чат публичный
    # - или текущий пользователь состоит в чате
    if not chat.is_public:
        is_member = await chat_service._chat_repository.is_member(chat_id=chat_id, user_id=current_user.id)  # noqa: SLF001
        if not is_member:
            raise HTTPException(status_code=403, detail="You are not a member of this chat")

    members, total = await chat_member_service.get_members_paginated(chat_id=chat_id, page=page, limit=limit)
    items = [ChatMemberListItem.model_validate(m) for m in members]
    total_pages = (total + limit - 1) // limit if total > 0 else 0

    return ChatMemberListResponse(items=items, total=total, page=page, limit=limit, total_pages=total_pages)


@chat_router.post("/{chat_id}/members", response_model=ChatMemberListItem)
async def join_chat(
    chat_id: int,
    chat_service: ChatService = Depends(get_chat_service),
    chat_member_service: ChatMemberService = Depends(get_chat_member_service),
    current_user: User = Depends(get_current_user),
    _audit=Depends(setup_audit),
) -> ChatMemberListItem:
    """Вступить в чат"""
    chat = await chat_service.get_chat_by_id(chat_id)
    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found")

    if not chat.is_public:
        raise HTTPException(status_code=403, detail="This chat is private")

    member = await chat_member_service.join_chat(chat, current_user.id)
    return ChatMemberListItem.model_validate(member)


@chat_router.delete("/{chat_id}/members/me")
async def leave_chat(
    chat_id: int,
    chat_member_service: ChatMemberService = Depends(get_chat_member_service),
    current_user: User = Depends(get_current_user),
    _audit=Depends(setup_audit),
) -> dict[str, str]:
    """Выйти из чата"""
    success = await chat_member_service.leave_chat(chat_id=chat_id, user_id=current_user.id)
    if not success:
        raise HTTPException(status_code=404, detail="Membership not found")

    return {"message": "Left chat successfully"}


@chat_router.patch("/{chat_id}/members/{user_id}", response_model=ChatMemberListItem)
async def update_chat_member_role(
    chat_id: int,
    user_id: int,
    payload: ChatMemberRoleUpdate,
    chat_member_service: ChatMemberService = Depends(get_chat_member_service),
    current_user: User = Depends(get_current_user),
    _audit=Depends(setup_audit),
) -> ChatMemberListItem:
    """Обновить роль участника (только owner/admin)"""
    try:
        member = await chat_member_service.update_member_role(
            chat_id=chat_id,
            target_user_id=user_id,
            new_role=payload.role,
            current_user_id=current_user.id,
        )
        if not member:
            raise HTTPException(status_code=404, detail="Member not found")
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to update member role: {e!s}") from e
    else:
        return ChatMemberListItem.model_validate(member)


@chat_router.post("/{chat_id}/read", response_model=ChatMemberListItem)
async def set_last_read(
    chat_id: int,
    payload: ChatReadUpdate,
    chat_member_service: ChatMemberService = Depends(get_chat_member_service),
    current_user: User = Depends(get_current_user),
) -> ChatMemberListItem:
    """Обновить last_read_message_id для текущего пользователя"""
    try:
        member = await chat_member_service.set_last_read(
            chat_id=chat_id,
            current_user_id=current_user.id,
            last_read_message_id=payload.last_read_message_id,
        )
        if not member:
            raise HTTPException(status_code=404, detail="Membership not found")
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to update read state: {e!s}") from e
    else:
        return ChatMemberListItem.model_validate(member)



@chat_router.get("/{chat_id}/messages", response_model=ChatMessageListResponse)
async def fetch_chat_messages(
    chat_id: int,
    page: int = Query(1, ge=1, description="Номер страницы"),
    limit: int = Query(50, ge=1, le=200, description="Количество сообщений на странице"),
    chat_service: ChatService = Depends(get_chat_service),
    chat_message_service: ChatMessageService = Depends(get_chat_message_service),
    current_user: User = Depends(get_current_user),
) -> ChatMessageListResponse:
    """Получить сообщения чата с пагинацией"""
    await _ensure_can_read_chat(chat_service, chat_id, current_user.id)

    messages, total = await chat_message_service.get_messages_paginated(chat_id=chat_id, page=page, limit=limit)

    # Если хочешь подцеплять sender одним запросом (чтобы sender в response был заполнен),
    # проще сделать это на уровне репозитория через select + selectinload.
    # Но для совместимости с текущим сервисом просто валидируем как есть.
    items = [ChatMessageFull.model_validate(m) for m in messages]
    total_pages = (total + limit - 1) // limit if total > 0 else 0

    return ChatMessageListResponse(
        items=items,
        total=total,
        page=page,
        limit=limit,
        total_pages=total_pages,
    )


@chat_router.post("/{chat_id}/messages", response_model=ChatMessageFull)
async def create_chat_message(
    chat_id: int,
    payload: ChatMessageCreate,
    chat_service: ChatService = Depends(get_chat_service),
    chat_message_service: ChatMessageService = Depends(get_chat_message_service),
    current_user: User = Depends(get_current_user),
    _audit=Depends(setup_audit),
) -> ChatMessageFull:
    """Создать сообщение (HTTP fallback, даже если основной транспорт WS)"""
    await _ensure_can_write_chat(chat_service, chat_id, current_user.id)

    msg = await chat_message_service.create_message(chat_id=chat_id, sender_id=current_user.id, data=payload)
    return ChatMessageFull.model_validate(msg)


@chat_router.get("/messages/{message_id}", response_model=ChatMessageFull)
async def fetch_message(
    message_id: int,
    chat_message_service: ChatMessageService = Depends(get_chat_message_service),
    chat_service: ChatService = Depends(get_chat_service),
    current_user: User = Depends(get_current_user),
) -> ChatMessageFull:
    """Получить сообщение по ID"""
    msg = await chat_message_service.get_message_by_id(message_id)
    if not msg or msg.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Message not found")

    await _ensure_can_read_chat(chat_service, msg.chat_id, current_user.id)
    return ChatMessageFull.model_validate(msg)


@chat_router.patch("/messages/{message_id}", response_model=ChatMessageFull)
async def update_message(
    message_id: int,
    payload: ChatMessageUpdate,
    chat_message_service: ChatMessageService = Depends(get_chat_message_service),
    chat_service: ChatService = Depends(get_chat_service),
    current_user: User = Depends(get_current_user),
    _audit=Depends(setup_audit),
) -> ChatMessageFull:
    """Редактировать сообщение (только автор)"""
    msg = await chat_message_service.get_message_by_id(message_id)
    if not msg or msg.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Message not found")

    await _ensure_can_read_chat(chat_service, msg.chat_id, current_user.id)

    try:
        updated = await chat_message_service.edit_message(message_id, payload, current_user.id)
        if not updated:
            raise HTTPException(status_code=404, detail="Message not found")
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to update message: {e!s}") from e
    else:
        return ChatMessageFull.model_validate(updated)


@chat_router.delete("/messages/{message_id}")
async def delete_message(
    message_id: int,
    chat_message_service: ChatMessageService = Depends(get_chat_message_service),
    chat_service: ChatService = Depends(get_chat_service),
    current_user: User = Depends(get_current_user),
    _audit=Depends(setup_audit),
) -> dict[str, str]:
    """Удалить сообщение (soft delete, только автор)"""
    msg = await chat_message_service.get_message_by_id(message_id)
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found")

    await _ensure_can_read_chat(chat_service, msg.chat_id, current_user.id)

    try:
        success = await chat_message_service.delete_message(message_id, current_user.id)
        if not success:
            raise HTTPException(status_code=404, detail="Message not found")
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    else:
        return {"message": "Message deleted successfully"}
