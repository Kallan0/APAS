from enum import StrEnum

from fastapi import Cookie, Depends, Header, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ApasError
from app.core.security import decode_access_token
from app.db.models import Membership, User
from app.db.session import get_db

AUTH_COOKIE_NAME = "apas_session"


class Role(StrEnum):
    ORG_ADMIN = "org_admin"
    AGENT_OWNER = "agent_owner"
    HR_REVIEWER = "hr_reviewer"
    APPROVER = "approver"
    AUDITOR = "auditor"


class Capability(StrEnum):
    MANAGE_ORG = "manage_org"
    MANAGE_AGENTS = "manage_agents"
    MANAGE_SCENARIOS = "manage_scenarios"
    EXECUTE_RUNS = "execute_runs"
    REVIEW_EVIDENCE = "review_evidence"
    SUBMIT_REVIEWS = "submit_reviews"
    DECIDE_PROBATION = "decide_probation"
    VIEW_AUDIT = "view_audit"
    MANAGE_SECRETS = "manage_secrets"


ROLE_CAPABILITIES: dict[Role, set[Capability]] = {
    Role.ORG_ADMIN: {
        Capability.MANAGE_ORG,
        Capability.MANAGE_AGENTS,
        Capability.MANAGE_SCENARIOS,
        Capability.EXECUTE_RUNS,
        Capability.REVIEW_EVIDENCE,
        Capability.SUBMIT_REVIEWS,
        Capability.DECIDE_PROBATION,
        Capability.VIEW_AUDIT,
        Capability.MANAGE_SECRETS,
    },
    Role.AGENT_OWNER: {
        Capability.MANAGE_AGENTS,
        Capability.MANAGE_SCENARIOS,
        Capability.EXECUTE_RUNS,
        Capability.REVIEW_EVIDENCE,
        Capability.SUBMIT_REVIEWS,
        Capability.VIEW_AUDIT,
        Capability.MANAGE_SECRETS,
    },
    Role.HR_REVIEWER: {
        Capability.MANAGE_SCENARIOS,
        Capability.REVIEW_EVIDENCE,
        Capability.SUBMIT_REVIEWS,
        Capability.VIEW_AUDIT,
    },
    Role.APPROVER: {
        Capability.REVIEW_EVIDENCE,
        Capability.SUBMIT_REVIEWS,
        Capability.DECIDE_PROBATION,
        Capability.VIEW_AUDIT,
    },
    Role.AUDITOR: {
        Capability.REVIEW_EVIDENCE,
        Capability.VIEW_AUDIT,
    },
}


class ActorContext:
    def __init__(self, user: User, organization_id: str, role: Role) -> None:
        self.user = user
        self.organization_id = organization_id
        self.role = role

    def has_capability(self, cap: Capability) -> bool:
        return cap in ROLE_CAPABILITIES.get(self.role, set())


async def get_current_user(
    db: AsyncSession = Depends(get_db),
    apas_session: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    authorization: str | None = Header(default=None),
) -> User:
    token: str | None = apas_session
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise ApasError(status.HTTP_401_UNAUTHORIZED, "UNAUTHENTICATED", "Authentication required.")

    try:
        claims = decode_access_token(token)
        user_id = str(claims["sub"])
    except Exception as exc:
        raise ApasError(
            status.HTTP_401_UNAUTHORIZED, "INVALID_TOKEN", "Invalid or expired session token."
        ) from exc

    user = await db.scalar(select(User).where(User.id == user_id, User.status == "active"))
    if user is None:
        raise ApasError(status.HTTP_401_UNAUTHORIZED, "USER_NOT_FOUND", "User account inactive.")
    return user


async def get_actor_context(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    x_org_id: str | None = Header(default=None, alias="X-Organization-Id"),
) -> ActorContext:
    """Resolve active organization strictly from verified server-side memberships."""
    stmt = select(Membership).where(Membership.user_id == user.id, Membership.status == "active")
    if x_org_id:
        stmt = stmt.where(Membership.organization_id == x_org_id)
    membership = await db.scalar(stmt.order_by(Membership.created_at.asc()))
    if membership is None:
        # Return 403 without leaking whether the requested org exists (AT-010)
        raise ApasError(
            status.HTTP_403_FORBIDDEN,
            "ORGANIZATION_ACCESS_DENIED",
            "Access to the requested organization is denied.",
        )
    return ActorContext(
        user=user,
        organization_id=membership.organization_id,
        role=Role(membership.role),
    )


def require_capability(capability: Capability):
    async def _dependency(actor: ActorContext = Depends(get_actor_context)) -> ActorContext:
        if not actor.has_capability(capability):
            raise ApasError(
                status.HTTP_403_FORBIDDEN,
                "FORBIDDEN",
                f"Role '{actor.role.value}' lacks required permission '{capability.value}'.",
            )
        return actor

    return _dependency
