"""Idempotent seed script for required PEP Procurement Hub demo users."""

from __future__ import annotations

import bcrypt
from sqlalchemy import select

from config import Config
from models import User, db


def hash_password(plain_password: str, rounds: int = 12) -> str:
    """Hash a plaintext password using bcrypt."""
    salt = bcrypt.gensalt(rounds=rounds)
    return bcrypt.hashpw(plain_password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    if not plain_password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def get_demo_users_spec(config: type[Config] | Config = Config) -> list[dict]:
    """Return the exact four required demonstration accounts."""
    return [
        {
            "username": "creator1",
            "email": "creator1@pepbrands.internal",
            "password": config.DEMO_CREATOR1_PASSWORD,
            "is_creator": True,
            "is_approver": False,
        },
        {
            "username": "creator2",
            "email": "creator2@pepbrands.internal",
            "password": config.DEMO_CREATOR2_PASSWORD,
            "is_creator": True,
            "is_approver": False,
        },
        {
            "username": "approver1",
            "email": "approver1@pepbrands.internal",
            "password": config.DEMO_APPROVER1_PASSWORD,
            "is_creator": False,
            "is_approver": True,
        },
        {
            "username": "lead1",
            "email": "lead1@pepbrands.internal",
            "password": config.DEMO_LEAD1_PASSWORD,
            "is_creator": True,
            "is_approver": True,
        },
    ]


def seed_demo_users(config: type[Config] | Config = Config, reset_passwords: bool = False) -> dict[str, User]:
    """Create the four demo users if missing; optionally sync passwords."""
    session = db.session
    rounds = getattr(config, "BCRYPT_ROUNDS", 12)
    result: dict[str, User] = {}
    for spec in get_demo_users_spec(config):
        user = session.execute(
            select(User).where(User.username == spec["username"])
        ).scalar_one_or_none()
        if user is None:
            user = User(
                username=spec["username"],
                email=spec["email"],
                password_hash=hash_password(spec["password"], rounds=rounds),
                is_creator=spec["is_creator"],
                is_approver=spec["is_approver"],
            )
            session.add(user)
        else:
            user.email = spec["email"]
            user.is_creator = spec["is_creator"]
            user.is_approver = spec["is_approver"]
            if reset_passwords:
                user.password_hash = hash_password(spec["password"], rounds=rounds)
        result[spec["username"]] = user
    session.commit()
    return result


if __name__ == "__main__":
    db.init_app(Config.SQLALCHEMY_DATABASE_URI)
    db.create_all()
    users = seed_demo_users(Config, reset_passwords=True)
    print(f"Seeded {len(users)} demo users: {', '.join(sorted(users.keys()))}")
