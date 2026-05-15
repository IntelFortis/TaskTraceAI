"""Session recorder — captures agent runs as animated demo GIFs.

Uses only PIL (already a dependency via pillow). No extra deps needed.
"""

from __future__ import annotations

import textwrap
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class SessionRecorder:
    """Records agent steps and composes an animated demo GIF.

    Usage:
        recorder = SessionRecorder(output_dir=Path("demos"))
        config = AgentConfig(step_callback=lambda step: recorder.record_step(step))
        agent = Agent(...)
        result = await agent.run(task)
        gif_path = recorder.finish()
    """

    def __init__(self, output_dir: Path | str = "demos", frame_duration: int = 1500):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.frame_duration = frame_duration  # ms per frame
        self._steps: list[dict[str, str]] = []
        self._started_at: str = ""
        self._task: str = ""

    def record_step(self, step: Any) -> None:
        """Called for each agent step via AgentConfig.step_callback."""
        if not self._started_at:
            self._started_at = datetime.now(timezone.utc).isoformat()
        self._steps.append({
            "step_num": str(step.step_num),
            "thought": getattr(step, "thought", "")[:300],
            "action": getattr(step, "action", "") or "—",
            "observation": (getattr(step, "observation", "") or "")[:400],
        })

    def set_task(self, task: str) -> None:
        self._task = task

    def finish(self, filename: str | None = None) -> Path:
        """Compose all recorded steps into an animated GIF. Returns output path."""
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            raise RuntimeError("Pillow is required for demo recording: pip install pillow")

        if not self._steps:
            raise RuntimeError("No steps recorded — did you forget to set step_callback?")

        if filename is None:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"tasktraceai_demo_{ts}.gif"

        frames: list[Image.Image] = []

        # Build a title frame
        frames.append(self._render_title(Image, ImageDraw))

        # Build one frame per step
        for i, step in enumerate(self._steps):
            frame = self._render_step(i + 1, step, Image, ImageDraw)
            frames.append(frame)

        # Build summary frame
        frames.append(self._render_summary(Image, ImageDraw))

        output_path = self.output_dir / filename
        frames[0].save(
            output_path,
            save_all=True,
            append_images=frames[1:],
            duration=self.frame_duration,
            loop=0,
            optimize=False,
        )
        return output_path

    def _get_font(self, ImageDraw, size: int = 14):
        """Try to load a reasonable font, fall back to default."""
        try:
            from PIL import ImageFont
            # Try common monospace fonts
            for name in ["Consolas", "Courier New", "DejaVuSansMono", "monospace"]:
                try:
                    return ImageFont.truetype(name, size)
                except (OSError, IOError):
                    continue
        except ImportError:
            pass
        return ImageFont.load_default()

    def _render_title(self, Image, ImageDraw):
        W, H = 900, 520
        bg = (25, 25, 35)
        img = Image.new("RGB", (W, H), bg)
        draw = ImageDraw.Draw(img)
        font_title = self._get_font(ImageDraw, 28)
        font_body = self._get_font(ImageDraw, 14)

        draw.text((50, 120), "TaskTraceAI Demo", fill=(0, 200, 200), font=font_title)
        if self._task:
            wrapped = textwrap.fill(f"Task: {self._task}", width=70)
            draw.text((50, 180), wrapped, fill=(200, 200, 200), font=font_body)
        draw.text((50, 300), f"Steps: {len(self._steps)} | Generated: {self._started_at[:19]}",
                  fill=(150, 150, 150), font=font_body)
        draw.text(
            (50, 400),
            "TaskTraceAI",
            fill=(100, 100, 100),
            font=font_body,
        )
        return img

    def _render_step(self, frame_num: int, step: dict, Image, ImageDraw):
        W, H = 900, 520
        bg = (25, 25, 35)
        img = Image.new("RGB", (W, H), bg)
        draw = ImageDraw.Draw(img)
        font_header = self._get_font(ImageDraw, 18)
        font_body = self._get_font(ImageDraw, 13)
        font_small = self._get_font(ImageDraw, 11)

        # Header
        draw.text((20, 12), f"Step {step['step_num']} / {len(self._steps)}  |  {step['action']}",
                  fill=(0, 200, 200), font=font_header)
        draw.line([(20, 42), (W - 20, 42)], fill=(60, 60, 80))

        # Left column: thought
        y = 52
        draw.text((20, y), "THOUGHT", fill=(180, 180, 100), font=font_small)
        y += 20
        thought_lines = textwrap.fill(step["thought"], width=55)
        for line in thought_lines.split("\n")[:8]:
            draw.text((20, y), line, fill=(220, 220, 220), font=font_body)
            y += 20

        # Right column: observation
        y = 52
        draw.text((480, y), "OBSERVATION", fill=(100, 200, 100), font=font_small)
        y += 20
        obs_lines = textwrap.fill(step["observation"], width=50)
        for line in obs_lines.split("\n")[:12]:
            draw.text((480, y), line, fill=(180, 180, 220), font=font_body)
            y += 18

        # Progress bar
        bar_y = H - 30
        draw.rectangle([(20, bar_y), (W - 20, bar_y + 8)], outline=(80, 80, 80))
        progress = frame_num / len(self._steps)
        bar_w = int((W - 40) * progress)
        draw.rectangle([(20, bar_y), (20 + bar_w, bar_y + 8)], fill=(0, 180, 180))

        progress_text = f"Progress: {frame_num}/{len(self._steps)}"
        draw.text((W - 200, bar_y - 18), progress_text, fill=(150, 150, 150), font=font_small)

        return img

    def _render_summary(self, Image, ImageDraw):
        W, H = 900, 520
        bg = (25, 25, 35)
        img = Image.new("RGB", (W, H), bg)
        draw = ImageDraw.Draw(img)
        font_title = self._get_font(ImageDraw, 28)
        font_body = self._get_font(ImageDraw, 14)

        draw.text((50, 150), "Task Complete!", fill=(0, 220, 100), font=font_title)
        draw.text((50, 220), f"Total steps: {len(self._steps)}", fill=(200, 200, 200), font=font_body)
        draw.text((50, 260), f"Completed: {self._started_at[:19]}", fill=(150, 150, 150), font=font_body)

        # Tool usage summary
        tools_used: dict[str, int] = {}
        for s in self._steps:
            action = s["action"]
            tools_used[action] = tools_used.get(action, 0) + 1

        y = 320
        draw.text((50, y), "Tools used:", fill=(180, 180, 180), font=font_body)
        for tool, count in tools_used.items():
            y += 22
            draw.text((70, y), f"{tool}: {count}x", fill=(200, 200, 200), font=font_body)

        return img
