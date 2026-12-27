"""Build a GitHub-friendly chart from the local KPI export."""
import json
from pathlib import Path
from run import ROOT

summary = json.loads((ROOT / "build/summary.json").read_text())
a, b = summary["zones"]["All"]
parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="960" height="355" viewBox="0 0 960 355" role="img">',
         '<title>Delivery speed versus promise attainment in a synthetic city</title>',
         '<rect width="960" height="355" rx="18" fill="#102634"/>']


def label(x, y, text, size=16, color="#f4f8fa", weight=400):
    parts.append(f'<text x="{x}" y="{y}" font-family="Arial,sans-serif" font-size="{size}" '
                 f'font-weight="{weight}" fill="{color}">{text}</text>')


label(36, 40, "ISTANBUL    /    SIMULATED ORDERS    •    NOVEMBER 2026", 14, "#9bd8cd", 700)
label(36, 86, "More promises kept. Fewer deliveries in 20 minutes.", 32, weight=700)
for y, key, title, color in [(144, "on_time_pct", "Within quoted time", "#57ddbc"),
                              (238, "within_20_pct", "Within 20 minutes", "#ffae68")]:
    label(36, y+9, title, 19, weight=700)
    label(36, y+36, f'{b[key]-a[key]:+.2f} percentage points', 15, color)
    for dy, period, source, tint in [(0, "01–14", a, "#9bb2c1"), (31, "15–28", b, color)]:
        label(275, y+dy+9, period, 15, "#d6e2eb")
        parts.append(f'<rect x="341" y="{y+dy-5}" width="485" height="16" rx="4" fill="#263f50"/>')
        parts.append(f'<rect x="341" y="{y+dy-5}" width="{4.85*source[key]}" height="16" rx="4" fill="{tint}"/>')
        label(850, y+dy+10, f'{source[key]:.2f}%', 18, tint, 700)
label(36, 327, "Each period contains 7,000 placements. Rates use delivered orders grouped by placement date.", 16, "#c5d7e3")
parts.append("</svg>")
(ROOT / "docs/promise.svg").write_text("\n".join(parts)+"\n")
