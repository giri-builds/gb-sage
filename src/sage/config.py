from pathlib import Path

from pydantic import Field, HttpUrl
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    ollama_base_url: HttpUrl = Field(default="http://127.0.0.1:11434")
    ollama_model: str = "llama3.1:8b"

    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384

    qdrant_url: HttpUrl = Field(default="http://127.0.0.1:6333")

    kb_ai_path: Path = Path("/Users/1067761/giri-builds/ai-engineering")
    kb_platform_path: Path = Path("/Users/1067761/giri-builds/platform-engineering")
    kb_data_path: Path = Path("/Users/1067761/giri-builds/data-engineering")

    gmail_credentials_path: Path = Path("secrets/credentials.json")
    gmail_token_path: Path = Path("secrets/token.json")
    gmail_query: str = "label:Notes"

    otel_exporter_otlp_endpoint: str = "http://127.0.0.1:4317"
    otel_service_name: str = "gb-sage"

    pending_dir: Path = Path("pending")

    @property
    def kb_paths(self) -> dict[str, Path]:
        return {
            "ai": self.kb_ai_path,
            "platform": self.kb_platform_path,
            "data": self.kb_data_path,
        }

    @property
    def collection_for(self) -> dict[str, str]:
        return {kb: f"kb_{kb}" for kb in self.kb_paths}


settings = Settings()
