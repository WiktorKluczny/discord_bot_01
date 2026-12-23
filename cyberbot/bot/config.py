import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Config:
    token: str
    client_id: str
    client_secret: str
    guild_id: int
    base_url: str
    web_host: str
    web_port: int
    nvd_api_key: str
    db_path: str
    log_message_content: bool = False
    log_retention_days: int = 30


def load_config() -> Config:
    load_dotenv()
    required = ("DISCORD_TOKEN", "DISCORD_CLIENT_ID", "DISCORD_CLIENT_SECRET", "GUILD_ID")
    missing = [k for k in required if not os.getenv(k)]
    if missing:
        raise SystemExit(f"Missing values in .env: {', '.join(missing)}")
    return Config(
        token=os.environ["DISCORD_TOKEN"],
        client_id=os.environ["DISCORD_CLIENT_ID"],
        client_secret=os.environ["DISCORD_CLIENT_SECRET"],
        guild_id=int(os.environ["GUILD_ID"]),
        base_url=os.getenv("BASE_URL", "http://localhost:8080").rstrip("/"),
        web_host=os.getenv("WEB_HOST", "127.0.0.1"),
        web_port=int(os.getenv("WEB_PORT", "8080")),
        nvd_api_key=os.getenv("NVD_API_KEY", ""),
        db_path=os.getenv("DB_PATH", "cyberbot.db"),
        log_message_content=os.getenv("LOG_MESSAGE_CONTENT", "").lower() in ("1", "true", "yes"),
        log_retention_days=max(1, int(os.getenv("LOG_RETENTION_DAYS") or 30)),
    )
