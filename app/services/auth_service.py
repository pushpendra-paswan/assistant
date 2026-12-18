import uuid
from datetime import datetime, timedelta, timezone

import jwt
from pwdlib import PasswordHash
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import User
from app.repositories import user_repository

# Argon2 with pwdlib's recommended settings.
password_hash = PasswordHash.recommended()

# Checked when the email is unknown, so a login takes about as long as for a
# real user, and the response time does not reveal which emails exist.
DUMMY_HASH = password_hash.hash("dummy-password")

ALGORITHM = "HS256"


class EmailTakenError(Exception):
    pass


async def register_user(session: AsyncSession, email: str, password: str) -> User:
    user = User(email=email.lower(), password_hash=password_hash.hash(password))
    try:
        await user_repository.add(session, user)
    except IntegrityError as error:
        # The unique email column is the real check. It also catches two
        # registrations with the same email at the same moment.
        await session.rollback()
        raise EmailTakenError("This email is already registered") from error
    await session.commit()
    return user


async def authenticate_user(session: AsyncSession, email: str, password: str) -> User | None:
    """Return None for an unknown email and for a wrong password alike."""
    user = await user_repository.get_by_email(session, email.lower())
    if user is None:
        password_hash.verify(password, DUMMY_HASH)
        return None
    if not password_hash.verify(password, user.password_hash):
        return None
    return user


def create_access_token(user_id: uuid.UUID) -> str:
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_expire_minutes)
    # Only the user ID: anyone can read a JWT, the signature only stops changes.
    payload = {"sub": str(user_id), "exp": expires_at}
    return jwt.encode(payload, settings.jwt_secret_key.get_secret_value(), algorithm=ALGORITHM)


async def get_user_from_token(session: AsyncSession, token: str) -> User | None:
    """Return None for an expired, damaged or wrongly signed token, or a deleted user."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key.get_secret_value(),
            # A fixed list, so a token cannot choose a weaker algorithm or "none".
            algorithms=[ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
    except jwt.InvalidTokenError:
        return None
    return await user_repository.get_by_id(session, uuid.UUID(payload["sub"]))
