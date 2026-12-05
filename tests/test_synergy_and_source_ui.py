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
