"""出装、召唤师技能的富文本（主窗口和浮窗共用）：装备和召唤师技能都只放图标。
图标还没下载好时先显示名字，下载完 IconCache.version 变化后界面重新渲染。"""

from __future__ import annotations
from html import escape

GRAY = "#8b93a7"


def _pct(x) -> str:
    return "—" if x is None else f"{x * 100:.1f}%"


def _img(path: str, size: int) -> str:
    return f'<img src="{path}" width="{size}" height="{size}" align="middle">'


def item(icons, it: dict, size: int, trigger_tags: dict | None = None) -> str:
    """装备：只放图标（还没下载好时临时用名字）；命中已选海克斯触发机制时附带闪电角标提示。"""
    iid = str(it.get("id") or "")
    p = icons.local("item", it.get("id"), it.get("icon")) if icons else None
    html = _img(p, size) if p else (it.get("name") or iid or "")
    trig = (trigger_tags or {}).get(iid) if iid else None
    if trig:
        reason = escape(str(trig.get("reason") or ""))
        badge = escape(str(trig.get("badge") or "⚡"))
        sym = badge[0] if badge else "⚡"
        html = f"<span title='{reason}'>{html}<b style='color:#f5c542;font-size:11px'>{sym}</b></span>"
    return html


def spell_pair(icons, row: dict, size: int) -> str:
    """召唤师技能组合：只放图标（没下载好时临时用名字）。"""
    out = []
    for s in row.get("spells") or []:
        p = icons.local("spell", s.get("id"), s.get("icon")) if icons and s.get("id") else None
        out.append(_img(p, size) if p else s.get("name", ""))
    return "&nbsp;".join(out)


def skills_line(d: dict, show_win: bool) -> str | None:
    """加点只写主副：「主 Q · 副 E」（不列逐级加点）。"""
    sk = d.get("skills") or []
    mx = [k for k in (sk[0].get("max") or []) if k in "QWE"] if sk else []
    if not mx:
        return None
    s = "<b>加点</b>　主 " + mx[0] + (" · 副 " + mx[1] if len(mx) > 1 else "")
    if show_win and sk[0].get("win") is not None:
        s += f" <span style='color:{GRAY}'>{_pct(sk[0]['win'])}</span>"
    return s


def lines(d: dict, icons, show_win: bool, size: int = 24, compact: bool = False) -> list[str]:
    """出装相关的几行：召唤师技能（有数据时）、核心三件（最多 3 套）、鞋子、出门装。compact=浮窗（图标小一号、行更紧凑）。"""
    b = d.get("builds") or {}
    wr = (lambda x: f" <span style='color:{GRAY}'>{_pct(x)}</span>") if show_win else (lambda x: "")
    out = []
    sums = d.get("summoners") or []  # panel.sort_summoners 已经筛好（出场 ≥3% 且 ≥1000 局、按胜率、最多三组）
    if sums and d.get("summoner_source"):
        out.append("<span style='color:" + GRAY + "'>召唤师技能：" + escape(d["summoner_source"])
                   + " · " + escape(str(d.get("summoner_source_date") or "日期未知")) + "</span>")
    def stat(s):  # 胜率在前（按胜率排的），排得下就带上出场；关了显示胜率只写出场
        return (f"胜率 {_pct(s.get('win'))} · " if show_win else "") + f"出场 {_pct(s.get('pick'))}"
    if sums and compact:  # 浮窗：一组一行，第一行带标题，第二行对齐
        for i, s in enumerate(sums):
            head = "<b>召唤师技能</b>　" if i == 0 else "<span style='color:transparent'><b>召唤师技能</b></span>　"
            out.append(head + spell_pair(icons, s, size) + f" <span style='color:{GRAY}'>{stat(s)}</span>")
    elif sums:
        out.append("<b>召唤师技能</b>")
        out.extend(f"　{spell_pair(icons, s, size)} <span style='color:{GRAY}'>{stat(s)}</span>" for s in sums)

    trigger_tags = d.get("item_trigger_tags") or None
    its = (d.get("item_stats") or [])[: 4 if compact else 6]
    if its:  # 统计数据里的装备（数据里有 hero_items.json 才有）
        out.append("<b>常出装备</b>　" + "　".join(item(icons, x["item"], size, trigger_tags) + wr(x.get("win")) for x in its))

    def core(c):
        separator = " → " if c.get("ordered") is True else " + "
        return separator.join(item(icons, x, size, trigger_tags) for x in c.get("items") or []) + wr(c.get("win"))
    cores = b.get("core") or []
    if cores:  # 标出用的是哪档（前 5% 或全体）：官方资料写明时总是标，否则只在选了分段时标
        band = d.get("core_band")
        out.append("<b>核心三件</b>" + (f" <span style='color:{GRAY}'>{escape(band)}</span>" if band else ""))
        out.extend("　" + core(c) for c in cores[:3])
    shoes = (b.get("shoes") or [])[:2]
    if shoes:
        out.append("<b>鞋子</b>　" + "　".join(item(icons, x["item"], size) + wr(x.get("win")) for x in shoes))
    if b.get("start"):
        s = b["start"][0]
        out.append("<b>出门装</b>　" + " + ".join(item(icons, x, size) for x in s.get("items") or []) + wr(s.get("win")))
    return out


def plans_lines(d: dict, icons, show_win: bool = True, size: int = 22, *, interactive: bool = True) -> list[str]:
    """成套流派方案（像海斗一样：方案切换 + 核心三件 + 配套海克斯 + 胜率）。"""
    plans = (d or {}).get("plans") or []
    active = (d or {}).get("active_plan") or (plans[0] if plans else None)
    if not plans or not active:
        return []
    out: list[str] = []
    if len(plans) > 1 and interactive:
        tabs = []
        for p in plans:
            is_cur = p["key"] == active["key"]
            wr = f" {_pct(p.get('win'))}" if show_win and p.get("win") is not None else ""
            label = escape(f"{p['title']}{wr}")
            if is_cur:
                tabs.append(f"<b style='color:#e7c35a'>[{label}]</b>")
            else:
                tabs.append(f"<a href='select_plan:{escape(p['key'])}' style='color:#62a8ff'>{label}</a>")
        out.append("<b>成套方案</b>　" + "　".join(tabs))
    else:
        wr = f" <span style='color:{GRAY}'>{_pct(active.get('win'))}</span>" if show_win and active.get("win") is not None else ""
        out.append(f"<b>成套方案</b>　<b style='color:#e7c35a'>{escape(active['title'])}</b>{wr}")
    if active.get("summary"):
        out.append(f"　<span style='color:{GRAY}'>思路：</span>{escape(str(active['summary']))}")
    trigger_tags = (d or {}).get("item_trigger_tags") or None
    core_html = " → ".join(item(icons, x, size, trigger_tags) for x in (active.get("core_items") or []))
    shoe_html = "　" + item(icons, active["shoes"][0], size) if active.get("shoes") else ""
    out.append(f"　<span style='color:{GRAY}'>出装：</span>{core_html}{shoe_html}")
    core_augs = active.get("core_augments") or []
    if core_augs:
        aug_text = "、".join(
            escape(a["name"]) + (f"({a['delta']:+.1f})" if a.get("delta") is not None else "")
            for a in core_augs[:4]
        )
        out.append(f"　<span style='color:#e7c35a'>完美海克斯：</span>{aug_text}")
    backup_augs = active.get("backup_augments") or []
    if backup_augs:
        bak_text = "、".join(
            escape(a["name"]) + (f"({a['delta']:+.1f})" if a.get("delta") is not None else "")
            for a in backup_augs[:4]
        )
        out.append(f"　<span style='color:#62a8ff'>平替海克斯：</span>{bak_text}")
    avoid_augs = active.get("avoid_augments") or []
    if avoid_augs:
        avoid_text = "、".join(
            escape(a["name"]) + (f"({a['delta']:+.1f})" if a.get("delta") is not None else "")
            for a in avoid_augs[:4]
        )
        out.append(f"　<span style='color:#ff7a6b'>避坑海克斯：</span><span style='color:#ff7a6b'>{avoid_text}</span>")
    return out


def extra_lines(d: dict, icons, tips: list[dict] | None = None, size: int = 22) -> list[str]:
    """成套方案、海克斯搭配推荐、已选海克斯联动装备、动态对策装、购装进度与局内 Tips。"""
    out: list[str] = []
    out.extend(plans_lines(d, icons, size=size))
    hcombos = (d or {}).get("hero_combos") or []
    if hcombos:
        pos_combos = [c for c in hcombos if not c.get("is_trap")]
        trap_combos = [c for c in hcombos if c.get("is_trap")]
        if pos_combos:
            out.append("<b>🔥 英雄专属组合</b>")
            for c in pos_combos[:4]:
                badge = escape(f"{c.get('tier') or ''}{c.get('tag') or ''}".strip())
                badge_html = f"<b style='color:#ffb347'>[{badge}]</b> " if badge else ""
                aug = escape(str(c.get("aug") or ""))
                aid = c.get("augment_id")
                pick = f"<a href='pick_aug:{escape(str(aid))}' style='color:#62a8ff'>+</a>" if aid else ""
                desc = escape(str(c.get("desc") or ""))
                if len(desc) > 42:
                    desc = desc[:41] + "…"
                out.append(f"　{badge_html}<b>{aug}</b>{pick} <span style='color:{GRAY}'>{desc}</span>")
        if trap_combos:
            tparts = [
                f"<b>{escape(str(c.get('aug') or ''))}</b>({escape(str(c.get('desc') or '')[:22])})"
                for c in trap_combos[:2]
            ]
            out.append("　<span style='color:#ff7a6b'>⚠ 英雄陷阱：</span><span style='color:#ff7a6b'>" + "；".join(tparts) + "</span>")
    synergies = (d or {}).get("augment_synergies") or []
    if synergies:
        if synergies[0].get("mode") == "followup":
            names = "、".join(
                f"{escape(x['name'])}" + (f"({x['delta']:+.1f})" if x.get("delta") is not None else "")
                for x in synergies[:4]
            )
            arch = escape(synergies[0].get("archetype") or "")
            out.append(f"<b>后续海克斯搭配</b> <span style='color:#c9a0ff'>[{arch}]</span>　{names}")
        else:
            for grp in synergies[:2]:
                arch = escape(grp.get("archetype") or "")
                members = " + ".join(escape(m["name"]) for m in (grp.get("augments") or [])[:3])
                out.append(f"<b>海克斯搭配</b> <span style='color:#c9a0ff'>[{arch}]</span>　{members}")
    aug_items = (d or {}).get("augment_linked_items") or []
    if aug_items:
        reasons = []
        for x in aug_items[:5]:
            r = str(x.get("reason") or "").strip()
            if r and r not in reasons:
                reasons.append(r)
        hint = f" <span style='color:#c9a0ff'>[{escape(reasons[0])}]</span>" if reasons else ""
        parts = []
        for x in aug_items[:5]:
            icon_html = item(icons, x, size)
            name = escape(str(x.get("name") or ""))
            if x.get("trigger_badge") and "<img " in icon_html and name:
                parts.append(f"{icon_html}<span style='color:{GRAY};font-size:11px'>{name}</span>")
            else:
                parts.append(icon_html)
        out.append(f"<b>海克斯联动</b>{hint}　" + "　".join(parts))
    counters = (d or {}).get("counter_items") or []
    if counters:
        parts = [f"{item(icons, x, size)} <span style='color:{GRAY}'>{escape(x.get('reason') or '')}</span>"
                 for x in counters[:2]]
        out.append("<b>对策装</b>　" + "　".join(parts))
    traps = (d or {}).get("trap_items") or []
    if traps:
        tparts = []
        for x in traps[:3]:
            icon_html = item(icons, x, size)
            name = escape(str(x.get("name") or ""))
            label = f"{icon_html} {name}" if ("<img " in icon_html and name) else icon_html
            tparts.append(f"{label}<span style='color:#ff7a6b'>({x['delta']:+.1f}%)</span>")
        out.append("<b style='color:#ff7a6b'>⚠ 陷阱装备</b>　" + "　".join(tparts))
    prog = (d or {}).get("purchase_progress")
    if prog and prog.get("target"):
        tgt = prog["target"]
        if prog.get("can_buy_now"):
            status = "<span style='color:#5fd38d'>可直接购买</span>"
        else:
            status = f"<span style='color:#e7c35a'>还差 {prog['gold_short']} 金币</span>"
        out.append(f"<b>下件核心</b>　{item(icons, tgt, size)} {escape(tgt.get('name') or '')} · {status}")
    for tip in (tips or [])[:2]:
        color = "#5fd38d" if tip.get("severity") == "success" else "#e7c35a"
        out.append(f"<span style='color:{color}'><b>{escape(tip.get('title') or '提示')}</b>：{escape(tip.get('message') or '')}</span>")
    return out


_STYLE_FILLERS: dict[str, tuple[tuple[str, str], ...]] = {
    "肉坦": (("2502", "无终恨意"), ("3083", "狂徒铠甲"), ("6665", "千变者贾修"), ("3065", "振奋盔甲"), ("3075", "荆棘之甲"), ("3068", "日炎圣盾")),
    "法": (("4645", "影焰"), ("3135", "虚空之杖"), ("3157", "中娅沙漏"), ("3089", "灭世者的死亡之帽"), ("4646", "风暴狂涌"), ("6653", "兰德里的折磨")),
    "灼烧": (("6653", "兰德里的折磨"), ("2503", "黯炎火炬"), ("3116", "瑞莱的冰晶节杖"), ("4645", "影焰"), ("3135", "虚空之杖"), ("3157", "中娅沙漏")),
    "盾奶": (("6617", "月石再生器"), ("3107", "救赎"), ("6616", "流水法杖"), ("3504", "炽热香炉"), ("3222", "米凯尔的祝福"), ("3083", "狂徒铠甲")),
    "大招": (("6696", "公理圆弧"), ("3161", "朔极之矛"), ("6694", "赛瑞尔达的怨恨"), ("3071", "黑色切割者"), ("3042", "魔切"), ("3142", "幽梦之灵")),
    "暴击": (("3031", "无尽之刃"), ("3036", "多米尼克领主的致意"), ("3094", "疾射火炮"), ("3072", "饮血剑"), ("6676", "收集者"), ("3046", "幻影之舞")),
    "特效": (("3153", "破败王者之刃"), ("3124", "鬼索的狂暴之刃"), ("3302", "界弓"), ("3091", "智慧末刃"), ("6672", "海妖杀手"), ("3085", "卢安娜的飓风")),
    "穿甲": (("3142", "幽梦之灵"), ("6692", "星蚀"), ("6694", "赛瑞尔达的怨恨"), ("6696", "公理圆弧"), ("3814", "夜之锋刃"), ("6676", "收集者")),
    "战士": (("6610", "焚天"), ("3071", "黑色切割者"), ("6333", "死亡之舞"), ("3053", "斯特拉克的挑战护手"), ("3161", "朔极之矛"), ("3065", "振奋盔甲")),
}


def _plan_six_items(d: dict, plan: dict) -> tuple[list[dict], float | None]:
    """为指定流派生成风格一致的六神装（优先匹配同流派的官方 6 件套，不混入其他流派装备）。"""
    core_items = list(plan.get("core_items") or [])
    core_ids = {str(x.get("id") or "") for x in core_items if x.get("id")}
    full_builds = (d.get("builds") or {}).get("full") or []
    for fb in full_builds:
        fitems = list(fb.get("items") or [])[:6]
        fids = {str(x.get("id") or "") for x in fitems if x.get("id")}
        if len(fitems) >= 5 and len(core_ids & fids) >= min(2, len(core_ids)):
            return fitems[:6], fb.get("win")

    seen: set[str] = set()
    merged: list[dict] = []
    for it in core_items + list(plan.get("shoes") or []):
        sid = str((it or {}).get("id") or "")
        if sid and sid not in seen:
            seen.add(sid)
            merged.append(it)

    style_key = f"{plan.get('title') or ''}{plan.get('style') or ''}"
    fillers: tuple[tuple[str, str], ...] = ()
    for kw, cand in _STYLE_FILLERS.items():
        if kw in style_key:
            fillers = cand
            break
    for fid, fname in fillers:
        if len(merged) >= 6:
            break
        if fid not in seen:
            seen.add(fid)
            merged.append({"id": fid, "name": fname})

    if len(merged) < 6:
        for src_it in (
            [x["item"] for x in (d.get("item_stats") or []) if isinstance(x, dict) and x.get("item")]
            + [it for c in ((d.get("builds") or {}).get("core") or []) for it in (c.get("items") or [])]
        ):
            sid = str((src_it or {}).get("id") or "")
            if sid and sid not in seen:
                seen.add(sid)
                merged.append(src_it)
            if len(merged) >= 6:
                break
    return merged[:6], plan.get("win")


def _pick_distinct_routes(plans: list[dict], active: dict | None, limit: int = 2) -> list[dict]:
    """挑选最多 2 套差异化出装路线（如石头人的 AP 流 + 纯肉流），确保当前激活路线在列。"""
    if not plans:
        return []
    picked: list[dict] = []
    seen_styles: set[str] = set()
    if active:
        picked.append(active)
        seen_styles.add(str(active.get("style") or active.get("title") or ""))
    for p in plans:
        if len(picked) >= limit:
            break
        if active and p.get("key") == active.get("key"):
            continue
        st = str(p.get("style") or p.get("title") or "")
        if st not in seen_styles:
            picked.append(p)
            seen_styles.add(st)
    if len(picked) < limit:
        for p in plans:
            if len(picked) >= limit:
                break
            if all(p.get("key") != x.get("key") for x in picked):
                picked.append(p)
    return picked


def _aug_icon(icons, aid: str | None, url: str | None, size: int) -> str:
    if not icons or not aid:
        return ""
    p = icons.local("augment", str(aid), url)
    return _img(p, size) + "&nbsp;" if p else ""


def clean_hero_lines(
    d: dict,
    icons,
    show_win: bool = True,
    *,
    size: int = 22,
    sel_ids: set[str] | None = None,
    compact: bool = False,
) -> list[str]:
    """极简卡片视图（仿 arammayhem.com/zh-cn/build/）：
    1) 最佳强化符文：棱彩 / 黄金 / 白银 3 列并排卡片（带图标 + 收益，点击名字即标已选）；
    2) 强化组合：图标 + 梯队徽章 + 1 行机制说明 + 陷阱提示；
    3) 出装流派：流派切换 + 六神装 6 图标 + 核心三件与鞋子。
    """
    if not d:
        return []
    out: list[str] = []
    sel = sel_ids or set()
    aug_icon_sz = 16 if compact else 18
    link_col = "#e8ecf4" if compact else "#222"
    sub_col = "#9aa3b8" if compact else "#666"
    cell_bg = "rgba(255,255,255,0.05)" if compact else "#f6f7fa"

    # 1. 最佳强化符文：棱彩 / 黄金 / 白银 3 列并排表格（一眼看清各稀有度最优）
    augs = [a for a in (d.get("augments") or []) if a.get("name") and a.get("delta") is not None and a.get("sample") != "low"]
    augs.sort(key=lambda a: -float(a["delta"]))
    rarity_cols = (
        ("prismatic", "棱彩", "#c9a0ff"),
        ("gold", "黄金", "#e7c35a"),
        ("silver", "白银", "#9aa5be"),
    )
    per_col = 4 if compact else 6
    col_lists = [[a for a in augs if a.get("rarity") == rkey][:per_col] for rkey, _, _ in rarity_cols]
    max_rows = max((len(c) for c in col_lists), default=0)
    if max_rows > 0:
        header_cells = "".join(
            f"<td width='33%' style='padding:2px 4px;border-bottom:1px solid {rcol};'>"
            f"<b style='color:{rcol}'>◆ {rlabel}</b></td>"
            for _, rlabel, rcol in rarity_cols
        )
        body_rows = []
        for idx in range(max_rows):
            tds = []
            for cidx, clist in enumerate(col_lists):
                if idx >= len(clist):
                    tds.append("<td width='33%'></td>")
                    continue
                a = clist[idx]
                aid = str(a.get("id") or "")
                ic = _aug_icon(icons, aid, a.get("icon"), aug_icon_sz)
                nm = escape(str(a["name"]))
                delta_v = float(a["delta"])
                d_col = "#5fd38d" if delta_v >= 0 else "#ff7a6b"
                stat = f" <span style='color:{d_col};font-size:11px'>{delta_v:+.1f}</span>" if show_win else ""
                if aid and aid in sel:
                    name_html = f"<a href='rm_aug:{escape(aid)}' style='color:#e7c35a;text-decoration:none'><b>{nm}✓</b></a>"
                elif aid:
                    name_html = f"<a href='pick_aug:{escape(aid)}' style='color:{link_col};text-decoration:none'>{nm}</a>"
                else:
                    name_html = nm
                tds.append(f"<td width='33%' style='padding:2px 4px;background-color:{cell_bg};'>{ic}{name_html}{stat}</td>")
            body_rows.append("<tr>" + "".join(tds) + "</tr>")
        out.append(
            "<table width='100%' cellspacing='3' cellpadding='0'>"
            f"<tr>{header_cells}</tr>" + "".join(body_rows) + "</table>"
        )

    # 2. 强化组合（仿 arammayhem.com 组合卡片：图标 + 梯队 + 1 行精简说明）
    hcombos = d.get("hero_combos") or []
    pos_combos = [c for c in hcombos if not c.get("is_trap")][:3]
    trap_combos = [c for c in hcombos if c.get("is_trap")][:2]
    if pos_combos or trap_combos:
        c_rows = []
        for c in pos_combos:
            aid = c.get("augment_id")
            ic = _aug_icon(icons, aid, c.get("icon"), aug_icon_sz)
            badge = escape(f"{c.get('tier') or ''}{c.get('tag') or ''}".strip())
            badge_html = f"<b style='color:#ffb347'>[{badge}]</b> " if badge else ""
            aug = escape(str(c.get("aug") or ""))
            if aid and str(aid) in sel:
                aug_html = f"<a href='rm_aug:{escape(str(aid))}' style='color:#e7c35a;text-decoration:none'><b>{aug}✓</b></a>"
            elif aid:
                aug_html = f"<a href='pick_aug:{escape(str(aid))}' style='color:{link_col};text-decoration:none'><b>{aug}</b></a>"
            else:
                aug_html = f"<b>{aug}</b>"
            desc = escape(str(c.get("desc") or ""))
            max_len = 30 if compact else 54
            if len(desc) > max_len:
                desc = desc[:max_len - 1] + "…"
            c_rows.append(
                f"<tr><td style='padding:3px 6px;background-color:{cell_bg};'>"
                f"{ic}{badge_html}{aug_html} <span style='color:{sub_col}'>{desc}</span></td></tr>"
            )
        for c in trap_combos:
            aug = escape(str(c.get("aug") or ""))
            desc = escape(str(c.get("desc") or "")[:36])
            c_rows.append(
                f"<tr><td style='padding:2px 6px;background-color:{cell_bg};'>"
                f"<b style='color:#ff7a6b'>⚠ 陷阱 · {aug}</b> <span style='color:#ff7a6b'>{desc}</span></td></tr>"
            )
        out.append(
            "<b>强化组合</b>"
            "<table width='100%' cellspacing='2' cellpadding='0'>" + "".join(c_rows) + "</table>"
        )

    # 3. 出装流派（直接并列展示 2 套差异化路线，如 AP 流 + 坦克流，每套带 6 图标六神装，点击名称切换）
    plans = d.get("plans") or []
    active = d.get("active_plan") or (plans[0] if plans else None)
    trigger_tags = d.get("item_trigger_tags") or None
    if plans and active:
        routes = _pick_distinct_routes(plans, active, limit=2)
        p_rows = []
        for p in routes:
            is_cur = p.get("key") == active.get("key")
            six_items, wr_val = _plan_six_items(d, p)
            wr_s = f" <span style='color:{sub_col};font-size:11px'>{_pct(wr_val)}</span>" if show_win and wr_val is not None else ""
            title_s = escape(str(p.get("title") or "推荐流派"))
            if is_cur:
                head = f"<b style='color:#e7c35a'>[{title_s}]</b>{wr_s}"
            else:
                head = f"<a href='select_plan:{escape(str(p['key']))}' style='color:#62a8ff;text-decoration:none'><b>{title_s}</b></a>{wr_s}"
            icons_html = "&nbsp;".join(item(icons, x, size, trigger_tags) for x in six_items[:6])
            p_rows.append(
                f"<tr><td style='padding:3px 6px;background-color:{cell_bg};'>"
                f"{head}<br>{icons_html}</td></tr>"
            )
        out.append(
            "<b>出装流派</b>"
            "<table width='100%' cellspacing='2' cellpadding='0'>" + "".join(p_rows) + "</table>"
        )
    else:
        b = d.get("builds") or {}
        cores = b.get("core") or []
        if cores:
            out.append("<b>核心出装</b>")
            for c in cores[:2]:
                out.append("　" + " › ".join(item(icons, x, size, trigger_tags) for x in (c.get("items") or [])))

    # 仅在已选海克斯命中联动装备时追加 1 行图标
    aug_items = d.get("augment_linked_items") or []
    if aug_items:
        out.append("<b>联动装备</b>　" + "&nbsp;".join(item(icons, x, size) for x in aug_items[:4]))
    return out
