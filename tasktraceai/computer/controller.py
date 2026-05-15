"""Computer control — screen capture, mouse, and keyboard automation."""

import platform
from dataclasses import dataclass

IS_WINDOWS = platform.system() == "Windows"
IS_MAC = platform.system() == "Darwin"
IS_LINUX = platform.system() == "Linux"


@dataclass
class ScreenSize:
    width: int
    height: int


class ComputerController:
    """Cross-platform computer control with screen capture and input automation.

    Uses pyautogui for input and mss for fast screen capture.
    Falls back gracefully when dependencies are missing.
    """

    def __init__(self, safe_mode: bool = True):
        self.safe_mode = safe_mode
        self._pyautogui = None
        self._mss = None
        self._init_backends()

    def _init_backends(self):
        try:
            import pyautogui
            pyautogui.FAILSAFE = self.safe_mode
            pyautogui.PAUSE = 0.1
            self._pyautogui = pyautogui
        except ImportError:
            pass

        try:
            import mss
            self._mss = mss.MSS()
        except ImportError:
            pass

    @property
    def available(self) -> bool:
        return self._pyautogui is not None

    @property
    def screen_size(self) -> ScreenSize:
        if self._pyautogui:
            size = self._pyautogui.size()
            return ScreenSize(width=size.width, height=size.height)
        return ScreenSize(width=1920, height=1080)

    async def screenshot(self, region: tuple[int, int, int, int] | None = None) -> "Screenshot":
        """Capture the screen as a Screenshot object."""
        if self._mss:
            monitor = region or self._mss.monitors[1] if len(self._mss.monitors) > 1 else self._mss.monitors[0]
            if region:
                monitor = {"top": region[1], "left": region[0], "width": region[2], "height": region[3]}
            img = self._mss.grab(monitor)
            return Screenshot.from_mss(img)
        elif self._pyautogui:
            img = self._pyautogui.screenshot(region=region)
            return Screenshot.from_pil(img)
        else:
            raise RuntimeError("No screen capture backend available. Install mss or pyautogui.")

    def move(self, x: int, y: int, duration: float = 0.3):
        if self._pyautogui:
            self._pyautogui.moveTo(x, y, duration=duration)

    def click(self, x: int | None = None, y: int | None = None, button: str = "left"):
        if self._pyautogui:
            if x is not None and y is not None:
                self._pyautogui.click(x, y, button=button)
            else:
                self._pyautogui.click(button=button)

    def double_click(self, x: int | None = None, y: int | None = None):
        if self._pyautogui:
            if x is not None and y is not None:
                self._pyautogui.doubleClick(x, y)
            else:
                self._pyautogui.doubleClick()

    def right_click(self, x: int | None = None, y: int | None = None):
        self.click(x, y, button="right")

    def type_text(self, text: str, interval: float = 0.02):
        if self._pyautogui:
            self._pyautogui.typewrite(text, interval=interval)

    def press_key(self, key: str):
        if self._pyautogui:
            self._pyautogui.press(key)

    def hotkey(self, *keys: str):
        if self._pyautogui:
            self._pyautogui.hotkey(*keys)

    def scroll(self, amount: int, x: int | None = None, y: int | None = None):
        if self._pyautogui:
            self._pyautogui.scroll(amount, x, y)

    def drag(self, x1: int, y1: int, x2: int, y2: int, duration: float = 0.5):
        if self._pyautogui:
            self._pyautogui.moveTo(x1, y1)
            self._pyautogui.drag(x2 - x1, y2 - y1, duration=duration)

    def get_mouse_position(self) -> tuple[int, int]:
        if self._pyautogui:
            pos = self._pyautogui.position()
            return (pos.x, pos.y)
        return (0, 0)

    def get_active_window_title(self) -> str:
        if IS_WINDOWS:
            try:
                import ctypes
                user32 = ctypes.windll.user32
                hwnd = user32.GetForegroundWindow()
                length = user32.GetWindowTextLengthW(hwnd)
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                return buf.value
            except Exception:
                return "Unknown"
        return "Unknown"


class Screenshot:
    """Represents a screen capture that can be saved, analyzed, or sent to vision models."""

    def __init__(self, data: bytes, width: int, height: int, format: str = "png"):
        self.data = data
        self.width = width
        self.height = height
        self.format = format
        self.size = (width, height)

    @classmethod
    def from_mss(cls, mss_image) -> "Screenshot":
        import mss.tools
        data = mss.tools.to_png(mss_image.rgb, mss_image.size)
        if data is None:
            raise RuntimeError("Failed to encode screenshot as PNG")
        return cls(data=data, width=mss_image.width, height=mss_image.height)

    @classmethod
    def from_pil(cls, pil_image) -> "Screenshot":
        import io
        buf = io.BytesIO()
        pil_image.save(buf, format="PNG")
        return cls(data=buf.getvalue(), width=pil_image.width, height=pil_image.height)

    def to_pil(self):
        import io
        from PIL import Image
        return Image.open(io.BytesIO(self.data))

    def save(self, path: str):
        with open(path, "wb") as f:
            f.write(self.data)

    def to_base64(self) -> str:
        import base64
        return base64.b64encode(self.data).decode("utf-8")

    def __repr__(self) -> str:
        return f"Screenshot({self.width}x{self.height}, {len(self.data)} bytes)"
