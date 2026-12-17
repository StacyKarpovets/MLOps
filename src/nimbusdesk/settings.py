from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(os.environ.get("PROJECT_ROOT", Path(__file__).resolve().parents[2]))


def _abs(path: str) -> Path:
    p = Path(path)
    return p if p.is_absolute() else (PROJECT_ROOT / p)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    database_url: str = "sqlite:///./artifacts/nimbus.sqlite3"
    qdrant_url: str = ""
    qdrant_api_key: str = ""
    vector_store: str = "local"  # local | qdrant
    vector_path: str = "artifacts/local_vectors.json"

    domain_api_url: str = "http://127.0.0.1:8081"
    domain_state_path: str = "artifacts/domain_state.json"

    user_tokens: str = '{"tok-alice":"alice","tok-anton":"anton","tok-olga":"olga","tok-boris":"boris"}'
    # Empty means internal/admin endpoints are disabled.
    service_token: str = ""
    # Test-only failure injection via X-Fault-Mode; never enabled by default.
    allow_fault_injection: bool = False

    config_path: str = "config/baseline.yaml"
    artifacts_dir: str = "artifacts"
    traces_dir: str = "traces"

    llm_provider: str = "mock"  # mock | openai
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    judge_model: str = "openai/gpt-oss-20b"
    judge_base_url: str = ""
    judge_api_key: str = ""

    otel_exporter_otlp_endpoint: str = ""
    log_level: str = "INFO"

    @property
    def tokens(self) -> dict[str, str]:
        raw = self.user_tokens.strip()
        try:
            return {str(k): str(v) for k, v in json.loads(raw).items()}
        except json.JSONDecodeError:
            # allow "tok=user,tok2=user2"
            out: dict[str, str] = {}
            for pair in raw.split(","):
                if "=" in pair:
                    k, v = pair.split("=", 1)
                    out[k.strip()] = v.strip()
            return out

    @property
    def artifacts(self) -> Path:
        p = _abs(self.artifacts_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def traces(self) -> Path:
        p = _abs(self.traces_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache
def get_settings() -> Settings:
    return Settings()
