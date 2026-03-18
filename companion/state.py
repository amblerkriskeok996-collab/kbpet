from __future__ import annotations

from dataclasses import dataclass
from typing import Any


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


@dataclass(slots=True)
class PetState:
    name: str = "Kirbo"
    mood: str = "curious"
    mode: str = "wander"
    hunger: float = 2.0
    intimacy: float = 1.0
    energy: float = 7.0
    boredom: float = 3.0
    last_comment: str = "正在巡视桌面。"

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "PetState":
        if not payload:
            return cls()
        return cls(
            name=str(payload.get("name", "Kirbo")),
            mood=str(payload.get("mood", "curious")),
            mode=str(payload.get("mode", "wander")),
            hunger=float(payload.get("hunger", 2.0)),
            intimacy=float(payload.get("intimacy", 1.0)),
            energy=float(payload.get("energy", 7.0)),
            boredom=float(payload.get("boredom", 3.0)),
            last_comment=str(payload.get("last_comment", "正在巡视桌面。")),
        )

    def apply_tick(self, observation: dict[str, Any]) -> None:
        idle_seconds = float(observation.get("idle_seconds", 0.0))
        active_title = str(observation.get("active_window", "")).lower()

        self.hunger = clamp(self.hunger + 0.02, 0.0, 10.0)
        self.boredom = clamp(self.boredom + 0.015, 0.0, 10.0)
        self.energy = clamp(self.energy - 0.01, 0.0, 10.0)

        if any(token in active_title for token in ("code", "cursor", "terminal", "powershell", "cmd")):
            self.mode = "supervisor"
            self.mood = "focused"
            self.boredom = clamp(self.boredom - 0.04, 0.0, 10.0)
        elif idle_seconds > 120:
            self.mode = "hungry"
            self.mood = "needy"
            self.hunger = clamp(self.hunger + 0.05, 0.0, 10.0)
        else:
            self.mode = "wander"
            if self.hunger > 7:
                self.mood = "hungry"
            elif self.energy < 3:
                self.mood = "sleepy"
            else:
                self.mood = "curious"

        cpu_percent = float(observation.get("cpu_percent", 0.0))
        if cpu_percent > 80:
            self.last_comment = "你的机器有点喘，我先轻点闹。"
        elif self.mode == "supervisor":
            self.last_comment = "检测到你在写代码，我切到监督模式。"
        elif self.mode == "hungry":
            self.last_comment = "你太久没理我了，我开始找东西吃。"

    def apply_affection(self, amount: float, comment: str) -> None:
        self.intimacy = clamp(self.intimacy + amount, 0.0, 10.0)
        self.boredom = clamp(self.boredom - amount * 0.6, 0.0, 10.0)
        self.last_comment = comment

    def feed(self, comment: str) -> None:
        self.hunger = clamp(self.hunger - 2.0, 0.0, 10.0)
        self.energy = clamp(self.energy + 0.8, 0.0, 10.0)
        self.mood = "happy"
        self.last_comment = comment
