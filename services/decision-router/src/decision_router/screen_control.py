"""Pictures of the screen and single actions on it, for everything that works with the user's screen."""

from __future__ import annotations

from dataclasses import dataclass
import threading
import time
from typing import Any, List, Tuple
from uuid import uuid4

_IMAGE_FORMATS = {"jpeg", "webp", "png"}
_IMAGE_WIDTH = 1280
_USER_BUSY_RETRIES = 3
_USER_BUSY_WAIT_S = 1.0
_AFTER_ALLOW_WAIT_S = 4.0
_capture_lock = threading.Lock()


@dataclass(frozen=True)
class ScreenPicture:
    data: str  # base64
    mime_type: str
    geometry: Tuple[int, int, int, int]  # left, top, width and height of the pictured part, in real pixels
    private_places: Tuple[Tuple[int, int, int, int], ...] = ()  # left, top, right and bottom of what is blacked out

    def shows(self, x: int, y: int) -> bool:
        """False for a point in a private window, which is only a black area in the picture."""
        return not any(left <= x < right and top <= y < bottom for left, top, right, bottom in self.private_places)


def capture_picture() -> ScreenPicture:
    """Takes one picture with private windows blacked out. Leaves the Screen switch as it was."""
    from windows_agent.actions.screen_stream import screen_stream_service as screen

    with _capture_lock:
        consent_before, width_before = screen.screen_consent_granted, screen.max_width
        screen.set_consent(True)
        screen.max_width = _IMAGE_WIDTH
        try:
            packet = screen.capture_frame(include_unchanged=True, include_image=True)
        finally:
            screen.max_width = width_before
            screen.set_consent(consent_before)
    if not packet.image_base64 or packet.format not in _IMAGE_FORMATS:
        raise RuntimeError("no picture of the screen came back")
    left, top = packet.offset_x, packet.offset_y
    private: List[Tuple[int, int, int, int]] = [
        (m["left"] + left, m["top"] + top, m["right"] + left, m["bottom"] + top) for m in packet.masked_rects if "right" in m
    ]
    return ScreenPicture(
        data=packet.image_base64,
        mime_type=f"image/{packet.format}",
        geometry=(left, top, packet.source_width, packet.source_height),
        private_places=tuple(private),
    )


def clear_emergency_stop() -> None:
    """Allows screen actions again. Called when the user starts something new after a stop."""
    from windows_agent.actions.panic_guard import panic_kill_switch

    if panic_kill_switch.is_aborted:
        panic_kill_switch.reset()


def execute_screen_action(action: Any, *, approved: bool = False, own_window_allowed: bool = True) -> Any:
    """Runs one screen action, waiting briefly when the user is moving the mouse. Blocks, so call it in a thread."""
    from core_security.confirm_tokens import confirm_token_manager
    from windows_agent.actions.computer_use import computer_use_driver, confirmation_details

    limits = {} if own_window_allowed else {"own_window_allowed": False}
    result = None
    for attempt in range(_USER_BUSY_RETRIES + 1):
        if approved:
            # The hand that pressed Allow is still on the mouse; that must not count as the user taking over.
            computer_use_driver.wait_until_user_rests(_AFTER_ALLOW_WAIT_S)
        elif attempt:
            time.sleep(_USER_BUSY_WAIT_S)
        if approved:
            approval_id = f"screen_{uuid4().hex[:12]}"
            token, _, _ = confirm_token_manager.mint(
                approval_id=approval_id, action_type="computer_use", details=confirmation_details(action), ttl_seconds=30
            )
            action = action.model_copy(update={"approval_id": approval_id, "confirm_token": token})
        result = computer_use_driver.execute(action, **limits)
        if result.status != "paused_user_input":
            break
    return result
