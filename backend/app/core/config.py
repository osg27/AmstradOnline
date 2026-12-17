from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_TESTER_USERNAMES = ["Lucarse", "LesleyM", "Fenryr", "MagicKnight", "SaltUrPasta"]


class Settings(BaseSettings):
    DATABASE_URL: str
    JWT_SECRET: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    CORS_ORIGINS: list[str] | str = ["http://localhost:5173"]
    ADMIN_USERNAME: str | None = None
    SUPER_ADMIN_USERNAME: str = "OldStyleGaming"
    TESTER_USERNAMES: list[str] | str = DEFAULT_TESTER_USERNAMES
    PUBLIC_APP_URL: str = "http://localhost:5173"
    APP_BASE_URL: str = ""
    SMTP_HOST: str = "smtp.ionos.co.uk"
    SMTP_PORT: int = 465
    SMTP_USERNAME: str = ""
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = "info@oldstylegaming.co.uk"
    SMTP_FROM_NAME: str = "Old Style Gaming"
    RETROACHIEVEMENTS_API_KEY: SecretStr = SecretStr("")
    DEVELOPER_SHOWCASE_ENABLED: bool = False
    PROTECTED_ADMIN_ONLY: bool = True
    # Private directory for uploaded developer games (never served publicly).
    DEVELOPER_ASSET_ROOT: str = '/var/lib/osg-protected/assets'
    # 32 random bytes, base64 or hex. Set once; never regenerate (it unwraps every upload's key).
    DEVELOPER_MASTER_KEY: SecretStr = SecretStr('')

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value):
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("TESTER_USERNAMES", mode="before")
    @classmethod
    def parse_tester_usernames(cls, value):
        if isinstance(value, str):
            value = [username.strip() for username in value.split(",") if username.strip()]
        return list(dict.fromkeys([*DEFAULT_TESTER_USERNAMES, *value]))


settings = Settings()
