from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence

from lms_shared.config import BaseServiceSettings
from lms_shared.db import create_engine, create_session_factory
from lms_shared.errors import ConflictError
from sqlalchemy import func, select

from lms_identity.models import PlatformAdmin
from lms_identity.security import hash_password


async def create_platform_admin(*, email: str, password: str, name: str) -> str:
    settings = BaseServiceSettings()  # type: ignore[call-arg]
    engine = create_engine(settings.database_url, enforce_rls_role=False)
    try:
        factory = create_session_factory(engine)
        async with factory() as session:
            existing = (
                await session.execute(
                    select(PlatformAdmin.id).where(
                        func.lower(PlatformAdmin.email) == email.lower()
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                raise ConflictError("平台管理员邮箱已存在")
            admin = PlatformAdmin(
                email=email,
                password_hash=hash_password(password),
                name=name,
            )
            session.add(admin)
            await session.commit()
            return str(admin.id)
    finally:
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="lms_identity.cli")
    subcommands = parser.add_subparsers(dest="command", required=True)
    create_admin = subcommands.add_parser(
        "create-platform-admin", help="创建平台管理员"
    )
    create_admin.add_argument("--email", required=True)
    create_admin.add_argument("--password", dest="password", required=True)
    create_admin.add_argument("--name", required=True)

    args = parser.parse_args(argv)
    if args.command == "create-platform-admin":
        admin_id = asyncio.run(
            create_platform_admin(
                email=args.email,
                password=args.password,
                name=args.name,
            )
        )
        print(admin_id)
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
