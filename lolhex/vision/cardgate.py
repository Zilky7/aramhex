"""海克斯选卡界面的轻量级视觉门控（参考海斗小助手的 pre-OCR 视觉门控思路）。

在执行较重的整屏检测 OCR 之前，先用极低开销的像素特征检查画面是否像海克斯三选一/四选一界面：
1. 底部刷新按钮区域色彩/明度特征检测（至少 2 张卡存在激活态/按钮态像素）；
2. 卡片左右垂直边框的水平亮度梯度搜索，校验卡宽范围、卡宽一致性与卡距一致性。

全模块仅依赖 numpy，不依赖外部原生库。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

import numpy as np

# 16:9 基准下 3 张卡 / 4 张卡的相对窗口比例（与 detector.DEFAULT_BOXES 几何对齐）
_CARD_WIDTH_H = 0.285
_CARD_PITCH_H = 0.342
_REROLL_Y0 = 0.725
_REROLL_Y1 = 0.785
_BORDER_Y0 = 0.34
_BORDER_Y1 = 0.49


@dataclass(frozen=True)
class GateResult:
    likely: bool
    option_count: int
    reroll_visible: bool
    reroll_active_slots: tuple[int, ...] = ()
    border_aligned: bool = False
    border_scores: tuple[float, ...] = ()
    reason: str | None = None
    rejected_checks: tuple[str, ...] = field(default_factory=tuple)


def expected_card_x_ranges(width: int, height: int, option_count: int = 3) -> list[tuple[int, int]]:
    """返回 option_count（3 或 4）张卡片在窗口中的预期 (left, right) 像素区间。"""
    if width <= 0 or height <= 0 or option_count not in (3, 4):
        return []
    pitch = _CARD_PITCH_H * height
    card_w = _CARD_WIDTH_H * height
    mid = width / 2.0
    out: list[tuple[int, int]] = []
    for i in range(option_count):
        cx = mid + (i - (option_count - 1) / 2.0) * pitch
        x0 = max(0, int(round(cx - card_w / 2.0)))
        x1 = min(width, int(round(cx + card_w / 2.0)))
        out.append((x0, max(x0 + 1, x1)))
    return out


def check_reroll_buttons(img: np.ndarray, option_count: int = 3) -> tuple[bool, tuple[int, ...]]:
    """检测卡片下方刷新按钮区域是否存在至少 2 个有效按钮特征（蓝绿/金灰/亮色按钮像素占比 >= 8%）。"""
    if img is None or getattr(img, "ndim", 0) != 3 or img.shape[0] < 60 or img.shape[1] < 120:
        return False, ()
    h, w = img.shape[:2]
    y0 = max(0, int(round(h * _REROLL_Y0)))
    y1 = min(h, int(round(h * _REROLL_Y1)))
    if y1 <= y0:
        return False, ()
    ranges = expected_card_x_ranges(w, h, option_count)
    active: list[int] = []
    for idx, (x0, x1) in enumerate(ranges):
        cw = x1 - x0
        bx0 = max(0, x0 + int(cw * 0.25))
        bx1 = min(w, x1 - int(cw * 0.25))
        if bx1 <= bx0:
            continue
        crop = img[y0:y1, bx0:bx1]
        if crop.size == 0:
            continue
        # BGR 顺序
        b = crop[:, :, 0].astype(np.int16)
        g = crop[:, :, 1].astype(np.int16)
        r = crop[:, :, 2].astype(np.int16)
        mx = np.maximum(np.maximum(r, g), b)
        mn = np.minimum(np.minimum(r, g), b)
        sat = mx - mn
        # 对应 LOL 刷新按钮常见的银灰/金边/海克斯青蓝/高亮字特征
        is_silver = (mx >= 65) & (mx <= 190) & (sat <= 60)
        is_gold = (r >= 100) & (g >= 70) & (g <= 190) & (b <= 135)
        is_hex_cyan = (g >= 105) & (b >= 105) & (r <= 120)
        is_bright = (mx >= 145) & (mn >= 105) & (sat <= 85)
        ratio = float(np.mean(is_silver | is_gold | is_hex_cyan | is_bright))
        if ratio >= 0.08:
            active.append(idx)
    return len(active) >= 2, tuple(active)


def detect_card_borders(img: np.ndarray, option_count: int = 3) -> tuple[bool, tuple[float, ...], tuple[str, ...]]:
    """沿水平方向搜索卡片左右边框的亮暗跃变，校验边界强度、卡宽与卡距一致性。"""
    if img is None or getattr(img, "ndim", 0) != 3 or img.shape[0] < 80 or img.shape[1] < 160:
        return False, (), ("image-too-small",)
    h, w = img.shape[:2]
    # 下采样到不超过 360px 高以保证亚毫秒级开销
    step = max(1, h // 360)
    small = img[::step, ::step]
    sh, sw = small.shape[:2]
    scale_x = w / max(1, sw)
    y0 = max(0, int(round(sh * _BORDER_Y0)))
    y1 = min(sh, int(round(sh * _BORDER_Y1)))
    if y1 <= y0 + 2:
        return False, (), ("band-too-thin",)
    lum = np.max(small[y0:y1], axis=2).astype(np.float32)  # (band_h, sw)
    ranges = expected_card_x_ranges(w, h, option_count)
    search_r = max(4, int(round(sh * 0.06)))

    def _find_edge(est_x: float, direction: int) -> tuple[float, float]:
        if option_count == 4 and (est_x <= 3 or est_x >= sw - 3):
            return est_x, 18.0
        lo = max(3, int(round(est_x - search_r)))
        hi = min(sw - 3, int(round(est_x + search_r)))
        best_x, best_score = est_x, 0.0
        for x in range(lo, hi):
            outside = lum[:, x - direction * 2]
            inside = lum[:, x + direction * 2]
            mask = outside < 75.0
            diff = np.where(mask, np.maximum(0.0, inside - outside), 0.0)
            score = float(np.mean(diff))
            if score > best_score:
                best_score = score
                best_x = float(x)
        return best_x, best_score

    borders: list[tuple[float, float, float]] = []
    for x0, x1 in ranges:
        lx, ls = _find_edge(x0 / scale_x, 1)
        rx, rs = _find_edge(x1 / scale_x, -1)
        borders.append((lx * scale_x, rx * scale_x, min(ls, rs)))

    widths = [r - l for l, r, _ in borders]
    centers = [(l + r) / 2.0 for l, r, _ in borders]
    pitches = [centers[i + 1] - centers[i] for i in range(len(centers) - 1)]
    scores = tuple(round(s, 1) for _, _, s in borders)

    checks = {
        "border-score": all(s >= 18.0 for _, _, s in borders),
        "card-width-range": all(h * 0.20 <= cw <= h * 0.34 for cw in widths),
        "card-width-consistency": (max(widths) - min(widths)) <= h * 0.035 if widths else False,
        "card-pitch-range": all(h * 0.26 <= p <= h * 0.39 for p in pitches),
        "card-pitch-consistency": (max(pitches) - min(pitches)) <= h * 0.035 if pitches else False,
    }
    rejected = tuple(k for k, ok in checks.items() if not ok)
    return len(rejected) == 0, scores, rejected


def passes_card_gate(img: np.ndarray, counts: Sequence[int] = (3, 4)) -> GateResult:
    """组合刷新按钮门控与卡片边框梯度门控，判断画面是否可能是选卡界面。"""
    best: GateResult | None = None
    for count in counts:
        reroll_ok, active = check_reroll_buttons(img, count)
        border_ok, scores, rejected = detect_card_borders(img, count)
        if reroll_ok and border_ok:
            return GateResult(
                likely=True,
                option_count=count,
                reroll_visible=True,
                reroll_active_slots=active,
                border_aligned=True,
                border_scores=scores,
                reason=None,
            )
        cand = GateResult(
            likely=reroll_ok or border_ok,
            option_count=count,
            reroll_visible=reroll_ok,
            reroll_active_slots=active,
            border_aligned=border_ok,
            border_scores=scores,
            reason=None if (reroll_ok or border_ok) else ("no-visible-reroll-buttons" if not reroll_ok else "no-aligned-card-borders"),
            rejected_checks=rejected,
        )
        if best is None or (cand.likely and not best.likely) or (len(cand.reroll_active_slots) > len(best.reroll_active_slots)):
            best = cand
    return best or GateResult(likely=False, option_count=3, reroll_visible=False, reason="no-candidate")
