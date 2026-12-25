"""What the user allows on the screen, for services that act on it in their own process."""

from fastapi import APIRouter

from contracts.desktop.models import ScreenPermission
from decision_router.screen_host import screen_hosts

router = APIRouter(prefix="/api/v1/router/screen", tags=["screen"])


@router.get("/permission", response_model=ScreenPermission, summary="The Screen and Control switches of the running conversation")
def permission() -> ScreenPermission:
    return screen_hosts.permission()
