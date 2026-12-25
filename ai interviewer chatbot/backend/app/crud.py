from sqlalchemy import func
from sqlalchemy.orm import Session
from passlib.context import CryptContext

from . import models, schemas

pwd_context = CryptContext(
    schemes=["bcrypt"],
    deprecated="auto"
)


def get_user_by_email(db: Session, email: str):
    return (
        db.query(models.User)
        .filter(models.User.email == email)
        .first()
    )


def get_user_by_email_case_insensitive(db: Session, email: str):
    normalized = email.strip().lower()
    return (
        db.query(models.User)
        .filter(func.lower(models.User.email) == normalized)
        .first()
    )


def create_user(db: Session, user: schemas.UserCreate):
    hashed = pwd_context.hash(user.password.get_secret_value())

    db_user = models.User(
        name=user.name,
        email=user.email,
        college=user.college,
        hashed_password=hashed,
    )

    db.add(db_user)
    db.commit()
    db.refresh(db_user)
    return db_user


def verify_password(
    plain_password: str,
    hashed_password: str,
) -> bool:
    return pwd_context.verify(
        plain_password,
        hashed_password,
    )
