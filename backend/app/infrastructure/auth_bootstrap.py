"""Create the first administrator from explicitly supplied environment secrets."""

import asyncio
import os

from sqlalchemy import select

from app.core.security import hash_password
from app.db.session import SessionFactory
from app.models import User


async def bootstrap() -> None:
    email = os.environ.get("AUTH_BOOTSTRAP_EMAIL", "").strip().lower()
    password = os.environ.get("AUTH_BOOTSTRAP_PASSWORD", "")
    if not email or not password:
        raise SystemExit("Set AUTH_BOOTSTRAP_EMAIL and AUTH_BOOTSTRAP_PASSWORD to create an admin.")
    async with SessionFactory() as session:
        existing = await session.scalar(select(User.user_id).where(User.email == email))
        if existing:
            raise SystemExit("An account with that email already exists; no changes were made.")
        try:
            user = User(email=email, password_hash=hash_password(password), role="ADMIN")
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
        session.add(user)
        await session.commit()
    print(f"Created administrator account: {email}")


if __name__ == "__main__":
    asyncio.run(bootstrap())
