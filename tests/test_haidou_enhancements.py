"""测试参考海斗能力新增的各项增强模块：Live Client、LCU、OCR 自检、视觉门控、动态对策装与购装进度。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from lolhex import counter, diagnostics
from lolhex.config import Settings
from lolhex.game import (
    AutoAcceptController,
    build_managed_item_set,
    merge_item_sets,
    parse_cmdline_auth,
    parse_live_snapshot,
    parse_lockfile_auth,
    parse_ux_log_auth,
    reached_augment_milestones,
    upcoming_augment_tip,
)
from lolhex.ui import buildview


class TestLiveClientModule(unittest.TestCase):
    def test_parse_live_snapshot_and_milestones(self):
        raw = {
            "activePlayer": {
                "riotId": "Tester#1234",
                "level": 6,
                "currentGold": 1850.7,
                "championStats": {"currentHealth": 1200, "attackRange": 175},
            },
            "gameData": {"gameMode": "KIWI", "gameTime": 420.5},
            "allPlayers": [
                {
                    "riotId": "Tester#1234",
                    "team": "ORDER",
                    "championName": "亚索",
                    "rawChampionName": "game_character_displayname_Yasuo",
                    "level": 6,
                    "isDead": False,
                    "respawnTimer": 0,
                    "scores": {"kills": 4, "deaths": 2, "assists": 7},
                    "items": [{"itemID": 1001, "displayName": "鞋子", "count": 1, "price": 300}],
                },
                {
                    "riotId": "Enemy1#0001",
                    "team": "CHAOS",
                    "championName": "蒙多医生",
                    "level": 6,
                    "items": [
                        {"itemID": 3065, "displayName": "振奋盔甲", "count": 1, "price": 2800},
                        {"itemID": 3075, "displayName": "荆棘之甲", "count": 1, "price": 2450},
                    ],
                },
            ],
        }
        snap = parse_live_snapshot(raw, fetched_at=1000.0)
        self.assertIsNotNone(snap)
        self.assertTrue(snap["connected"])
        self.assertEqual(snap["active_champion_name"], "亚索")
        self.assertEqual(snap["current_gold"], 1850)
        self.assertEqual(len(snap["allies"]), 1)
        self.assertEqual(len(snap["enemies"]), 1)

        self.assertEqual(reached_augment_milestones(2, 3), [3])
        self.assertEqual(reached_augment_milestones(6, 7), [7])
        self.assertEqual(reached_augment_milestones(7, 8), [])
        self.assertEqual(reached_augment_milestones(None, 11), [3, 7, 11])

        tip = upcoming_augment_tip(snap)
        self.assertIsNotNone(tip)
        self.assertIn("7 级", tip["message"])


class TestLCUModule(unittest.TestCase):
    def test_auth_parsers(self):
        cmd = '"C:\\LeagueClientUx.exe" --app-port=54321 --remoting-auth-token=abc_XYZ-123'
        a1 = parse_cmdline_auth(cmd)
        self.assertIsNotNone(a1)
        self.assertEqual((a1.port, a1.token), (54321, "abc_XYZ-123"))

        a2 = parse_lockfile_auth("LeagueClient:9999:54321:tok987:https")
        self.assertIsNotNone(a2)
        self.assertEqual((a2.port, a2.token, a2.protocol), (54321, "tok987", "https"))

        a3 = parse_ux_log_auth("Opening https://riot:logtok@127.0.0.1:51234/index.html")
        self.assertIsNotNone(a3)
        self.assertEqual((a3.port, a3.token), (51234, "logtok"))

    def test_item_set_build_and_merge_preserves_user_sets(self):
        incoming = build_managed_item_set(157, "亚索", [{"type": "核心三件", "items": ["3031", "3046", "3031"]}])
        self.assertEqual(len(incoming["blocks"]), 1)
        self.assertEqual(len(incoming["blocks"][0]["items"]), 2)
        existing = [
            {"uid": "user-custom-1", "title": "我自己的出装"},
            {"uid": "aramhex-itemset-10", "title": "【AramHex】旧英雄-推荐出装"},
        ]
        merged = merge_item_sets(existing, [incoming])
        uids = [x["uid"] for x in merged]
        self.assertEqual(uids, ["aramhex-itemset-157", "user-custom-1"])

    def test_auto_accept_controller(self):
        now = [100.0]

        class FakeLCU:
            phase = "ReadyCheck"
            rc = {"state": "InProgress", "playerResponse": "None"}
            accepted_calls = 0

            def get_gameflow_phase(self):
                return self.phase

            def get_ready_check(self):
                return self.rc

            def accept_ready_check(self):
                self.accepted_calls += 1
                self.rc = {"state": "InProgress", "playerResponse": "Accepted"}
                return True

        fake = FakeLCU()
        ctrl = AutoAcceptController(fake, delay_seconds=1.5, clock=lambda: now[0])
        self.assertEqual(ctrl.tick(enabled=True), "scheduled")
        self.assertEqual(fake.accepted_calls, 0)
        now[0] += 1.6
        self.assertEqual(ctrl.tick(enabled=True), "accepted")
        self.assertEqual(fake.accepted_calls, 1)
        # 同一轮不重复调用
        self.assertEqual(ctrl.tick(enabled=True), "accepted")
        self.assertEqual(fake.accepted_calls, 1)

        # 秒退/拒接后秒排：轮询未扫到中间非 ReadyCheck 阶段，但 playerResponse 回到 None 且 timer 重置
        fake.rc = {"state": "InProgress", "playerResponse": "None", "timer": 0.5}
        now[0] += 1.0
        self.assertEqual(ctrl.tick(enabled=True), "scheduled")
        now[0] += 1.6
        self.assertEqual(ctrl.tick(enabled=True), "accepted")
        self.assertEqual(fake.accepted_calls, 2)

        # 手动拒绝后本轮不会强制接受
        fake.rc = {"state": "InProgress", "playerResponse": "Declined", "timer": 3.0}
        now[0] += 1.0
        self.assertEqual(ctrl.tick(enabled=True), "declined")
        self.assertEqual(fake.accepted_calls, 2)


class TestCounterAndPurchaseProgress(unittest.TestCase):
    def test_counter_items_and_purchase_progress(self):
        item_meta = {
            "1038": {"name": "暴风之剑", "total": 1300, "into": ["3031"], "types": ["Damage"]},
            "1018": {"name": "灵巧披风", "total": 600, "into": ["3031"], "types": ["CriticalStrike"]},
            "3031": {"name": "无尽之刃", "total": 3400, "into": [], "types": ["Damage", "CriticalStrike"]},
            "3033": {"name": "凡性的提醒", "total": 3200, "into": [], "types": ["Damage", "ArmorPenetration"]},
            "3165": {"name": "莫雷洛秘典", "total": 2950, "into": [], "types": ["SpellDamage"]},
            "3072": {"name": "饮血剑", "total": 3400, "into": [], "types": ["Damage", "LifeSteal"]},
        }
        snap = {
            "connected": True,
            "current_gold": 1600,
            "attack_range": 175,
            "self_items": [{"id": "1038", "name": "暴风之剑", "price": 1300}],
            "enemies": [
                {"items": [{"id": "3072", "name": "饮血剑", "price": 3400}]},
                {"items": [{"id": "3072", "name": "饮血剑", "price": 3400}]},
                {"items": [{"id": "3072", "name": "饮血剑", "price": 3400}]},
            ],
        }
        counters = counter.evaluate_counter_items(snap, item_meta, item_metadata=item_meta)
        self.assertTrue(any(c["id"] == "3033" for c in counters))

        prog = counter.evaluate_purchase_progress(snap, ["3031"], item_meta, item_metadata=item_meta)
        self.assertIsNotNone(prog)
        self.assertEqual(prog["target"]["id"], "3031")
        self.assertEqual(prog["deducted_cost"], 1300)
        self.assertEqual(prog["remaining_cost"], 2100)
        self.assertEqual(prog["gold_short"], 500)
        self.assertFalse(prog["can_buy_now"])

    def test_augment_item_linkage_and_buildview_extra(self):
        fake_store = SimpleNamespace(
            items={"4645": {"name": "影焰", "icon": ""}, "3031": {"name": "无尽之刃", "icon": ""}},
            augments={"3081": {"name": "命运之武器", "desc": "暴击强化"}},
            augment_items=lambda hid, aid: {"items": [{"item": "4645"}]} if aid == "3081" else None,
        )
        linked = counter.augment_item_recommendations(fake_store, "1", ["3081"])
        self.assertTrue(any(x["id"] == "4645" for x in linked))
        lines = buildview.extra_lines(
            {"augment_linked_items": linked, "counter_items": [], "purchase_progress": None},
            icons=None,
            tips=[{"title": "心之钢", "message": "对面近战多", "severity": "success"}],
        )
        self.assertTrue(any("海克斯联动" in ln for ln in lines))
        self.assertTrue(any("心之钢" in ln for ln in lines))

    def test_augment_synergy_recommendations(self):
        fake_store = SimpleNamespace(
            augments={
                "1": {"name": "尤里卡", "desc": "技能急速"},
                "2": {"name": "循环往复", "desc": "技能急速"},
                "3": {"name": "秘术冲拳", "desc": "普攻减少冷却"},
                "4": {"name": "珠光护手", "desc": "技能暴击"},
                "5": {"name": "易损", "desc": "装备和持续伤害暴击"},
            }
        )
        hero_augs = [
            {"id": "1", "name": "尤里卡", "delta": 3.5, "sample": "high"},
            {"id": "2", "name": "循环往复", "delta": 2.4, "sample": "high"},
            {"id": "3", "name": "秘术冲拳", "delta": 1.8, "sample": "high"},
            {"id": "4", "name": "珠光护手", "delta": 4.0, "sample": "high"},
            {"id": "5", "name": "易损", "delta": 2.1, "sample": "high"},
        ]
        # 未选海克斯时：自动归纳本英雄热门流派搭配
        groups = counter.recommend_augment_synergies(fake_store, hero_augs, [])
        self.assertTrue(len(groups) >= 1)
        self.assertEqual(groups[0]["mode"], "archetype")
        # 已选「珠光护手」后：推荐「易损」构成技能暴击爆发流
        followups = counter.recommend_augment_synergies(fake_store, hero_augs, ["4"])
        self.assertTrue(any(x["id"] == "5" and x["mode"] == "followup" for x in followups))
        note = counter.offer_synergy_for_slot(fake_store, ["4"], "5")
        self.assertIsNotNone(note)
        self.assertIn("珠光护手", note)

    def test_build_playstyle_plans_and_offer_match(self):
        builds = {
            "core": [
                {
                    "win": 0.562,
                    "games": 4200,
                    "items": [
                        {"id": "6653", "name": "兰德里的折磨", "icon": ""},
                        {"id": "4645", "name": "影焰", "icon": ""},
                        {"id": "3089", "name": "灭世者的死亡之帽", "icon": ""},
                    ],
                },
                {
                    "win": 0.541,
                    "games": 1800,
                    "items": [
                        {"id": "3031", "name": "无尽之刃", "icon": ""},
                        {"id": "3046", "name": "幻影之舞", "icon": ""},
                        {"id": "3036", "name": "多米尼克领主的致意", "icon": ""},
                    ],
                },
            ],
            "shoes": [{"item": {"id": "3020", "name": "法师之靴", "icon": ""}}],
        }
        hero_augs = [
            {"id": "10", "name": "炼狱导管", "delta": 3.8, "sample": "high", "desc": "技能灼烧"},
            {"id": "11", "name": "珠光护手", "delta": 3.2, "sample": "high", "desc": "技能暴击"},
            {"id": "12", "name": "双刀流", "delta": 2.9, "sample": "high", "desc": "攻速特效"},
            {"id": "13", "name": "尤里卡", "delta": 2.5, "sample": "high", "desc": "技能急速"},
        ]
        plans = counter.build_playstyle_plans(None, builds, hero_augs)
        self.assertEqual(len(plans), 2)
        self.assertEqual(plans[0]["key"], "plan-0")
        self.assertIn("法伤", plans[0]["title"])
        self.assertTrue(any(a["id"] == "10" for a in plans[0]["core_augments"]))
        self.assertIn("暴击", plans[1]["title"])
        self.assertTrue(any(a["id"] == "12" for a in plans[1]["core_augments"]))
        match = counter.offer_plan_match(plans[0], "10")
        self.assertIsNotNone(match)
        self.assertIn("方案核心", match)
        lines = buildview.plans_lines({"plans": plans, "active_plan": plans[0]}, icons=None)
        self.assertTrue(any("成套方案" in ln for ln in lines))
        self.assertTrue(any("select_plan:plan-1" in ln for ln in lines))

    def test_resolve_data_sources_priority(self):
        from lolhex.data.public import DATA_SOURCES, MIRROR_RAW_BASE, resolve_data_sources

        default_list = resolve_data_sources()
        self.assertEqual(default_list[0], MIRROR_RAW_BASE.rstrip("/"))
        self.assertIn(DATA_SOURCES[0].rstrip("/"), default_list)

        custom_list = resolve_data_sources("https://cdn.example.com/aramhex-data/")
        self.assertEqual(custom_list[0], "https://cdn.example.com/aramhex-data")
        self.assertEqual(custom_list[1], MIRROR_RAW_BASE.rstrip("/"))


class TestDiagnosticsAndSettings(unittest.TestCase):
    def test_ocr_runtime_preflight_structure(self):
        res = diagnostics.check_ocr_runtime()
        self.assertIn("ok", res)
        self.assertIn("vc_runtime", res)
        self.assertIn("summary", res)
        self.assertIsInstance(res["issues"], list)

    def test_settings_roundtrip_new_fields(self):
        import sys
        from unittest.mock import patch

        stub_rank = SimpleNamespace(valid_result=lambda x: True)
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            s = Settings(mini_build_bar=False, card_visual_gate=False,
                         live_client_enabled=True, lcu_auto_accept=True, lcu_auto_accept_delay=2.5)
            self.assertTrue(s.save(cfg_path))
            with patch.dict(sys.modules, {"lolhex.rank": stub_rank}):
                loaded = Settings.load(cfg_path)
            self.assertFalse(loaded.mini_build_bar)
            self.assertFalse(loaded.card_visual_gate)
            self.assertTrue(loaded.live_client_enabled)
            self.assertTrue(loaded.lcu_auto_accept)
            self.assertAlmostEqual(loaded.lcu_auto_accept_delay, 2.5)

    def test_update_check_supports_portable_only_release_without_official(self):
        from unittest.mock import patch
        from lolhex import update

        class FakeResp:
            status_code = 200
            def raise_for_status(self):
                pass
            def json(self):
                return {
                    "tag_name": "v9.9.9",
                    "body": "便携版更新",
                    "html_url": "https://github.com/Zilky7/aramhex/releases/tag/v9.9.9",
                    "draft": False,
                    "prerelease": False,
                    "assets": [{"name": "AramHex-Portable-9.9.9.zip", "size": 100, "browser_download_url": "https://example/p.zip"}],
                }

        with patch.object(update.official, "updatable", return_value=False), \
             patch.object(update.requests, "get", return_value=FakeResp()):
            info = update.check("1.3.0", strict=True)
        self.assertIsNotNone(info)
        self.assertEqual(info["version"], "9.9.9")
        self.assertIsNone(info["url"])
        self.assertEqual(info["page"], "https://github.com/Zilky7/aramhex/releases/tag/v9.9.9")

    def test_engine_test_lcu_connection(self):
        from lolhex.engine import Engine
        from lolhex.game.lcu import LCUAuth

        eng = Engine.__new__(Engine)
        eng.settings = Settings()

        class FakeLCU:
            def __init__(self, ok):
                self._ok = ok
            def discover(self, force=False):
                return LCUAuth(port=54321, token="tok", source="cmdline") if self._ok else None
            def get_gameflow_phase(self):
                return "Lobby"

        eng._get_lcu_client = lambda: FakeLCU(True)
        res = eng.test_lcu_connection()
        self.assertTrue(res["ok"])
        self.assertEqual(res["port"], 54321)
        self.assertIn("Lobby", res["message"])

        eng._get_lcu_client = lambda: FakeLCU(False)
        res_fail = eng.test_lcu_connection()
        self.assertFalse(res_fail["ok"])


if __name__ == "__main__":
    unittest.main()
