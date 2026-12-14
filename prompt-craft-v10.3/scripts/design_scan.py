#!/usr/bin/env python3
"""
design_scan.py — 参考图前置体检（与 probe.py 同口径）

为什么和 probe.py 同口径：反推的闭环是「先测参考图 → 写 → 出图 → 量差值」。
两侧的数必须是同一把尺，否则差值没法算。所以这里的 mean / med / dark / mid /
bright / nw / p1 / p99 / sat / lit / shadow / soft / strong / flat 全部按
probe.py 的原式重算，同一张图两边跑出来的数字逐位相同。

在此之上多给三样 probe 不给的东西：
  1. 五等分明度（等分阈值 .20/.40/.60/.80，只作分布形状用，不是摄影分区，
     与 dark/mid/bright 不是同一把尺，不要混着比）
  2. 空间色带：左/中/右、上/中/下三段的**色相角 + 占比**（近单色时直接说无信息）
  3. 12×6 对比热力锚点：最抢眼的 5 块 + 最平的 3 块（分数已归一到 0–100）

输出：
    python design_scan.py REF.png                # 人读
    python design_scan.py REF.png --json         # 机读，给 verify.py 当基线
    python design_scan.py REF.png --long-edge 1408   # 覆盖默认目标长边

目标分辨率与 align_bboxes.py dims 同一个函数算（dims_for_ratio），不另立标准。
"""
import argparse
import json
import math
import os
import sys

import numpy as np
from PIL import Image

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass

sys.dont_write_bytecode = True  # 别在包里留 __pycache__
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from align_bboxes import dims_for_ratio, DEFAULT_AREA, MAX_SIDE  # noqa: E402
except Exception:  # 单独拷出去跑时退化成内置同式
    DEFAULT_AREA, MAX_SIDE = 1536 * 1024, 1664

    def dims_for_ratio(ratio, target_area=DEFAULT_AREA, max_side=MAX_SIDE):
        th = math.sqrt(target_area / max(ratio, 1e-6))
        tw = th * ratio
        s = min(1.0, max_side / max(tw, th))
        return (int(round(tw * s / 16)) * 16, int(round(th * s / 16)) * 16), False

GRID_X, GRID_Y = 6, 12


def _hex(rgb):
    return "#{:02X}{:02X}{:02X}".format(int(rgb[0]), int(rgb[1]), int(rgb[2]))


def hue_of(rgb):
    r, g, b = [v / 255.0 for v in rgb]
    mx, mn = max(r, g, b), min(r, g, b)
    d = mx - mn
    if d < 1e-6:
        return None
    if mx == r:
        h = ((g - b) / d) % 6
    elif mx == g:
        h = (b - r) / d + 2
    else:
        h = (r - g) / d + 4
    return (h * 60.0) % 360.0


def probe_metrics(arr, lum):
    """与 scripts/probe.py 逐位同式。arr 是 0–1 的 float32 HxWx3。"""
    gm = np.hypot(*np.gradient(lum))
    sat = np.where(arr.max(2) > 0, (arr.max(2) - arr.min(2)) / np.maximum(arr.max(2), 1e-6), 0)
    strong = float((gm > .08).mean())
    return {
        "mean": float(lum.mean()),
        "med": float(np.median(lum)),
        "dark": float((lum < .15).mean()),
        "mid": float(((lum >= .15) & (lum <= .75)).mean()),
        "bright": float((lum > .75).mean()),
        "nw": float((lum > .95).mean()),
        "p1": float(np.percentile(lum, 1)),
        "p99": float(np.percentile(lum, 99)),
        "sat": float(sat.mean()),
        "lit": float(sat[lum > np.percentile(lum, 80)].mean()),
        "shadow": float(sat[lum < np.percentile(lum, 25)].mean()),
        "soft": 1.0 - strong,
        "strong": strong,
        "flat": float((gm < .02).mean()),
    }, gm


def quintiles(lum):
    """五等分，只看分布形状。阈值 .20/.40/.60/.80。"""
    tot = lum.size
    cuts = [.20, .40, .60, .80]
    edges = [0.0] + cuts + [1.01]
    out = []
    for i in range(5):
        m = (lum >= edges[i]) & (lum < edges[i + 1])
        out.append(float(m.sum()) / tot)
    return out


def strip_profile(arr, lum, x0, x1, y0, y1):
    """一块区域的：色相角众数、该色相占比、有彩像素占比、平均明度、平均饱和。"""
    a = arr[y0:y1, x0:x1].reshape(-1, 3)
    l = lum[y0:y1, x0:x1].reshape(-1)
    if a.size == 0:
        return None
    mx, mn = a.max(1), a.min(1)
    sat = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
    chroma = (sat > .15) & (mx > .10) & (mx < .98)
    share = float(chroma.mean())
    mean_lum = float(l.mean())
    if share < .05:
        return {"hue": None, "share": share, "mean_lum": mean_lum,
                "mean_sat": float(sat.mean()), "note": "近单色，无色相信息"}
    # 色相直方图（12 档 30°），按有彩像素计
    sel = a[chroma]
    hs = []
    for rgb in sel[:: max(1, sel.shape[0] // 4000)]:
        h = hue_of(rgb)
        if h is not None:
            hs.append(h)
    hs = np.asarray(hs)
    bins = np.mod((hs // 30).astype(int), 12)
    counts = np.bincount(bins, minlength=12)
    top = int(np.argmax(counts))
    return {"hue": int(top * 30 + 15), "share": share, "mean_lum": mean_lum,
            "mean_sat": float(sat.mean()),
            "note": "占该区有彩像素 %.0f%%" % (100.0 * counts[top] / max(1, counts.sum()))}


def accents(arr, k=4):
    """高饱和点缀色：按像素占比排序，合并近重复。占比是相对全图。"""
    flat = arr.reshape(-1, 3)
    mx, mn = flat.max(1), flat.min(1)
    sat = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
    mask = (sat > .55) & (mx > .235)
    tot = flat.shape[0]
    if mask.sum() < 20:
        return []
    hi = (flat[mask] * 255).astype(np.uint8) // 24 * 24 + 12
    vals, counts = np.unique(hi, axis=0, return_counts=True)
    order = np.argsort(-counts)
    out = []
    for i in order:
        c = vals[i]
        if all(np.linalg.norm(c.astype(float) - p["rgb"].astype(float)) > 55 for p in out):
            out.append({"hex": _hex(c), "rgb": c,
                        "share": float(counts[i]) / tot})
        if len(out) >= k:
            break
    return out


def heat(arr, lum, gm):
    """12×6 热力网格。score = 0.4·明度std + 0.3·梯度均值 + 0.3·饱和均值，归一到 0–100。
    权重是相对值，跨图不可比，只用来在本图内部排序「哪儿最抢眼 / 哪儿最平」。"""
    H, W = lum.shape
    mx, mn = arr.max(2), arr.min(2)
    sat = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
    cells = []
    for r in range(GRID_Y):
        for c in range(GRID_X):
            y0, y1 = int(r * H / GRID_Y), int((r + 1) * H / GRID_Y)
            x0, x1 = int(c * W / GRID_X), int((c + 1) * W / GRID_X)
            std = float(lum[y0:y1, x0:x1].std())
            gm_mean = float(gm[y0:y1, x0:x1].mean())
            s_mean = float(sat[y0:y1, x0:x1].mean())
            cells.append({
                "score": 0.4 * std + 0.3 * gm_mean + 0.3 * s_mean,
                "x": (c + 0.5) / GRID_X * 100,
                "y": (r + 0.5) / GRID_Y * 100,
                "flat": float((gm[y0:y1, x0:x1] < .02).mean()),
            })
    top = max(c["score"] for c in cells) or 1.0
    for c in cells:
        c["score"] = c["score"] / top * 100.0
    return cells


def main():
    ap = argparse.ArgumentParser(
        description="参考图前置体检（与 probe.py 同口径；目标分辨率与 align_bboxes.py dims 同源）",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("image", help="输入图片路径")
    ap.add_argument("--long-edge", type=int, default=None,
                    help="只用于打印「在你指定长边下」的尺寸；不给则用 dims_for_ratio 的面积口径（默认 %d）" % DEFAULT_AREA)
    ap.add_argument("--json", action="store_true", help="输出 JSON（给 verify.py 当参考基线）")
    args = ap.parse_args()

    im = Image.open(args.image).convert("RGB")
    W, H = im.size
    arr = np.asarray(im, dtype=np.float32) / 255.0
    lum = 0.2126 * arr[..., 0] + 0.7152 * arr[..., 1] + 0.0722 * arr[..., 2]
    m, gm = probe_metrics(arr, lum)

    target, clamped = dims_for_ratio(W / H)
    if args.long_edge:
        s = args.long_edge / max(W, H)
        target_alt = (max(256, round(W * s / 16) * 16), max(256, round(H * s / 16) * 16))
    else:
        target_alt = None

    q = quintiles(lum)
    w3, h3 = W // 3, H // 3
    lr = [strip_profile(arr, lum, 0, w3, 0, H),
          strip_profile(arr, lum, w3, 2 * w3, 0, H),
          strip_profile(arr, lum, 2 * w3, W, 0, H)]
    tb = [strip_profile(arr, lum, 0, W, 0, h3),
          strip_profile(arr, lum, 0, W, h3, 2 * h3),
          strip_profile(arr, lum, 0, W, 2 * h3, H)]
    acc = accents(arr)
    cells = heat(arr, lum, gm)
    top5 = sorted(cells, key=lambda c: -c["score"])[:5]
    quiet3 = sorted(cells, key=lambda c: c["flat"])[:3]

    data = {
        "image": args.image, "width": W, "height": H, "aspect": round(W / H, 4),
        "target": {"w": target[0], "h": target[1], "clamped": bool(clamped)},
        "probe": {k: round(v, 6) for k, v in m.items()},
        "quintile": [round(v, 4) for v in q],
        "strips_lr": lr, "strips_tb": tb,
        "accents": [{"hex": a["hex"], "share": round(a["share"], 4)} for a in acc],
        "anchors": [{"x": round(c["x"], 1), "y": round(c["y"], 1), "score": round(c["score"], 1)} for c in top5],
        "quiet": [{"x": round(c["x"], 1), "y": round(c["y"], 1), "flat": round(c["flat"], 3)} for c in quiet3],
    }
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=1))
        return

    def s(p):
        if p is None:
            return "-"
        if p["hue"] is None:
            return "单色(有彩 %.0f%%)" % (p["share"] * 100)
        return "%d°(有彩 %.0f%%, %s)" % (p["hue"], p["share"] * 100, p["note"])

    print("=== DESIGN SCAN: %s ===" % args.image)
    print("size %d %d   aspect %.3f" % (W, H, W / H))
    print("target %dx%d (16mult, area %.2fM)%s  [与 align_bboxes.py dims 同源]"
          % (target[0], target[1], target[0] * target[1] / 1e6,
             "  clamped" if clamped else ""))
    if target_alt:
        print("        你指定的长边 %d → %dx%d（合法，但不是默认口径）"
              % (args.long_edge, target_alt[0], target_alt[1]))
    print("mean %.3f med %.3f" % (m["mean"], m["med"]))
    print("dark %.3f mid %.3f bright %.3f nw %.4f p1 %.3f p99 %.3f"
          % (m["dark"], m["mid"], m["bright"], m["nw"], m["p1"], m["p99"]))
    print("sat %.3f lit %.3f shadow %.3f" % (m["sat"], m["lit"], m["shadow"]))
    print("soft %.3f strong %.3f flat %.3f" % (m["soft"], m["strong"], m["flat"]))
    print("quintile  L0 %.1f%% L1 %.1f%% L2 %.1f%% L3 %.1f%% L4 %.1f%%"
          "   (等分 .20/.40/.60/.80，只看形状，别和 dark/mid/bright 混比)"
          % tuple(v * 100 for v in q))
    print("strips L/M/R  %s  |  %s  |  %s" % (s(lr[0]), s(lr[1]), s(lr[2])))
    print("strips T/M/B  %s  |  %s  |  %s" % (s(tb[0]), s(tb[1]), s(tb[2])))
    hues = [p["hue"] for p in lr + tb if p and p["hue"] is not None]
    if len(hues) == 6 and len(set(hues)) == 1:
        print("              ↑ 六段同为 %d°，这张图是单一色相统治，色带不提供分区信息；"
              "分区看下面的明度锚点" % hues[0])
    print("accents       %s"
          % (", ".join("%s %.1f%%" % (a["hex"], a["share"] * 100) for a in acc)
             or "None (全图无明显高饱和点缀)"))
    print("anchors (本图内部相对分 0–100，跨图不可比):")
    for i, c in enumerate(top5, 1):
        print("  A%d (%.1f%%, %.1f%%)  %.0f" % (i, c["x"], c["y"], c["score"]))
    print("quiet  (最平的三块，flat 占比):")
    print("  " + ", ".join("(%.0f%%, %.0f%%) flat %.0f%%" % (c["x"], c["y"], c["flat"] * 100)
                           for c in quiet3))


if __name__ == "__main__":
    main()
