"""单英雄资料面板：胜率与评级、海克斯全表、出装、加点。主窗口和游戏内浮窗共用。"""

from __future__ import annotations

from . import cloud, recommend

MIN_SHARE = 0.1     # 旧的非核心出装栏目仍按现有规则过滤低出场组合。

# 召唤师技能组合：出场率 ≥3% 且至少 1000 局的，按胜率排，最多三组（用户 10-23 定，和官网数据页一致）。
# 以前是 ≥10%、最多两组：一半英雄只剩一组，格温的疾跑+雪球（5%、胜率最高、1 万多局）被挡掉。
# 一组都不够时（极少见）放出场最多的那一组。
SUMMONER_MIN_PICK = 0.03
SUMMONER_MIN_GAMES = 1000
SUMMONER_SHOW = 3


def sort_summoners(rows: list[dict]) -> list[dict]:
    enough = sorted((r for r in rows if r["pick"] >= SUMMONER_MIN_PICK and r["games"] >= SUMMONER_MIN_GAMES),
                    key=lambda r: -r["win"])
    return enough[:SUMMONER_SHOW] or sorted(rows, key=lambda r: -r["games"])[:1]


def by_win(rows: list[dict], min_games: int = 0) -> list[dict]:
    """非核心出装栏目保持原有的出场筛选和胜率排序。"""
    def share(x):
        return x.get("pick") or x.get("games") or 0
    top = max((share(x) for x in rows), default=0)
    keep = [x for x in rows if x.get("win") is not None and share(x) >= top * MIN_SHARE
            and (x.get("games") or min_games) >= min_games]
    return sorted(keep, key=lambda x: -x["win"])


def hero_panel(
    store,
    hero_key,
    k: int = 300,
    *,
    allow_network: bool = True,
    selected_augments: list[str] | None = None,
    live_snapshot: dict | None = None,
    selected_plan_key: str | None = None,
) -> dict | None:
    hid = store.resolve_hero(hero_key)
    if not hid:
        return None
    data = store.hero(hid, allow_network=allow_network) or {}
    ag = store.win_data(hid, allow_network=allow_network) or {}
    ag_augs = ag.get("augments") or {}
    # 测试服数据的新海克斯：只显示测试服胜率，不算 Δ，不进「推荐海克斯」排行（不是同一个版本的数据）
    provisional = store.provisional_augments() if hasattr(store, "provisional_augments") else {}
    blend = recommend.band_blend(store, hid, ag, k)  # 选了分段：Δ 和三选一一样按分段、全体综合

    augs = []
    for a in data.get("augments", []):
        meta = store.augments.get(a["id"], {})
        x = ag_augs.get(a["id"]) or {}
        d = None
        if a["id"] in provisional:
            pass
        elif blend is not None:
            d = (blend.get(a["id"]) or {}).get("delta")
        elif x.get("win") is not None and x.get("games") and ag.get("sample_win") is not None:
            d = recommend.smoothed_delta(x["win"], x["games"], ag["sample_win"], k)
        augs.append({**a, "name": meta.get("name", a["id"]), "icon": meta.get("icon"),
                     "desc": meta.get("desc"), "win": x.get("win"), "games": x.get("games"),
                     "source": ("pbe" if a["id"] in provisional else "public") if x else None,
                     "delta": None if d is None else round(d, 2),
                     "sample": recommend.sample_level(((blend or {}).get(a["id"]) or {}).get("games_all")
                                                      or x.get("games"))})

    items = store.items

    def item(i, name=None):
        it = items.get(str(i), {})
        return {"id": str(i), "name": it.get("name") or name or str(i), "icon": it.get("icon")}

    b = data.get("builds") or {}
    # 核心三件由资料包完成样本筛选和推荐排序；其他旧栏目保持原有客户端规则。
    # 1.1.7：选了前 5% 且这个英雄前 5% 有够格路线时换成前 5% 的，否则用资料包里的全体（选了分段时标「全体」）。
    # 1.3.1：局数不到门槛的路线不显示，不够三条就少显示几条，一条都没有就不显示这一栏（云控 core_min_games）。
    # 前 5% 的路线筛完一条不剩时退回全体，标签按实际用的那份写。
    if hasattr(store, "core_min_games") and cloud.feature("core_min_games"):
        least = store.core_min_games()

        def enough(rows):
            return [x for x in rows or [] if not (type(x.get("games")) is int and x["games"] < least)]
    else:
        def enough(rows):
            return rows or []
    band_core = enough(store.core_builds(hid) if hasattr(store, "core_builds") else None)
    core = band_core or enough(b.get("core"))
    # 1.3.1：官方资料写明这位英雄用前 5% 还是全体时总是标出来，不管玩家选没选分段（云控 core_band_label）
    population = (store.core_population(hid) if not band_core and hasattr(store, "core_population")
                  and cloud.feature("core_band_label") else None)
    if not core:
        core_band = None
    elif population:
        from .data.store import CORE_LABELS
        core_band = CORE_LABELS[population]
    else:
        core_band = store.equipment_label(bool(band_core)) if hasattr(store, "equipment_label") else None
    builds = {
        "full": [{**x, "items": [item(i) for i in x["items"]]} for x in by_win(b.get("full", []))],
        "core": [{**x, "items": [item(i) for i in x["items"]]} for x in core],
        "first": [{**x, "item": item(x["item"])} for x in by_win(b.get("first", []))],
        "shoes": [{**x, "item": item(x["item"])} for x in by_win(b.get("shoes", []))],
        "start": [{**x, "items": [item(i) for i in x["items"]]} for x in by_win(b.get("start", []))],
    }
    # 统计数据里的召唤师技能、装备（数据里有 hero_spells.json / hero_items.json 才有）
    summoners, sum_src, item_stats = [], "", []
    if hasattr(store, "hero_spells"):
        spells = store.spells
        rows, sum_src = store.hero_spells(hid)
        summoners = [{**r, "spells": [{"id": x, "name": (spells.get(x) or {}).get("name") or x,
                                       "icon": (spells.get(x) or {}).get("icon")} for x in r["spells"]]}
                     for r in sort_summoners(rows)]
        rows, _ = store.hero_items(hid)
        item_stats = [{**r, "item": item(r["item"])} for r in rows[:6]]
    rank = (store.ranks.get("heroes") or {}).get(hid, {})
    n_heroes = len(store.ranks.get("heroes") or {}) or None
    status = store.status()
    official = status.get("official") or {}

    from . import counter
    plans = counter.build_playstyle_plans(store, builds, augs, item_stats, hero_id=hid)
    active_plan = next((p for p in plans if p["key"] == selected_plan_key), None)
    if active_plan is None and selected_augments and plans:
        sel_set = {str(x) for x in selected_augments}
        def _plan_match_score(p: dict) -> tuple[int, int]:
            c_hit = sum(1 for a in (p.get("core_augments") or ()) if str(a.get("id")) in sel_set)
            b_hit = sum(1 for a in (p.get("backup_augments") or ()) if str(a.get("id")) in sel_set)
            return (c_hit * 2 + b_hit, -int(p.get("index") or 0))
        best_p = max(plans, key=_plan_match_score)
        if _plan_match_score(best_p)[0] > 0:
            active_plan = best_p
    if active_plan is None:
        active_plan = plans[0] if plans else None
    trap_items = counter.evaluate_trap_items(store, hid)
    hero_combos = counter.hero_combos_for_hero(store, hid)
    augment_synergies = counter.recommend_augment_synergies(store, augs, selected_augments)
    augment_linked_items = []
    item_trigger_tags = {}
    counter_items = []
    purchase_progress = None
    if selected_augments or live_snapshot:
        if selected_augments:
            augment_linked_items = counter.augment_item_recommendations(
                store, hid, list(selected_augments), builds=builds, item_stats=item_stats,
            )
            item_trigger_tags = counter.augment_trigger_tags(list(selected_augments))
        if live_snapshot and live_snapshot.get("connected"):
            if active_plan and active_plan.get("core_items"):
                core_ids = [x["id"] for x in active_plan["core_items"] if x.get("id")]
            else:
                core_ids = [x["id"] for c in builds["core"][:1] for x in (c.get("items") or []) if x.get("id")]
            if not core_ids:
                core_ids = [x["item"]["id"] for x in item_stats[:4] if x.get("item", {}).get("id")]
            counter_items = counter.evaluate_counter_items(
                live_snapshot, store.items, exclude_item_ids=set(core_ids),
            )
            purchase_progress = counter.evaluate_purchase_progress(live_snapshot, core_ids, store.items)

    return {
        "hero": store.heroes.get(hid),
        "rank": {**rank, "total": n_heroes},
        "augments": augs, "builds": builds, "core_band": core_band, "skills": data.get("skills", []), "spells": data.get("spells", {}),
        "partners": [{**p, "hero": store.heroes.get(p["hero"], {"id": p["hero"]})}
                     for p in data.get("partners", [])],
        "date": data.get("date"), "patch": store.static.get("patch"),
        "data_patch": ag.get("patch"), "data_revision": status.get("dataset_revision"),
        "official_revision": official.get("official_revision"), "official_origin": official.get("official_origin"),
        "splash": data.get("splash"),
        "win_source": ag.get("label") or "暂无统计数据", "summoners": summoners,
        "summoner_source": sum_src if summoners else "", "summoner_source_date": str(getattr(getattr(store, "dataset", None), "snapshot_at", "") or "")[:10] or None,
        "item_stats": item_stats,
        "plans": plans,
        "active_plan": active_plan,
        "augment_synergies": augment_synergies,
        "augment_linked_items": augment_linked_items,
        "item_trigger_tags": item_trigger_tags,
        "counter_items": counter_items,
        "trap_items": trap_items,
        "hero_combos": hero_combos,
        "purchase_progress": purchase_progress,
    }
