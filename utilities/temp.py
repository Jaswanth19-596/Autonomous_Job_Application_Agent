import os
import httpx
from dotenv import load_dotenv

load_dotenv()

token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
if not token:
    raise SystemExit("Set TELEGRAM_BOT_TOKEN in .env first.")


def telegram_request(method, **payload):
    try:
        response = httpx.post(
            f"https://api.telegram.org/bot{token}/{method}", json=payload, timeout=15,
        )
        data = response.json()
    except httpx.RequestError:
        raise SystemExit("Could not connect to api.telegram.org.") from None
    except ValueError:
        raise SystemExit(f"Telegram returned an invalid response (HTTP {response.status_code}).") from None

    if not data.get("ok"):
        detail = data.get("description", "Unknown API error").replace(token, "[redacted]")
        raise SystemExit(f"Telegram API error {response.status_code}: {detail}")
    return data["result"]


chat_ids = set()
for update in telegram_request("getUpdates", allowed_updates=["message"], timeout=10):
    chat = update.get("message", {}).get("chat", {})
    if chat.get("type") == "private":
        chat_ids.add(chat["id"])

if not chat_ids:
    bot = telegram_request("getMe")
    raise SystemExit(
        f"No private messages found for @{bot['username']}.\n"
        f"Open https://t.me/{bot['username']}, tap Start, and send a new message.\n"
        "Then run python -m utilities.temp again."
    )

for chat_id in sorted(chat_ids):
    print(chat_id)
