"""Authorize Gmail MCP once and load its OAuth credentials in workers."""

import argparse
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from mcp_connection.config import GMAIL_TOKEN_PATH


SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
]


def load_gmail_credentials() -> Credentials:
    try:
        return Credentials.from_authorized_user_file(str(GMAIL_TOKEN_PATH), SCOPES)
    except (OSError, ValueError) as exc:
        raise RuntimeError(
            f"Could not load Gmail credentials at {GMAIL_TOKEN_PATH}. "
            "Run python -m mcp_connection.gmail_auth on your local machine."
        ) from exc


def main() -> None:
    parser = argparse.ArgumentParser(description="Authorize Google Gmail MCP with offline access.")
    parser.add_argument("--web", action="store_true", help="Use a Web application OAuth client.")
    parser.add_argument("--port", type=int, help="Loopback port (default: 8085 for web, automatic for desktop).")
    args = parser.parse_args()
    client_id = os.getenv("GOOGLE_CLIENT_ID")
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET")
    if not client_id or not client_secret:
        parser.error("Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET for your AI-agent OAuth client.")

    client_type = "web" if args.web else "installed"
    port = args.port if args.port is not None else (8085 if args.web else 0)
    flow = InstalledAppFlow.from_client_config(
        {
            client_type: {
                "client_id": client_id,
                "client_secret": client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        },
        SCOPES,
        autogenerate_code_verifier=True,
    )
    credentials = flow.run_local_server(port=port, access_type="offline", prompt="consent")
    if not credentials.refresh_token:
        parser.error("Google did not return a refresh token. Check the OAuth client and grant offline access.")

    GMAIL_TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=GMAIL_TOKEN_PATH.parent, delete=False) as file:
        temporary_path = Path(file.name)
        try:
            file.write(credentials.to_json())
            file.close()
            temporary_path.replace(GMAIL_TOKEN_PATH)
        finally:
            temporary_path.unlink(missing_ok=True)
    print(f"Gmail OAuth credentials saved to {GMAIL_TOKEN_PATH}")


if __name__ == "__main__":
    main()
