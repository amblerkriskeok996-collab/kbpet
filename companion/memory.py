from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .state import PetState


class MemoryStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}

    def save(self, state: PetState, history: list[dict[str, Any]]) -> None:
        payload = {
            "state": asdict(state),
            "history": history[-40:],
        }
        self.path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
