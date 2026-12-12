"""将 hexdata.com.cn 导出的强化符文联动与负向陷阱数据合入 lolhex/data/augment_synergies.json。

用法:
    python scripts/import_hexdata_synergies.py <export.json>

export.json 期望格式:
{
  "patch": "16.24",
  "augments": {
    "<augment_id>": {
      "name": "...",
      "positive": [{"id": "...", "name": "...", "delta": 7.9, "games": 88364}],
      "negative": [{"id": "...", "name": "...", "delta": -2.0, "games": 21610}]
    }
  }
}
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SYNERGY_PATH = ROOT / "lolhex" / "data" / "augment_synergies.json"
STATIC_PATH = ROOT / "lolhex" / "data" / "static_bundled.json"


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("Usage: python scripts/import_hexdata_synergies.py <export.json>")
        return 1
    src = Path(argv[1])
    raw = json.loads(src.read_text(encoding="utf-8"))
    cur = json.loads(SYNERGY_PATH.read_text(encoding="utf-8"))
    static_augs = json.loads(STATIC_PATH.read_text(encoding="utf-8")).get("augments") or {}

    aug_map = raw.get("augments") or {}
    anti_pairs: dict[tuple[str, str], dict] = {}
    for entry in cur.get("anti_combos") or []:
        a, b = str(entry.get("a") or ""), str(entry.get("b") or "")
        if a and b:
            key = (min(a, b), max(a, b))
            anti_pairs[key] = entry

    added_combos = 0
    existing_combos = {c["id"]: c for c in cur.get("combos") or [] if c.get("id")}
    for aid, info in aug_map.items():
        sid = str(aid)
        if sid not in static_augs:
            continue
        aname = info.get("name") or static_augs[sid].get("name") or sid
        positives = [
            p for p in (info.get("positive") or [])
            if str(p.get("id")) in static_augs and float(p.get("delta") or 0) >= 1.5 and int(p.get("games") or 0) >= 5000
        ]
        if positives:
            cid = f"hexdata_{sid}"
            partners = [sid] + [str(p["id"]) for p in positives[:8]]
            top_desc = " / ".join(f"{p.get('name', p['id'])}({float(p['delta']):+.1f}%)" for p in positives[:4])
            existing_combos[cid] = {
                "id": cid,
                "name": f"{aname}联动",
                "anchors": [sid],
                "partners": partners,
                "bonus": round(min(3.2, max(1.8, float(positives[0]["delta"]) * 0.45)), 2),
                "reason": f"hexdata.com.cn 实测正向同选：{top_desc}",
            }
            added_combos += 1

        for neg in info.get("negative") or []:
            nid = str(neg.get("id") or "")
            if nid not in static_augs or sid == nid:
                continue
            delta = float(neg.get("delta") or 0)
            games = int(neg.get("games") or 0)
            if delta <= -1.0 and games >= 5000:
                key = (min(sid, nid), max(sid, nid))
                nname = neg.get("name") or static_augs[nid].get("name") or nid
                if key not in anti_pairs or delta < float(anti_pairs[key].get("delta") or 0):
                    anti_pairs[key] = {
                        "a": key[0],
                        "b": key[1],
                        "delta": round(delta, 1),
                        "reason": f"{aname}+{nname} 实测负向联动({delta:+.1f}%，{games}场)",
                    }

    cur["source"] = f"hexdata-{raw.get('patch') or 'latest'}"
    cur["combos"] = list(existing_combos.values())
    cur["anti_combos"] = sorted(anti_pairs.values(), key=lambda x: float(x.get("delta") or 0))
    SYNERGY_PATH.write_text(json.dumps(cur, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Updated {SYNERGY_PATH}: {len(cur['combos'])} combos ({added_combos} from hexdata), {len(cur['anti_combos'])} anti_combos.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
