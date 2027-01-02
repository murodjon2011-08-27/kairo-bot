"""Ilova sozlamalari: barcha qiymatlar muhit o'zgaruvchilari yoki .env faylidan o'qiladi."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).with_name(".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Maxfiy kalitlar: SecretStr ularni log va traceback'da yashiradi
    bot_token: SecretStr
    gemini_api_key: SecretStr

    # Modellar eskiradi, shuning uchun kodni o'zgartirmasdan .env orqali almashtiriladi
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_pro_model: str = "gemini-4-carbon"
    gemini_image_model: str = "gemini-nano-banana-2.1"
    # False: Google loglarida so'rovlar saqlanmasin
    gemini_store_logs: bool = False

    # Ruxsatlar. ID'lar vergul bilan yoziladi: 123,456
    admin_ids: Annotated[set[int], NoDecode] = Field(
        default_factory=set, validation_alias=AliasChoices("admin_ids", "admin_id")
    )
    # Bo'sh bo'lsa bot hammaga ochiq
    allowed_user_ids: Annotated[set[int], NoDecode] = Field(default_factory=set)

    # Cheklovlar (xarajatni nazorat qilish uchun)
    history_max_turns: int = Field(10, ge=1, le=50)
    history_max_users: int = Field(5000, ge=1)
    max_concurrent_requests: int = Field(10, ge=1)
    daily_image_limit: int = Field(10, ge=0)
    daily_pro_limit: int = Field(10, ge=0)

    # Tarmoq va qayta urinish
    text_timeout: float = Field(90.0, gt=0)
    image_timeout: float = Field(150.0, gt=0)
    max_retries: int = Field(3, ge=0, le=8)
    retry_base_delay: float = Field(2.0, ge=0)
    retry_max_delay: float = Field(30.0, ge=0)

    # Foydalanuvchilar bazasi. Render'da fayl o'chib ketadi, shuning uchun PostgreSQL tavsiya etiladi
    database_url: SecretStr | None = None
    users_db_path: str = "users.db"

    log_level: str = "INFO"

    @field_validator("admin_ids", "allowed_user_ids", mode="before")
    @classmethod
    def parse_ids(cls, value: object) -> object:
        if isinstance(value, str):
            return {int(part) for part in value.split(",") if part.strip()}
        return value

    @field_validator("bot_token", "gemini_api_key")
    @classmethod
    def not_empty(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("qiymat bo'sh bo'lmasligi kerak")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
