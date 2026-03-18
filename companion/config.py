from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from urllib.parse import urlparse


REPO_ROOT = Path(__file__).resolve().parents[1]


@dataclass(slots=True)
class AppConfig:
    api_key: str
    api_url: str
    model: str
    memory_path: Path

    def candidate_api_urls(self) -> list[str]:
        urls = [self.api_url.rstrip("/")]
        parsed = urlparse(self.api_url)
        if parsed.netloc == "api.yunwu.cloud":
            urls.insert(0, "https://yunwu.ai/v1")
        deduped: list[str] = []
        for url in urls:
            if url not in deduped:
                deduped.append(url)
        return deduped


def _parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip().lower()] = value.strip()
    return values


def _resolve_env_file() -> Path | None:
    env_override = os.environ.get("AI_COMPANION_PET_ENV")
    candidates = [
        Path(env_override) if env_override else None,
        REPO_ROOT / ".env.txt",
        REPO_ROOT / ".env",
    ]
    for candidate in candidates:
        if candidate and candidate.exists():
            return candidate
    return None


def load_config() -> AppConfig:
    env_file = _resolve_env_file()
    values = _parse_env_file(env_file) if env_file else {}
    api_key = values.get("openai_api_key") or values.get("apikey", "")
    api_url = values.get("openai_base_url") or values.get("apiurl", "https://api.openai.com/v1")
    model = values.get("model_name") or values.get("model", "gpt-4o-mini")
    return AppConfig(
        api_key=api_key,
        api_url=api_url.rstrip("/"),
        model=model,
        memory_path=REPO_ROOT / "pet_memory.json",
    )
