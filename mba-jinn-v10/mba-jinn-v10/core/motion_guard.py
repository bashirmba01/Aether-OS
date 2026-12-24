"""Human-like pointer motion, visual click-patch verification & SoM badge layout."""
from __future__ import annotations

import io
import math
import random
from typing import Any

from PIL import Image, ImageChops


def _minimum_jerk(t: float) -> float:
    return t * t * t * (10.0 - 15.0 * t + 6.0 * t * t)


def _clamp_to(bounds: tuple[int, int, int, int] | None, x: float, y: float) -> tuple[float, float]:
    if not bounds:
        return x, y
    bx, by, bw, bh = bounds
    return (
        min(float(bx + max(1, bw) - 1), max(float(bx), x)),
        min(float(by + max(1, bh) - 1), max(float(by), y)),
    )


def fitts_duration_ms(distance_px: float, *, slow: bool = False) -> int:
    """Fitts's law movement duration bounded cleanly for desktop control."""
    base, per, low, high = (200.0, 105.0, 170.0, 900.0) if slow else (140.0, 75.0, 110.0, 620.0)
    ms = base + per * math.log2(1.0 + max(0.0, float(distance_px)) / 24.0)
    return int(round(min(high, max(low, ms))))


def _stroke(
    a: tuple[float, float],
    b: tuple[float, float],
    time_ms: int,
    bend: float,
    rng: random.Random,
    step_ms: int,
) -> list[tuple[float, float, float]]:
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    length = math.hypot(dx, dy) or 1.0
    cx = (a[0] + b[0]) / 2.0 - (dy / length) * bend
    cy = (a[1] + b[1]) / 2.0 + (dx / length) * bend
    count = max(1, int(round(time_ms / max(4, step_ms))))
    phase = rng.random() * math.pi * 2.0
    tremor = min(1.2, length / 300.0)
    pts: list[tuple[float, float, float]] = []
    for i in range(1, count + 1):
        u = _minimum_jerk(i / float(count))
        v = 1.0 - u
        wobble = math.sin(phase + u * math.pi * 3.0) * tremor * math.sin(u * math.pi)
        px = v * v * a[0] + 2.0 * v * u * cx + u * u * b[0] - (dy / length) * wobble
        py = v * v * a[1] + 2.0 * v * u * cy + u * u * b[1] + (dx / length) * wobble
        pts.append((px, py, (time_ms * i) / float(count)))
    return pts


def human_pointer_path(
    start: tuple[int, int],
    end: tuple[int, int],
    *,
    slow: bool = False,
    bounds: tuple[int, int, int, int] | None = None,
    rng: random.Random | None = None,
    step_ms: int = 10,
) -> list[tuple[int, int, int]]:
    """Generate a smooth minimum-jerk curved pointer trajectory with exact endpoint landing."""
    r = rng or random.Random()
    sx, sy = float(start[0]), float(start[1])
    ex, ey = float(end[0]), float(end[1])
    dx, dy = ex - sx, ey - sy
    dist = math.hypot(dx, dy)
    if dist < 2.0:
        return [(int(round(ex)), int(round(ey)), 0)]

    total_ms = fitts_duration_ms(dist, slow=slow)
    bend = (-1.0 if r.random() < 0.5 else 1.0) * min(80.0, dist * (0.03 + r.random() * 0.08))
    if dist > 240.0:
        over = min(14.0, dist * 0.025) * (0.6 + r.random() * 0.4)
        ux, uy = dx / dist, dy / dist
        px, py = _clamp_to(bounds, ex + ux * over - uy * over * 0.3, ey + uy * over + ux * over * 0.3)
        main_ms = int(round(total_ms * 0.84))
        settle_ms = max(70, total_ms - main_ms)
        raw_pts = _stroke((sx, sy), (px, py), main_ms, bend, r, step_ms) + [
            (q[0], q[1], q[2] + main_ms)
            for q in _stroke((px, py), (ex, ey), settle_ms, 0.0, r, step_ms)
        ]
    else:
        raw_pts = _stroke((sx, sy), (ex, ey), total_ms, bend, r, step_ms)

    route: list[tuple[int, int, int]] = []
    for rx, ry, rt in raw_pts:
        cx, cy = _clamp_to(bounds, rx, ry)
        ix, iy = int(round(cx)), int(round(cy))
        if route and route[-1][0] == ix and route[-1][1] == iy:
            continue
        route.append((ix, iy, int(round(rt))))
    end_i = (int(round(ex)), int(round(ey)))
    if not route or (route[-1][0], route[-1][1]) != end_i:
        route.append((end_i[0], end_i[1], total_ms))
    return route


def settle_before_click_s(rng: random.Random | None = None) -> float:
    """Short human confirmation settle delay before pressing mouse button."""
    r = rng or random.Random()
    return (45.0 + r.random() * 55.0) / 1000.0


def patch_matches(
    old_jpeg: bytes | None,
    new_jpeg: bytes | None,
    screen_x: int,
    screen_y: int,
    *,
    screen_w: int = 0,
    screen_h: int = 0,
    origin: tuple[int, int] = (0, 0),
    box_w: int = 240,
    box_h: int = 108,
    ignore_cursor_radius: int = 14,
) -> bool:
    """Compare local 240x108 screen patch around target to detect layout shifts/popups."""
    if not old_jpeg or not new_jpeg:
        return False
    if old_jpeg == new_jpeg:
        return True
    try:
        with Image.open(io.BytesIO(old_jpeg)) as im_a, Image.open(io.BytesIO(new_jpeg)) as im_b:
            a = im_a.convert("RGB")
            b = im_b.convert("RGB")
            if a.size != b.size or a.width <= 0 or a.height <= 0:
                return False
            fw, fh = a.size
            sw = int(screen_w) if screen_w and screen_w > 0 else fw
            sh = int(screen_h) if screen_h and screen_h > 0 else fh
            ox, oy = int(origin[0]), int(origin[1])
            fx = int(round((int(screen_x) - ox) * fw / float(sw)))
            fy = int(round((int(screen_y) - oy) * fh / float(sh)))
            w = min(int(box_w), fw)
            h = min(int(box_h), fh)
            left = min(fw - w, max(0, fx - w // 2))
            top = min(fh - h, max(0, fy - h // 2))
            pa = a.crop((left, top, left + w, top + h))
            pb = b.crop((left, top, left + w, top + h))
            diff_im = ImageChops.difference(pa, pb)
            # Local cursor coordinate relative to patch
            cx, cy = fx - left, fy - top
            r2 = max(0, int(ignore_cursor_radius)) ** 2
            changed_px = 0
            total_px = w * h
            limit = min(320, max(10, math.ceil(total_px * 0.003)))
            pixels = diff_im.get_flattened_data() if hasattr(diff_im, "get_flattened_data") else diff_im.getdata()
            for idx, (dr, dg, db) in enumerate(pixels):
                if (dr + dg + db) > 84:
                    if r2 > 0:
                        px_x = idx % w
                        px_y = idx // w
                        if (px_x - cx) ** 2 + (px_y - cy) ** 2 <= r2:
                            continue
                    changed_px += 1
                    if changed_px > limit:
                        return False
            return True
    except Exception:
        return False


def layout_number_badges(
    elements: list[dict[str, Any]],
    width: int,
    height: int,
    *,
    origin: tuple[int, int] = (0, 0),
    max_badges: int = 48,
) -> list[dict[str, Any]]:
    """Place collision-free Set-of-Marks numbered badges beside interactive UIA elements."""
    ox, oy = int(origin[0]), int(origin[1])
    w, h = max(1, int(width)), max(1, int(height))
    half = 14
    valid: list[tuple[int, int, int, int, int, dict[str, Any]]] = []
    for el in elements or []:
        rect = el.get("rect") or []
        if len(rect) != 4:
            continue
        rl, rt, rw, rh = int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3])
        if rw < 4 or rh < 4:
            continue
        valid.append((rt, rl, rw, rh, int(el.get("n") or 0), el))
    valid.sort(key=lambda row: (row[0], row[1]))

    placed: list[dict[str, Any]] = []
    rects = [
        (rl - ox, rt - oy, rl - ox + rw, rt - oy + rh)
        for rt, rl, rw, rh, _, _ in valid
    ]

    def _crowded(px: float, py: float) -> bool:
        return any(abs(p["_lx"] - px) < 33 and abs(p["_ly"] - py) < 32 for p in placed)

    def _free(px: float, py: float) -> bool:
        if px < half + 2 or py < half + 2 or px > w - half - 2 or py > h - half - 2:
            return False
        if _crowded(px, py):
            return False
        return not any(
            px + half > r[0] and px - half < r[2] and py + half > r[1] and py - half < r[3]
            for r in rects
        )

    for idx, (rt, rl, rw, rh, n_id, el) in enumerate(valid):
        l, t, r, b = rects[idx]
        mid_y = (t + b) / 2.0
        mid_x = (l + r) / 2.0
        candidates = (
            (l - half - 5, mid_y),
            (r + half + 5, mid_y),
            (mid_x, b + half + 3),
            (mid_x, t - half - 3),
        )
        chosen = next((pt for pt in candidates if _free(pt[0], pt[1])), None)
        if chosen is None:
            fx = max(half + 2, min(w - half - 2, l))
            fy = max(half + 2, min(h - half - 2, t))
            if _crowded(fx, fy):
                continue
            bx, by = int(round(fx)), int(round(fy))
        else:
            bx, by = int(round(chosen[0])), int(round(chosen[1]))
        placed.append({
            "n": len(placed) + 1,
            "element_n": n_id or (len(placed) + 1),
            "x": ox + bx,
            "y": oy + by,
            "label": str(el.get("name") or el.get("aid") or el.get("role") or "")[:48],
            "_lx": bx,
            "_ly": by,
        })
        if len(placed) >= max_badges:
            break

    for item in placed:
        item.pop("_lx", None)
        item.pop("_ly", None)
    return placed
