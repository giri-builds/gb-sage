"""Gmail client + a fake for tests.

Real client uses the official google-api-python-client with read-only scope.
Token is cached at `secrets/token.json` after first OAuth flow.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Iterable, Protocol

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


@dataclass
class GmailMessage:
    id: str
    sender: str
    subject: str
    received_at: datetime
    html_body: str
    text_body: str


class GmailClient(Protocol):
    def list_messages(self, query: str, max_messages: int) -> list[GmailMessage]: ...


def _decode_b64(data: str) -> str:
    return base64.urlsafe_b64decode(data.encode("ascii") + b"==").decode("utf-8", errors="replace")


def _walk_parts(payload: dict) -> Iterable[dict]:
    yield payload
    for part in payload.get("parts", []) or []:
        yield from _walk_parts(part)


def _extract_bodies(payload: dict) -> tuple[str, str]:
    html = ""
    text = ""
    for part in _walk_parts(payload):
        mime = part.get("mimeType", "")
        body = part.get("body", {}) or {}
        data = body.get("data", "")
        if not data:
            continue
        if mime == "text/html" and not html:
            html = _decode_b64(data)
        elif mime == "text/plain" and not text:
            text = _decode_b64(data)
    return html, text


def _header(headers: list[dict], name: str) -> str:
    name_lower = name.lower()
    for h in headers:
        if h.get("name", "").lower() == name_lower:
            return h.get("value", "")
    return ""


def authenticate(credentials_path: Path, token_path: Path):
    """Run OAuth flow if needed; return Credentials. Imports kept local so the
    rest of the package doesn't pull in google libs unless used."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not credentials_path.exists():
                raise FileNotFoundError(
                    f"OAuth credentials not found at {credentials_path}. "
                    "Create a Desktop OAuth client in Google Cloud Console "
                    "and save the JSON there."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), SCOPES)
            creds = flow.run_local_server(port=0)
        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(creds.to_json())
    return creds


class RealGmailClient:
    def __init__(self, credentials_path: Path, token_path: Path):
        self.credentials_path = credentials_path
        self.token_path = token_path
        self._service = None

    def _service_lazy(self):
        if self._service is None:
            from googleapiclient.discovery import build

            creds = authenticate(self.credentials_path, self.token_path)
            self._service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        return self._service

    def list_messages(self, query: str, max_messages: int) -> list[GmailMessage]:
        service = self._service_lazy()
        ids: list[str] = []
        page_token = None
        while len(ids) < max_messages:
            req = service.users().messages().list(
                userId="me",
                q=query,
                maxResults=min(100, max_messages - len(ids)),
                pageToken=page_token,
            )
            resp = req.execute()
            ids.extend(m["id"] for m in resp.get("messages", []) or [])
            page_token = resp.get("nextPageToken")
            if not page_token:
                break

        out: list[GmailMessage] = []
        for mid in ids[:max_messages]:
            full = service.users().messages().get(userId="me", id=mid, format="full").execute()
            payload = full.get("payload", {}) or {}
            headers = payload.get("headers", []) or []
            html, text = _extract_bodies(payload)
            received = parsedate_to_datetime(_header(headers, "Date") or "") or datetime.now(timezone.utc)
            if received.tzinfo is None:
                received = received.replace(tzinfo=timezone.utc)
            out.append(
                GmailMessage(
                    id=mid,
                    sender=_header(headers, "From"),
                    subject=_header(headers, "Subject"),
                    received_at=received,
                    html_body=html,
                    text_body=text,
                )
            )
        return out


class FakeGmailClient:
    """Test fake. Returns whatever messages were passed to the constructor,
    truncated to `max_messages`."""

    def __init__(self, messages: list[GmailMessage]) -> None:
        self._messages = messages
        self.last_query: str | None = None

    def list_messages(self, query: str, max_messages: int) -> list[GmailMessage]:
        self.last_query = query
        return list(self._messages[:max_messages])
