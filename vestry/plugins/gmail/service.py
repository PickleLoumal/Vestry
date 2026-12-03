"""Gmail REST adapter. Standard-library MIME owns composition and decoding."""

import asyncio
import base64
import hashlib
import io
import json
import re
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formataddr, getaddresses
from urllib.parse import quote, urlencode

import httpx
from bs4 import BeautifulSoup

from vestry.infrastructure.credentials import CredentialError

from . import contracts as c
from .errors import GmailError
from .oauth import GmailAuth

ROOT = "https://gmail.googleapis.com/gmail/v1/users/me"
MAX_BYTES = 100 * 1024 * 1024
TEXT_LIMIT = 100_000
SUMMARY_HEADERS = ("Subject", "From", "To", "Cc", "Date", "Reply-To")
SUMMARY_HEADER_NAMES = frozenset(h.lower() for h in SUMMARY_HEADERS)


class AttachmentSelectionError(GmailError):
    """A mailbox lookup completed, but no single attachment was selected."""

    def __init__(self, code: str, message_id: str, available: list[dict]):
        super().__init__(code)
        self.details = {"message_id": message_id, "available_attachments": available}
        if not available:
            self.summary = "This email has no MIME attachments to read."
        elif code == "attachment_not_found":
            self.summary = (
                "The requested attachment is not in this email. "
                "Select an attachment_id or exact filename from available_attachments."
            )
        else:
            self.summary = (
                "This email has multiple matching attachments. "
                "Select an attachment_id from available_attachments."
            )


def decode(value: str) -> bytes:
    try:
        return base64.b64decode(
            value + "=" * (-len(value) % 4), altchars=b"-_", validate=True
        )
    except ValueError:
        raise GmailError("invalid_base64_content") from None


def encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def segment(value: str) -> str:
    if not value or value in {".", ".."}:
        raise GmailError("invalid_gmail_id")
    return quote(value, safe="")


def parts(payload: dict):
    yield payload
    for child in payload.get("parts", []):
        yield from parts(child)


def headers(payload: dict) -> dict[str, str]:
    return {
        header["name"].lower(): header["value"] for header in payload.get("headers", [])
    }


def mime(payload: c.MimePayload) -> EmailMessage:
    message = EmailMessage(policy=policy.SMTP)
    if payload.parts:
        message.set_type(payload.mime_type)
        for child in payload.parts:
            message.attach(mime(child))
    else:
        body = payload.body
        raw = (
            b""
            if body is None
            else decode(body.base64_url_content)
            if body.base64_url_content is not None
            else body.content.encode(payload.charset or "utf-8")
        )
        try:
            main, sub = payload.mime_type.split("/", 1)
            if main == "text":
                message.set_content(
                    raw.decode(payload.charset or "utf-8"),
                    subtype=sub,
                    charset=payload.charset or "utf-8",
                )
            else:
                message.set_content(raw, maintype=main, subtype=sub)
        except (ValueError, LookupError, UnicodeError):
            raise GmailError("invalid_mime_payload") from None
    if payload.filename or payload.content_disposition:
        message.add_header(
            "Content-Disposition",
            payload.content_disposition
            or ("inline" if payload.content_id else "attachment"),
            **({"filename": payload.filename} if payload.filename else {}),
        )
    if payload.content_id:
        message["Content-ID"] = f"<{payload.content_id.strip('<>')}>"
    return message


def text_content(part: dict, encoded: str) -> str:
    content_type = EmailMessage()
    content_type["Content-Type"] = headers(part).get("content-type", part["mimeType"])
    data = decode(encoded)
    try:
        return data.decode(
            content_type.get_content_charset() or "utf-8", errors="replace"
        )
    except LookupError:
        return data.decode("utf-8", errors="replace")


def visible_html_text(content: str) -> str:
    document = BeautifulSoup(content, "html.parser")
    for tag in document.select("head, script, style, template, [hidden]"):
        tag.decompose()
    for tag in document.find_all(
        ["br", "p", "div", "tr", "li", "h1", "h2", "h3", "blockquote"]
    ):
        tag.append("\n")
    for tag in document.find_all(["td", "th"]):
        tag.append(" ")
    return "\n".join(
        " ".join(line.split())
        for line in document.get_text().splitlines()
        if line.strip()
    )


def is_file(part: dict) -> bool:
    return (
        bool(part.get("filename"))
        or headers(part).get("content-disposition", "").split(";", 1)[0].strip().lower()
        == "attachment"
    )


def attachment_parts(payload: dict):
    for part in parts(payload):
        external = part.get("body", {}).get("attachmentId")
        if is_file(part) or (
            external and part.get("mimeType") not in {"text/plain", "text/html"}
        ):
            yield part


def attachment_reference(part: dict) -> c.AttachmentRef:
    body = part.get("body", {})
    return c.AttachmentRef(
        part_id=part.get("partId", ""),
        filename=part.get("filename", ""),
        mime_type=part.get("mimeType", "application/octet-stream"),
        size=body.get("size", 0),
        attachment_id=body.get("attachmentId"),
    )


def message_url(email: str, message_id: str) -> str:
    query = urlencode({"authuser": email})
    return f"https://mail.google.com/mail/u/?{query}#all/{quote(message_id, safe='')}"


def read_part(part: dict) -> c.ReadPart:
    body = part.get("body", {})
    content = None
    binary = body.get("data")
    if part.get("mimeType", "").startswith("text/") and binary is not None:
        content = text_content(part, binary)
        binary = None
    return c.ReadPart(
        part_id=part.get("partId", ""),
        mime_type=part.get("mimeType", "application/octet-stream"),
        filename=part.get("filename", ""),
        headers=part.get("headers", []),
        body=c.ReadBody(
            size=body.get("size", 0),
            attachment_id=body.get("attachmentId"),
            content=content,
            base64_url_content=binary,
        ),
        parts=[read_part(child) for child in part.get("parts", [])],
    )


def classification_to_google(values: list[c.ClassificationLabel]) -> list[dict]:
    return [
        {
            "labelId": value.label_id,
            **(
                {
                    "fields": [
                        {
                            "fieldId": field.field_id,
                            **(
                                {"selection": field.selection}
                                if field.selection is not None
                                else {}
                            ),
                        }
                        for field in value.fields
                    ]
                }
                if value.fields is not None
                else {}
            ),
        }
        for value in values
    ]


def message_metadata(raw: dict, email: str, format: str) -> dict:
    return {
        "id": raw["id"],
        "thread_id": raw.get("threadId", ""),
        "label_ids": raw.get("labelIds", []),
        "snippet": raw.get("snippet", ""),
        "internal_date": raw.get("internalDate"),
        "raw": raw.get("raw"),
        "format": format,
        "history_id": raw.get("historyId"),
        "size_estimate": raw.get("sizeEstimate"),
        "classification_label_values": [
            c.ClassificationLabel(
                label_id=value["labelId"],
                fields=[
                    c.ClassificationField(
                        field_id=field["fieldId"], selection=field.get("selection")
                    )
                    for field in value.get("fields", [])
                ],
            )
            for value in raw.get("classificationLabelValues", [])
        ],
        "url": message_url(email, raw["id"]),
    }


def normalized(raw: dict, email: str, format: str = "full") -> c.Message:
    payload = raw.get("payload")
    return c.Message(
        **message_metadata(raw, email, format),
        payload=read_part(payload) if payload else None,
    )


def label(raw: dict) -> c.Label:
    return c.Label(
        id=raw["id"],
        name=raw["name"],
        type=raw.get("type"),
        messages_total=raw.get("messagesTotal"),
        messages_unread=raw.get("messagesUnread"),
        threads_total=raw.get("threadsTotal"),
        threads_unread=raw.get("threadsUnread"),
    )


class GmailService:
    def __init__(self, auth: GmailAuth, actor: str, session_id: str, workspace):
        self.auth, self.actor, self.session_id, self.workspace = (
            auth,
            actor,
            session_id,
            workspace,
        )
        self.byte_count = 0
        self._client: httpx.AsyncClient

    @property
    def email(self) -> str:
        return self.auth.status(self.actor).get("email") or ""

    async def request(self, method: str, path: str, *, params=None, body=None) -> dict:
        token = await self.auth.access_token(self.actor)
        for attempt in range(2):
            try:
                async with self._client.stream(
                    method,
                    ROOT + path,
                    params=params,
                    json=body,
                    headers={"Authorization": f"Bearer {token}"},
                ) as response:
                    chunks = []
                    async for chunk in response.aiter_bytes():
                        self.byte_count += len(chunk)
                        if self.byte_count > MAX_BYTES:
                            raise GmailError("gmail_result_size_limit")
                        chunks.append(chunk)
                    raw = b"".join(chunks)
            except httpx.HTTPError:
                # Never retry an ambiguous write: Google may already have sent it.
                raise GmailError(
                    "google_unavailable"
                    if method == "GET"
                    else "gmail_write_outcome_unknown"
                ) from None
            if response.status_code == 401 and attempt == 0:
                await self.auth.mark_expired(self.actor, token)
                token = await self.auth.access_token(self.actor)
                continue
            if response.status_code >= 400:
                codes = {
                    401: "reauth_required",
                    403: "gmail_permission_denied",
                    404: "gmail_resource_not_found",
                    429: "gmail_rate_limited",
                    400: "gmail_request_rejected",
                    409: "gmail_conflict",
                }
                raise GmailError(
                    codes.get(
                        response.status_code,
                        "google_unavailable"
                        if method == "GET"
                        else "gmail_write_outcome_unknown",
                    )
                )
            return json.loads(raw) if raw else {}
        raise GmailError("reauth_required")

    async def message(self, message_id: str, format="full", *, summary=False) -> dict:
        params = [("format", format)]
        if summary:
            params.extend(("metadataHeaders", name) for name in SUMMARY_HEADERS)
        return await self.request(
            "GET", f"/messages/{segment(message_id)}", params=params
        )

    async def body_parts(self, message_id: str, part: dict) -> list[c.MessageText]:
        if is_file(part):
            return []
        mime_type = part.get("mimeType", "").lower()
        children = part.get("parts", [])
        if mime_type == "multipart/related" and children:
            # RFC 2387: start names the root; otherwise the first part is the root.
            content_type = EmailMessage()
            content_type["Content-Type"] = headers(part).get("content-type", mime_type)
            start = content_type.get_param("start")
            root = next(
                (
                    p
                    for p in children
                    if start and headers(p).get("content-id") == start
                ),
                children[0],
            )
            return await self.body_parts(message_id, root)
        if mime_type == "multipart/alternative":
            for child in sorted(
                children, key=lambda p: p.get("mimeType") != "text/plain"
            ):
                selected = await self.body_parts(message_id, child)
                if selected:
                    return selected
            return []
        if mime_type.startswith("multipart/"):
            return [
                text
                for child in children
                for text in await self.body_parts(message_id, child)
            ]
        if mime_type not in {"text/plain", "text/html"}:
            return []
        body = part.get("body", {})
        if not body.get("data") and body.get("attachmentId"):
            body = await self.request(
                "GET",
                f"/messages/{segment(message_id)}/attachments/{segment(body['attachmentId'])}",
            )
        text = text_content(part, body["data"]) if body.get("data") else ""
        if mime_type == "text/html":
            text = await asyncio.to_thread(visible_html_text, text)
        if not text.strip():
            return []
        return [
            c.MessageText(
                part_id=part.get("partId", ""), mime_type=mime_type, text=text
            )
        ]

    async def readable(self, raw: dict) -> c.ReadableMessage:
        payload = raw.get("payload", {})
        return c.ReadableMessage(
            **message_metadata(raw, self.email, "readable"),
            headers=[
                h
                for h in payload.get("headers", [])
                if h["name"].lower() in SUMMARY_HEADER_NAMES
            ],
            body=await self.body_parts(raw["id"], payload),
            attachments=[attachment_reference(p) for p in attachment_parts(payload)],
        )

    async def read_message(self, identifier: str, format: str, *, summary=False):
        raw = await self.message(
            identifier, "full" if format == "readable" else format, summary=summary
        )
        return (
            await self.readable(raw)
            if format == "readable"
            else normalized(raw, self.email, format)
        )

    async def search(self, request: c.Search) -> dict:
        params = [("maxResults", str(min(request.max_results, 500)))]
        if request.query:
            params.append(("q", request.query))
        if request.next_page_token:
            params.append(("pageToken", request.next_page_token))
        params.extend(("labelIds", item) for item in request.label_ids or [])
        return await self.request("GET", "/messages", params=params)

    async def thread(self, request: c.ReadThread) -> c.Thread:
        thread_id = request.thread_id
        if request.message_id:
            thread_id = (await self.message(request.message_id, "minimal"))["threadId"]
        raw = await self.request(
            "GET", f"/threads/{segment(thread_id)}", params={"format": "full"}
        )
        messages = sorted(
            raw.get("messages", []), key=lambda item: int(item.get("internalDate", 0))
        )
        return c.Thread(
            id=raw["id"],
            total_messages=len(messages),
            truncated=len(messages) > request.max_messages,
            messages=[
                await self.readable(item) for item in messages[-request.max_messages :]
            ],
        )

    async def attachment(self, request: c.ReadAttachment) -> c.Attachment:
        message = await self.message(request.message_id)
        attachments = list(attachment_parts(message.get("payload", {})))
        matches = [
            part
            for part in attachments
            if (
                part.get("body", {}).get("attachmentId") == request.attachment_id
                if request.attachment_id
                else not request.filename or part.get("filename") == request.filename
            )
        ]
        if len(matches) != 1:
            raise AttachmentSelectionError(
                "attachment_not_found"
                if not matches
                else "attachment_filename_ambiguous",
                request.message_id,
                [attachment_reference(part).model_dump() for part in attachments],
            )
        part = matches[0]
        attachment_id = part.get("body", {}).get("attachmentId")
        body = (
            await self.request(
                "GET",
                f"/messages/{segment(request.message_id)}/attachments/{segment(attachment_id)}",
            )
            if attachment_id
            else part.get("body", {})
        )
        raw = decode(body.get("data", ""))
        if not raw:
            raise GmailError("attachment_empty")
        sha = hashlib.sha256(raw).hexdigest()
        identity = hashlib.sha256(
            f"{self.email}:{request.message_id}:{part.get('partId')}:{sha}".encode()
        ).hexdigest()
        source_id = f"gmail-{identity}"
        filename = part.get("filename") or "attachment"
        safe_name = re.sub(r"[^\w. -]", "_", filename)[:120].lstrip(".") or "attachment"
        relative_path = f"gmail/{identity[:16]}/{safe_name}"
        scope = {"owner_id": self.actor, "session_id": self.session_id}
        existing = await self.workspace.session_data_binding(
            **scope, source_id=source_id
        )
        if existing is None:
            await self.workspace.stage_session_data_file(
                **scope,
                source_id=source_id,
                relative_path=relative_path,
                media_type=part.get("mimeType", "application/octet-stream"),
                handle=io.BytesIO(raw),
                metadata={
                    "filename": filename,
                    "plugin": "gmail",
                    "message_id": request.message_id,
                    "attachment_id": attachment_id,
                    "url": message_url(self.email, message["id"]),
                },
            )
            try:
                await self.workspace.commit_staged_session_data_files(
                    **scope, source_ids=frozenset({source_id})
                )
            except BaseException:
                await self.workspace.discard_staged_session_data_files(
                    **scope, source_ids=frozenset({source_id})
                )
                raise
        preview = (
            raw.decode("utf-8", errors="replace")
            if part.get("mimeType", "").startswith("text/")
            else None
        )
        return c.Attachment(
            message_id=request.message_id,
            attachment_id=attachment_id,
            filename=filename,
            mime_type=part.get("mimeType", "application/octet-stream"),
            size=len(raw),
            source_id=source_id,
            path=f"/data/{relative_path}",
            sha256=sha,
            preview=preview[:TEXT_LIMIT] if preview else None,
            preview_truncated=preview is not None and len(preview) > TEXT_LIMIT,
        )

    async def labels(self) -> list[dict]:
        return (await self.request("GET", "/labels")).get("labels", [])

    async def create_label(self, request: c.CreateLabel) -> dict:
        for item in await self.labels():
            if item["name"] == request.name:
                return item
        return await self.request(
            "POST",
            "/labels",
            body={
                "name": request.name,
                "labelListVisibility": request.label_list_visibility,
                "messageListVisibility": request.message_list_visibility,
            },
        )

    async def label_ids(self, names: list[str] | None, *, create=False) -> list[str]:
        if not names:
            return []
        known = {item["name"]: item["id"] for item in await self.labels()}
        result = []
        for name in names:
            if name not in known:
                if not create:
                    raise GmailError("label_not_found")
                known[name] = (await self.create_label(c.CreateLabel(name=name)))["id"]
            result.append(known[name])
        return result

    async def modify(self, ids: list[str], add: list[str], remove: list[str]):
        if {"SENT", "DRAFT"}.intersection(add + remove):
            raise GmailError("protected_system_label")
        if set(add).intersection(remove):
            raise GmailError("conflicting_label_changes")
        await self.request(
            "POST",
            "/messages/batchModify",
            body={"ids": ids, "addLabelIds": add, "removeLabelIds": remove},
        )

    async def compose(
        self, request: c.Compose | c.UpdateDraft, existing: EmailMessage | None = None
    ) -> dict:
        message = existing if existing is not None else mime(request.payload)
        if existing is not None and request.payload is not None:
            replacement = mime(request.payload)
            for name, value in existing.items():
                if (
                    not name.lower().startswith("content-")
                    and name.lower() != "mime-version"
                ):
                    replacement[name] = value
            message = replacement
        for field, header in (
            ("to", "To"),
            ("cc", "Cc"),
            ("bcc", "Bcc"),
            ("subject", "Subject"),
            ("from_address", "From"),
            ("reply_to", "Reply-To"),
        ):
            value = getattr(request, field)
            if value is None:
                continue
            if "\r" in value or "\n" in value:
                raise GmailError("invalid_message_header")
            if field in {"to", "cc", "bcc"} and value:
                value = ", ".join(
                    formataddr((display, self.email if address == "me" else address))
                    for display, address in getaddresses([value])
                )
            if header in message:
                del message[header]
            if value:
                message[header] = value
        if "From" not in message and existing is None:
            message["From"] = self.email
        thread_id = None
        if request.reply_message_id:
            original = await self.message(request.reply_message_id, "metadata")
            original_headers = headers(original.get("payload", {}))
            message_id = original_headers.get("message-id")
            if not message_id:
                raise GmailError("reply_message_id_missing")
            for name in ("In-Reply-To", "References"):
                if name in message:
                    del message[name]
            message["In-Reply-To"] = message_id
            message["References"] = (
                original_headers.get("references", "") + " " + message_id
            ).strip()
            thread_id = original["threadId"]
        raw = message.as_bytes()
        if len(raw) > 35 * 1024 * 1024:
            raise GmailError("message_too_large")
        return {
            "raw": encode(raw),
            **({"threadId": thread_id} if thread_id else {}),
            **(
                {
                    "classificationLabelValues": classification_to_google(
                        request.classification_label_values
                    )
                }
                if request.classification_label_values is not None
                else {}
            ),
        }

    async def read_messages(
        self, identifiers: list[str], format: str, result: c.Result, *, summary=False
    ):
        # Overlap network reads without issuing the entire mailbox page at once.
        # The result count is unchanged; consume tasks in the requested order.
        slots = asyncio.Semaphore(8)

        async def read(identifier: str):
            async with slots:
                try:
                    return await self.read_message(identifier, format, summary=summary)
                except (GmailError, CredentialError) as exc:
                    return c.Failure(id=identifier, code=exc.code)

        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(read(identifier)) for identifier in identifiers]
        for task in tasks:
            value = task.result()
            if isinstance(value, c.Failure):
                result.errors.append(value)
            else:
                result.messages.append(value)

    async def execute(self, name: str, arguments: dict) -> dict:
        capability = next((item for item in c.CATALOG if item.name == name), None)
        if capability is None:
            raise GmailError("unknown_gmail_tool")
        return await self.execute_prepared(
            name, capability.input.model_validate(arguments)
        )

    async def execute_prepared(self, name: str, request: c.Input) -> dict:
        """Execute the typed request produced by the calling transport."""
        self.byte_count = 0
        async with self.auth.client() as client:
            self._client = client
            return await self._execute(name, request)

    async def _execute(self, name: str, request: c.Input) -> dict:
        result = c.Result(action=name)
        if name == "get_profile":
            raw = await self.request("GET", "/profile")
            result.profile = c.Profile(
                email=raw["emailAddress"],
                messages_total=raw["messagesTotal"],
                threads_total=raw["threadsTotal"],
            )
        elif name in {"search_email_ids", "search_emails"}:
            raw = await self.search(request)
            result.next_page_token = raw.get("nextPageToken")
            result.result_size_estimate = raw.get("resultSizeEstimate")
            if name == "search_email_ids":
                result.messages = [
                    normalized(item, self.email, "minimal")
                    for item in raw.get("messages", [])
                ]
            else:
                await self.read_messages(
                    [item["id"] for item in raw.get("messages", [])],
                    "metadata",
                    result,
                    summary=True,
                )
        elif name == "read_email":
            result.messages = [
                await self.read_message(request.message_id, request.format)
            ]
        elif name == "batch_read_email":
            await self.read_messages(request.message_ids[:100], "readable", result)
        elif name == "read_email_thread":
            result.threads = [await self.thread(request)]
        elif name == "batch_read_email_threads":
            seen = set()
            for identifier in list(
                dict.fromkeys(request.message_ids or request.thread_ids)
            )[:100]:
                try:
                    thread = await self.thread(
                        c.ReadThread(
                            **{
                                "message_id"
                                if request.message_ids
                                else "thread_id": identifier
                            },
                            max_messages=request.max_messages,
                        )
                    )
                    if thread.id not in seen:
                        result.threads.append(thread)
                        seen.add(thread.id)
                except (GmailError, CredentialError) as exc:
                    result.errors.append(c.Failure(id=identifier, code=exc.code))
        elif name == "read_attachment":
            result.attachment = await self.attachment(request)
        elif name == "list_labels":
            for item in await self.labels():
                if request.label_names is None or item["name"] in request.label_names:
                    result.labels.append(
                        label(
                            await self.request("GET", f"/labels/{segment(item['id'])}")
                        )
                    )
        elif name == "create_label":
            result.labels = [label(await self.create_label(request))]
        elif name in {"batch_modify_email", "apply_labels_to_emails"}:
            if name == "apply_labels_to_emails":
                add = await self.label_ids(
                    request.add_label_names, create=request.create_missing_labels
                )
                remove = await self.label_ids(request.remove_label_names)
            else:
                add, remove = request.add_labels or [], request.remove_labels or []
            ids = list(dict.fromkeys(request.message_ids))
            for offset in range(0, len(ids), 1000):
                try:
                    await self.modify(ids[offset : offset + 1000], add, remove)
                    result.affected_ids.extend(ids[offset : offset + 1000])
                except (GmailError, CredentialError) as exc:
                    result.errors.extend(
                        c.Failure(id=identifier, code=exc.code)
                        for identifier in ids[offset:]
                    )
                    break
        elif name == "bulk_label_matching_emails":
            # Collect first: removing INBOX changes queries and invalidates offsets.
            ids, page = [], None
            while True:
                raw = await self.search(
                    c.Search(query=request.query, max_results=100, next_page_token=page)
                )
                ids.extend(item["id"] for item in raw.get("messages", []))
                page = raw.get("nextPageToken")
                if not page:
                    break
            ids = list(dict.fromkeys(ids))
            add = await self.label_ids(
                [request.label_name], create=request.create_label_if_missing
            )
            for offset in range(0, len(ids), 1000):
                chunk = ids[offset : offset + 1000]
                try:
                    await self.modify(chunk, add, ["INBOX"] if request.archive else [])
                    result.affected_ids.extend(chunk)
                except (GmailError, CredentialError) as exc:
                    result.errors.extend(
                        c.Failure(id=identifier, code=exc.code)
                        for identifier in ids[offset:]
                    )
                    break
        elif name in {"archive_emails", "delete_emails"}:
            ids = list(
                dict.fromkeys(
                    filter(
                        None,
                        request.thread_ids
                        if name == "archive_emails"
                        else request.message_ids,
                    )
                )
            )
            if name == "archive_emails" and len(ids) > 100:
                raise GmailError("archive_thread_limit_100")
            for identifier in ids:
                try:
                    if name == "archive_emails":
                        await self.request(
                            "POST",
                            f"/threads/{segment(identifier)}/modify",
                            body={"removeLabelIds": ["INBOX"]},
                        )
                    else:
                        await self.request(
                            "POST", f"/messages/{segment(identifier)}/trash"
                        )
                    result.affected_ids.append(identifier)
                except (GmailError, CredentialError) as exc:
                    result.errors.append(c.Failure(id=identifier, code=exc.code))
        elif name == "list_drafts":
            raw = await self.request(
                "GET",
                "/drafts",
                params={
                    "maxResults": min(request.max_results, 500),
                    **(
                        {"pageToken": request.next_page_token}
                        if request.next_page_token
                        else {}
                    ),
                },
            )
            result.next_page_token = raw.get("nextPageToken")
            result.result_size_estimate = raw.get("resultSizeEstimate")
            for item in raw.get("drafts", []):
                try:
                    draft = await self.request(
                        "GET",
                        f"/drafts/{segment(item['id'])}",
                        params={"format": "metadata"},
                    )
                    result.drafts.append(
                        c.Draft(
                            id=draft["id"],
                            message=normalized(
                                draft["message"], self.email, "metadata"
                            ),
                        )
                    )
                except (GmailError, CredentialError) as exc:
                    result.errors.append(c.Failure(id=item["id"], code=exc.code))
        elif name in {"create_draft", "send_email", "update_draft"}:
            if name == "update_draft":
                old = await self.request(
                    "GET",
                    f"/drafts/{segment(request.draft_id)}",
                    params={"format": "raw"},
                )
                existing = BytesParser(policy=policy.SMTP).parsebytes(
                    decode(old["message"]["raw"])
                )
                message = await self.compose(request, existing)
                if "threadId" not in message and old["message"].get("threadId"):
                    message["threadId"] = old["message"]["threadId"]
                if (
                    request.classification_label_values is None
                    and "classificationLabelValues" in old["message"]
                ):
                    message["classificationLabelValues"] = old["message"][
                        "classificationLabelValues"
                    ]
                raw = await self.request(
                    "PUT",
                    f"/drafts/{segment(request.draft_id)}",
                    body={"message": message},
                )
            else:
                message = await self.compose(request)
                raw = await self.request(
                    "POST",
                    "/messages/send" if name == "send_email" else "/drafts",
                    body=message if name == "send_email" else {"message": message},
                )
            if name == "send_email":
                result.messages = [normalized(raw, self.email, "minimal")]
            else:
                result.drafts = [
                    c.Draft(
                        id=raw["id"],
                        message=normalized(raw["message"], self.email, "minimal"),
                    )
                ]
        elif name == "send_draft":
            result.messages = [
                normalized(
                    await self.request(
                        "POST", "/drafts/send", body={"id": request.draft_id}
                    ),
                    self.email,
                    "minimal",
                )
            ]
        elif name == "forward_emails":
            ids = list(dict.fromkeys(filter(None, request.message_ids)))
            if len(ids) > 10:
                raise GmailError("forward_message_limit_10")
            for identifier in ids:
                try:
                    raw = await self.message(identifier, "raw")
                    original = BytesParser(policy=policy.SMTP).parsebytes(
                        decode(raw["raw"])
                    )
                    introduction = request.payload or c.MimePayload(
                        body=c.MimeBody(content="")
                    )
                    composed = await self.compose(
                        c.Send(
                            to=request.to,
                            cc=request.cc,
                            bcc=request.bcc,
                            subject="Fwd: " + str(original.get("Subject", "")),
                            payload=introduction,
                        )
                    )
                    message = BytesParser(policy=policy.SMTP).parsebytes(
                        decode(composed["raw"])
                    )
                    message.add_attachment(original, filename="forwarded.eml")
                    sent = await self.request(
                        "POST",
                        "/messages/send",
                        body={"raw": encode(message.as_bytes())},
                    )
                    result.messages.append(normalized(sent, self.email, "minimal"))
                    result.affected_ids.append(identifier)
                except (GmailError, CredentialError) as exc:
                    result.errors.append(c.Failure(id=identifier, code=exc.code))
        result.partial = bool(result.errors) or any(
            thread.truncated for thread in result.threads
        )
        output = result.model_dump(mode="json", exclude_none=True)
        fields = getattr(request, "response_fields", None)
        if fields is not None:
            collection = (
                "drafts" if name in {"create_draft", "update_draft"} else "messages"
            )
            output[collection] = [
                {key: value for key, value in item.items() if key in fields}
                for item in output[collection]
            ]
        if (
            name in {"batch_read_email", "batch_read_email_threads"}
            and len(json.dumps(output).encode()) > MAX_BYTES
        ):
            raise GmailError("gmail_result_size_limit")
        return output
