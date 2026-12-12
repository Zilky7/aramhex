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
