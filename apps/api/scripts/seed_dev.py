"""Idempotently seed local development test credentials and the Tara HR demo pack."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from app.core.config import get_settings
from app.core.permissions import Role
from app.core.security import hash_password
from app.db.models import Membership, Organization, User
from app.db.session import AsyncSessionLocal, Base, engine
from app.services.seed_service import seed_hr_case_manager_demo

ALLOWED_SEED_ENVIRONMENTS = frozenset({"development", "dev", "local", "test"})

DEV_USERS = [
    ("admin@acme-hr.example", "Acme Org Admin", Role.ORG_ADMIN.value, "ApasTest123!"),
    ("owner@acme-hr.example", "Tara Agent Owner", Role.AGENT_OWNER.value, "ApasTest123!"),
    ("reviewer@acme-hr.example", "HR Domain Reviewer", Role.HR_REVIEWER.value, "ApasTest123!"),
    ("approver@acme-hr.example", "Probation Approver", Role.APPROVER.value, "ApasTest123!"),
    ("auditor@acme-hr.example", "Read-Only Auditor", Role.AUDITOR.value, "ApasTest123!"),
]


async def main() -> None:
    env = get_settings().environment.strip().lower()
    if env not in ALLOWED_SEED_ENVIRONMENTS:
        raise RuntimeError(
            f"Refusing to run seed_dev.py in environment '{env}'. "
            f"Allowed environments: {sorted(ALLOWED_SEED_ENVIRONMENTS)}."
        )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as db:
        org = await db.scalar(select(Organization).where(Organization.slug == "acme-hr-assurance"))
        if org is None:
            org = Organization(name="Acme HR Assurance", slug="acme-hr-assurance", settings={})
            db.add(org)
            await db.flush()

        admin_user_id: str | None = None
        for email, display_name, role, password in DEV_USERS:
            user = await db.scalar(select(User).where(User.email == email))
            if user is None:
                user = User(
                    email=email,
                    display_name=display_name,
                    password_hash=hash_password(password),
                    status="active",
                )
                db.add(user)
                await db.flush()

            if role == Role.ORG_ADMIN.value:
                admin_user_id = user.id

            mem = await db.scalar(
                select(Membership).where(
                    Membership.organization_id == org.id,
                    Membership.user_id == user.id,
                )
            )
            if mem is None:
                db.add(
                    Membership(
                        organization_id=org.id,
                        user_id=user.id,
                        role=role,
                        status="active",
                    )
                )

        # Second isolated tenant for cross-tenant verification
        beta_org = await db.scalar(select(Organization).where(Organization.slug == "beta-corp"))
        if beta_org is None:
            beta_org = Organization(name="Beta Corp", slug="beta-corp", settings={})
            db.add(beta_org)
            await db.flush()

        beta_user = await db.scalar(select(User).where(User.email == "admin@beta-corp.example"))
        if beta_user is None:
            beta_user = User(
                email="admin@beta-corp.example",
                display_name="Beta Corp Admin",
                password_hash=hash_password("ApasTest123!"),
                status="active",
            )
            db.add(beta_user)
            await db.flush()

        beta_mem = await db.scalar(
            select(Membership).where(
                Membership.organization_id == beta_org.id,
                Membership.user_id == beta_user.id,
            )
        )
        if beta_mem is None:
            db.add(
                Membership(
                    organization_id=beta_org.id,
                    user_id=beta_user.id,
                    role=Role.ORG_ADMIN.value,
                    status="active",
                )
            )

        await db.commit()

        assert admin_user_id is not None
        seed_result = await seed_hr_case_manager_demo(
            db,
            organization_id=org.id,
            actor_id=admin_user_id,
        )
        print("Seeded Acme HR Assurance:", seed_result)


if __name__ == "__main__":
    asyncio.run(main())
