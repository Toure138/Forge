"""Read approved mail with the current person's grant (spec 023, P7)."""

from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import partial
from typing import Literal
from uuid import UUID

from app.agents.blocks.write import AccessLost
from app.auth.dependencies import Principal
from app.core.authz import OrgContext, permissions_now
from app.core.clock import Clock
from app.core.mail_refs import MailRefs
from app.db.context import RequestDb
from app.drive.client import DriveError
from app.drive.gmail import GmailClient, GmailResult
from app.drive.mail_text import MAILBOX, MAX_MAIL_CHARACTERS, mail_text
from app.drive.tokens import ConnectionGone, ReconnectRequired
from app.schemas.mail import ApprovalEmail
from app.services import mail_connections, organizations
from app.services.document_access import Listing
from app.services.drive_access import CheckBounds
from app.services.mail_connections import MailConnections
from app.services.search import DocumentText, ListedDocument, Passage

MailReason = Literal["mail_disabled", "mail_not_authorized", "mail_unreachable"]


class MailUnavailable(Exception):
    def __init__(self, reason: MailReason) -> None:
        super().__init__(reason)
        self.reason = reason


class MailSearchFailed(Exception):
    """The search had no usable answer and may be tried again."""


async def mail_level_now(db: RequestDb, ctx: OrgContext) -> Literal["standard", "confidential"]:
    await organizations.require_open(db)  # spec 030
    if "workflows:use" not in await permissions_now(db, ctx.organization_id, ctx.principal.user_id):
        raise AccessLost
    level = await organizations.mail_access_now(db)
    if level == "off":
        raise MailUnavailable("mail_disabled")
    if mail_connections.status_of(await mail_connections.read_mine(db)) != "active":
        raise MailUnavailable("mail_not_authorized")
    return level


@dataclass(frozen=True)
class FoundEmail:
    email_id: UUID
    ref: str = field(repr=False)
    characters: int = MAX_MAIL_CHARACTERS


@dataclass(frozen=True)
class MailCitation:
    chunk_id: UUID
    email_id: UUID
    ref: str = field(repr=False)


class MailAccess:
    def __init__(
        self,
        principal: Principal,
        run_id: UUID,
        emails: Sequence[FoundEmail],
        grants: MailConnections,
        gmail: GmailClient,
        keys: MailRefs | None,
        clock: Clock,
    ) -> None:
        self._principal = principal
        self._run_id = run_id
        self._emails = {email.email_id: email for email in emails}
        self._grants = grants
        self._gmail = gmail
        self._keys = keys
        self._clock = clock
        self._texts: dict[UUID, DocumentText | None] = {}

    def _open(self, email_id: UUID) -> str | None:
        email = self._emails.get(email_id)
        if email is None or self._keys is None:
            return None
        gmail_id = self._keys.open_ref(self._principal.user_id, self._run_id, email.ref)
        if gmail_id is None or self._keys.email_id(self._run_id, gmail_id) != email_id:
            return None
        return gmail_id

    async def _request[T](
        self, request: Callable[[str], Awaitable[GmailResult[T]]]
    ) -> GmailResult[T]:
        if self._keys is None or not self._grants.available:
            raise MailUnavailable("mail_not_authorized")
        connection = await self._grants.current(self._principal)
        if connection is None or connection.status != "connected":
            raise MailUnavailable("mail_not_authorized")
        user_id = self._principal.user_id
        try:
            refresh = await self._grants.refresh_token(self._principal, connection)
            token = await self._grants.tokens.get(user_id, connection.connection_id, refresh)
            result = await request(token)
            if result.token_refused:
                self._grants.tokens.forget(user_id, refused=token)
                token = await self._grants.tokens.get(user_id, connection.connection_id, refresh)
                result = await request(token)
            if result.outcome != "refused":
                return result
        except ConnectionGone:
            raise MailUnavailable("mail_not_authorized") from None
        except ReconnectRequired:
            pass
        except DriveError:
            return GmailResult("unreachable")
        self._grants.tokens.forget(user_id)
        await self._grants.to_be_renewed(self._principal, connection)
        raise MailUnavailable("mail_not_authorized")

    async def _twice[T](
        self, request: Callable[[str], Awaitable[GmailResult[T]]]
    ) -> GmailResult[T]:
        result = await self._request(request)
        return await self._request(request) if result.outcome == "unreachable" else result

    async def search(self, words: str, since: datetime, limit: int) -> tuple[FoundEmail, ...]:
        if self._keys is None:
            raise MailUnavailable("mail_not_authorized")
        result = await self._request(lambda token: self._gmail.search(token, words, since, limit))
        if result.value is None:
            raise MailSearchFailed()
        return tuple(
            FoundEmail(
                self._keys.email_id(self._run_id, metadata.gmail_id),
                self._keys.seal_ref(self._principal.user_id, self._run_id, metadata.gmail_id),
            )
            for metadata in result.value
        )

    async def _read(self, document_id: UUID) -> DocumentText | None:
        if self._keys is None:
            raise MailUnavailable("mail_not_authorized")
        gmail_id = self._open(document_id)
        if gmail_id is None:
            return None
        if document_id not in self._texts:
            result = await self._twice(lambda token: self._gmail.message(token, gmail_id))
            self._texts[document_id] = (
                mail_text(result.value, document_id) if result.value is not None else None
            )
        return self._texts[document_id]

    async def read(
        self, document_id: UUID, *, max_characters: int, near: Sequence[float] | None = None
    ) -> DocumentText | None:
        text = await self._read(document_id)
        if text is None:
            return None
        passages = []
        remaining = max_characters
        for passage in text.passages:
            if len(passage.text) > remaining:
                break
            passages.append(passage)
            remaining -= len(passage.text)
        return replace(text, passages=passages) if passages else None

    async def passages(
        self, chunk_ids: Sequence[UUID], *, bounds: CheckBounds | None = None
    ) -> list[Passage]:
        wanted = set(chunk_ids)
        found = {
            p.chunk_id: p
            for text in self._texts.values()
            if text is not None
            for p in text.passages
            if p.chunk_id in wanted
        }
        for email_id in self._emails:
            if wanted <= found.keys():
                break
            if email_id in self._texts:
                continue
            text = await self._read(email_id)
            if text is not None:
                found.update((p.chunk_id, p) for p in text.passages if p.chunk_id in wanted)
        return [found[chunk_id] for chunk_id in chunk_ids if chunk_id in found]

    async def still_citable(
        self, chunk_ids: Sequence[UUID], *, bounds: CheckBounds | None = None
    ) -> set[UUID]:
        return {p.chunk_id for p in await self.passages(chunk_ids, bounds=bounds)}

    async def approval_emails(self, email_ids: Collection[UUID]) -> list[ApprovalEmail]:
        if self._keys is None:
            raise MailUnavailable("mail_not_authorized")
        emails = []
        for email_id in self._emails:
            if email_id not in email_ids:
                continue
            gmail_id = self._open(email_id)
            if gmail_id is None:
                continue
            result = await self._twice(partial(self._gmail.metadata, gmail_id=gmail_id))
            if result.value is not None:
                metadata = result.value
                emails.append(
                    ApprovalEmail(
                        email_id=email_id,
                        sender=metadata.sender,
                        subject=metadata.subject,
                        date=metadata.date,
                    )
                )
        return emails

    async def list_documents(
        self,
        document_ids: Collection[UUID] | None = None,
        *,
        added_since: datetime | None = None,
        limit: int | None = None,
    ) -> Listing:
        if self._keys is None:
            raise MailUnavailable("mail_not_authorized")
        documents = []
        for email_id, email in self._emails.items():
            if document_ids is not None and email_id not in document_ids:
                continue
            gmail_id = self._open(email_id)
            if gmail_id is None:
                continue
            result = await self._twice(partial(self._gmail.metadata, gmail_id=gmail_id))
            metadata = result.value
            if metadata is not None and (added_since is None or metadata.date >= added_since):
                name = metadata.subject or "(sans objet)"
                documents.append(ListedDocument(email_id, MAILBOX, name, email.characters))
        return Listing(documents[:limit], limit is not None and len(documents) > limit)
