"""官方局内只读接口（Live Client Data API: https://127.0.0.1:2999/liveclientdata/allgamedata）。

仅做本地只读查询，绕过系统代理，不向游戏发送任何写请求。
用于可选增强功能：
- 局内自动识别本局英雄（不受皮肤、切屏或中途启动影响）；
- 监听海克斯解锁等级节点（3 / 7 / 11 / 15 级），精准触发 OCR 扫描窗口；
- 提取敌我 10 人实时装备、当前金币、阵亡与复活倒计时，驱动动态对策装、购装进度与局内 Tips。
"""

from __future__ import annotations

import json
import logging
import ssl
import time
import urllib.error
import urllib.request
from typing import Any

log = logging.getLogger(__name__)

LIVE_CLIENT_URL = "https://127.0.0.1:2999/liveclientdata/allgamedata"
AUGMENT_LEVELS: tuple[int, ...] = (3, 7, 11, 15)
PRE_UNLOCK_LEVELS: dict[int, int] = {6: 7, 10: 11, 14: 15}


def _localhost_opener() -> urllib.request.OpenerDirector:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=ctx),
    )


def _norm_name(value: Any) -> str:
    return str(value or "").strip()


def _base_name(value: Any) -> str:
    return _norm_name(value).lower().split("#")[0].strip()


def _num(value: Any, default: float | None = None) -> float | None:
    if value is None or value == "":
        return default
    try:
        n = float(value)
    except (TypeError, ValueError):
        return default
    return n


def _int(value: Any, default: int = 0) -> int:
    n = _num(value)
    return int(n) if n is not None else default


def _parse_item(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    item_id = _int(raw.get("itemID") or raw.get("itemId") or raw.get("id"), 0)
    name = _norm_name(raw.get("displayName") or raw.get("name"))
    raw_name = _norm_name(raw.get("rawDisplayName") or raw.get("rawName"))
    if not item_id and not name and not raw_name:
        return None
    return {
        "id": str(item_id) if item_id > 0 else "",
        "name": name,
        "raw_name": raw_name,
        "count": max(1, _int(raw.get("count"), 1)),
        "price": _int(raw.get("price"), 0),
        "consumable": bool(raw.get("consumable")),
    }


def parse_live_snapshot(raw: Any, *, fetched_at: float | None = None) -> dict[str, Any] | None:
    """将 allgamedata 原始 JSON 规范化为稳定的结构化快照。"""
    if not isinstance(raw, dict):
        return None
    active = raw.get("activePlayer") if isinstance(raw.get("activePlayer"), dict) else {}
    game_data = raw.get("gameData") if isinstance(raw.get("gameData"), dict) else {}
    all_players_raw = raw.get("allPlayers") if isinstance(raw.get("allPlayers"), list) else []

    active_name = _norm_name(
        active.get("riotId") or active.get("riotIdGameName") or active.get("summonerName")
    )
    active_keys = {k for k in (_norm_name(active_name).lower(), _base_name(active_name)) if k}
    stats = active.get("championStats") if isinstance(active.get("championStats"), dict) else {}

    players: list[dict[str, Any]] = []
    self_player: dict[str, Any] | None = None
    for idx, entry in enumerate(all_players_raw):
        if not isinstance(entry, dict):
            continue
        riot_id = _norm_name(entry.get("riotId") or entry.get("riotIdGameName"))
        summoner = _norm_name(entry.get("summonerName"))
        cand_keys = {
            k for k in (
                riot_id.lower(),
                _base_name(riot_id),
                summoner.lower(),
                _base_name(summoner),
            ) if k
        }
        is_self = bool(active_keys and (active_keys & cand_keys))
        scores = entry.get("scores") if isinstance(entry.get("scores"), dict) else {}
        items = [it for it in (_parse_item(x) for x in (entry.get("items") or [])) if it]
        p = {
            "index": idx,
            "team": _norm_name(entry.get("team")).upper(),
            "is_self": is_self,
            "summoner_name": riot_id or summoner,
            "champion_name": _norm_name(entry.get("championName")),
            "raw_champion_name": _norm_name(entry.get("rawChampionName")),
            "level": _int(entry.get("level"), 0),
            "is_dead": bool(entry.get("isDead")),
            "respawn_timer": float(_num(entry.get("respawnTimer"), 0.0) or 0.0),
            "kills": _int(scores.get("kills"), 0),
            "deaths": _int(scores.get("deaths"), 0),
            "assists": _int(scores.get("assists"), 0),
            "items": items,
        }
        players.append(p)
        if is_self and self_player is None:
            self_player = p

    self_team = self_player["team"] if self_player else ""
    allies = [p for p in players if self_team and p["team"] == self_team]
    enemies = [p for p in players if self_team and p["team"] and p["team"] != self_team]

    level = _int(active.get("level"), 0) or (self_player["level"] if self_player else 0)
    current_gold = _num(active.get("currentGold"))
    cur_hp = _num(stats.get("currentHealth"))
    is_dead = (
        bool(self_player["is_dead"])
        if self_player is not None
        else (cur_hp is not None and cur_hp <= 0)
    )
    respawn_timer = self_player["respawn_timer"] if self_player is not None else 0.0

    return {
        "connected": True,
        "fetched_at": fetched_at if fetched_at is not None else time.time(),
        "game_mode": _norm_name(game_data.get("gameMode")).upper(),
        "game_time": float(_num(game_data.get("gameTime"), 0.0) or 0.0),
        "active_player_name": active_name,
        "active_champion_name": self_player["champion_name"] if self_player else "",
        "active_raw_champion_name": self_player["raw_champion_name"] if self_player else "",
        "level": level,
        "current_gold": int(current_gold) if current_gold is not None else None,
        "is_dead": is_dead,
        "respawn_timer": respawn_timer,
        "attack_range": _num(stats.get("attackRange")),
        "self_items": list(self_player["items"]) if self_player else [],
        "allies": allies,
        "enemies": enemies,
        "players": players,
    }


def reached_augment_milestones(prev_level: int | None, cur_level: int | None) -> list[int]:
    """返回从 prev_level 升到 cur_level 期间新跨过的海克斯解锁等级节点（3/7/11/15）。"""
    if cur_level is None or cur_level <= 0:
        return []
    if prev_level is None:
        return [lv for lv in AUGMENT_LEVELS if cur_level >= lv]
    return [lv for lv in AUGMENT_LEVELS if prev_level < lv <= cur_level]


def upcoming_augment_tip(snapshot: dict[str, Any] | None) -> dict[str, Any] | None:
    """在海克斯关键解锁等级前一级（6/10/14 级）给出简短提示。"""
    if not snapshot or not snapshot.get("connected"):
        return None
    mode = str(snapshot.get("game_mode") or "").upper()
    if mode and mode not in ("KIWI", "ARAM"):
        return None
    level = int(snapshot.get("level") or 0)
    target = PRE_UNLOCK_LEVELS.get(level)
    if target is None:
        return None
    is_dead = bool(snapshot.get("is_dead"))
    respawn = float(snapshot.get("respawn_timer") or 0.0)
    if is_dead and 0 < respawn <= 5.0:
        msg = f"即将复活，{target} 级可选海克斯，注意苟住"
    elif is_dead:
        msg = f"{target} 级可选海克斯，留意经验值"
    else:
        msg = f"{target} 级可选海克斯，注意苟住"
    return {
        "id": f"augment-unlock-{target}",
        "severity": "warning",
        "title": "即将解锁海克斯",
        "message": msg,
    }


class LiveClient:
    """本地 Live Client Data 只读轮询器。"""

    def __init__(self, url: str = LIVE_CLIENT_URL, timeout: float = 1.5):
        self.url = url
        self.timeout = timeout
        self._opener = _localhost_opener()
        self.last_snapshot: dict[str, Any] | None = None
        self.last_error: str | None = None

    def fetch(self) -> dict[str, Any] | None:
        req = urllib.request.Request(self.url, headers={"Accept": "application/json"})
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                if getattr(resp, "status", 200) != 200:
                    self.last_error = f"http-{resp.status}"
                    return None
                raw = json.loads(resp.read().decode("utf-8", errors="replace"))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            self.last_error = str(exc)
            return None
        snap = parse_live_snapshot(raw)
        if snap is not None:
            self.last_snapshot = snap
            self.last_error = None
        return snap
