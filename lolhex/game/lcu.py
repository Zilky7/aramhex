"""英雄联盟客户端 LCU 本地接口（可选效率工具模块）。

仅在用户主动启用自动接受匹配或点击「导入商店装备组」时工作：
- 3 级 LCU 凭证发现：进程命令行 -> 进程目录 lockfile -> LeagueClientUx.log / 手动游戏目录；
- 显式绕过系统代理（ProxyHandler({})），仅访问 127.0.0.1；
- 自动接受匹配（支持 0~10 秒延迟、单轮去重、尊重手动拒绝）；
- 一键同步推荐装备组到游戏内商店（保留玩家原有装备组，仅替换 AramHex 管理的装备组）。
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import ssl
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

MANAGED_TITLE_PREFIX = "【AramHex】"
MANAGED_UID_PREFIX = "aramhex-itemset-"
_CMD_ARG_RE = re.compile(r'(?:^|\s)"?--([A-Za-z0-9-]+)=(?:"([^"]*)"|\'([^\']*)\'|([^\s"]+))"?')
_LOG_URL_RE = re.compile(r"(https?)://riot:([^@\s]+)@127\.0\.0\.1:(\d+)")


@dataclass(frozen=True)
class LCUAuth:
    port: int
    token: str
    protocol: str = "https"
    source: str = ""

    @property
    def base_url(self) -> str:
        return f"{self.protocol}://127.0.0.1:{self.port}"

    @property
    def auth_header(self) -> str:
        raw = f"riot:{self.token}".encode("utf-8")
        return "Basic " + base64.b64encode(raw).decode("ascii")


def parse_cmdline_auth(cmdline: str) -> LCUAuth | None:
    if not cmdline:
        return None
    token = port_str = None
    for m in _CMD_ARG_RE.finditer(cmdline):
        key = m.group(1)
        val = m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else m.group(4))
        if key == "remoting-auth-token":
            token = val
        elif key == "app-port":
            port_str = val
    if token and port_str and port_str.isdigit():
        port = int(port_str)
        if 1 <= port <= 65535:
            return LCUAuth(port=port, token=token, protocol="https", source="cmdline")
    return None


def parse_lockfile_auth(text: str, source: str = "lockfile") -> LCUAuth | None:
    parts = (text or "").strip().split(":")
    if len(parts) < 5:
        return None
    port_str, token, proto = parts[2].strip(), parts[3].strip(), parts[4].strip().lower()
    if port_str.isdigit() and token and proto in ("http", "https"):
        port = int(port_str)
        if 1 <= port <= 65535:
            return LCUAuth(port=port, token=token, protocol=proto, source=source)
    return None


def parse_ux_log_auth(text: str, source: str = "log") -> LCUAuth | None:
    auth = parse_cmdline_auth(text)
    if auth:
        return LCUAuth(port=auth.port, token=auth.token, protocol=auth.protocol, source=source)
    m = _LOG_URL_RE.search(text or "")
    if m:
        proto, token, port_str = m.group(1), m.group(2), m.group(3)
        port = int(port_str)
        if token and 1 <= port <= 65535:
            return LCUAuth(port=port, token=token, protocol=proto, source=source)
    return None


def _query_lcu_processes() -> list[dict[str, Any]]:
    if os.name != "nt":
        return []
    cmd = (
        "$ErrorActionPreference='Stop';"
        "[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false);"
        "Get-CimInstance Win32_Process -Filter \"Name='LeagueClientUx.exe' OR Name='LeagueClient.exe'\" "
        "| Select-Object Name,ProcessId,ExecutablePath,CommandLine | ConvertTo-Json -Compress"
    )
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", cmd],
            capture_output=True, text=True, encoding="utf-8", timeout=5, creationflags=creationflags,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return []
        parsed = json.loads(proc.stdout.strip())
        if isinstance(parsed, dict):
            return [parsed]
        return [x for x in parsed if isinstance(x, dict)] if isinstance(parsed, list) else []
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


def _discover_in_dir(root: Path, source_prefix: str) -> list[LCUAuth]:
    candidates: list[LCUAuth] = []
    for lock_path in (root / "lockfile", root / "LeagueClient" / "lockfile", root.parent / "lockfile"):
        try:
            if lock_path.is_file():
                auth = parse_lockfile_auth(lock_path.read_text(encoding="utf-8", errors="replace"),
                                           source=f"{source_prefix}-lockfile")
                if auth:
                    candidates.append(auth)
        except OSError:
            continue
    log_dirs = [root, root / "LeagueClient", root / "Logs" / "LeagueClient Logs", root / "Logs"]
    log_files: list[Path] = []
    for d in log_dirs:
        try:
            if d.is_dir():
                for p in d.iterdir():
                    if p.is_file() and "LeagueClientUx.log" in p.name and "-tracing" not in p.name:
                        log_files.append(p)
        except OSError:
            continue
    log_files.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0.0, reverse=True)
    for lp in log_files[:3]:
        try:
            auth = parse_ux_log_auth(lp.read_text(encoding="utf-8", errors="replace"),
                                     source=f"{source_prefix}-log")
            if auth:
                candidates.append(auth)
        except OSError:
            continue
    return candidates


def _localhost_opener() -> urllib.request.OpenerDirector:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=ctx),
    )


def build_managed_item_set(
    hero_id: int | str,
    hero_name: str,
    blocks: list[dict[str, Any]],
    *,
    title_suffix: str = "推荐出装",
) -> dict[str, Any]:
    """构造符合 LCU /lol-item-sets/v1/item-sets 规范的装备组。"""
    clean_blocks = []
    for blk in blocks:
        label = str(blk.get("type") or "").strip()[:60]
        raw_items = blk.get("items") or []
        seen: set[str] = set()
        items = []
        for item_id in raw_items:
            sid = str(item_id or "").strip()
            if sid.isdigit() and sid not in seen:
                seen.add(sid)
                items.append({"id": sid, "count": 1})
        if label and items:
            clean_blocks.append({"type": label, "items": items})
    title = f"{MANAGED_TITLE_PREFIX}{hero_name}-{title_suffix}"
    uid = f"{MANAGED_UID_PREFIX}{hero_id}"
    cid = int(hero_id) if str(hero_id).isdigit() and int(hero_id) > 0 else 0
    return {
        "uid": uid,
        "title": title,
        "associatedMaps": [11, 12],
        "associatedChampions": [cid] if cid else [],
        "blocks": clean_blocks,
        "map": "any",
        "mode": "any",
        "preferredItemSlots": [],
        "sortrank": 0,
        "sortRank": 0,
        "startedFrom": "blank",
        "type": "custom",
    }


def merge_item_sets(existing: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """合并装备组：移除旧的 AramHex 托管装备组，保留玩家自定义装备组。"""
    def _is_managed(entry: Any) -> bool:
        if not isinstance(entry, dict):
            return False
        uid = str(entry.get("uid") or "")
        title = str(entry.get("title") or "")
        return uid.startswith(MANAGED_UID_PREFIX) or title.startswith(MANAGED_TITLE_PREFIX)

    kept = [x for x in (existing or []) if isinstance(x, dict) and not _is_managed(x)]
    return list(incoming) + kept


class LCUClient:
    """轻量 LCU HTTP 客户端（支持自动凭证发现、自动接受对局与装备组同步）。"""

    def __init__(self, manual_league_path: str = "", timeout: float = 3.0):
        self.manual_league_path = manual_league_path
        self.timeout = timeout
        self._opener = _localhost_opener()
        self.auth: LCUAuth | None = None
        self._last_discover_at: float = 0.0

    def _request(self, method: str, path: str, body: Any = None, auth: LCUAuth | None = None) -> tuple[int, Any]:
        target = auth or self.auth
        if target is None:
            return 0, None
        data = None
        headers = {"Accept": "application/json", "Authorization": target.auth_header}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(f"{target.base_url}{path}", data=data, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace").strip()
                parsed = json.loads(raw) if raw else None
                return getattr(resp, "status", 200), parsed
        except urllib.error.HTTPError as err:
            try:
                raw = err.read().decode("utf-8", errors="replace").strip()
                parsed = json.loads(raw) if raw else None
            except Exception:
                parsed = None
            return err.code, parsed
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            return 0, None

    def discover(self, force: bool = False) -> LCUAuth | None:
        now = time.monotonic()
        if not force and self.auth is not None and now - self._last_discover_at < 30.0:
            return self.auth
        self._last_discover_at = now
        candidates: list[LCUAuth] = []
        procs = _query_lcu_processes()
        procs.sort(key=lambda p: 0 if str(p.get("Name") or "").lower() == "leagueclientux.exe" else 1)
        for p in procs:
            auth = parse_cmdline_auth(str(p.get("CommandLine") or ""))
            if auth:
                candidates.append(auth)
            exe = str(p.get("ExecutablePath") or "").strip()
            if exe:
                candidates.extend(_discover_in_dir(Path(exe).parent, "process"))
        if self.manual_league_path:
            candidates.extend(_discover_in_dir(Path(self.manual_league_path), "manual"))

        seen: set[tuple[int, str]] = set()
        for cand in candidates:
            key = (cand.port, cand.token)
            if key in seen:
                continue
            seen.add(key)
            status, _ = self._request("GET", "/lol-gameflow/v1/gameflow-phase", auth=cand)
            if 200 <= status < 300:
                self.auth = cand
                log.info("LCU 已连接（来源=%s，端口=%d）", cand.source, cand.port)
                return cand
        self.auth = None
        return None

    def ensure_auth(self) -> LCUAuth | None:
        return self.auth or self.discover(force=False)

    def get_gameflow_phase(self) -> str | None:
        if not self.ensure_auth():
            return None
        status, data = self._request("GET", "/lol-gameflow/v1/gameflow-phase")
        if status in (0, 401):
            self.auth = None
            if self.discover(force=True):
                status, data = self._request("GET", "/lol-gameflow/v1/gameflow-phase")
        return data if (200 <= status < 300 and isinstance(data, str)) else None

    def get_ready_check(self) -> dict[str, Any] | None:
        if not self.ensure_auth():
            return None
        status, data = self._request("GET", "/lol-matchmaking/v1/ready-check")
        return data if (200 <= status < 300 and isinstance(data, dict)) else None

    def accept_ready_check(self) -> bool:
        if not self.ensure_auth():
            return False
        status, _ = self._request("POST", "/lol-matchmaking/v1/ready-check/accept")
        return 200 <= status < 300

    def get_current_summoner(self) -> dict[str, Any] | None:
        if not self.ensure_auth():
            return None
        status, data = self._request("GET", "/lol-summoner/v1/current-summoner")
        return data if (200 <= status < 300 and isinstance(data, dict)) else None

    def get_current_champion(self) -> str | None:
        """读取选人阶段当前玩家自己锁定/选中的英雄 ID（比截图 OCR 更实时准确）。"""
        if not self.ensure_auth():
            return None
        status, data = self._request("GET", "/lol-champ-select/v1/current-champion")
        if 200 <= status < 300 and isinstance(data, int) and data > 0:
            return str(data)
        return None

    def has_managed_item_set(self) -> bool | None:
        """检查客户端当前是否已存在 AramHex 托管的商店装备组。"""
        if not self.ensure_auth():
            return None
        summoner = self.get_current_summoner()
        sid = (summoner or {}).get("summonerId") or (summoner or {}).get("accountId") or (summoner or {}).get("id")
        if not sid:
            return None
        st_get, payload = self._request("GET", f"/lol-item-sets/v1/item-sets/{sid}/sets")
        if not (200 <= st_get < 300) or not isinstance(payload, dict):
            return None
        existing = payload.get("itemSets") if isinstance(payload.get("itemSets"), list) else []
        return any(
            isinstance(x, dict) and (
                str(x.get("uid") or "").startswith(MANAGED_UID_PREFIX)
                or str(x.get("title") or "").startswith(MANAGED_TITLE_PREFIX)
            )
            for x in existing
        )

    def sync_item_sets(self, hero_id: int | str, hero_name: str, blocks: list[dict[str, Any]]) -> dict[str, Any]:
        """写入推荐装备组到游戏客户端商店。"""
        if not self.discover(force=self.auth is None):
            return {"ok": False, "message": "未连接到英雄联盟客户端，请先登录客户端"}
        phase = self.get_gameflow_phase()
        if phase in ("GameStart", "InProgress"):
            return {"ok": False, "message": "对局已开始，装备组需在选人或大厅阶段写入才会生效"}
        summoner = self.get_current_summoner()
        sid = (summoner or {}).get("summonerId") or (summoner or {}).get("accountId") or (summoner or {}).get("id")
        if not sid:
            return {"ok": False, "message": "未能获取当前召唤师 ID"}
        item_set = build_managed_item_set(hero_id, hero_name, blocks)
        if not item_set["blocks"]:
            return {"ok": False, "message": "当前英雄没有可写入的推荐装备"}
        endpoint = f"/lol-item-sets/v1/item-sets/{sid}/sets"
        st_get, payload = self._request("GET", endpoint)
        if not (200 <= st_get < 300) or not isinstance(payload, dict):
            return {"ok": False, "message": f"读取客户端装备组失败（HTTP {st_get}）"}
        existing = payload.get("itemSets") if isinstance(payload.get("itemSets"), list) else []
        merged = merge_item_sets(existing, [item_set])
        next_payload = {
            **payload,
            "accountId": int(payload.get("accountId") or sid),
            "itemSets": merged,
            "timestamp": int(time.time() * 1000),
        }
        st_put, _ = self._request("PUT", endpoint, body=next_payload)
        if 200 <= st_put < 300:
            return {"ok": True, "title": item_set["title"], "message": f"已导入商店装备组：{item_set['title']}"}
        if st_put == 413:
            return {"ok": False, "message": "客户端自定义装备组数量已满，请先删除部分旧装备组"}
        return {"ok": False, "message": f"写入商店装备组失败（HTTP {st_put}）"}


class AutoAcceptController:
    """自动接受匹配状态机（支持延迟、单轮去重与手动拒绝保护）。"""

    def __init__(self, client: LCUClient, *, delay_seconds: float = 1.0, clock=time.monotonic):
        self.client = client
        self.delay_seconds = max(0.0, min(10.0, float(delay_seconds)))
        self._clock = clock
        self._round_seen_at: float | None = None
        self._round_done: bool = False
        self._accepted_at: float | None = None
        self._last_timer: float | None = None
        self._last_resp: str | None = None
        self.last_status: str = "idle"

    def reset_round(self) -> None:
        self._round_seen_at = None
        self._round_done = False
        self._accepted_at = None
        self._last_timer = None
        self._last_resp = None

    def tick(self, *, enabled: bool, delay_seconds: float | None = None) -> str:
        if delay_seconds is not None:
            self.delay_seconds = max(0.0, min(10.0, float(delay_seconds)))
        if not enabled:
            self.reset_round()
            self.last_status = "disabled"
            return self.last_status
        phase = self.client.get_gameflow_phase()
        if phase != "ReadyCheck":
            self.reset_round()
            self.last_status = "idle" if phase else "disconnected"
            return self.last_status
        rc = self.client.get_ready_check()
        if not rc or rc.get("state") != "InProgress":
            self.reset_round()
            self.last_status = "idle"
            return self.last_status
        now = self._clock()
        resp = rc.get("playerResponse")
        raw_timer = rc.get("timer")
        timer = float(raw_timer) if isinstance(raw_timer, (int, float)) else None
        # 秒退/拒接后秒排可能连续两次轮询都是 ReadyCheck：
        # 若计时器回落，或 playerResponse 从 Accepted/Declined 变回 None，说明已进入新一轮匹配确认
        if (
            (timer is not None and self._last_timer is not None and timer + 0.5 < self._last_timer)
            or (resp == "None" and self._last_resp in ("Accepted", "Declined"))
        ):
            self.reset_round()
        self._last_timer = timer
        self._last_resp = resp if isinstance(resp, str) else None
        if resp == "Accepted":
            self._round_done = True
            self.last_status = "accepted"
            return self.last_status
        if resp == "Declined":
            self._round_done = True
            self.last_status = "declined"
            return self.last_status
        if self._round_done:
            # 刚发完 accept 的短窗口内避免重复 POST；超过 1.5 秒仍为 None 则视为新一轮或上次未生效，允许重新接受
            if self._accepted_at is not None and now - self._accepted_at < 1.5:
                return self.last_status
            self._round_done = False
            self._accepted_at = None
            self._round_seen_at = now
        if self._round_seen_at is None:
            self._round_seen_at = now
        if now - self._round_seen_at < self.delay_seconds:
            self.last_status = "scheduled"
            return self.last_status
        ok = self.client.accept_ready_check()
        if ok:
            self._round_done = True
            self._accepted_at = now
            self.last_status = "accepted"
            log.info("LCU：已自动接受对局匹配")
        else:
            self.last_status = "retry"
        return self.last_status
