"""Knowledge bases of the active organization (spec 004, plan « Contrat API »).

GET    /knowledge-bases          -> my bases (`knowledge_bases:use`)
POST   /knowledge-bases          -> create one; I become its sole base Owner (`knowledge_bases:use`)
GET    /knowledge-bases/administration -> every base, metadata only (`knowledge_bases:administer`)
GET    /knowledge-bases/{kb_id}  -> the base, with my permissions in it (`kb:read`)
PATCH  /knowledge-bases/{kb_id}  -> rename it (`kb:manage`)
PUT    /knowledge-bases/{kb_id}/level  -> change its level (`kb:manage` or administer)
DELETE /knowledge-bases/{kb_id}  -> delete it really, documents and originals (`kb:manage` or
                                    administer)
GET    /knowledge-bases/{kb_id}/members            -> its members (`kb:read`)
POST   /knowledge-bases/{kb_id}/members            -> add one by email (`kb:manage`; administer:
                                                      a base Owner, or oneself)
PUT    /knowledge-bases/{kb_id}/members/{user_id}  -> change a member's role (`kb:manage`;
                                                      administer: to base Owner only)
DELETE /knowledge-bases/{kb_id}/members/{user_id}  -> remove a member (`kb:manage`)

Every route of one base goes through `authz.require_kb`, the single gate (plan « Autorisation »):
a base of another organization, or that a Member of the organization is not a member of, answers
as a base that does not exist. « administer » is `knowledge_bases:administer`, which manages a base
without reading it (FR-11 to FR-13): `require_kb(…, administer=True)`; what it allows among the
member actions is decided by `authz.can_manage_kb_member`, in the service. The fixed path
`/administration` is declared BEFORE `/{kb_id}`, which would otherwise capture it (422).
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Response

from app.api.dependencies import ClockDep, SettingsDep, StoreDep
from app.core.authz import (
    KbContext,
    KnowledgeBaseRole,
    OrgContext,
    kb_permissions_for,
    require,
    require_kb,
)
from app.db.context import RequestDbDep
from app.schemas.drive import DriveMountsSummary
from app.schemas.knowledge_bases import (
    KnowledgeBaseAdminItem,
    KnowledgeBaseCreate,
    KnowledgeBaseDetail,
    KnowledgeBaseLevelUpdate,
    KnowledgeBaseMember,
    KnowledgeBaseMemberAdd,
    KnowledgeBaseMemberUpdate,
    KnowledgeBaseRename,
    KnowledgeBaseSummary,
)
from app.services import drive_mounts, knowledge_bases, storage

router = APIRouter(prefix="/knowledge-bases", tags=["knowledge-bases"])


def _summary(info: knowledge_bases.KnowledgeBaseInfo) -> KnowledgeBaseSummary:
    return KnowledgeBaseSummary(
        id=info.id,
        name=info.name,
        level=info.level,  # type: ignore[arg-type]  # CHECK constraint: one of the levels
        my_role=info.role.value,
        document_count=info.document_count,
    )


def _detail(info: knowledge_bases.KnowledgeBaseInfo) -> KnowledgeBaseDetail:
    return KnowledgeBaseDetail(
        **_summary(info).model_dump(),
        created_at=info.created_at,
        permissions=sorted(kb_permissions_for(info.role)),
    )


@router.get("", name="list_my_knowledge_bases", response_model=list[KnowledgeBaseSummary])
async def list_my_knowledge_bases(
    ctx: Annotated[OrgContext, require("knowledge_bases:use")], db: RequestDbDep
) -> list[KnowledgeBaseSummary]:
    return [_summary(info) for info in await knowledge_bases.list_mine(db, ctx)]


@router.post("", name="create_knowledge_base", response_model=KnowledgeBaseDetail, status_code=201)
async def create_knowledge_base(
    body: KnowledgeBaseCreate,
    ctx: Annotated[OrgContext, require("knowledge_bases:use")],
    db: RequestDbDep,
    clock: ClockDep,
) -> KnowledgeBaseDetail:
    info = await knowledge_bases.create(db, ctx, name=body.name, level=body.level, now=clock.now())
    return _detail(info)


def _member(info: knowledge_bases.KbMemberInfo) -> KnowledgeBaseMember:
    return KnowledgeBaseMember(
        user_id=info.user_id,
        name=info.name,
        email=info.email,
        role=info.role.value,
        added_as_admin_at=info.added_as_admin_at,
    )


def _admin_item(
    info: knowledge_bases.KnowledgeBaseAdminInfo, mounts: DriveMountsSummary
) -> KnowledgeBaseAdminItem:
    return KnowledgeBaseAdminItem(
        id=info.id,
        name=info.name,
        level=info.level,  # type: ignore[arg-type]  # CHECK constraint: one of the levels
        members=[_member(member) for member in info.members],
        document_count=info.document_count,
        size_bytes=info.size_bytes,
        created_at=info.created_at,
        ownerless=info.ownerless,
        drive_mounts=mounts,
    )


# Declared BEFORE `/{kb_id}` (plan « Contrat API »).
@router.get(
    "/administration",
    name="list_knowledge_bases_for_administration",
    response_model=list[KnowledgeBaseAdminItem],
)
async def list_knowledge_bases_for_administration(
    ctx: Annotated[OrgContext, require("knowledge_bases:administer")],
    db: RequestDbDep,
    clock: ClockDep,
) -> list[KnowledgeBaseAdminItem]:
    infos = await knowledge_bases.admin_list(db, ctx)
    mounts = await drive_mounts.summaries(db, ctx.organization_id, now=clock.now())
    return [_admin_item(info, mounts[info.id]) for info in infos]


@router.get("/{kb_id}", name="get_knowledge_base", response_model=KnowledgeBaseDetail)
async def get_knowledge_base(
    ctx: Annotated[KbContext, require_kb("kb:read")], db: RequestDbDep
) -> KnowledgeBaseDetail:
    return _detail(await knowledge_bases.get(db, ctx))


@router.patch("/{kb_id}", name="rename_knowledge_base", response_model=KnowledgeBaseDetail)
async def rename_knowledge_base(
    body: KnowledgeBaseRename,
    ctx: Annotated[KbContext, require_kb("kb:manage")],
    db: RequestDbDep,
    clock: ClockDep,
) -> KnowledgeBaseDetail:
    await knowledge_bases.rename(db, ctx, name=body.name, now=clock.now())
    return _detail(await knowledge_bases.get(db, ctx))


@router.put(
    "/{kb_id}/level",
    name="change_knowledge_base_level",
    response_model=KnowledgeBaseDetail | KnowledgeBaseAdminItem,
)
async def change_knowledge_base_level(
    body: KnowledgeBaseLevelUpdate,
    ctx: Annotated[KbContext, require_kb("kb:manage", administer=True)],
    db: RequestDbDep,
    clock: ClockDep,
) -> KnowledgeBaseDetail | KnowledgeBaseAdminItem:
    """The base as the caller may see it: its detail for a member, its administration view for
    an administrator who is not one (FR-13: never « my role » nor any document)."""
    await knowledge_bases.change_level(db, ctx, level=body.level, now=clock.now())
    if ctx.role is None:
        info = await knowledge_bases.admin_item(db, ctx)
        mounts = await drive_mounts.summaries(
            db, ctx.org.organization_id, now=clock.now(), knowledge_base_id=info.id
        )
        return _admin_item(info, mounts[info.id])
    return _detail(await knowledge_bases.get(db, ctx))


@router.delete("/{kb_id}", name="delete_knowledge_base", status_code=204, response_class=Response)
async def delete_knowledge_base(
    ctx: Annotated[KbContext, require_kb("kb:manage", administer=True)],
    db: RequestDbDep,
    clock: ClockDep,
    store: StoreDep,
) -> Response:
    document_ids = await knowledge_bases.delete_base(db, ctx, now=clock.now())
    # Committed BEFORE any file is touched (FR-35): from here, nothing of the base is readable.
    await db.release()
    await storage.delete_originals(store, ctx.org.organization_id, document_ids)
    return Response(status_code=204)


# --- members ---


@router.get(
    "/{kb_id}/members",
    name="list_knowledge_base_members",
    response_model=list[KnowledgeBaseMember],
)
async def list_knowledge_base_members(
    ctx: Annotated[KbContext, require_kb("kb:read")], db: RequestDbDep
) -> list[KnowledgeBaseMember]:
    return [_member(info) for info in await knowledge_bases.list_members(db, ctx)]


@router.post(
    "/{kb_id}/members",
    name="add_knowledge_base_member",
    response_model=KnowledgeBaseMember,
    status_code=201,
)
async def add_knowledge_base_member(
    body: KnowledgeBaseMemberAdd,
    ctx: Annotated[KbContext, require_kb("kb:manage", administer=True)],
    db: RequestDbDep,
    clock: ClockDep,
) -> KnowledgeBaseMember:
    info = await knowledge_bases.add_member(
        db, ctx, email=body.email, role=KnowledgeBaseRole(body.role), now=clock.now()
    )
    return _member(info)


@router.put(
    "/{kb_id}/members/{user_id}",
    name="change_knowledge_base_member_role",
    response_model=KnowledgeBaseMember,
)
async def change_knowledge_base_member_role(
    user_id: UUID,
    body: KnowledgeBaseMemberUpdate,
    ctx: Annotated[KbContext, require_kb("kb:manage", administer=True)],
    db: RequestDbDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> KnowledgeBaseMember:
    info = await knowledge_bases.change_member_role(
        db,
        ctx,
        user_id=user_id,
        role=KnowledgeBaseRole(body.role),
        settings=settings,
        now=clock.now(),
    )
    return _member(info)


@router.delete(
    "/{kb_id}/members/{user_id}",
    name="remove_knowledge_base_member",
    status_code=204,
    response_class=Response,
)
async def remove_knowledge_base_member(
    user_id: UUID,
    ctx: Annotated[KbContext, require_kb("kb:manage")],
    db: RequestDbDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> Response:
    await knowledge_bases.remove_member(
        db, ctx, user_id=user_id, settings=settings, now=clock.now()
    )
    return Response(status_code=204)
