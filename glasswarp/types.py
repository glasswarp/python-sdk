"""Data types for the Glasswarp SDK."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Optional, Union


@dataclass
class Rig:
    id: str
    name: Optional[str]
    online: bool
    gpu: Optional[str]
    os: Optional[str]
    api_access_enabled: bool
    has_active_session: bool


@dataclass
class Session:
    session_id: str
    rig_id: str
    mode: Literal["desktop", "app"]
    status: Literal["active", "ended", "failed"]
    started_at: Optional[str] = None
    action_count: int = 0
    idle_timeout_seconds: Optional[int] = None
    capture_mode: str = "unknown"


@dataclass
class ApiKey:
    id: str
    name: str
    key_prefix: str
    environment: str
    scopes: list[str] = field(default_factory=list)
    allowed_rig_ids: Optional[list[str]] = None
    created_at: Optional[str] = None
    last_used_at: Optional[str] = None
    revoked_at: Optional[str] = None


@dataclass
class Screenshot:
    """`width`/`height` are the JPEG size; `native_*` is the desktop capture size."""

    jpeg: bytes
    width: int
    height: int
    timestamp: int
    native_width: int = 0
    native_height: int = 0
    capture_mode: str = "unknown"


@dataclass
class Target:
    """Sparse click target in *native capture* coordinates (VP0.5 grounding)."""

    id: str
    x: int
    y: int
    w: int
    h: int
    role: Optional[str] = None
    name: Optional[str] = None
    source: Optional[str] = None  # uia | cv | grid | client
    focused: bool = False
    masked: bool = False
    value: Optional[str] = None  # "[redacted]" when masked

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.w // 2, self.y + self.h // 2


@dataclass
class ObserveText:
    """Compact structured text from observe (window + readable targets)."""

    window_title: str = ""
    window_role: str = ""
    targets: list[str] = field(default_factory=list)
    summary: str = ""


@dataclass
class ObserveResult:
    """One-RTT observe: JPEG + dirty + targets (+ structured text)."""

    jpeg: bytes
    width: int
    height: int
    native_width: int
    native_height: int
    timestamp: int
    dirty: Optional[dict[str, Any]] = None
    targets: list[Target] = field(default_factory=list)
    marked: bool = False
    changed: bool = True
    capture_mode: str = "unknown"
    text: Optional[ObserveText] = None
    timing: Optional[dict[str, Any]] = None


@dataclass
class StreamConnection:
    """WebRTC signaling credentials for a live video stream."""
    signaling_url: str
    viewer_token: str
    rig_id: str
    session_id: str
    connect_url: str
    instructions: dict[str, str] = field(default_factory=dict)


# ── Input events ─────────────────────────────────────────────────────────

@dataclass
class MouseMove:
    x: int
    y: int
    type: str = "mouse_move"


@dataclass
class MouseClick:
    button: Literal["left", "right", "middle"] = "left"
    x: Optional[int] = None
    y: Optional[int] = None
    type: str = "mouse_click"


@dataclass
class MouseDown:
    button: Literal["left", "right", "middle"] = "left"
    x: Optional[int] = None
    y: Optional[int] = None
    type: str = "mouse_down"


@dataclass
class MouseUp:
    button: Literal["left", "right", "middle"] = "left"
    x: Optional[int] = None
    y: Optional[int] = None
    type: str = "mouse_up"


@dataclass
class MouseScroll:
    dx: int = 0
    dy: int = 0
    type: str = "mouse_scroll"


@dataclass
class KeyPress:
    key: str = ""
    type: str = "key_press"


@dataclass
class KeyDown:
    key: str = ""
    type: str = "key_down"


@dataclass
class KeyUp:
    key: str = ""
    type: str = "key_up"


@dataclass
class TypeText:
    text: str = ""
    type: str = "type_text"


InputEvent = Union[
    MouseMove, MouseClick, MouseDown, MouseUp, MouseScroll, KeyPress, KeyDown, KeyUp, TypeText
]
