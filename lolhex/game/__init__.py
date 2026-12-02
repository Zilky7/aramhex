"""可选游戏客户端与局内只读接口模块。"""

from .lcu import (
    AutoAcceptController,
    LCUAuth,
    LCUClient,
    MANAGED_TITLE_PREFIX,
    MANAGED_UID_PREFIX,
    build_managed_item_set,
    merge_item_sets,
    parse_cmdline_auth,
    parse_lockfile_auth,
    parse_ux_log_auth,
)
from .liveclient import (
    AUGMENT_LEVELS,
    LIVE_CLIENT_URL,
    LiveClient,
    parse_live_snapshot,
    reached_augment_milestones,
    upcoming_augment_tip,
)

__all__ = [
    "AUGMENT_LEVELS",
    "AutoAcceptController",
    "LCUAuth",
    "LCUClient",
    "LIVE_CLIENT_URL",
    "LiveClient",
    "MANAGED_TITLE_PREFIX",
    "MANAGED_UID_PREFIX",
    "build_managed_item_set",
    "merge_item_sets",
    "parse_cmdline_auth",
    "parse_live_snapshot",
    "parse_lockfile_auth",
    "parse_ux_log_auth",
    "reached_augment_milestones",
    "upcoming_augment_tip",
]
