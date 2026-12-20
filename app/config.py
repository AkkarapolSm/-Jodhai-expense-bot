from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    auto_verify_email: bool = True
    inbound_email_address: str = "inbox@yourapp.com"
    webhook_shared_secret: str = ""
    public_base_url: str = ""  # e.g. https://xxxx.ngrok-free.app (used for CSV export & OAuth links)

    # Google OAuth 2.0 (multi-user Gmail API sync)
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""  # optional; defaults to {PUBLIC_BASE_URL}/auth/google/callback
    gmail_token_secret: str = ""  # optional HMAC secret for OAuth state signing

    # Supabase
    supabase_url: str = ""
    supabase_service_role_key: str = ""

    # LINE
    line_channel_secret: str = ""
    line_channel_access_token: str = ""

    # LLM
    llm_provider: str = "gemini"  # gemini | openai | ollama
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"


@lru_cache
def get_settings() -> Settings:
    return Settings()
