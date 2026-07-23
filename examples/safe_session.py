"""Customer-side session hygiene helpers for examples and templates.

EXAMPLE / CUSTOMER CODE — not platform. Mirrors the checklist in
https://docs.glasswarp.com/guides/safe-agent-sessions

Glasswarp provides consent, indicator, kill switch, audit, Live View.
These helpers are the *brain* layer: budgets, intent logs, allowlists, HITL.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

DOCS_URL = "https://docs.glasswarp.com/guides/safe-agent-sessions"

# Default allowlist for demos (paths are matched case-insensitively by basename
# or full path substring). Override with ALLOWED_APPS=app1.exe,app2.exe
_DEFAULT_ALLOWED_APPS = (
    "notepad.exe",
    "mspaint.exe",
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
)

# Action kinds that should pause when REQUIRE_CONFIRM=1
RISKY_KINDS = frozenset(
    {
        "delete",
        "send",
        "purchase",
        "install",
        "save_as",
        "download",
        "run",
        "admin",
        "security",
        "network",
    }
)


def env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in ("0", "false", "no", "off", "")


def max_steps(default: int = 40) -> int:
    return int(os.environ.get("MAX_STEPS", str(default)))


def max_minutes(default: float | None = None) -> float | None:
    raw = os.environ.get("MAX_MINUTES")
    if raw is None or raw.strip() == "":
        return default
    return float(raw)


def require_confirm() -> bool:
    """When true, confirm_risky() prompts on stdin before risky acts."""
    return env_flag("REQUIRE_CONFIRM", False)


def allowed_apps() -> tuple[str, ...]:
    raw = os.environ.get("ALLOWED_APPS", "").strip()
    if not raw:
        return _DEFAULT_ALLOWED_APPS
    return tuple(p.strip() for p in raw.split(",") if p.strip())


def print_safe_session_banner(*, mode: str = "example") -> None:
    """Print once at process start so demos don't silently skip the checklist."""
    apps = ", ".join(allowed_apps()[:6])
    confirm = "on" if require_confirm() else "off (set REQUIRE_CONFIRM=1 to enable)"
    print(
        "Safe session hygiene (customer/brain — not platform):\n"
        f"  docs: {DOCS_URL}\n"
        f"  mode: {mode}\n"
        f"  MAX_STEPS / MAX_MINUTES via env; REQUIRE_CONFIRM={confirm}\n"
        f"  ALLOWED_APPS (default or env): {apps}\n"
        "  Prefer a dedicated rig; watch Console → Sessions → Live View; always end_session.\n"
        "  Do not put passwords or secrets in prompts.\n"
    )


def log_intent(step: int | str, message: str, **fields: Any) -> None:
    """Record what the agent is about to do (human-auditable)."""
    extra = "".join(f" {k}={v!r}" for k, v in fields.items())
    print(f"  intent[{step}] {message}{extra}")


def is_risky(kind: str | None = None, *, tags: Iterable[str] | None = None) -> bool:
    kinds = {*(tags or [])}
    if kind:
        kinds.add(kind.lower())
    return bool(kinds & RISKY_KINDS) or any(
        k.startswith("risk:") for k in kinds
    )


def confirm_risky(
    description: str,
    *,
    kind: str | None = None,
    tags: Iterable[str] | None = None,
) -> bool:
    """
    Return True if the action may proceed.
    When REQUIRE_CONFIRM=1 and the action is risky, prompt on stdin.
    Showcase demos leave REQUIRE_CONFIRM off so they can run unattended.
    """
    if not is_risky(kind, tags=tags):
        return True
    if not require_confirm():
        log_intent("risk", f"proceed without prompt (REQUIRE_CONFIRM off): {description}")
        return True
    try:
        answer = input(f"Confirm risky action ({kind or 'risk'}): {description} [y/N] ")
    except EOFError:
        return False
    ok = answer.strip().lower() in ("y", "yes")
    log_intent("risk", "approved" if ok else "denied", detail=description)
    return ok


def ensure_app_allowed(app_path: str) -> None:
    """Raise if launch path is outside ALLOWED_APPS."""
    needle = app_path.replace("/", "\\").lower()
    base = needle.rsplit("\\", 1)[-1]
    allowed = allowed_apps()
    for entry in allowed:
        e = entry.lower()
        if e in needle or base == e or base == e.replace(".exe", "") + ".exe":
            return
    raise SystemExit(
        f"App not on allowlist: {app_path!r}\n"
        f"ALLOWED_APPS={','.join(allowed)}\n"
        f"See {DOCS_URL}"
    )


@dataclass
class SessionBudget:
    """Step + wall-clock budget for an agent loop."""

    max_steps: int = 40
    max_minutes: float | None = None
    started_at: float = field(default_factory=time.monotonic)
    step: int = 0

    @classmethod
    def from_env(cls, *, default_steps: int = 40, default_minutes: float | None = None) -> SessionBudget:
        return cls(
            max_steps=max_steps(default_steps),
            max_minutes=max_minutes(default_minutes),
        )

    def tick(self) -> bool:
        """Advance step; return False if budget exhausted."""
        self.step += 1
        if self.step > self.max_steps:
            log_intent(self.step, "stop — MAX_STEPS exceeded", limit=self.max_steps)
            return False
        if self.max_minutes is not None:
            elapsed_m = (time.monotonic() - self.started_at) / 60.0
            if elapsed_m >= self.max_minutes:
                log_intent(
                    self.step,
                    "stop — MAX_MINUTES exceeded",
                    minutes=round(elapsed_m, 2),
                    limit=self.max_minutes,
                )
                return False
        return True
