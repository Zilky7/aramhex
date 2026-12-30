"""验证源码模式下隐藏不可用设置项、开机自启路径修复，以及基于海克斯流派的搭配推荐。"""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from lolhex import counter, recommend
from lolhex.ui import autostart


def _fake_store():
    augments = {
        "1030": {"name": "尤里卡", "rarity": "prismatic", "desc": "获得相当于法术强度的技能急速。"},
        "1068": {"name": "循环往复", "rarity": "gold", "desc": "获得技能急速。"},
        "1041": {"name": "歌利亚巨人", "rarity": "prismatic", "desc": "体型变大，获得生命值和适应之力。"},
        "1048": {"name": "珠光护手", "rarity": "prismatic", "desc": "你的技能可以造成暴击。"},
        "1007": {"name": "大力", "rarity": "silver", "desc": "获得攻击力。"},
    }
    win_rows = {
        "1030": {"win": 0.56, "games": 5000},
        "1068": {"win": 0.53, "games": 5000},
        "1041": {"win": 0.58, "games": 5000},
        "1048": {"win": 0.54, "games": 5000},
        "1007": {"win": 0.51, "games": 5000},
    }
    return SimpleNamespace(
        augments=augments,
        ranks={"heroes": {"17": {"win": 0.50}}, "augments": win_rows},
        static={"patch": "16.23"},
        hero=lambda hid, allow_network=False: {"augments": []},
        win_data=lambda hid, allow_network=False: {"sample_win": 0.50, "augments": win_rows, "label": "全体"},
        excluded_augments=lambda: set(),
    )


def test_synergy_recommendation_alongside_winrate():
    store = _fake_store()
    # 纯胜率最高是 1041（歌利亚巨人 58%），但玩家已选 1030（尤里卡，法强极速无限技能）
    ev = recommend.evaluate(store, "17", ["1068", "1041", "1007"], selected_augments=["1030"])
    # 纯胜率首选仍为歌利亚巨人
    assert ev["best_index"] == 1
    assert "歌利亚巨人" in ev["advice"]
    # 流派搭配推荐应指向与「尤里卡」构成真Combo的「循环往复」
    assert ev["synergy_best_index"] == 0
    assert "循环往复" in ev["synergy_advice"]
    assert "尤里卡" in ev["synergy_advice"]
    assert ev["slots"][0].get("synergy_best") is True
    assert ev["slots"][0].get("synergy_score", 0) > ev["slots"][0]["score"]


def test_plan_match_recommendation():
    store = _fake_store()
    plan = {
        "key": "plan-0",
        "title": "法强爆发流",
        "archetypes": ["技能暴击爆发流", "无限技能流"],
        "core_augments": [{"id": "1048", "name": "珠光护手"}],
        "backup_augments": [],
    }
    ev = recommend.evaluate(store, "17", ["1041", "1048"], active_plan=plan)
    assert ev["best_index"] == 0
    assert ev["synergy_best_index"] == 1
    assert "珠光护手" in ev["synergy_advice"]
    assert "法强爆发流" in ev["synergy_advice"]


def test_synergy_json_ids_all_valid_and_no_false_positive():
    import json
    from pathlib import Path

    static_augs = json.loads(
        (Path(__file__).resolve().parents[1] / "lolhex" / "data" / "static_bundled.json").read_text(encoding="utf-8")
    )["augments"]
    syn = counter.load_augment_synergies()
    for c in syn["combos"]:
        for aid in c["anchors"] + c["partners"]:
            assert aid in static_augs, f"Combo {c['id']} has unknown augment ID {aid}"
    for a in syn["archetypes"]:
        for aid in a["ids"]:
            assert aid in static_augs, f"Archetype {a['name']} has unknown augment ID {aid}"
    # 回归基本功（1004）不再因描述里提到治疗/护盾而被误归类到盾奶永动流
    arches_1004 = counter.slot_archetypes(SimpleNamespace(augments=static_augs), "1004")
    assert "盾奶永动流" not in arches_1004


def test_autostart_command_contains_repo_root():
    cmd = autostart._command()
    assert "--minimized" in cmd
    assert "sys.path.insert" in cmd
    assert "lolhex.__main__" in cmd


def test_ethereal_weapon_onhit_items_and_profile_filtering():
    eth_ids = counter.onhit_item_ids(for_ethereal_weapon=True)
    assert {"3115", "3100", "3153", "3091", "6672"}.issubset(eth_ids)
    assert "3085" not in eth_ids and "3087" not in eth_ids

    store = SimpleNamespace(
        augments={"1029": {"name": "虚幻武器", "desc": "你的技能可施加。每个目标有1秒冷却时间。"}},
        items={},
    )
    ap_builds = {"core": [{"items": [{"id": "6653"}, {"id": "3089"}, {"id": "3115"}]}]}
    ap_recs = counter.augment_item_recommendations(store, "17", ["1029"], builds=ap_builds)
    ap_ids = [x["id"] for x in ap_recs]
    assert "3115" in ap_ids and "3100" in ap_ids
    assert ap_ids[0] == "3115"  # 本英雄常规出装里的 OnHit 装优先排第一
    assert "3153" not in ap_ids  # 纯物理装不会混入纯法师推荐
    assert all("虚幻武器" in (x.get("reason") or "") for x in ap_recs)

    ad_builds = {"core": [{"items": [{"id": "3153"}, {"id": "3031"}, {"id": "3036"}]}]}
    ad_recs = counter.augment_item_recommendations(store, "157", ["1029"], builds=ad_builds)
    ad_ids = [x["id"] for x in ad_recs]
    assert ad_ids[0] == "3153"
    assert "3100" not in ad_ids


def test_buildview_highlights_ethereal_weapon_trigger_items():
    from lolhex.ui import buildview

    tags = counter.augment_trigger_tags(["1029"])
    assert "3115" in tags and "3089" not in tags
    assert "虚幻武器" in tags["3115"]["reason"]

    panel_data = {
        "builds": {
            "core": [{
                "ordered": True,
                "items": [
                    {"id": "3115", "name": "纳什之牙"},
                    {"id": "3089", "name": "灭世者的死亡之帽"},
                ],
            }],
        },
        "item_trigger_tags": tags,
        "augment_linked_items": [
            {"id": "3115", "name": "纳什之牙", "reason": "虚幻武器：技能可触发攻击特效", "trigger_badge": "⚡特效"},
            {"id": "3100", "name": "巫妖之祸", "reason": "虚幻武器：技能可触发攻击特效", "trigger_badge": "⚡特效"},
        ],
    }
    lines = buildview.lines(panel_data, None, show_win=True)
    core_line = next(line for line in lines if "纳什之牙" in line)
    assert "纳什之牙<b style='color:#f5c542;font-size:11px'>⚡</b>" in core_line
    assert "灭世者的死亡之帽<b" not in core_line

    extra = buildview.extra_lines(panel_data, None)
    aug_line = next(line for line in extra if "海克斯联动" in line)
    assert "虚幻武器：技能可触发攻击特效" in aug_line
    assert "纳什之牙纳什之牙" not in aug_line


def test_offer_cards_show_augment_linked_items():
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from lolhex.ui.overlay import BadgeLayer

    store = _fake_store()
    store.augments["1029"] = {"name": "虚幻武器", "rarity": "gold", "desc": "技能可触发攻击特效。"}
    store.hero = lambda hid, allow_network=False: {
        "augments": [],
        "builds": {"core": [{"items": ["3115", "3100", "3089"], "win": 0.54}]},
    }
    ev = recommend.evaluate(store, "17", ["1029", "1041", "1007"])
    slot0 = ev["slots"][0]
    linked = slot0.get("linked_items") or []
    assert linked
    assert linked[0]["trigger_badge"] == "⚡特效"
    assert any(x["id"] in ("3115", "3100") for x in linked)
    assert any("联动装备：" in r for r in slot0["reasons"])

    badges = BadgeLayer()
    badges.target_h = 1080
    snap = {
        "evaluation": ev,
        "offer": {"boxes": [(100, 300, 300, 360), (400, 300, 600, 360), (700, 300, 900, 360)]},
        "settings": {"show_winrate": True, "badge_position": "top"},
    }
    layout = badges._badge_layout(snap)
    _, _, _, lines, _, _, _, _, _ = layout[0]
    assert any(ln.startswith("⚡特效：") for ln in lines)
    badges.deleteLater()
    app.processEvents()


def test_anti_combo_warns_against_negative_synergy():
    store = _fake_store()
    store.augments["1029"] = {"name": "虚幻武器", "rarity": "gold", "desc": ""}
    store.augments["1225"] = {"name": "双刀流", "rarity": "prismatic", "desc": ""}
    store.augments["1058"] = {"name": "秘术冲拳", "rarity": "gold", "desc": ""}

    anti = counter.evaluate_slot_synergy(store, ["1029"], None, "1225")
    assert anti["synergy"] and "负向陷阱" in anti["synergy"]
    assert anti["synergy_bonus"] < 0

    pos = counter.evaluate_slot_synergy(store, ["1029"], None, "1058")
    assert pos["synergy"] and "真Combo" in pos["synergy"]
    assert pos["synergy_bonus"] > 0


def test_fit_meta_and_timing_tags_in_evaluate():
    store = _fake_store()
    store.augments["1353"] = {"name": "坦克引擎", "rarity": "gold", "desc": ""}
    store.augments["1999"] = {"name": "冷门强卡", "rarity": "silver", "desc": ""}
    store.augments["1998"] = {"name": "热门弱卡", "rarity": "silver", "desc": ""}
    win_rows = {
        "1353": {"win": 0.56, "games": 5000},
        "1999": {"win": 0.56, "games": 5000},
        "1998": {"win": 0.45, "games": 5000},
    }
    store.win_data = lambda hid, allow_network=False: {"sample_win": 0.50, "augments": win_rows, "label": "全体"}
    store.hero = lambda hid, allow_network=False: {
        "augments": [
            {"id": "1353", "tier": "S", "rarity": "gold", "pick": 0.03},
            {"id": "1999", "tier": "A", "rarity": "silver", "pick": 0.008},
            {"id": "1998", "tier": "C", "rarity": "silver", "pick": 0.08},
        ],
    }

    ev1 = recommend.evaluate(store, "17", ["1353", "1999", "1998"], slot_order=1)
    assert ev1["slots"][0]["timing_tag"] == "⏰ 前期必拿"
    assert ev1["slots"][0]["fit_tag"].startswith("强适配")
    assert ev1["slots"][1]["meta_tag"] == "💎 冷门黑马"
    assert ev1["slots"][2]["meta_tag"] == "⚠ 热门偏弱"
    assert ev1["slots"][2]["fit_tag"].startswith("不适配")

    ev3 = recommend.evaluate(store, "17", ["1353", "1999", "1998"], slot_order=3)
    assert ev3["slots"][0]["timing_tag"] == "⏰ 偏晚慎拿"


def test_sync_item_sets_prefers_lcu_champ_select_hero(tmp_path, monkeypatch):
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path))
    from lolhex.config import Settings
    from lolhex.engine import Engine

    settings = Settings.load()
    settings.seen_welcome = True
    eng = Engine(settings)
    try:
        # 模拟选人阶段 OCR 之前误识别/旧缓存为莫甘娜(25)，但 LCU 实际已换成女警(51)
        eng.state["hero_id"] = "25"
        synced = {}

        class FakeLCU:
            auth = object()
            manual_league_path = ""
            def discover(self, force=False):
                return self.auth
            def get_gameflow_phase(self):
                return "ChampSelect"
            def get_current_champion(self):
                return "51"
            def sync_item_sets(self, hid, hero_name, blocks):
                synced["hid"] = hid
                synced["hero_name"] = hero_name
                synced["blocks"] = blocks
                return {"ok": True, "message": f"ok:{hero_name}"}

        eng._lcu_client = FakeLCU()
        res = eng.sync_item_sets_to_lcu()
        assert res["ok"] is True
        assert synced["hid"] == "51"
        assert eng.state["hero_id"] == "51"
        core_sets = [frozenset(b["items"]) for b in synced["blocks"] if b["type"].startswith(("当前方案", "可选流派", "其他核心路线"))]
        assert len(core_sets) == len(set(core_sets))
    finally:
        eng.stop()


def test_poll_lcu_champ_select_auto_updates_managed_item_set(tmp_path, monkeypatch):
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path))
    from lolhex.config import Settings
    from lolhex.engine import Engine

    settings = Settings.load()
    settings.seen_welcome = True
    eng = Engine(settings)
    try:
        synced = []

        class FakeLCU:
            auth = object()
            manual_league_path = ""
            def discover(self, force=False):
                return self.auth
            def get_gameflow_phase(self):
                return "ChampSelect"
            def get_current_champion(self):
                return "51"
            def has_managed_item_set(self):
                return True
            def sync_item_sets(self, hid, hero_name, blocks):
                synced.append((hid, hero_name))
                return {"ok": True, "message": f"ok:{hero_name}"}

        eng._lcu_client = FakeLCU()
        eng._last_lcu_cs_poll = 0.0
        eng._poll_lcu_champ_select()
        assert eng.state["hero_id"] == "51"
        assert synced and synced[0][0] == "51"
    finally:
        eng.stop()


def test_infinite_ult_ashe_archmage_recommends_cdr_items():
    store = _fake_store()
    store.augments["2087"] = {"name": "大法师", "rarity": "prismatic", "desc": ""}
    store.augments["1349"] = {"name": "终极唤醒", "rarity": "gold", "desc": ""}
    ad_builds = {"core": [{"items": [{"id": "3153"}, {"id": "3091"}, {"id": "3085"}]}]}
    recs = counter.augment_item_recommendations(store, "22", ["2087"], builds=ad_builds)
    rec_ids = [x["id"] for x in recs]
    assert "6696" in rec_ids  # 公理圆弧
    assert "3161" in rec_ids  # 朔极之矛
    assert "3118" not in rec_ids  # 纯法强残疫不混入 AD 寒冰推荐
    assert all(x.get("trigger_badge") == "⏱减CD" for x in recs)

    syn = counter.evaluate_slot_synergy(store, ["2087"], None, "1349")
    assert syn["synergy"] and "大招多重联动" in syn["synergy"]


def test_playstyle_plan_includes_backup_and_avoid_augments():
    from lolhex.ui import buildview

    store = _fake_store()
    builds = {"core": [{"items": [{"id": "3153", "name": "破败王者之刃"}], "win": 0.55}]}
    hero_augs = [
        {"id": "1225", "name": "双刀流", "delta": 4.2, "sample": "high"},
        {"id": "1107", "name": "接二连三", "delta": 3.5, "sample": "high"},
        {"id": "1087", "name": "台风", "delta": 2.8, "sample": "high"},
        {"id": "1041", "name": "歌利亚巨人", "delta": 2.2, "sample": "high"},
        {"id": "1007", "name": "大力", "delta": 1.1, "sample": "high"},
        {"id": "1048", "name": "珠光护手", "delta": -4.5, "sample": "high"},
        {"id": "1030", "name": "尤里卡", "delta": -3.1, "sample": "high"},
    ]
    plans = counter.build_playstyle_plans(store, builds, hero_augs)
    assert plans
    p = plans[0]
    assert p["core_augments"]
    assert p["backup_augments"]
    assert [x["id"] for x in p["avoid_augments"]] == ["1048", "1030"]

    lines = buildview.plans_lines({"plans": plans, "active_plan": p}, None)
    text = "\n".join(lines)
    assert "思路：" in text
    assert "完美海克斯：" in text
    assert "平替海克斯：" in text
    assert "避坑海克斯：" in text
    assert "珠光护手(-4.5)" in text

    assert counter.offer_plan_match(p, "1048").startswith("⚠ 避坑")


def test_special_plans_json_valid_and_ashe_infinite_ult():
    import json
    from pathlib import Path

    static = json.loads(
        (Path(__file__).resolve().parents[1] / "lolhex" / "data" / "static_bundled.json").read_text(encoding="utf-8")
    )
    meta = counter.load_bundled_item_metadata()
    specs = counter.load_special_plans()
    assert "22" in specs
    for hid, plist in specs.items():
        assert hid in static["heroes"], f"Unknown hero {hid} in special_plans.json"
        for sp in plist:
            for iid in sp.get("core_items", []) + sp.get("shoes", []):
                assert iid in meta, f"Unknown item {iid} in special_plans.json"
            for aid in sp.get("core_augments", []) + sp.get("backup_augments", []) + sp.get("avoid_augments", []):
                assert aid in static["augments"], f"Unknown augment {aid} in special_plans.json"

    store = SimpleNamespace(
        augments=static["augments"],
        items={},
    )
    builds = {"core": [{"items": [{"id": "3153", "name": "破败王者之刃"}], "win": 0.52}]}
    plans = counter.build_playstyle_plans(store, builds, [], hero_id="22")
    ult_plan = next((p for p in plans if p["key"] == "ashe_infinite_ult"), None)
    assert ult_plan is not None
    assert ult_plan["title"] == "★ 无限大招流"
    assert [x["id"] for x in ult_plan["core_items"]] == ["6696", "3161", "6694"]
    assert any(a["id"] == "2087" for a in ult_plan["core_augments"])
    assert any(a["id"] == "1388" for a in ult_plan["backup_augments"])
    assert any(a["id"] == "1152" for a in ult_plan["avoid_augments"])


def test_trap_items_and_auto_plan_switch_on_selected_augment():
    from lolhex.config import app_home
    from lolhex.data.store import DataStore
    from lolhex.panel import hero_panel
    from lolhex.ui import buildview

    store = DataStore(app_home() / "data")
    d = hero_panel(store, "22", selected_augments=["2087"])
    assert d["active_plan"]["key"] == "ashe_infinite_ult"
    traps = d.get("trap_items") or []
    trap_ids = {x["id"] for x in traps}
    assert "3118" in trap_ids or "4005" in trap_ids
    extra = buildview.extra_lines(d, None)
    assert any("陷阱装备" in ln for ln in extra)


def test_hero_combos_overlay_and_trap_warning():
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from lolhex.ui import buildview
    from lolhex.ui.overlay import BadgeLayer

    combos = counter.load_hero_combos()
    assert len(combos) >= 90
    assert "蒸汽机器人" in combos and "德玛西亚之力" in combos

    store = _fake_store()
    store.heroes = {
        "53": {"id": "53", "name": "布里茨", "nick": "蒸汽机器人"},
        "86": {"id": "86", "name": "盖伦", "nick": "德玛西亚之力"},
    }
    store.augments["1029"] = {"name": "虚幻武器", "rarity": "gold", "desc": ""}

    bc = counter.hero_combos_for_hero(store, "53")
    assert any(c["aug"] == "虚幻武器" and c["tier"] == "S+" for c in bc)
    extra = buildview.extra_lines({"hero_combos": bc}, None)
    assert any("英雄专属组合" in ln for ln in extra)

    ev_blitz = recommend.evaluate(store, "53", ["1029", "1007", "1041"])
    assert ev_blitz["slots"][0].get("hero_combo", {}).get("tier") == "S+"

    ev_garen = recommend.evaluate(store, "86", ["1048", "1007", "1041"])
    assert ev_garen["slots"][0].get("hero_combo", {}).get("is_trap") is True

    badges = BadgeLayer()
    badges.target_h = 1080
    snap_b = {
        "evaluation": ev_blitz,
        "offer": {"boxes": [(100, 300, 300, 360), (400, 300, 600, 360), (700, 300, 900, 360)]},
        "settings": {"show_winrate": True, "badge_position": "top"},
    }
    lines_b = badges._badge_layout(snap_b)[0][3]
    assert any(ln.startswith("🔥 S+") for ln in lines_b)

    snap_g = {
        "evaluation": ev_garen,
        "offer": {"boxes": [(100, 300, 300, 360), (400, 300, 600, 360), (700, 300, 900, 360)]},
        "settings": {"show_winrate": True, "badge_position": "top"},
    }
    lines_g = badges._badge_layout(snap_g)[0][3]
    assert any(ln.startswith("⚠ 英雄陷阱：") for ln in lines_g)
    badges.deleteLater()
    app.processEvents()


@pytest.mark.source
def test_source_mode_hides_unavailable_official_settings(tmp_path, monkeypatch):
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path))
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from lolhex.config import Settings
    from lolhex.engine import Engine
    from lolhex.ui.mainwindow import MainWindow
    from lolhex.ui.overlay import Overlay

    settings = Settings.load()
    settings.seen_welcome = True
    engine = Engine(settings)
    overlay = Overlay(engine)
    window = MainWindow(engine, overlay)
    overlay.timer.stop()
    window.show()
    window.tabs.setCurrentIndex(2)
    for _ in range(5):
        app.processEvents()
    try:
        assert not window.set_usage.isVisible()
        assert not window.rank_label.isVisible()
        assert not window.rank_box.isVisible()
        assert not window.rank_input.isVisible()
        assert not window.rank_result.isVisible()
        assert window.set_lang.isVisible()
        assert window.set_auto.isVisible()
        assert window.btn_check.isVisible()
    finally:
        window.hide()
        overlay.set_visible(False)
        engine.stop()
        window.deleteLater()
        overlay.panel.deleteLater()
        overlay.badges.deleteLater()
        overlay.champ.deleteLater()
        overlay.mini_bar.deleteLater()
        app.processEvents()
