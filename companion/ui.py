from __future__ import annotations

import random
import time
import tkinter as tk
from pathlib import Path
from tkinter import simpledialog

from .brain import AgentBrain
from .config import load_config
from .memory import MemoryStore
from .state import PetState


ASSET_DIR = Path(__file__).resolve().parents[1] / "assets"
FRAME_COUNTS = {
    "sleep": 3,
    "eat": 12,
    "walk_left": 10,
    "walk_right": 10,
    "idle": 4,
    "idle2": 48,
    "fall": 20,
    "hold": 5,
}
FRAME_INTERVALS = {
    "sleep": 0.35,
    "eat": 0.15,
    "walk_left": 0.15,
    "walk_right": 0.15,
    "idle": 0.25,
    "idle2": 0.18,
    "fall": 0.12,
    "hold": 0.1,
}
FILE_MAP = {
    "sleep": "sleep.gif",
    "eat": "eat.gif",
    "walk_left": "walkleft.gif",
    "walk_right": "walkright.gif",
    "idle": "idle.gif",
    "idle2": "idle2.gif",
    "fall": "fall.gif",
    "hold": "hold.gif",
}


def _draw_rounded_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    radius: float,
    **kwargs: object,
) -> int:
    points = [
        x1 + radius,
        y1,
        x2 - radius,
        y1,
        x2,
        y1,
        x2,
        y1 + radius,
        x2,
        y2 - radius,
        x2,
        y2,
        x2 - radius,
        y2,
        x1 + radius,
        y2,
        x1,
        y2,
        x1,
        y2 - radius,
        x1,
        y1 + radius,
        x1,
        y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=24, **kwargs)


class PetApp:
    def __init__(self) -> None:
        self.config = load_config()
        self.memory = MemoryStore(self.config.memory_path)
        saved = self.memory.load()
        self.state = PetState.from_dict(saved.get("state", {}))
        self.brain = AgentBrain(self.config, self.memory, self.state)

        self.window = tk.Tk()
        self.window.title("AI Companion Pet")
        self.window.config(bg="magenta")
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.wm_attributes("-transparentcolor", "magenta")

        self.frames = self._load_frames()
        self.current_action = "idle"
        self.current_frame = self.frames[self.current_action][0]
        self.last_action_time = time.time()
        self.last_change_time = time.time()
        self.action_duration = 4.0
        self.thinking_until = 0.0
        self.talking_until = 0.0
        self.bubble_visible_until = 0.0
        self.last_user_message = ""
        self.pending_chat = False

        self.width = 200
        self.height = 168
        self.screen_w = self.window.winfo_screenwidth()
        self.screen_h = self.window.winfo_screenheight()

        self.x = float((self.screen_w - self.width) / 2)
        self.y = float(self.screen_h - self.height - 48)
        self.vel_x = 0.0
        self.vel_y = 0.0
        self.gravity = 0.22
        self.bounce_factor = 0.55
        self.side_bounce_factor = 0.72
        self.ground_level = self.screen_h - self.height - 24
        self.is_falling = False

        self.dragging = False
        self.drag_moved = False
        self.press_ts = 0.0
        self.start_x = 0
        self.start_y = 0
        self.drag_offset_x = 0
        self.drag_offset_y = 0
        self.last_drag_positions: list[tuple[float, int, int]] = []
        self.max_drag_samples = 5

        self.canvas = tk.Canvas(
            self.window,
            width=self.width,
            height=self.height,
            bg="magenta",
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack()
        self.image_id = self.canvas.create_image(self.width // 2, 116, image=self.current_frame)
        self.bubble_shadow_id = _draw_rounded_rect(
            self.canvas,
            11,
            11,
            191,
            67,
            18,
            fill="#d46b8d",
            outline="",
            stipple="gray50",
        )
        self.bubble_id = _draw_rounded_rect(
            self.canvas,
            8,
            8,
            188,
            64,
            18,
            fill="#fffaf6",
            outline="#ef9fba",
            width=2,
        )
        self.bubble_tail_shadow_id = self.canvas.create_polygon(
            54,
            64,
            70,
            64,
            61,
            79,
            fill="#d46b8d",
            outline="",
            stipple="gray50",
        )
        self.bubble_tail_id = self.canvas.create_polygon(
            51,
            61,
            67,
            61,
            58,
            76,
            fill="#fffaf6",
            outline="#ef9fba",
            width=2,
            joinstyle="round",
        )
        self.text_id = self.canvas.create_text(
            92,
            36,
            text=self._format_bubble(self.state.last_comment),
            fill="#5a3141",
            font=("Microsoft YaHei UI", 8, "bold"),
            width=126,
        )
        self.status_id = self.canvas.create_text(
            100,
            158,
            text="",
            fill="#6d4c58",
            font=("Consolas", 8),
        )
        self.badge_id = self.canvas.create_text(
            161,
            24,
            text="",
            fill="#8f4d65",
            font=("Consolas", 8, "bold"),
        )
        self.badge_bg_id = _draw_rounded_rect(
            self.canvas,
            143,
            14,
            178,
            32,
            9,
            fill="#ffe3ec",
            outline="",
        )
        self.canvas.tag_raise(self.badge_bg_id, self.bubble_id)
        self.canvas.tag_raise(self.badge_id, self.badge_bg_id)

        self.window.geometry(f"{self.width}x{self.height}+{int(self.x)}+{int(self.y)}")
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<Double-Button-1>", self._chat_event)
        self.canvas.bind("<Button-2>", self._feed)
        self.canvas.bind("<Button-3>", self._right_click_menu)

    def run(self) -> None:
        self.brain.start()
        self._render_loop()
        self._brain_loop()
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.window.mainloop()

    def close(self) -> None:
        if getattr(self, "brain", None) is not None:
            self.brain.stop()
        if getattr(self, "window", None) is not None and self.window.winfo_exists():
            self.window.destroy()

    def _load_frames(self) -> dict[str, list[tk.PhotoImage]]:
        frames: dict[str, list[tk.PhotoImage]] = {}
        for action, file_name in FILE_MAP.items():
            path = ASSET_DIR / file_name
            frames[action] = [
                tk.PhotoImage(file=str(path), format=f"gif -index {index}").subsample(2, 2)
                for index in range(FRAME_COUNTS[action])
            ]
        return frames

    def _on_press(self, event: tk.Event) -> None:
        self.dragging = True
        self.drag_moved = False
        self.press_ts = time.time()
        self.start_x = event.x_root
        self.start_y = event.y_root
        self.drag_offset_x = event.x_root - int(self.x)
        self.drag_offset_y = event.y_root - int(self.y)
        self.vel_x = 0.0
        self.vel_y = 0.0
        self.last_drag_positions = []
        self.current_action = "hold"
        self.last_action_time = time.time()
        self.state.last_comment = "欸，要抱我起来嘛"
        self._show_bubble(4.0)

    def _on_drag(self, event: tk.Event) -> None:
        if not self.dragging:
            return
        if abs(event.x_root - self.start_x) > 4 or abs(event.y_root - self.start_y) > 4:
            self.drag_moved = True
        self.x = float(event.x_root - self.drag_offset_x)
        self.y = float(event.y_root - self.drag_offset_y)
        self.start_x = event.x_root
        self.start_y = event.y_root
        self.last_drag_positions.append((time.time(), event.x_root, event.y_root))
        if len(self.last_drag_positions) > self.max_drag_samples:
            self.last_drag_positions.pop(0)
        self.window.geometry(f"{self.width}x{self.height}+{int(self.x)}+{int(self.y)}")

    def _on_release(self, _: tk.Event) -> None:
        self.dragging = False

        if len(self.last_drag_positions) >= 2:
            t1, x1, y1 = self.last_drag_positions[-2]
            t2, x2, y2 = self.last_drag_positions[-1]
            dt = t2 - t1
            if dt > 0:
                self.vel_x = max(-2.0, min(2.0, (x2 - x1) / dt * 0.008))
                self.vel_y = max(-3.5, min(3.5, (y2 - y1) / dt * 0.008))
                self.state.last_comment = "哦呀，要干嘛呀 (๑•̀ㅁ•́๑)"
                self._show_bubble(5.0)
                self.brain.submit_interaction("drag_release", "主人把你拎起来后又放开了")

    def _feed(self, _: tk.Event) -> None:
        self.state.feed("投喂收到啦 (๑´ڡ`๑)")
        self.talking_until = time.time() + 1.5
        self._show_bubble(6.0)
        self.current_action = "eat"
        self.last_action_time = time.time()
        self.brain.submit_interaction("feed", "主人刚刚投喂了你")

    def _chat_event(self, _: tk.Event) -> None:
        self._chat()

    def _chat(self) -> None:
        text = simpledialog.askstring("Talk to Kirbo", "想对桌宠说什么？", parent=self.window)
        if text:
            self.last_user_message = text
            self.pending_chat = True
            self.state.last_comment = "思考中... 咕唧"
            self.state.mode = "chat"
            self.thinking_until = time.time() + 15.0
            self.talking_until = 0.0
            self._show_bubble(15.0)
            self.current_action = "idle2"
            self.last_action_time = time.time()
            self.brain.submit_user_message(text)

    def _right_click_menu(self, event: tk.Event) -> None:
        menu = tk.Menu(self.window, tearoff=0)
        menu.add_command(label="Chat", command=self._chat)
        menu.add_command(label="Feed", command=lambda: self._feed(event))
        menu.add_separator()
        menu.add_command(label="Close", command=self.close)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _brain_loop(self) -> None:
        if self.pending_chat and time.time() > self.thinking_until:
            self.pending_chat = False
            self.state.last_comment = random.choice(
                [
                    "我刚刚发呆了一下，你再说一次嘛",
                    "脑袋转慢了半拍，抱歉呀 (´•ω•̥`)",
                    "咕唧，我有点卡壳了，再聊一次好不好",
                ]
            )
            self.talking_until = time.time() + 3.5
            self._show_bubble(8.0)
            self.current_action = "eat"
            self.last_action_time = time.time()

        while not self.brain.outbox.empty():
            message = self.brain.outbox.get_nowait()
            source = str(message.get("source", "ambient"))
            if self.pending_chat and source != "chat":
                continue
            self.pending_chat = False
            self.state.last_comment = str(message["comment"])
            self.state.mood = str(message["mood"])
            self.state.mode = str(message["intent"])
            self.thinking_until = 0.0
            self.talking_until = time.time() + 3.5
            if source == "ambient":
                self._show_bubble(4.8)
            elif source == "interaction":
                self._show_bubble(6.5)
            else:
                self._show_bubble(9.5)
            self.current_action = self._action_for_mode()
            self.last_action_time = time.time()
        self.window.after(250, self._brain_loop)

    def _render_loop(self) -> None:
        self._step_motion()
        self._update_frame()
        self._redraw()
        self.window.after(33, self._render_loop)

    def _step_motion(self) -> None:
        if self.dragging:
            return

        current_time = time.time()
        if current_time < self.thinking_until:
            self.vel_x *= 0.7
            self.vel_y *= 0.5
            self.y += (self.ground_level - self.y) * 0.08
        elif current_time < self.talking_until:
            self.vel_x *= 0.85
            self.vel_y *= 0.85

        floor_collision = self.y >= self.ground_level
        if floor_collision:
            self.y = self.ground_level
            if self.vel_y > 0:
                self.vel_y = -self.vel_y * self.bounce_factor
            if self.current_action not in ("walk_left", "walk_right"):
                self.vel_x *= 0.90
                if abs(self.vel_x) < 0.06:
                    self.vel_x = 0.0

        if self.state.mode == "supervisor":
            self.vel_x += random.choice([-0.05, 0.05])
            self.y += (24 - self.y) * 0.05
        elif self.state.mode == "hungry":
            self.vel_x += random.choice([-0.08, 0.08])

        self.vel_y += self.gravity
        self.vel_x = max(-1.4, min(1.4, self.vel_x))
        self.vel_y = max(-4.0, min(4.0, self.vel_y))

        self.x += self.vel_x
        self.y += self.vel_y

        if self.x <= 0:
            self.x = 0
            self.vel_x *= -self.side_bounce_factor
        elif self.x + self.width >= self.screen_w:
            self.x = self.screen_w - self.width
            self.vel_x *= -self.side_bounce_factor

        if self.y < 0:
            self.y = 0
            if self.vel_y < 0:
                self.vel_y = -self.vel_y * self.bounce_factor

        if self.y >= self.ground_level:
            self.y = self.ground_level
            if abs(self.vel_y) > 0.9:
                self.vel_y = -self.vel_y * self.bounce_factor
            else:
                self.vel_y = 0.0
            self.is_falling = False
        else:
            self.is_falling = True

        if not self.is_falling and current_time - self.last_change_time > self.action_duration:
            self.last_change_time = current_time
            self.current_action = self._pick_idle_action()
            self.action_duration = 4.0 if self.current_action in ("idle", "idle2") else 3.0
            if self.current_action == "walk_left":
                self.vel_x = -0.8
            elif self.current_action == "walk_right":
                self.vel_x = 0.8
            elif self.current_action in ("eat", "sleep"):
                self.vel_x = 0.0
            self.last_action_time = current_time

        if self.is_falling:
            if self.current_action != "fall":
                self.current_action = "fall"
                self.last_action_time = current_time
        elif self.current_action == "fall":
            self.current_action = self._action_for_mode()
            self.last_action_time = current_time

        self.window.geometry(f"{self.width}x{self.height}+{int(self.x)}+{int(self.y)}")

    def _pick_idle_action(self) -> str:
        if self.state.mode == "supervisor":
            return random.choice(["walk_left", "walk_right", "idle"])
        if self.state.mode == "hungry":
            return random.choice(["eat", "walk_left", "walk_right", "idle2"])
        if self.state.mood == "sleepy":
            return "sleep"
        return random.choice(["idle", "idle2", "walk_left", "walk_right"])

    def _action_for_mode(self) -> str:
        if self.dragging:
            return "hold"
        if self.is_falling:
            return "fall"
        if time.time() < self.thinking_until:
            return "idle2"
        if time.time() < self.talking_until:
            return "eat"
        if self.state.mode == "supervisor":
            return "walk_left" if self.vel_x < 0 else "walk_right"
        if self.state.mode == "hungry":
            return "eat" if abs(self.vel_x) < 0.2 else ("walk_left" if self.vel_x < 0 else "walk_right")
        if self.state.mode == "chat":
            return "idle2"
        if self.state.mood == "sleepy":
            return "sleep"
        return "idle"

    def _update_frame(self) -> None:
        frames = self.frames[self.current_action]
        interval = FRAME_INTERVALS[self.current_action]
        frame_index = int(((time.time() - self.last_action_time) / interval) % len(frames))
        self.current_frame = frames[frame_index]

    def _redraw(self) -> None:
        now = time.time()
        bubble_visible = now < self.bubble_visible_until
        if now < self.thinking_until:
            bubble_fill = "#eef7ff"
            bubble_outline = "#79b8ff"
            shadow_fill = "#92c4ff"
            badge_fill = "#d7ebff"
            badge_text_color = "#4677a8"
            badge_text = "..."
        elif now < self.talking_until:
            bubble_fill = "#fff4da"
            bubble_outline = "#f3ba5d"
            shadow_fill = "#d8a44f"
            badge_fill = "#ffe7b3"
            badge_text_color = "#9b6b16"
            badge_text = "AI"
        else:
            bubble_fill = "#fffaf6"
            bubble_outline = "#ef9fba"
            shadow_fill = "#d46b8d"
            badge_fill = "#ffe3ec"
            badge_text_color = "#8f4d65"
            badge_text = ""

        bubble_state = "normal" if bubble_visible else "hidden"
        self.canvas.itemconfigure(self.bubble_shadow_id, fill=shadow_fill, state=bubble_state)
        self.canvas.itemconfigure(self.bubble_tail_shadow_id, fill=shadow_fill, state=bubble_state)
        self.canvas.itemconfigure(self.bubble_id, fill=bubble_fill, outline=bubble_outline, state=bubble_state)
        self.canvas.itemconfigure(self.bubble_tail_id, fill=bubble_fill, outline=bubble_outline, state=bubble_state)
        self.canvas.itemconfigure(self.image_id, image=self.current_frame)
        self.canvas.itemconfigure(self.text_id, text=self._format_bubble(self.state.last_comment), state=bubble_state)
        self.canvas.itemconfigure(self.badge_bg_id, fill=badge_fill, state=bubble_state)
        self.canvas.itemconfigure(self.badge_id, text=badge_text, fill=badge_text_color, state=bubble_state)
        status = f"{self.state.mode} | hunger {self.state.hunger:.1f} | love {self.state.intimacy:.1f}"
        self.canvas.itemconfigure(self.status_id, text=status)

    @staticmethod
    def _format_bubble(text: str) -> str:
        clean = (text or "...").strip()
        clean = clean[:30]
        return "\n".join(clean[i : i + 10] for i in range(0, len(clean), 10))

    def _show_bubble(self, duration: float) -> None:
        self.bubble_visible_until = time.time() + duration


def run_app() -> None:
    app = PetApp()
    try:
        app.run()
    finally:
        app.close()
