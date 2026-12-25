from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class DesktopActionType(str, Enum):
    SYSTEM_TELEMETRY = "system_telemetry"
    APP_LAUNCH = "app_launch"
    APP_CLOSE = "app_close"
    LIST_WINDOWS = "list_windows"
    RUN_ALLOWLISTED_COMMAND = "run_allowlisted_command"
    COMPUTER_USE = "computer_use"
    OPEN_URL = "open_url"
    PLAY_VIDEO = "play_video"  # finds a video or song on YouTube and starts it
    WINDOW_CONTROL = "window_control"
    MEDIA_CONTROL = "media_control"
    POWER_CONTROL = "power_control"


class WindowOperation(str, Enum):
    FOCUS = "focus"
    MINIMIZE = "minimize"
    MAXIMIZE = "maximize"
    RESTORE = "restore"
    SHOW_DESKTOP = "show_desktop"


class MediaCommand(str, Enum):
    PLAY_PAUSE = "play_pause"
    NEXT = "next"
    PREVIOUS = "previous"
    VOLUME_UP = "volume_up"
    VOLUME_DOWN = "volume_down"
    VOLUME_SET = "volume_set"
    MUTE = "mute"


class PowerCommand(str, Enum):
    LOCK = "lock"
    SLEEP = "sleep"
    SIGN_OUT = "sign_out"
    RESTART = "restart"
    SHUTDOWN = "shutdown"
    CANCEL_SHUTDOWN = "cancel_shutdown"


class ComputerUseMode(str, Enum):
    DRY_RUN = "dry_run"
    GUIDE = "guide"
    BACKGROUND = "background"
    DRIVE = "drive"


class ComputerUseActionType(str, Enum):
    CLICK = "click"
    DOUBLE_CLICK = "double_click"
    TRIPLE_CLICK = "triple_click"
    RIGHT_CLICK = "right_click"
    MIDDLE_CLICK = "middle_click"
    MOUSE_DOWN = "mouse_down"  # holds the left button until mouse_up
    MOUSE_UP = "mouse_up"
    MOVE = "move"
    DRAG = "drag"
    SCROLL = "scroll"
    TYPE_TEXT = "type_text"
    PRESS_KEYS = "press_keys"
    KEY_DOWN = "key_down"  # holds the key until key_up
    KEY_UP = "key_up"
    FOCUS_WINDOW = "focus_window"
    SWITCH_TAB = "switch_tab"  # brings an open browser tab to the front
    WAIT_FOR = "wait_for"  # until something with this name is on the screen
    SCROLL_TO = "scroll_to"  # until something with this name is visible


class UIElementBox(BaseModel):
    label: str
    control_type: str = "window"
    left: int
    top: int
    right: int
    bottom: int
    hwnd: Optional[int] = None
    is_password: bool = False
    offscreen: bool = Field(default=False, description="Scrolled out of sight")
    source: str = "win32_window"

    @property
    def center_x(self) -> int:
        return self.left + max(0, self.right - self.left) // 2

    @property
    def center_y(self) -> int:
        return self.top + max(0, self.bottom - self.top) // 2


class FormField(BaseModel):
    """One field of a form on the screen. The label is unique within the form."""

    label: str
    kind: str = Field(default="text", description="text | date | choice | checkbox")
    value: str = Field(default="", description="What it holds now; always empty for private fields")
    options: List[str] = Field(default_factory=list, description="Known options of a choice")
    group: str = ""
    hint: str = ""
    required: bool = False
    private: bool = Field(default=False, description="Password, code, card or identity number: only the user fills it in")


class FormSnapshot(BaseModel):
    title: str
    hwnd: int
    fields: List[FormField] = Field(default_factory=list)


class FormValue(BaseModel):
    label: str = Field(..., min_length=1, max_length=200)
    value: str = Field(..., max_length=5000)


class FormValueResult(BaseModel):
    label: str
    ok: bool = False
    value: str = Field(default="", description="What the field shows after filling it in")
    problem: str = ""
    options: List[str] = Field(default_factory=list)


class GuideAnnotation(BaseModel):
    id: str
    label: str
    x: int
    y: int
    width: int = 0
    height: int = 0
    kind: str = "highlight"  # "highlight" | "click_target" | "callout" | "dry_run"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ScreenFramePacket(BaseModel):
    frame_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    width: int
    height: int
    source_width: int
    source_height: int
    monitor_index: int = 1
    offset_x: int = 0
    offset_y: int = 0
    format: str = "jpeg"  # "jpeg" | "webp" | "bmp" | "png" | "metadata"
    quality: int = 75
    frame_hash: str = ""
    changed: bool = True
    masked_rects: List[Dict[str, Any]] = Field(default_factory=list)
    scoped_app: Optional[str] = None
    scoped_hwnd: Optional[int] = None
    backend: str = "win32_metadata_only"
    image_base64: Optional[str] = None
    elements: List[UIElementBox] = Field(default_factory=list)


class ComputerUseAction(BaseModel):
    action: ComputerUseActionType
    mode: ComputerUseMode = ComputerUseMode.DRY_RUN
    x: Optional[int] = None
    y: Optional[int] = None
    x2: Optional[int] = None
    y2: Optional[int] = None
    button: str = "left"  # "left" | "right" | "middle"
    dx: int = Field(default=0, description="Wheel notches; positive scrolls to the right")
    dy: int = Field(default=0, description="Wheel notches; positive scrolls up")
    text: Optional[str] = None
    keys: List[str] = Field(default_factory=list, description="Pressed together; with a click, Ctrl or Shift held meanwhile")
    seconds: float = Field(default=8.0, ge=0.5, le=20.0, description="Only for wait_for: how long at most")
    target_query: Optional[str] = None
    target_hwnd: Optional[int] = None
    target_label: Optional[str] = None
    is_password_field: bool = False
    approval_id: Optional[str] = None
    confirm_token: Optional[str] = None


class ScreenPermission(BaseModel):
    """What the user allows on the screen right now. Only the switches in the app change it."""

    session_active: bool = Field(default=False, description="A voice conversation is running, so the user can be asked")
    screen_on: bool = Field(default=False, description="Pictures of the screen may be taken")
    mode: ComputerUseMode = ComputerUseMode.DRY_RUN


class ComputerUseResult(BaseModel):
    ok: bool
    mode: ComputerUseMode
    action: ComputerUseActionType
    status: str  # "preview" | "guided" | "executed" | "paused_user_input" | "requires_drive_mode" | "confirmation_required" | "not_found" | "blocked" | "aborted" | "failed"
    message: str
    planned_events: List[Dict[str, Any]] = Field(default_factory=list)
    annotation: Optional[GuideAnnotation] = None
    safety_reason: Optional[str] = None
    requires_confirmation: bool = False
    data: Dict[str, Any] = Field(default_factory=dict)


class AllowlistedCommandType(str, Enum):
    GET_IP_CONFIG = "get_ip_config"
    GET_WIFI_STATUS = "get_wifi_status"
    GET_DISK_SPACE = "get_disk_space"
    GET_SYSTEM_INFO = "get_system_info"
    FLUSH_DNS = "flush_dns"
    BATTERY_REPORT = "battery_report"  # health: what the battery still holds compared with when it was new


class WindowInfo(BaseModel):
    title: str = Field(description="Visible window title")
    handle: Optional[int] = Field(default=None, description="Window handle (HWND)")
    process_name: Optional[str] = Field(default=None, description="Process executable name")


class SystemTelemetry(BaseModel):
    cpu_percent: float = Field(description="Current CPU utilization percentage (0.0 to 100.0)")
    memory_used_percent: float = Field(description="Physical memory utilization percentage (0.0 to 100.0)")
    memory_total_gb: float = Field(description="Total installed physical RAM in gigabytes")
    battery_percent: Optional[int] = Field(default=None, description="Battery charge percentage (0 to 100)")
    is_charging: Optional[bool] = Field(default=None, description="Whether AC power is connected")
    open_windows: List[WindowInfo] = Field(default_factory=list, description="Currently visible top-level windows")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc), description="Timestamp of telemetry collection")


class AppLaunchRequest(BaseModel):
    app_name: str = Field(description="Name of an installed application (e.g. notepad, calc, code)")
    arguments: List[str] = Field(default_factory=list, description="Safe arguments to pass to the application")


class AppCloseRequest(BaseModel):
    target: str = Field(description="Window title substring or process name to close")
    force: bool = Field(default=False, description="Whether to forcibly terminate the application process")


class AllowlistedScriptRequest(BaseModel):
    command: AllowlistedCommandType = Field(description="Approved system command to execute")
    params: Dict[str, Any] = Field(default_factory=dict, description="Validated parameters for the command")


class DesktopActionResult(BaseModel):
    action: DesktopActionType
    status: str = Field(description="'success' or 'failed'")
    message: str
    data: Optional[Dict[str, Any]] = None
