from typing import Optional
from pydantic import BaseModel, EmailStr, SecretStr, field_validator

# Re-export Session schemas
from app.schemas.session import SessionCreateRequest as SessionCreate, SessionResponse

PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_BYTES = 72  # bcrypt hard limit


# User & Auth Schemas
class UserCreate(BaseModel):
    name: str
    email: EmailStr
    password: SecretStr
    college: Optional[str] = None

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value):
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if not raw.strip():
            raise ValueError("Password cannot be empty or whitespace only.")
        if len(raw) < PASSWORD_MIN_LENGTH:
            raise ValueError(f"Password must be at least {PASSWORD_MIN_LENGTH} characters long.")
        if len(raw.encode("utf-8")) > PASSWORD_MAX_BYTES:
            raise ValueError(f"Password must not exceed {PASSWORD_MAX_BYTES} UTF-8 bytes.")
        return value


class UserRead(BaseModel):
    id: int
    name: str
    email: str
    college: Optional[str] = None

    class Config:
        from_attributes = True


class Token(BaseModel):
    access_token: str
    token_type: str