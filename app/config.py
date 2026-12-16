"""Settings, read from the environment (and a local .env file in development)."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Postgres connection string. On Vercel use Supabase's transaction pooler (port 6543).
    database_url: str = "sqlite:///./local.db"

    # Supabase project URL, e.g. https://abcd.supabase.co. Sign-in tokens are checked
    # against its public signing keys.
    supabase_url: str = ""
    supabase_service_role_key: str = ""
    # Only for projects still on the legacy shared JWT secret (HS256).
    supabase_jwt_secret: str = ""

    # Sites allowed to call the API from a browser
    allowed_origins: list[str] = Field(
        default=[
            "https://www.prasantkumarsahu.com",
            "https://prasantkumarsahu.com",
            "http://localhost:3000",
        ]
    )
    # Vercel preview deployments of the portfolio
    allowed_origin_regex: str = r"https://portfolio-ui-[a-z0-9-]+\.vercel\.app"

    # Signed-in accounts that can read the contact inbox and remove any comment
    admin_emails: list[str] = Field(default_factory=list)

    # Gemini for the "Ask about me" chat
    google_generative_ai_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    # Used for retries when the main model is overloaded (common on the free tier)
    gemini_backup_model: str = "gemini-3.6-flash"

    # The profile the chat answers from, published by the portfolio site
    profile_url: str = "https://www.prasantkumarsahu.com/assistant-profile.md"


@lru_cache
def get_settings() -> Settings:
    return Settings()
