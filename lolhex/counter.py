"""已选海克斯联动装备、局内动态对策装与购装进度计算引擎（参考海斗小助手能力设计）。

本模块为纯函数计算，不直接发起网络请求：
- 纯视觉模式下即可使用：记录已选海克斯 → 联动推荐对应装备；
- 开启 Live Client（127.0.0.1:2999）后自动解锁：
  1. 敌方实时装备与阵容威胁分析 → 动态对策装推荐；
  2. 结合当前金币与小件合成树（item_metadata.json）→ 下一件核心装购装进度；
  3. 局内 Tips（心之钢适配度 + 即将解锁海克斯提醒）。
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

_BUNDLED_DIR = Path(__file__).resolve().parent / "data" / "bundled"

# 精准海克斯 ID → 装备触发机制规则（不依赖可能缺失富文本标签的描述文本）
# mode="onhit_ability": 技能触发攻击特效（虚幻武器），从 item_metadata.json 的 OnHit 成装中排除仅普攻触发的电刃/飓风
# mode="onhit_all": 攻击特效高频触发（双刀流、接二连三）
# items=(...): 显式装备 ID 列表
_ETHEREAL_EXCLUDE_ONHIT = frozenset({"3085", "3087"})  # 卢安娜的飓风、斯塔缇克电刃（仅普攻/充能触发）

_AUGMENT_ID_ITEM_RULES: dict[str, dict[str, Any]] = {
    "1029": {
        "mode": "onhit_ability",
        "reason": "虚幻武器：技能可触发攻击特效",
        "badge": "⚡特效",
    },
    "1225": {
        "mode": "onhit_all",
        "reason": "双刀流：高频触发攻击特效",
        "badge": "⚡特效",
    },
    "1107": {
        "mode": "onhit_all",
        "reason": "接二连三：额外触发攻击特效",
        "badge": "⚡特效",
    },
    "1002": {
        "items": ("3084", "6610", "3157", "3121", "6692", "3100", "3078", "6662"),
        "reason": "尖端发明家：装备冷却大幅缩减",
        "badge": "⏱冷却",
    },
    "1092": {
        "items": ("6653", "2503", "3153", "6672", "3115", "6692", "3068", "2502"),
        "reason": "易损：装备与持续伤害可暴击",
        "badge": "💥暴击",
    },
}

# 常见海克斯关键词 → 经典联动装备 ID 列表（仅作无统计数据时的补充参考）
_AUGMENT_KEYWORD_ITEMS: tuple[tuple[tuple[str, ...], tuple[str, ...], str], ...] = (
    (("护盾", "治疗", "回复", "圣物", "星界赐福", "风语者"), ("6617", "3107", "3504", "6616"), "治疗/护盾海克斯联动"),
    (("暴击", "珠光护手", "易损", "暴走"), ("3031", "6676", "4645", "3036"), "暴击海克斯联动"),
    (("灼烧", "持续伤害", "炼狱导管", "恶魔"), ("6653", "2503", "3116"), "持续灼烧海克斯联动"),
    (("生命值", "体型", "坦克", "歌利亚", "心之钢", "钢化"), ("3084", "2502", "6665", "3083"), "生命/坦克海克斯联动"),
    (("攻速", "攻击特效", "双刀", "利刃", "台风"), ("3124", "3153", "3091", "6672"), "攻速/特效海克斯联动"),
    (("技能急速", "尤里卡", "循环往复", "急速"), ("3161", "4629", "3003"), "高技能急速海克斯联动"),
)

# 对策装规则表：(威胁标签, 触发阈值, 推荐装备IDs, 简短理由)
_COUNTER_RULES: tuple[tuple[str, float, tuple[str, ...], str], ...] = (
    ("healing", 2.0, ("3165", "3033", "3075"), "敌方回复/吸血偏多，建议补重伤"),
    ("magic", 2.5, ("2504", "4401", "3156", "3065"), "敌方法术伤害偏高，建议补魔抗"),
    ("armor", 2.0, ("3036", "3135", "3071"), "敌方护甲/前排偏多，建议补穿透"),
    ("crit_as", 2.0, ("3143", "3110", "3075"), "敌方普攻/暴击输出高，建议补护甲减攻速"),
    ("shield", 2.0, ("6695",), "敌方护盾偏多，物理输出可考虑巨蛇之牙"),
)

_HEALING_TYPES = {"LifeSteal", "SpellVamp", "HealthRegen"}
_HEALING_ITEM_NAMES = ("饮血剑", "破败王者之刃", "贪欲九头蛇", "月石再生器", "振奋盔甲", "峡谷制造者", "海克斯科技枪刃", "星蚀")
_SHIELD_ITEM_NAMES = ("炽天使之拥", "斯特拉克的挑战护手", "玛莫提乌斯之噬", "不朽盾弓", "钢铁烈阳之匣", "月石再生器", "芬布尔之冬")
_TANK_ITEM_TYPES = {"Armor", "SpellBlock"}
_CRIT_AS_TYPES = {"CriticalStrike", "AttackSpeed"}


@lru_cache(maxsize=1)
def load_bundled_item_metadata() -> dict[str, dict[str, Any]]:
    path = _BUNDLED_DIR / "item_metadata.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


@lru_cache(maxsize=1)
def _reverse_recipe_parents() -> dict[str, list[str]]:
    """构造 child_item_id -> [parent_item_id, ...] 映射，用于递归识别已拥有的小件。"""
    meta = load_bundled_item_metadata()
    parents: dict[str, list[str]] = {}
    for iid, info in meta.items():
        if not isinstance(info, dict):
            continue
        for dst in info.get("into") or ():
            s_dst = str(dst)
            parents.setdefault(str(iid), []).append(s_dst)
    return parents


def _item_info(item_id: str, store_items: dict[str, Any] | None, item_meta: dict[str, Any]) -> dict[str, Any]:
    sid = str(item_id)
    it = (store_items or {}).get(sid) or {}
    m = item_meta.get(sid) or {}
    return {
        "id": sid,
        "name": it.get("name") or m.get("name") or sid,
        "icon": it.get("icon") or m.get("icon") or "",
        "total": int(m.get("total") or 0),
        "types": list(m.get("types") or []),
    }


def onhit_item_ids(
    item_metadata: dict[str, dict[str, Any]] | None = None,
    *,
    for_ethereal_weapon: bool = False,
) -> set[str]:
    """从 item_metadata.json 返回带有官方 OnHit（攻击特效）标签的成装 ID 集合。"""
    meta = item_metadata if item_metadata is not None else load_bundled_item_metadata()
    out: set[str] = set()
    for iid, info in meta.items():
        if not isinstance(info, dict):
            continue
        if int(info.get("total") or 0) < 2000:
            continue
        if "OnHit" not in (info.get("types") or ()):
            continue
        sid = str(iid)
        if for_ethereal_weapon and sid in _ETHEREAL_EXCLUDE_ONHIT:
            continue
        out.add(sid)
    return out


def augment_trigger_tags(
    selected_augments: list[str] | tuple[str, ...] | None,
    *,
    item_metadata: dict[str, dict[str, Any]] | None = None,
) -> dict[str, dict[str, str]]:
    """根据已选海克斯，返回 {item_id: {'badge': ..., 'reason': ...}}，用于装备栏直接高亮可触发装备。"""
    if not selected_augments:
        return {}
    meta = item_metadata if item_metadata is not None else load_bundled_item_metadata()
    tags: dict[str, dict[str, str]] = {}
    for aid in selected_augments:
        rule = _AUGMENT_ID_ITEM_RULES.get(str(aid))
        if not rule:
            continue
        mode = rule.get("mode")
        if mode == "onhit_ability":
            ids = onhit_item_ids(meta, for_ethereal_weapon=True)
        elif mode == "onhit_all":
            ids = onhit_item_ids(meta, for_ethereal_weapon=False)
        else:
            ids = set(rule.get("items") or ())
        info = {"badge": rule["badge"], "reason": rule["reason"]}
        for iid in ids:
            tags.setdefault(str(iid), info)
    return tags


def _infer_hero_profile(
    builds: dict[str, Any] | None,
    item_stats: list[dict[str, Any]] | None,
    item_meta: dict[str, dict[str, Any]],
) -> tuple[int, int, int, set[str]]:
    """根据英雄常见出装推断 AP / AD / 坦克倾向，并收集该英雄自然常出的装备 ID。"""
    ap = ad = tank = 0
    native_ids: set[str] = set()
    for c in (builds or {}).get("core") or ():
        for it in c.get("items") or ():
            iid = str(it.get("id") or "")
            if iid:
                native_ids.add(iid)
    for row in item_stats or ():
        it = row.get("item") if isinstance(row, dict) else None
        iid = str((it or {}).get("id") or "")
        if iid:
            native_ids.add(iid)
    for iid in native_ids:
        types = set((item_meta.get(iid) or {}).get("types") or ())
        if "SpellDamage" in types:
            ap += 1
        if "Damage" in types or "CriticalStrike" in types:
            ad += 1
        if types & _TANK_ITEM_TYPES:
            tank += 1
    return ap, ad, tank, native_ids


def _score_candidate_for_profile(
    iid: str,
    item_meta: dict[str, dict[str, Any]],
    ap: int,
    ad: int,
    tank: int,
    native_ids: set[str],
) -> int:
    """结合英雄定位与常出装给联动装备打分，避免纯法师被优先推荐纯物理装。"""
    types = set((item_meta.get(iid) or {}).get("types") or ())
    is_ap = "SpellDamage" in types
    is_ad = "Damage" in types or "CriticalStrike" in types
    is_tank = bool(types & _TANK_ITEM_TYPES) or ("Health" in types and not is_ap and not is_ad)
    score = 0
    if iid in native_ids:
        score += 25
    if ap > ad and ap > 0:
        if is_ap:
            score += 15
        elif is_ad and not is_ap:
            score -= 10
    elif ad > ap and ad > 0:
        if is_ad:
            score += 15
        elif is_ap and not is_ad:
            score -= 10
    if tank >= 2 and tank >= max(ap, ad):
        if is_tank or "Health" in types:
            score += 12
    # 常用高收益特效装微调（同分时更贴合实战）
    if iid in ("3115", "3100", "3153", "3091", "6672", "3302", "3078", "3042", "6662"):
        score += 2
    return score


def augment_item_recommendations(
    store: Any,
    hero_id: str | None,
    selected_augments: list[str],
    *,
    builds: dict[str, Any] | None = None,
    item_stats: list[dict[str, Any]] | None = None,
    limit: int = 6,
) -> list[dict[str, Any]]:
    """根据已选海克斯列表返回联动推荐装备列表。"""
    if not selected_augments:
        return []
    item_meta = load_bundled_item_metadata()
    store_items = getattr(store, "items", None) or {}
    augments_dict = getattr(store, "augments", None) or {}
    get_aug_items = getattr(store, "augment_items", None)
    ap, ad, tank, native_ids = _infer_hero_profile(builds, item_stats, item_meta)

    found: dict[str, dict[str, Any]] = {}
    for aid in selected_augments[:4]:
        sid = str(aid)
        meta = augments_dict.get(sid) or {}
        aug_name = meta.get("name") or sid
        # 1. 优先读取统计数据里的 hero_augment_items（如命运之武器等）
        if hero_id and callable(get_aug_items):
            try:
                stats_entry = get_aug_items(hero_id, sid)
            except Exception:
                stats_entry = None
            for row in (stats_entry or {}).get("items") or []:
                iid = str(row.get("item") or "").strip()
                if not iid:
                    continue
                info = _item_info(iid, store_items, item_meta)
                entry = found.setdefault(iid, {**info, "sources": [], "priority": 100})
                if aug_name not in entry["sources"]:
                    entry["sources"].append(aug_name)
                    entry["reason"] = f"「{aug_name}」高胜率联动"
        # 2. 按海克斯 ID 精准绑定装备触发机制（如虚幻武器 -> OnHit 成装）
        rule = _AUGMENT_ID_ITEM_RULES.get(sid)
        if rule:
            mode = rule.get("mode")
            if mode == "onhit_ability":
                cand_ids = sorted(onhit_item_ids(item_meta, for_ethereal_weapon=True))
                # 魔宗(3004)与魔切(3042)重复，推荐列表保留成装魔切即可
                if "3042" in cand_ids and "3004" in cand_ids:
                    cand_ids.remove("3004")
            elif mode == "onhit_all":
                cand_ids = sorted(onhit_item_ids(item_meta, for_ethereal_weapon=False))
                if "3042" in cand_ids and "3004" in cand_ids:
                    cand_ids.remove("3004")
            else:
                cand_ids = [str(x) for x in (rule.get("items") or ())]
            scored_cands = []
            for iid in cand_ids:
                if iid not in item_meta and iid not in store_items:
                    continue
                rel = _score_candidate_for_profile(iid, item_meta, ap, ad, tank, native_ids)
                scored_cands.append((rel, iid))
            scored_cands.sort(key=lambda x: (-x[0], x[1]))
            # 若已有明显定位匹配（rel >= 0），过滤掉严重跨定位的装备（rel < 0）
            positive = [x for x in scored_cands if x[0] >= 0]
            chosen = (positive or scored_cands)[:limit]
            for rel, iid in chosen:
                info = _item_info(iid, store_items, item_meta)
                prio = 80 + rel
                entry = found.setdefault(
                    iid,
                    {**info, "sources": [], "priority": prio, "reason": rule["reason"], "trigger_badge": rule["badge"]},
                )
                if prio > entry["priority"]:
                    entry["priority"] = prio
                    entry["reason"] = rule["reason"]
                    entry["trigger_badge"] = rule["badge"]
                if aug_name not in entry["sources"]:
                    entry["sources"].append(aug_name)
            continue
        # 3. 文本/关键词联动补充
        text = f"{aug_name} {meta.get('desc') or ''}"
        for keywords, item_ids, reason in _AUGMENT_KEYWORD_ITEMS:
            if any(kw in text for kw in keywords):
                for iid in item_ids:
                    if iid not in item_meta and iid not in store_items:
                        continue
                    info = _item_info(iid, store_items, item_meta)
                    entry = found.setdefault(iid, {**info, "sources": [], "priority": 50, "reason": f"「{aug_name}」{reason}"})
                    if aug_name not in entry["sources"]:
                        entry["sources"].append(aug_name)

    ranked = sorted(found.values(), key=lambda x: (-x["priority"], -len(x["sources"]), x["id"]))
    return ranked[:limit]


def evaluate_counter_items(
    live_snapshot: dict[str, Any] | None,
    store_items: dict[str, Any] | None = None,
    *,
    item_metadata: dict[str, dict[str, Any]] | None = None,
    exclude_item_ids: set[str] | tuple[str, ...] = (),
    limit: int = 4,
) -> list[dict[str, Any]]:
    """根据 Live Client 敌方 5 人出装实时评估威胁维度，给出针对性对策装。"""
    if not live_snapshot or not live_snapshot.get("connected"):
        return []
    enemies = live_snapshot.get("enemies") or []
    if not enemies:
        return []
    meta = item_metadata if item_metadata is not None else load_bundled_item_metadata()
    owned_ids = {str(it.get("id") or "") for it in (live_snapshot.get("self_items") or []) if it.get("id")}
    excluded = owned_ids | {str(x) for x in exclude_item_ids if x}

    # 统计敌方威胁分
    threats: dict[str, float] = {"healing": 0.0, "magic": 0.0, "armor": 0.0, "crit_as": 0.0, "shield": 0.0}
    for enemy in enemies:
        for it in enemy.get("items") or []:
            iid = str(it.get("id") or "")
            name = str(it.get("name") or "")
            info = meta.get(iid) or {}
            types = set(info.get("types") or ())
            price = int(info.get("total") or it.get("price") or 0)
            weight = 1.0 if price >= 2000 else 0.4
            if (types & _HEALING_TYPES) or any(h in name for h in _HEALING_ITEM_NAMES):
                threats["healing"] += weight
            if "SpellDamage" in types:
                threats["magic"] += weight
            if "Armor" in types and "Health" in types:
                threats["armor"] += weight
            elif "Armor" in types:
                threats["armor"] += weight * 0.7
            if types & _CRIT_AS_TYPES:
                threats["crit_as"] += weight * 0.8
            if any(s in name for s in _SHIELD_ITEM_NAMES):
                threats["shield"] += weight

    # 根据自己已有装备推测倾向（AP/AD/坦克）以优先推荐适配自己的对策装
    self_ap = self_ad = self_tank = 0
    for it in live_snapshot.get("self_items") or []:
        types = set((meta.get(str(it.get("id") or "")) or {}).get("types") or ())
        if "SpellDamage" in types:
            self_ap += 1
        if "Damage" in types or "CriticalStrike" in types:
            self_ad += 1
        if types & _TANK_ITEM_TYPES:
            self_tank += 1

    def _pick_best_for_role(candidates: tuple[str, ...]) -> str | None:
        # AP 优先法强装、AD 优先物理装、坦克优先防御装
        scored: list[tuple[int, str]] = []
        for cid in candidates:
            if cid in excluded:
                continue
            types = set((meta.get(cid) or {}).get("types") or ())
            bonus = 0
            if self_ap > self_ad and "SpellDamage" in types:
                bonus += 3
            elif self_ad >= self_ap and ("Damage" in types or "ArmorPenetration" in types or "CriticalStrike" in types):
                bonus += 3
            if self_tank >= 2 and (types & _TANK_ITEM_TYPES):
                bonus += 2
            scored.append((bonus, cid))
        if not scored:
            return None
        scored.sort(key=lambda x: -x[0])
        return scored[0][1]

    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for tag, threshold, candidates, reason in _COUNTER_RULES:
        score = threats.get(tag, 0.0)
        if score < threshold:
            continue
        chosen = _pick_best_for_role(candidates)
        if not chosen or chosen in seen:
            continue
        seen.add(chosen)
        info = _item_info(chosen, store_items, meta)
        results.append({
            **info,
            "threat": tag,
            "score": round(score, 2),
            "reason": reason,
        })
    results.sort(key=lambda x: -x["score"])
    return results[:limit]


def _is_component_of(component_id: str, target_id: str, parents: dict[str, list[str]], depth: int = 0) -> bool:
    if depth > 4 or not component_id or component_id == target_id:
        return False
    direct = parents.get(component_id) or ()
    if target_id in direct:
        return True
    return any(_is_component_of(p, target_id, parents, depth + 1) for p in direct)


def evaluate_purchase_progress(
    live_snapshot: dict[str, Any] | None,
    recommended_core_ids: list[str],
    store_items: dict[str, Any] | None = None,
    *,
    item_metadata: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """计算下一件推荐核心装的购装进度（自动抵扣身上已买的小件价格）。"""
    if not live_snapshot or not live_snapshot.get("connected") or not recommended_core_ids:
        return None
    current_gold = live_snapshot.get("current_gold")
    if current_gold is None:
        return None
    meta = item_metadata if item_metadata is not None else load_bundled_item_metadata()
    parents = _reverse_recipe_parents() if item_metadata is None else {}
    if item_metadata is not None:
        for iid, info in meta.items():
            for dst in (info or {}).get("into") or ():
                parents.setdefault(str(iid), []).append(str(dst))

    owned_list = [str(it.get("id") or "") for it in (live_snapshot.get("self_items") or []) if it.get("id")]
    owned_set = set(owned_list)

    target_id = next((str(cid) for cid in recommended_core_ids if str(cid) and str(cid) not in owned_set), None)
    if not target_id:
        return None
    target_info = _item_info(target_id, store_items, meta)
    total_cost = target_info["total"]
    if total_cost <= 0:
        return None

    owned_components: list[dict[str, Any]] = []
    deducted = 0
    for oid in owned_list:
        if _is_component_of(oid, target_id, parents):
            comp_info = _item_info(oid, store_items, meta)
            deducted += comp_info["total"]
            owned_components.append(comp_info)
    remaining = max(0, total_cost - deducted)
    gold_short = max(0, remaining - int(current_gold))
    return {
        "target": target_info,
        "total_cost": total_cost,
        "deducted_cost": deducted,
        "remaining_cost": remaining,
        "current_gold": int(current_gold),
        "gold_short": gold_short,
        "can_buy_now": gold_short == 0,
        "owned_components": owned_components,
    }


def heartsteel_tip(live_snapshot: dict[str, Any] | None, *, hero_is_melee: bool | None = None) -> dict[str, Any] | None:
    """结合自身攻击距离与敌方前排数量，评估「心之钢」适配度提示。"""
    if not live_snapshot or not live_snapshot.get("connected"):
        return None
    atk_range = live_snapshot.get("attack_range")
    is_melee = hero_is_melee if hero_is_melee is not None else (atk_range is not None and atk_range <= 350)
    if not is_melee:
        return None
    enemies = live_snapshot.get("enemies") or []
    if len(enemies) < 3:
        return None
    meta = load_bundled_item_metadata()
    frontline = 0
    for enemy in enemies:
        has_tank_item = any(
            bool(set((meta.get(str(it.get("id") or "")) or {}).get("types") or ()) & {"Health", "Armor", "SpellBlock"})
            for it in (enemy.get("items") or [])
        )
        if has_tank_item:
            frontline += 1
    if frontline >= 3:
        return {"id": "heartsteel", "severity": "success", "title": "心之钢", "message": "对面肉盾/近战较多，适合出心之钢"}
    if frontline == 2:
        return {"id": "heartsteel", "severity": "info", "title": "心之钢", "message": "敌方前排中等，能贴身再考虑心之钢"}
    return None


_DATA_DIR = Path(__file__).resolve().parent / "data"


@lru_cache(maxsize=1)
def _canonical_name_to_id() -> dict[str, str]:
    """从内置 static_bundled.json 构造「精确中文名 -> 标准海克斯 ID」映射（不做模糊子串匹配）。"""
    path = _DATA_DIR / "static_bundled.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        augs = data.get("augments") if isinstance(data, dict) else {}
        return {
            str(v["name"]).strip(): str(k)
            for k, v in (augs or {}).items()
            if isinstance(v, dict) and v.get("name")
        }
    except (OSError, ValueError):
        return {}


@lru_cache(maxsize=1)
def load_augment_synergies() -> dict[str, Any]:
    """加载 ID 核对后的高置信度海克斯 Combo 与流派库；若用户数据目录有外部覆盖文件则合并优先使用。"""
    from .config import app_home

    base_path = _DATA_DIR / "augment_synergies.json"
    data: dict[str, Any] = {"combos": [], "archetypes": []}
    for candidate in (base_path, app_home() / "data" / "augment_synergies.json"):
        try:
            if not candidate.is_file():
                continue
            parsed = json.loads(candidate.read_text(encoding="utf-8"))
            if not isinstance(parsed, dict):
                continue
            if isinstance(parsed.get("combos"), list):
                by_id = {c.get("id"): c for c in data["combos"] if isinstance(c, dict) and c.get("id")}
                for c in parsed["combos"]:
                    if isinstance(c, dict) and c.get("id"):
                        by_id[c["id"]] = c
                data["combos"] = list(by_id.values())
            if isinstance(parsed.get("archetypes"), list):
                by_name = {a.get("name"): a for a in data["archetypes"] if isinstance(a, dict) and a.get("name")}
                for a in parsed["archetypes"]:
                    if isinstance(a, dict) and a.get("name"):
                        by_name[a["name"]] = a
                data["archetypes"] = list(by_name.values())
        except (OSError, ValueError):
            continue
    return data


def _resolve_canonical_id(augment_id: str | None, aug_name: str = "") -> str:
    """将海克斯 ID 或精确中文名解析为标准海克斯 ID（如 '1048'）。"""
    aid = str(augment_id or "").strip()
    syns = load_augment_synergies()
    known_ids = {
        str(x)
        for grp in syns.get("archetypes", [])
        for x in (grp.get("ids") or ())
    } | {
        str(x)
        for c in syns.get("combos", [])
        for x in list(c.get("anchors") or ()) + list(c.get("partners") or ())
    }
    if aid and aid in known_ids:
        return aid
    name = str(aug_name or "").strip()
    if name:
        mapped = _canonical_name_to_id().get(name)
        if mapped:
            return mapped
    return aid


def _match_archetypes(aug_name: str, aug_desc: str = "", augment_id: str | None = None) -> list[tuple[str, str]]:
    """严格按核对过的海克斯标准 ID 归类流派（不再使用容易误命中的描述文本关键词）。"""
    cid = _resolve_canonical_id(augment_id, aug_name)
    if not cid:
        return []
    hits: list[tuple[str, str]] = []
    for arch in load_augment_synergies().get("archetypes", []):
        if cid in (arch.get("ids") or ()):
            hits.append((str(arch["name"]), str(arch.get("summary") or "")))
    return hits


def slot_archetypes(store: Any, augment_id: str | None) -> list[str]:
    """返回某个海克斯命中的高置信度流派标签列表（仅按 ID 精准匹配）。"""
    if not augment_id:
        return []
    augs_dict = getattr(store, "augments", None) or {}
    meta = augs_dict.get(str(augment_id)) or {}
    name = meta.get("name") or ""
    return [title for title, _ in _match_archetypes(name, "", augment_id=str(augment_id))]


def _match_true_combo(
    store: Any,
    selected_augments: list[str],
    augment_id: str,
) -> dict[str, Any] | None:
    """检查候选海克斯与本局已选海克斯是否构成真 Combo（至少一方为 Combo 核心锚点，另一方为同套搭档）。"""
    augs_dict = getattr(store, "augments", None) or {}
    c_meta = augs_dict.get(str(augment_id)) or {}
    c_cid = _resolve_canonical_id(str(augment_id), c_meta.get("name") or "")
    if not c_cid:
        return None

    best_hit: dict[str, Any] | None = None
    combos = load_augment_synergies().get("combos", [])
    for sid in selected_augments:
        if str(sid) == str(augment_id):
            continue
        s_meta = augs_dict.get(str(sid)) or {}
        s_name = s_meta.get("name") or str(sid)
        s_cid = _resolve_canonical_id(str(sid), s_name)
        if not s_cid or s_cid == c_cid:
            continue
        for combo in combos:
            anchors = set(str(x) for x in (combo.get("anchors") or ()))
            partners = set(str(x) for x in (combo.get("partners") or ()))
            if (s_cid in anchors and c_cid in partners) or (c_cid in anchors and s_cid in partners):
                bonus = float(combo.get("bonus") or 2.4)
                if best_hit is None or bonus > best_hit["bonus"]:
                    best_hit = {
                        "combo_name": str(combo.get("name") or ""),
                        "partner_name": s_name,
                        "bonus": bonus,
                        "reason": str(combo.get("reason") or ""),
                    }
    return best_hit


def evaluate_slot_synergy(
    store: Any,
    selected_augments: list[str] | None,
    active_plan: dict[str, Any] | None,
    augment_id: str | None,
) -> dict[str, Any]:
    """综合高置信度真 Combo、同流派 ID 联动与当前成套方案，评估某张候选卡的搭配度与加分。
    原则：宁缺毋滥，没有可靠联动时不给虚高加分。
    """
    archetypes = slot_archetypes(store, augment_id)
    if not augment_id:
        return {"archetypes": [], "synergy": None, "synergy_reason": "", "plan_match": None, "matched_archetype": None, "synergy_bonus": 0.0}

    aid = str(augment_id)
    augs_dict = getattr(store, "augments", None) or {}
    c_set = set(archetypes)

    synergy_text: str | None = None
    synergy_reason = ""
    matched_arch: str | None = None
    bonus = 0.0

    # 1. 最高优先级：命中经过核对的真 Combo（例如 虚幻武器+秘术冲拳、珠光护手+易损、死亡之环+治疗等）
    if selected_augments:
        combo = _match_true_combo(store, list(selected_augments), aid)
        if combo:
            matched_arch = combo["combo_name"]
            synergy_text = f"真Combo「{combo['combo_name']}」· 搭配「{combo['partner_name']}」"
            synergy_reason = combo["reason"]
            bonus += combo["bonus"]
        elif c_set:
            # 2. 次优先级：与已选海克斯同属一个 ID 核对流派
            partner_hits: list[tuple[str, str]] = []
            for sid in selected_augments:
                if str(sid) == aid:
                    continue
                s_meta = augs_dict.get(str(sid)) or {}
                s_name = s_meta.get("name") or ""
                s_arches = set(slot_archetypes(store, str(sid)))
                shared = sorted(c_set & s_arches)
                if shared:
                    partner_hits.append((s_name or str(sid), shared[0]))
            if partner_hits:
                matched_arch = partner_hits[0][1]
                partners = list(dict.fromkeys(p[0] for p in partner_hits))[:2]
                synergy_text = f"搭配「{'/'.join(partners)}」（{matched_arch}）"
                bonus += 1.5 + 0.5 * min(2, len(partner_hits) - 1)

    # 3. 与当前选中成套流派方案的契合度
    plan_match = offer_plan_match(active_plan, aid) if active_plan else None
    if plan_match:
        bonus += 1.0 if plan_match.startswith("方案核心") else 0.4

    return {
        "archetypes": archetypes,
        "synergy": synergy_text,
        "synergy_reason": synergy_reason,
        "plan_match": plan_match,
        "matched_archetype": matched_arch,
        "synergy_bonus": round(bonus, 2),
    }


def recommend_augment_synergies(
    store: Any,
    hero_augments: list[dict[str, Any]],
    selected_augments: list[str] | None = None,
    *,
    limit: int = 4,
) -> list[dict[str, Any]]:
    """海克斯搭配推荐：
    - 若已选海克斯非空：找出与已选海克斯同流派、且本英雄胜率靠前的后续搭配海克斯；
    - 若未选海克斯：从本英雄高胜率海克斯中自动归纳 1~2 套最契合的流派搭配组合。
    """
    augs_dict = getattr(store, "augments", None) or {}
    selected = [str(x) for x in (selected_augments or []) if x]
    selected_set = set(selected)

    # 只从有名称的候选海克斯里挑，优先按 delta 胜率排序
    candidates = [a for a in (hero_augments or []) if a.get("id") and a.get("name") and a.get("id") not in selected_set]
    candidates.sort(key=lambda a: (a.get("delta") is None, -(a.get("delta") if a.get("delta") is not None else -999.0)))

    if selected:
        combos: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        # 1. 先挑命中高置信度真 Combo 且本英雄胜率不为负的后续海克斯
        for cand in candidates:
            if cand.get("delta") is not None and cand["delta"] < -1.5:
                continue
            hit = _match_true_combo(store, selected, str(cand["id"]))
            if not hit:
                continue
            seen_ids.add(str(cand["id"]))
            combos.append({
                "mode": "followup",
                "archetype": hit["combo_name"],
                "id": cand["id"],
                "name": cand["name"],
                "delta": cand.get("delta"),
                "with_names": [hit["partner_name"]],
                "reason": f"真Combo「{hit['combo_name']}」· 搭配「{hit['partner_name']}」",
            })
            if len(combos) >= limit:
                return combos
        # 2. 再补充同 ID 流派且本英雄正向胜率的后续海克斯
        active_arch: dict[str, list[str]] = {}
        for sid in selected:
            meta = augs_dict.get(sid) or {}
            sname = meta.get("name") or sid
            for arch_name, _ in _match_archetypes(sname, "", augment_id=sid):
                active_arch.setdefault(arch_name, []).append(sname)
        if not active_arch:
            return combos
        for cand in candidates:
            cid = str(cand["id"])
            if cid in seen_ids or (cand.get("delta") is not None and cand["delta"] < -1.0):
                continue
            c_arches = [a for a, _ in _match_archetypes(cand["name"], "", augment_id=cid) if a in active_arch]
            if not c_arches:
                continue
            arch = c_arches[0]
            partners = active_arch[arch]
            combos.append({
                "mode": "followup",
                "archetype": arch,
                "id": cand["id"],
                "name": cand["name"],
                "delta": cand.get("delta"),
                "with_names": partners[:2],
                "reason": f"搭配「{'/'.join(partners[:2])}」（{arch}）",
            })
            if len(combos) >= limit:
                break
        return combos

    # 未选海克斯时：按本英雄正向胜率海克斯聚合流派搭配（宁缺毋滥，不纳入负胜率海克斯）
    by_arch: dict[str, list[dict[str, Any]]] = {}
    arch_desc: dict[str, str] = {}
    pool = [c for c in candidates if (c.get("delta") is None or c.get("delta") >= 0.0) and c.get("sample") != "low"][:40]
    for cand in pool:
        for arch_name, summary in _match_archetypes(cand["name"], "", augment_id=str(cand["id"])):
            arch_desc[arch_name] = summary
            by_arch.setdefault(arch_name, []).append(cand)

    groups: list[dict[str, Any]] = []
    for arch_name, members in by_arch.items():
        if len(members) < 2:
            continue
        top_members = members[:4]
        avg_delta = sum((m.get("delta") or 0.0) for m in top_members) / len(top_members)
        groups.append({
            "mode": "archetype",
            "archetype": arch_name,
            "summary": arch_desc.get(arch_name, ""),
            "augments": [{"id": m["id"], "name": m["name"], "delta": m.get("delta")} for m in top_members],
            "score": round(avg_delta, 2),
        })
    groups.sort(key=lambda g: (-len(g["augments"]), -g["score"]))
    return groups[:2]


def offer_synergy_for_slot(
    store: Any,
    selected_augments: list[str] | None,
    augment_id: str | None,
) -> str | None:
    """检查当前三选一/四选一的某张卡是否与已选海克斯形成搭配，返回简短标注文本。"""
    if not augment_id or not selected_augments:
        return None
    return evaluate_slot_synergy(store, selected_augments, None, augment_id).get("synergy")


def _classify_build_style(item_ids: list[str], item_meta: dict[str, dict[str, Any]]) -> tuple[str, tuple[str, ...], str]:
    """根据核心三件的装备属性标签自动归类流派名、对应海克斯流派与简述。"""
    counts: dict[str, int] = {"ap": 0, "crit": 0, "as": 0, "ad": 0, "tank": 0, "support": 0, "burn": 0}
    burn_ids = {"6653", "2503", "3116"}
    for iid in item_ids:
        sid = str(iid)
        if sid in burn_ids:
            counts["burn"] += 1
        types = set((item_meta.get(sid) or {}).get("types") or ())
        if "SpellDamage" in types:
            counts["ap"] += 1
        if "CriticalStrike" in types:
            counts["crit"] += 1
        if "AttackSpeed" in types or "OnHit" in types:
            counts["as"] += 1
        if "Damage" in types or "ArmorPenetration" in types:
            counts["ad"] += 1
        if types & {"Armor", "SpellBlock", "Health"}:
            counts["tank"] += 1
        if "ManaRegen" in types and ("SpellDamage" in types or "AbilityHaste" in types):
            counts["support"] += 1

    if counts["support"] >= 2 and counts["ap"] <= 2:
        return "盾奶软辅流", ("盾奶永动流", "无限技能流"), "偏功能护盾与治疗续航，优先拿盾奶/急速海克斯"
    if counts["burn"] >= 1 and counts["ap"] >= 2:
        return "灼烧持续法伤流", ("灼烧持续伤害流", "无限技能流", "技能暴击爆发流"), "靠技能灼烧与高频率消耗打持续伤害"
    if counts["ap"] >= 2:
        return "法强爆发流", ("技能暴击爆发流", "无限技能流", "灼烧持续伤害流"), "以法强与爆发输出为核心，优先技能暴击/极速海克斯"
    if counts["crit"] >= 2 or (counts["crit"] >= 1 and counts["as"] >= 2):
        return "暴击走A流", ("普攻特效走A流", "技能暴击爆发流"), "高暴击与攻速拉扯输出，优先双刀/攻速/射程海克斯"
    if counts["as"] >= 2:
        return "攻速特效流", ("普攻特效走A流", "装备特效流"), "普攻与攻击特效高频触发，优先特效/攻速海克斯"
    if counts["tank"] >= 2 and counts["ad"] <= 1 and counts["ap"] <= 1:
        return "肉坦前排流", ("肉坦巨兽流", "盾奶永动流"), "高生命值与双抗承伤开团，优先体型/护盾/回复海克斯"
    if counts["ad"] >= 2 and counts["tank"] >= 1:
        return "战士半肉流", ("肉坦巨兽流", "机动突进流", "装备特效流"), "兼顾输出与坦度进场持续作战"
    if counts["ad"] >= 2:
        return "物理穿甲爆发流", ("机动突进流", "装备特效流", "无限技能流"), "高物理攻击与穿透秒杀脆皮"
    return "高胜率常规流", ("无限技能流", "装备特效流"), "基于大数据高胜率核心三件搭配的综合方案"


def build_playstyle_plans(
    store: Any,
    builds: dict[str, Any] | None,
    hero_augments: list[dict[str, Any]] | None,
    item_stats: list[dict[str, Any]] | None = None,
    *,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """为当前英雄生成 1~3 套「成套流派方案」（方案名 + 核心三件 + 鞋子 + 配套海克斯 + 胜率）。"""
    item_meta = load_bundled_item_metadata()
    b = builds or {}
    cores = list(b.get("core") or [])[:limit]
    if not cores and item_stats:
        top_items = [x["item"] for x in item_stats[:3] if x.get("item")]
        if top_items:
            cores = [{"items": top_items, "win": item_stats[0].get("win"), "games": item_stats[0].get("games")}]
    if not cores:
        return []

    shoes_list = [x["item"] for x in (b.get("shoes") or []) if x.get("item")]
    augs = [a for a in (hero_augments or []) if a.get("id") and a.get("name")]
    augs.sort(key=lambda a: (a.get("delta") is None, -(a.get("delta") if a.get("delta") is not None else -999.0)))
    reliable_augs = [a for a in augs if a.get("sample") != "low"] or augs

    plans: list[dict[str, Any]] = []
    used_titles: dict[str, int] = {}
    for idx, core in enumerate(cores):
        core_items = [x for x in (core.get("items") or []) if x.get("id")]
        if not core_items:
            continue
        item_ids = [str(x["id"]) for x in core_items]
        style_name, arch_names, summary = _classify_build_style(item_ids, item_meta)
        count = used_titles.get(style_name, 0) + 1
        used_titles[style_name] = count
        if count > 1 and core_items[0].get("name"):
            short_first = str(core_items[0]["name"])[:4]
            title = f"{short_first}{style_name}"
        else:
            title = style_name

        # 按流派匹配本英雄正向胜率海克斯（宁缺毋滥，不塞入负胜率海克斯）
        matched_augs: list[dict[str, Any]] = []
        backup_augs: list[dict[str, Any]] = []
        matched_ids: set[str] = set()
        positive_augs = [a for a in reliable_augs if a.get("delta") is None or a["delta"] >= 0.0]
        for a in positive_augs:
            arches = {name for name, _ in _match_archetypes(a["name"], "", augment_id=str(a["id"]))}
            if arches & set(arch_names):
                matched_augs.append({"id": a["id"], "name": a["name"], "delta": a.get("delta"), "rarity": a.get("rarity")})
                matched_ids.add(a["id"])
            if len(matched_augs) >= 4:
                break
        for a in positive_augs:
            if a["id"] in matched_ids:
                continue
            target = matched_augs if len(matched_augs) < 3 else backup_augs
            target.append({"id": a["id"], "name": a["name"], "delta": a.get("delta"), "rarity": a.get("rarity")})
            matched_ids.add(a["id"])
            if len(matched_augs) >= 3 and len(backup_augs) >= 3:
                break

        plans.append({
            "key": f"plan-{idx}",
            "index": idx,
            "title": title,
            "style": style_name,
            "archetypes": list(arch_names),
            "summary": summary,
            "win": core.get("win"),
            "games": core.get("games"),
            "core_items": core_items,
            "shoes": shoes_list[:1],
            "core_augments": matched_augs[:4],
            "backup_augments": backup_augs[:3],
        })
    return plans


def offer_plan_match(active_plan: dict[str, Any] | None, augment_id: str | None) -> str | None:
    """判断三选一/四选一某张卡是否契合当前选中的成套方案。"""
    if not active_plan or not augment_id:
        return None
    aid = str(augment_id)
    title = active_plan.get("title") or "当前方案"
    if any(str(a.get("id")) == aid for a in (active_plan.get("core_augments") or [])):
        return f"方案核心（{title}）"
    if any(str(a.get("id")) == aid for a in (active_plan.get("backup_augments") or [])):
        return f"方案备选（{title}）"
    return None
