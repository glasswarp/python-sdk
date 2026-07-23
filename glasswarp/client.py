"""Glasswarp API client."""

from __future__ import annotations

import base64
import os
import time
from dataclasses import asdict, fields
from typing import Any, Optional, Sequence, Union

import httpx

from glasswarp.types import (
    ApiKey,
    InputEvent,
    ObserveResult,
    Rig,
    Screenshot,
    Session,
    StreamConnection,
    Target,
)

DEFAULT_BASE_URL = "https://signal.glasswarp.com"

# Input batches count each event against ~30/sec sustained (burst 60).
_INPUT_429_RETRIES = 8


def _session_from_api(data: dict[str, Any]) -> Session:
    """Build a Session from API JSON, ignoring unknown keys (forward-compatible)."""
    allowed = {f.name for f in fields(Session)}
    return Session(**{k: v for k, v in data.items() if k in allowed})


class GlasswarpError(Exception):
    """Raised when the API returns a non-2xx status."""

    def __init__(
        self,
        status: int,
        message: str,
        *,
        body: dict[str, Any] | None = None,
        retry_after_ms: int | None = None,
    ) -> None:
        self.status = status
        self.message = message
        self.body = body or {}
        self.retry_after_ms = retry_after_ms
        super().__init__(f"[{status}] {message}")


class GlasswarpClient:
    """Synchronous client for the Glasswarp Platform API.

    Usage::

        from glasswarp import GlasswarpClient

        gw = GlasswarpClient(api_key="gw_live_sk_REPLACE_WITH_YOUR_KEY")
        rigs = gw.list_rigs()
        session = gw.create_session(rig_id=rigs[0].id)
        screenshot = gw.screenshot(session.session_id)
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = 30.0,
    ) -> None:
        self.api_key = api_key or os.environ.get("GLASSWARP_API_KEY", "")
        if not self.api_key:
            raise ValueError(
                "api_key is required — pass it or set GLASSWARP_API_KEY"
            )
        self.base_url = (base_url or os.environ.get("GLASSWARP_BASE_URL", DEFAULT_BASE_URL)).rstrip("/")
        self._http = httpx.Client(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=timeout,
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "GlasswarpClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    # ── Helpers ──────────────────────────────────────────────────────────

    def _json(self, response: httpx.Response) -> dict:
        if response.status_code >= 400:
            body: dict[str, Any] = {}
            try:
                parsed = response.json()
                if isinstance(parsed, dict):
                    body = parsed
                msg = body.get("error") or body.get("message") or response.text
            except Exception:
                msg = response.text
            retry_ms: int | None = None
            raw_ms = body.get("retry_after_ms")
            if isinstance(raw_ms, (int, float)) and raw_ms > 0:
                retry_ms = int(raw_ms)
            else:
                hdr = response.headers.get("Retry-After")
                if hdr:
                    try:
                        retry_ms = max(50, int(float(hdr) * 1000))
                    except ValueError:
                        pass
            raise GlasswarpError(
                response.status_code,
                str(msg),
                body=body,
                retry_after_ms=retry_ms,
            )
        return response.json()

    # ── Rigs ─────────────────────────────────────────────────────────────

    def list_rigs(self) -> list[Rig]:
        """List all rigs accessible to this API key."""
        data = self._json(self._http.get("/v1/rigs"))
        return [Rig(**r) for r in data.get("rigs", [])]

    def get_rig(self, rig_id: str) -> Rig:
        """Get details for a single rig."""
        data = self._json(self._http.get(f"/v1/rigs/{rig_id}"))
        return Rig(**data)

    # ── Sessions ─────────────────────────────────────────────────────────

    def create_session(
        self,
        rig_id: str,
        mode: str = "desktop",
        *,
        idle_timeout_seconds: int | None = None,
    ) -> Session:
        """Start a new API session on a rig.

        ``idle_timeout_seconds`` (60–3600, default 900 / 15m) is how long the
        session may sit with no screenshot/observe/input before the server ends
        it automatically. Longer idle = more wall-clock billed minutes.
        """
        body: dict = {"rig_id": rig_id, "mode": mode}
        if idle_timeout_seconds is not None:
            body["idle_timeout_seconds"] = idle_timeout_seconds
        data = self._json(self._http.post("/v1/sessions", json=body))
        return _session_from_api(data)

    def get_session(self, session_id: str) -> Session:
        """Get the current state of a session."""
        data = self._json(self._http.get(f"/v1/sessions/{session_id}"))
        return _session_from_api(data)

    def list_sessions(self) -> list[Session]:
        """List all active sessions for this API key's owner."""
        data = self._json(self._http.get("/v1/sessions"))
        return [_session_from_api(s) for s in data.get("sessions", [])]

    def end_session(self, session_id: str, *, keep_apps: bool = False) -> dict:
        """End a session (triggers safety_restore on the host).

        By default, apps launched via :meth:`launch_app` are killed. Pass
        ``keep_apps=True`` to leave them running (useful for demos that should
        leave Paint or Notepad open on the desktop).
        """
        path = f"/v1/sessions/{session_id}"
        if keep_apps:
            path += "?keep_apps=1"
        return self._json(self._http.request("DELETE", path))

    # ── Screenshot ───────────────────────────────────────────────────────

    def screenshot(
        self,
        session_id: str,
        *,
        max_width: int | None = None,
        quality: int | None = None,
        x: int | None = None,
        y: int | None = None,
        w: int | None = None,
        h: int | None = None,
    ) -> Screenshot:
        """Capture a JPEG of the current screen (from the host last-frame buffer).

        Capture stays at native desktop resolution (including 4K). Pass
        ``max_width`` / ``quality`` to downscale on the host for faster LLM
        ingest. Pass ``x,y,w,h`` for a ROI crop in native capture coords (VP0).
        Click coordinates should use ``native_width`` / ``native_height``.
        """
        params: dict[str, int] = {}
        if max_width is not None:
            params["max_width"] = max_width
        if quality is not None:
            params["quality"] = quality
        if x is not None and y is not None and w is not None and h is not None:
            params["x"] = x
            params["y"] = y
            params["w"] = w
            params["h"] = h

        response = self._http.get(
            f"/v1/sessions/{session_id}/screenshot",
            params=params or None,
        )
        if response.status_code >= 400:
            try:
                msg = response.json().get("error", response.text)
            except Exception:
                msg = response.text
            raise GlasswarpError(response.status_code, msg)

        width = int(response.headers.get("X-Screenshot-Width", "0"))
        height = int(response.headers.get("X-Screenshot-Height", "0"))
        return Screenshot(
            jpeg=response.content,
            width=width,
            height=height,
            timestamp=int(response.headers.get("X-Screenshot-Timestamp", "0")),
            native_width=int(
                response.headers.get("X-Screenshot-Native-Width", str(width))
            ),
            native_height=int(
                response.headers.get("X-Screenshot-Native-Height", str(height))
            ),
            capture_mode=str(
                response.headers.get("X-Capture-Mode") or "unknown"
            ),
        )

    def dirty_rects(self, session_id: str) -> dict:
        """Return accumulated DXGI dirty rects since last poll (VP0).

        Each rect is ``[x, y, w, h]`` in capture-buffer coordinates. When
        ``available`` is False (GDI capture fallback), dirty is unknown —
        treat as assume-changed, not unchanged. Empty ``rects`` with
        ``available`` True means no visual change since the previous take.
        """
        return self._json(self._http.get(f"/v1/sessions/{session_id}/dirty"))

    def list_targets(self, session_id: str) -> list[Target]:
        """Return sparse click targets (VP0.5). Empty until host UIA (P8)."""
        data = self._json(self._http.get(f"/v1/sessions/{session_id}/targets"))
        return [_parse_target(t) for t in (data.get("targets") or [])]

    def observe(
        self,
        session_id: str,
        *,
        max_width: int | None = None,
        quality: int | None = None,
        x: int | None = None,
        y: int | None = None,
        w: int | None = None,
        h: int | None = None,
        mark: bool = True,
        image: bool = True,
        targets: Sequence[Target] | None = None,
    ) -> ObserveResult:
        """One-RTT observe: JPEG + dirty + targets (+ structured text).

        Set ``image=False`` for text/targets-only verification (no JPEG) —
        much faster when you only need to check dialog state or focus.

        If ``targets`` is passed (e.g. client CV/grid), those override the
        host list and are used for optional SoM marking when ``mark=True``.
        """
        from glasswarp.types import ObserveText

        params: dict[str, int] = {}
        if max_width is not None:
            params["max_width"] = max_width
        if quality is not None:
            params["quality"] = quality
        if x is not None and y is not None and w is not None and h is not None:
            params["x"] = x
            params["y"] = y
            params["w"] = w
            params["h"] = h
        if mark and image:
            params["mark"] = 1
        if not image:
            params["image"] = 0

        data = self._json(
            self._http.get(
                f"/v1/sessions/{session_id}/observe",
                params=params or None,
            )
        )
        jpeg_b64 = data.get("jpeg_base64") or ""
        jpeg = base64.b64decode(jpeg_b64) if jpeg_b64 else b""
        host_targets = [_parse_target(t) for t in (data.get("targets") or [])]
        resolved = list(targets) if targets is not None else host_targets
        marked = bool(data.get("marked"))
        if image and mark and resolved and (targets is not None or not marked):
            from glasswarp.grounding import som_annotate

            jpeg = som_annotate(
                jpeg,
                resolved,
                native_width=int(data.get("native_width") or data.get("width") or 1),
                native_height=int(
                    data.get("native_height") or data.get("height") or 1
                ),
            )
            marked = True

        text_raw = data.get("text") or {}
        text = ObserveText(
            window_title=str(text_raw.get("window_title") or ""),
            window_role=str(text_raw.get("window_role") or ""),
            targets=list(text_raw.get("targets") or []),
            summary=str(text_raw.get("summary") or ""),
        )

        return ObserveResult(
            jpeg=jpeg,
            width=int(data.get("width") or 0),
            height=int(data.get("height") or 0),
            native_width=int(data.get("native_width") or data.get("width") or 0),
            native_height=int(
                data.get("native_height") or data.get("height") or 0
            ),
            timestamp=int(data.get("timestamp") or 0),
            dirty=data.get("dirty"),
            targets=resolved,
            marked=marked,
            changed=bool(data.get("changed", True)),
            capture_mode=str(data.get("capture_mode") or "unknown"),
            text=text,
            timing=data.get("timing"),
        )

    def click_target(
        self,
        session_id: str,
        target: Union[Target, str],
        *,
        targets: Sequence[Target] | None = None,
        button: str = "left",
    ) -> dict:
        """Click the center of a grounding target (by object or id)."""
        if isinstance(target, Target):
            t = target
        else:
            pool = list(targets or [])
            if not pool:
                pool = self.list_targets(session_id)
            match = next((x for x in pool if x.id == target), None)
            if match is None:
                raise GlasswarpError(400, f"Unknown target id: {target}")
            t = match
        cx, cy = t.center
        return self.click(session_id, x=cx, y=cy, button=button)

    # ── Stream ───────────────────────────────────────────────────────────

    def stream(self, session_id: str) -> StreamConnection:
        """Get WebRTC signaling credentials for a live 60fps video stream.

        Returns connection details including a ready-to-use WebSocket URL.
        Connect to ``connect_url``, send an SDP OFFER, receive an ANSWER,
        and exchange ICE candidates to start receiving H.264 video.
        """
        data = self._json(self._http.get(f"/v1/sessions/{session_id}/stream"))
        return StreamConnection(**data)

    # ── Apps ─────────────────────────────────────────────────────────────

    def launch_app(
        self,
        session_id: str,
        path: str,
        args: list[str] | None = None,
    ) -> dict:
        """Spawn an application on the remote rig (e.g. ``notepad.exe``).

        Returns ``{"ok": True, "pid": <int>}``. Tracked PIDs are killed on
        ``end_session`` or via :meth:`kill_app`.
        """
        body: dict = {"path": path}
        if args is not None:
            body["args"] = args
        return self._json(
            self._http.post(f"/v1/sessions/{session_id}/app/launch", json=body)
        )

    def kill_app(self, session_id: str, pid: int | None = None) -> dict:
        """Kill apps launched via :meth:`launch_app` in this session.

        Pass ``pid`` to kill one process; omit to kill all session-launched apps.
        """
        body: dict = {}
        if pid is not None:
            body["pid"] = pid
        return self._json(
            self._http.post(f"/v1/sessions/{session_id}/app/kill", json=body)
        )

    # ── Input ────────────────────────────────────────────────────────────

    def send_input(
        self, session_id: str, events: list[InputEvent | dict]
    ) -> dict:
        """Send input events (mouse, keyboard) to the session's rig.

        Accepts typed event dataclasses or plain dicts (same JSON shape as REST).

        Retries on HTTP 429 (input event rate limit) using ``retry_after_ms``.
        Each event in the batch counts toward the limit — keep batches modest
        (≤ ~30) or space calls when flooding clicks.
        """
        payload = [e if isinstance(e, dict) else asdict(e) for e in events]
        path = f"/v1/sessions/{session_id}/input"
        last_err: GlasswarpError | None = None
        for attempt in range(_INPUT_429_RETRIES):
            try:
                return self._json(
                    self._http.post(path, json={"events": payload})
                )
            except GlasswarpError as exc:
                if exc.status != 429 or attempt + 1 >= _INPUT_429_RETRIES:
                    raise
                last_err = exc
                wait_s = (exc.retry_after_ms or 250) / 1000.0
                time.sleep(min(5.0, max(0.05, wait_s)))
        assert last_err is not None
        raise last_err

    def click(
        self,
        session_id: str,
        x: Optional[int] = None,
        y: Optional[int] = None,
        button: str = "left",
    ) -> dict:
        """Convenience: click at (x, y)."""
        from glasswarp.types import MouseClick
        return self.send_input(session_id, [MouseClick(button=button, x=x, y=y)])  # type: ignore[arg-type]

    def type_text(self, session_id: str, text: str) -> dict:
        """Convenience: type a string."""
        from glasswarp.types import TypeText
        return self.send_input(session_id, [TypeText(text=text)])

    def key_press(self, session_id: str, key: str) -> dict:
        """Convenience: press and release a key."""
        from glasswarp.types import KeyPress
        return self.send_input(session_id, [KeyPress(key=key)])

    def move_mouse(self, session_id: str, x: int, y: int) -> dict:
        """Convenience: move the mouse cursor."""
        from glasswarp.types import MouseMove
        return self.send_input(session_id, [MouseMove(x=x, y=y)])

    def mouse_down(
        self,
        session_id: str,
        x: int,
        y: int,
        button: str = "left",
    ) -> dict:
        """Press a mouse button at (x, y) without releasing (start of a drag)."""
        from glasswarp.types import MouseDown
        return self.send_input(
            session_id, [MouseDown(button=button, x=x, y=y)]  # type: ignore[arg-type]
        )

    def mouse_up(
        self,
        session_id: str,
        x: int,
        y: int,
        button: str = "left",
    ) -> dict:
        """Release a mouse button at (x, y) (end of a drag)."""
        from glasswarp.types import MouseUp
        return self.send_input(
            session_id, [MouseUp(button=button, x=x, y=y)]  # type: ignore[arg-type]
        )

    def drag(
        self,
        session_id: str,
        x0: int,
        y0: int,
        x1: int,
        y1: int,
        *,
        button: str = "left",
        steps: int = 12,
    ) -> dict:
        """Drag from (x0,y0) to (x1,y1) with intermediate moves (native coords)."""
        from glasswarp.types import MouseDown, MouseMove, MouseUp

        steps = max(2, steps)
        events: list = [MouseDown(button=button, x=x0, y=y0)]
        for i in range(1, steps + 1):
            t = i / steps
            events.append(
                MouseMove(
                    x=int(round(x0 + (x1 - x0) * t)),
                    y=int(round(y0 + (y1 - y0) * t)),
                )
            )
        events.append(MouseUp(button=button, x=x1, y=y1))
        return self.send_input(session_id, events)  # type: ignore[arg-type]

    def scroll(self, session_id: str, dx: int = 0, dy: int = 0) -> dict:
        """Convenience: scroll the mouse wheel."""
        from glasswarp.types import MouseScroll
        return self.send_input(session_id, [MouseScroll(dx=dx, dy=dy)])


def _parse_target(raw: dict) -> Target:
    return Target(
        id=str(raw["id"]),
        x=int(raw["x"]),
        y=int(raw["y"]),
        w=int(raw["w"]),
        h=int(raw["h"]),
        role=raw.get("role"),
        name=raw.get("name"),
        source=raw.get("source"),
        focused=bool(raw.get("focused")),
        masked=bool(raw.get("masked")),
        value=raw.get("value"),
    )