import re

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import ApasError
from app.core.permissions import AUTH_COOKIE_NAME, Role, get_current_user
from app.core.rate_limit import enforce_auth_rate_limit, get_client_ip
from app.core.security import create_access_token, hash_password, verify_password
from app.db.models import Membership, Organization, User
from app.db.session import get_db
from app.schemas.api import LoginRequest, OrganizationOut, RegisterRequest, UserOut
from app.services.audit_service import record_audit_event

router = APIRouter(prefix="/auth", tags=["auth"])


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "org"
    return base[:80]


def _set_session_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite=settings.cookie_samesite,
        secure=settings.cookie_secure,
        max_age=settings.access_token_expire_minutes * 60,
        path="/",
    )


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict:
    enforce_auth_rate_limit("register:ip", get_client_ip(request))
    existing = await db.scalar(select(User).where(User.email == payload.email.lower()))
    if existing is not None:
        raise ApasError(status.HTTP_409_CONFLICT, "EMAIL_EXISTS", "An account with this email already exists.")

    user = User(
        email=payload.email.lower(),
        display_name=payload.display_name,
        password_hash=hash_password(payload.password),
        status="active",
    )
    db.add(user)
    await db.flush()

    base_slug = _slugify(payload.organization_name)
    slug = base_slug
    suffix = 1
    while await db.scalar(select(Organization).where(Organization.slug == slug)) is not None:
        suffix += 1
        slug = f"{base_slug}-{suffix}"

    org = Organization(name=payload.organization_name, slug=slug, settings={})
    db.add(org)
    await db.flush()

    membership = Membership(
        organization_id=org.id,
        user_id=user.id,
        role=Role.ORG_ADMIN.value,
        status="active",
    )
    db.add(membership)

    await record_audit_event(
        db,
        organization_id=org.id,
        actor_id=user.id,
        action="organization.created",
        target_type="organization",
        target_id=org.id,
        metadata={"slug": org.slug},
    )
    await db.commit()

    token = create_access_token(user.id, {"email": user.email})
    _set_session_cookie(response, token)
    return {
        "user": UserOut(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            status=user.status,
        ),
        "organization": OrganizationOut(
            id=org.id,
            name=org.name,
            slug=org.slug,
            role=membership.role,
            created_at=org.created_at,
        ),
    }


@router.post("/login")
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict:
    normalized_email = payload.email.lower()
    enforce_auth_rate_limit("login:ip", get_client_ip(request))
    enforce_auth_rate_limit("login:email", normalized_email)
    user = await db.scalar(select(User).where(User.email == normalized_email))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise ApasError(status.HTTP_401_UNAUTHORIZED, "INVALID_CREDENTIALS", "Invalid email or password.")
    if user.status != "active":
        raise ApasError(status.HTTP_403_FORBIDDEN, "ACCOUNT_DISABLED", "Account is inactive.")

    rows = (
        await db.execute(
            select(Membership, Organization)
            .join(Organization, Organization.id == Membership.organization_id)
            .where(Membership.user_id == user.id, Membership.status == "active")
            .order_by(Membership.created_at.asc())
        )
    ).all()

    orgs = [
        OrganizationOut(
            id=org.id,
            name=org.name,
            slug=org.slug,
            role=mem.role,
            created_at=org.created_at,
        )
        for mem, org in rows
    ]

    token = create_access_token(user.id, {"email": user.email})
    _set_session_cookie(response, token)
    return {
        "user": UserOut(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            status=user.status,
        ),
        "organizations": orgs,
    }


@router.post("/logout")
async def logout(response: Response) -> dict[str, bool]:
    response.delete_cookie(AUTH_COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/me")
async def me(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    rows = (
        await db.execute(
            select(Membership, Organization)
            .join(Organization, Organization.id == Membership.organization_id)
            .where(Membership.user_id == user.id, Membership.status == "active")
            .order_by(Membership.created_at.asc())
        )
    ).all()
    return {
        "user": UserOut(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            status=user.status,
        ),
        "organizations": [
            OrganizationOut(
                id=org.id,
                name=org.name,
                slug=org.slug,
                role=mem.role,
                created_at=org.created_at,
            )
            for mem, org in rows
        ],
    }
