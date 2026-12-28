"""Deliver an application interrupt to a private Telegram chat."""

import asyncio
import logging
import math
import os
import re

import httpx

from utilities.terminal_progress.input import TIMEOUT_RESPONSE

logger = logging.getLogger(__name__)


class TelegramAPIError(RuntimeError):
    def __init__(self, method: str, status: int | None = None):
        detail = "network request failed" if status is None else f"HTTP {status}"
        super().__init__(f"Telegram {method} failed ({detail}).")
        self.retryable = status is None or status == 429 or status >= 500


class TelegramHumanInput:
    def __init__(self, token: str, chat_id: int):
        self._base_url = f"https://api.telegram.org/bot{token}/"
        self.chat_id = chat_id

    @classmethod
    def from_env(cls):
        token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        if not token and not chat_id:
            return None
        if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
            raise ValueError("Set TELEGRAM_BOT_TOKEN to the bot token from BotFather.")
        if not chat_id.isascii() or not chat_id.isdecimal() or int(chat_id) <= 0:
            raise ValueError("Set TELEGRAM_CHAT_ID to your numeric private chat ID.")
        return cls(token, int(chat_id))

    async def _call(self, client, method, **payload):
        try:
            response = await client.post(method, json=payload)
        except httpx.RequestError:
            # HTTPX exceptions can include the full URL, which contains the bot token.
            raise TelegramAPIError(method) from None
        if not response.is_success:
            raise TelegramAPIError(method, response.status_code)
        try:
            body = response.json()
        except ValueError:
            raise TelegramAPIError(method, 502) from None
        if not body.get("ok"):
            raise TelegramAPIError(method, body.get("error_code", 502))
        return body["result"]

    async def check_chat(self) -> None:
        async with httpx.AsyncClient(base_url=self._base_url, timeout=15) as client:
            chat = await self._call(client, "getChat", chat_id=self.chat_id)
            if chat["type"] != "private":
                raise ValueError("TELEGRAM_CHAT_ID must be a private chat with your bot.")
            webhook = await self._call(client, "getWebhookInfo")
            if webhook["url"]:
                raise ValueError("Use a dedicated Telegram bot without a webhook for the application worker.")

    async def request_reply(self, prompt: str, job_id: int, timeout_seconds: float | None):
        text = f"Job #{job_id} needs your input\n\n{prompt}"
        instructions = "Reply directly to this message with your answer."
        if timeout_seconds is not None:
            instructions += f" You have {math.ceil(timeout_seconds)} seconds."

        async with httpx.AsyncClient(base_url=self._base_url, timeout=15) as client:
            # Keep each message below Telegram's limit, including text with emoji.
            parts = [text[i:i + 1900] for i in range(0, len(text), 1900)]
            message_ids = set()
            for index, part in enumerate(parts):
                payload = {"chat_id": self.chat_id, "text": part}
                if index == len(parts) - 1:
                    payload["text"] += f"\n\n{instructions}"
                    payload["reply_markup"] = {"force_reply": True}
                sent = await self._call(client, "sendMessage", **payload)
                message_ids.add(sent["message_id"])

            offset = 0
            try:
                async with asyncio.timeout(timeout_seconds):
                    while True:
                        try:
                            updates = await self._call(
                                client, "getUpdates", offset=offset, timeout=10,
                                allowed_updates=["message"],
                            )
                        except TelegramAPIError as error:
                            if not error.retryable:
                                raise
                            logger.warning("%s Retrying while waiting for job #%s.", error, job_id)
                            await asyncio.sleep(2)
                            continue
                        for update in updates:
                            offset = update["update_id"] + 1
                            message = update.get("message", {})
                            chat = message.get("chat", {})
                            reply_to = message.get("reply_to_message", {})
                            reply = message.get("text", "")
                            if (
                                chat.get("type") == "private"
                                and chat.get("id") == self.chat_id
                                and message.get("from", {}).get("id") == self.chat_id
                                and reply_to.get("message_id") in message_ids
                                and reply.strip()
                            ):
                                return reply.strip()
            except TimeoutError:
                return dict(TIMEOUT_RESPONSE)
