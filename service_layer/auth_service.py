"""Fill and submit credential forms through the existing Chrome MCP session."""

import asyncio
import json
import os


_ACTION_DELAY_SECONDS = 2


_CLEAR_CREDENTIAL_FIELDS = """(credentials) => {
    const documents = [document];
    for (const doc of documents) {
        for (const frame of doc.querySelectorAll('iframe, frame')) {
            if (frame.contentDocument) documents.push(frame.contentDocument);
        }
        for (const input of doc.querySelectorAll('input')) {
            const matches = input.type === 'password'
                ? credentials.passwords.includes(input.value)
                : ['text', 'email', 'tel'].includes(input.type) && credentials.usernames.includes(input.value);
            if (matches) input.value = '';
        }
    }
    return true;
}"""


class AuthService:
    def __init__(self, chrome_mcp):
        self._chrome_mcp = chrome_mcp

    async def login(self, page_id, username_field, password_field, submit_button):
        return await self._submit(page_id, username_field, password_field, submit_button)

    async def signup(
        self, page_id, username_field, password_field, submit_button,
        confirm_password_field=None, confirm_username_field=None,
    ):
        return await self._submit(
            page_id, username_field, password_field, submit_button,
            confirm_password_field=confirm_password_field, confirm_username_field=confirm_username_field,
        )

    async def _submit(
        self, page_id, username_field, password_field, submit_button,
        *, confirm_password_field=None, confirm_username_field=None,
    ):
        fields = [
            {"uid": uid, "value": os.getenv(env_key)}
            for uid, env_key in (
                (username_field, "JOB_AGENT_AUTH_USERNAME"),
                (confirm_username_field, "JOB_AGENT_AUTH_USERNAME"),
                (password_field, "JOB_AGENT_AUTH_PASSWORD"),
                (confirm_password_field, "JOB_AGENT_AUTH_PASSWORD"),
            )
            if uid
        ]
        if not fields:
            return "credential_fields_missing"
        if any(not field["value"] for field in fields):
            return "credentials_missing"

        session = self._chrome_mcp.chrome_mcp_session
        if session is None:
            return "browser_unavailable"

        status = "browser_error"
        try:
            # Call MCP directly to keep credential values out of LangChain tool traces.
            filled = await session.call_tool("fill_form", arguments={
                "pageId": page_id,
                "elements": fields,
                "includeSnapshot": False,
            })
            if not filled.isError:
                await asyncio.sleep(_ACTION_DELAY_SECONDS)
                clicked = await session.call_tool("click", arguments={
                    "pageId": page_id,
                    "uid": submit_button,
                    "includeSnapshot": False,
                })
                if not clicked.isError:
                    status = "form_submitted"
                    await asyncio.sleep(_ACTION_DELAY_SECONDS)
        except Exception:
            # An error can occur after only some fields have been filled.
            pass
        finally:
            cleared = await self._clear_credentials(
                session, page_id,
                [field["value"] for field in fields if field["uid"] in (username_field, confirm_username_field)],
                [field["value"] for field in fields if field["uid"] in (password_field, confirm_password_field)],
            )
        return status if cleared else "credential_cleanup_failed"

    async def _clear_credentials(self, session, page_id, usernames, passwords):
        credentials = json.dumps({"usernames": usernames, "passwords": passwords})
        try:
            # Match values in the current DOM since navigation can invalidate the original UIDs.
            result = await session.call_tool("evaluate_script", arguments={
                "pageId": page_id,
                "function": f"() => ({_CLEAR_CREDENTIAL_FIELDS})({credentials})",
                "waitForStableDom": False,
            })
        except Exception:
            return False
        return not result.isError
