import re

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ApasError
from app.core.permissions import (
    ActorContext,
    Capability,
    Role,
    get_current_user,
    require_capability,
)
from app.core.security import hash_password
from app.db.models import Membership, Organization, User
from app.db.session import get_db
from app.schemas.api import (
    CreateOrganizationRequest,
    InviteMemberRequest,
    MemberOut,
    OrganizationOut,
    UpdateMemberRoleRequest,
)
from app.services.audit_service import record_audit_event

router = APIRouter(prefix="/organizations", tags=["organizations"])


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:80] or "org"


@router.get("")
async def list_organizations(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[OrganizationOut]:
    rows = (
        await db.execute(
            select(Membership, Organization)
            .join(Organization, Organization.id == Membership.organization_id)
            .where(Membership.user_id == user.id, Membership.status == "active")
            .order_by(Organization.created_at.asc())
        )
    ).all()
    return [
        OrganizationOut(
            id=org.id,
            name=org.name,
            slug=org.slug,
            role=mem.role,
            created_at=org.created_at,
        )
        for mem, org in rows
    ]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_organization(
    payload: CreateOrganizationRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> OrganizationOut:
    base_slug = _slugify(payload.name)
    slug = base_slug
    suffix = 1
    while await db.scalar(select(Organization).where(Organization.slug == slug)) is not None:
        suffix += 1
        slug = f"{base_slug}-{suffix}"

    org = Organization(name=payload.name, slug=slug, settings={})
    db.add(org)
    await db.flush()

    mem = Membership(
        organization_id=org.id,
        user_id=user.id,
        role=Role.ORG_ADMIN.value,
        status="active",
    )
    db.add(mem)
    await record_audit_event(
        db,
        organization_id=org.id,
        actor_id=user.id,
        action="organization.created",
        target_type="organization",
        target_id=org.id,
        metadata={"name": org.name},
    )
    await db.commit()
    return OrganizationOut(
        id=org.id, name=org.name, slug=org.slug, role=mem.role, created_at=org.created_at
    )


def _assert_same_org(org_id: str, actor: ActorContext) -> None:
    if org_id != actor.organization_id:
        raise ApasError(
            status.HTTP_403_FORBIDDEN,
            "ORGANIZATION_ACCESS_DENIED",
            "Access to the requested organization is denied.",
        )


@router.get("/{org_id}/members")
async def list_members(
    org_id: str,
    actor: ActorContext = Depends(require_capability(Capability.MANAGE_ORG)),
    db: AsyncSession = Depends(get_db),
) -> list[MemberOut]:
    _assert_same_org(org_id, actor)
    rows = (
        await db.execute(
            select(Membership, User)
            .join(User, User.id == Membership.user_id)
            .where(Membership.organization_id == actor.organization_id)
            .order_by(Membership.created_at.asc())
        )
    ).all()
    return [
        MemberOut(
            id=mem.id,
            user_id=u.id,
            email=u.email,
            display_name=u.display_name,
            role=mem.role,
            status=mem.status,
            created_at=mem.created_at,
        )
        for mem, u in rows
    ]


@router.post("/{org_id}/invites", status_code=status.HTTP_201_CREATED)
async def invite_member(
    org_id: str,
    payload: InviteMemberRequest,
    actor: ActorContext = Depends(require_capability(Capability.MANAGE_ORG)),
    db: AsyncSession = Depends(get_db),
) -> MemberOut:
    _assert_same_org(org_id, actor)

    user = await db.scalar(select(User).where(User.email == payload.email.lower()))
    if user is None:
        user = User(
            email=payload.email.lower(),
            display_name=payload.display_name,
            password_hash=hash_password(payload.temporary_password),
            status="active",
        )
        db.add(user)
        await db.flush()

    existing = await db.scalar(
        select(Membership).where(
            Membership.organization_id == actor.organization_id,
            Membership.user_id == user.id,
        )
    )
    if existing is not None:
        raise ApasError(status.HTTP_409_CONFLICT, "MEMBER_EXISTS", "User is already a member of this organization.")

    mem = Membership(
        organization_id=actor.organization_id,
        user_id=user.id,
        role=payload.role,
        status="active",
    )
    db.add(mem)
    await db.flush()

    await record_audit_event(
        db,
        organization_id=actor.organization_id,
        actor_id=actor.user.id,
        action="membership.invited",
        target_type="membership",
        target_id=mem.id,
        metadata={"role": payload.role, "invited_user_id": user.id},
    )
    await db.commit()
    return MemberOut(
        id=mem.id,
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=mem.role,
        status=mem.status,
        created_at=mem.created_at,
    )


@router.patch("/{org_id}/members/{member_id}")
async def update_member_role(
    org_id: str,
    member_id: str,
    payload: UpdateMemberRoleRequest,
    actor: ActorContext = Depends(require_capability(Capability.MANAGE_ORG)),
    db: AsyncSession = Depends(get_db),
) -> MemberOut:
    _assert_same_org(org_id, actor)
    mem = await db.scalar(
        select(Membership).where(
            Membership.id == member_id,
            Membership.organization_id == actor.organization_id,
        )
    )
    if mem is None:
        raise ApasError(status.HTTP_404_NOT_FOUND, "MEMBER_NOT_FOUND", "Member not found.")

    old_role = mem.role
    old_status = mem.status
    mem.role = payload.role
    mem.status = payload.status

    user = await db.scalar(select(User).where(User.id == mem.user_id))
    await record_audit_event(
        db,
        organization_id=actor.organization_id,
        actor_id=actor.user.id,
        action="membership.updated",
        target_type="membership",
        target_id=mem.id,
        metadata={
            "old_role": old_role,
            "new_role": payload.role,
            "old_status": old_status,
            "new_status": payload.status,
        },
    )
    await db.commit()
    return MemberOut(
        id=mem.id,
        user_id=mem.user_id,
        email=user.email if user else "",
        display_name=user.display_name if user else "",
        role=mem.role,
        status=mem.status,
        created_at=mem.created_at,
    )
