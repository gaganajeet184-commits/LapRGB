"""Render a compact visual trace of the Adaptive Audio Sync output."""

from __future__ import annotations

import ast
import csv
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SECTIONS = [
    ("Intro", 0.0),
    ("Verse 1", 16.15),
    ("Pre-chorus", 36.82),
    ("Chorus", 57.54),
    ("Verse 2", 77.84),
    ("Pre-chorus", 98.73),
    ("Chorus", 120.12),
    ("Verse 3", 140.29),
    ("Pre-chorus", 160.57),
    ("Chorus / outro", 181.78),
]

WIDTH, HEIGHT = 1900, 720
LEFT, RIGHT = 90, 40
TOP = 110
PLOT_W = WIDTH - LEFT - RIGHT
DURATION = 230.5


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    name = "arialbd.ttf" if bold else "arial.ttf"
    return ImageFont.truetype(str(Path("C:/Windows/Fonts") / name), size)


def x_at(seconds: float) -> float:
    return LEFT + (seconds / DURATION) * PLOT_W


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: render_timeline.py trace.csv out.png")
        return 2
    trace = Path(sys.argv[1])
    out = Path(sys.argv[2])
    rows = list(csv.DictReader(trace.open(encoding="utf-8")))
    for row in rows:
        row["t"] = float(row["t"])
        row["luma"] = float(row["luma"])
        row["bass"] = float(row["bass"])
        row["mid"] = float(row["mid"])
        row["high"] = float(row["high"])
        row["colour"] = tuple(ast.literal_eval(row["colour"]))
    rows.sort(key=lambda row: row["t"])

    image = Image.new("RGB", (WIDTH, HEIGHT), (18, 20, 28))
    draw = ImageDraw.Draw(image)
    title_font = font(34, True)
    subtitle_font = font(17)
    label_font = font(15, True)
    small_font = font(13)
    tiny_font = font(11)

    draw.text((LEFT, 20), "Starboy - Adaptive Audio Sync trace", font=title_font, fill=(245, 247, 255))
    draw.text(
        (LEFT, 62),
        "Exact local MP3 (3:50 album version) - sensitivity 134 - band colour, timbre shade, 0->4 / 4->3->2->1->4 / white accents",
        font=subtitle_font,
        fill=(160, 170, 190),
    )

    # Section background bands and labels.
    strip_top, strip_h = TOP + 36, 54
    for index, (name, start) in enumerate(SECTIONS):
        end = SECTIONS[index + 1][1] if index + 1 < len(SECTIONS) else DURATION
        x0, x1 = x_at(start), x_at(end)
        shade = (26, 29, 40) if index % 2 == 0 else (31, 35, 48)
        draw.rectangle((x0, TOP, x1, strip_top + strip_h), fill=shade)
        draw.line((x0, TOP, x0, HEIGHT - 92), fill=(63, 69, 88), width=1)
        draw.text((x0 + 6, TOP - 25), name, font=label_font, fill=(210, 216, 232))
        draw.text((x0 + 6, TOP - 7), f"{int(start // 60)}:{start % 60:04.1f}", font=tiny_font, fill=(120, 130, 150))

    # Keyboard colour strip, one thin column per 0.1 s.
    for row in rows:
        x = x_at(row["t"])
        draw.line((x, strip_top, x, strip_top + strip_h), fill=row["colour"], width=2)
    draw.rectangle((LEFT, strip_top, LEFT + PLOT_W, strip_top + strip_h), outline=(90, 97, 118), width=1)
    draw.text((LEFT + 8, strip_top + strip_h + 8), "keyboard colour", font=tiny_font, fill=(150, 160, 180))

    # White/black accent markers.
    white_events = [row for row in rows if row["colour"] == (255, 255, 255)]
    black_events = [row for row in rows if row["colour"] == (0, 0, 0)]

    def count_runs(events: list[dict[str, object]]) -> int:
        runs = 0
        previous: float | None = None
        for row in events:
            current = float(row["t"])
            if previous is None or current - previous > 0.2:
                runs += 1
            previous = current
        return runs

    white_runs = count_runs(white_events)
    black_runs = count_runs(black_events)
    for row in white_events:
        x = x_at(row["t"])
        draw.line((x, strip_top - 6, x, strip_top + strip_h + 6), fill=(255, 255, 255), width=2)
    for row in black_events:
        x = x_at(row["t"])
        draw.line((x, strip_top - 6, x, strip_top + strip_h + 6), fill=(0, 0, 0), width=3)

    # Deliberate brightness patterns are rare; mark their starts so the
    # difference between a normal kick and a 0->4 / 4->3->2->1->4 accent is
    # visible at a glance.
    graph_top, graph_bottom = 260, 440
    pattern_runs: list[tuple[str, float]] = []
    previous_pattern = ""
    for row in rows:
        pattern = str(row.get("pattern", ""))
        if pattern and pattern != previous_pattern:
            pattern_runs.append((pattern, row["t"]))
        previous_pattern = pattern
    for pattern, when in pattern_runs:
        x = x_at(when)
        colour = (255, 120, 40) if pattern == "zero_four" else (255, 220, 80)
        draw.line((x, graph_top - 8, x, graph_bottom + 8), fill=colour, width=2)
        draw.text((x + 3, graph_top - 20), "0->4" if pattern == "zero_four" else "4->3->2->1->4", font=tiny_font, fill=colour)

    # Brightness graph.
    for value in (0.0, 0.25, 0.5, 0.75, 1.0):
        y = graph_bottom - value * (graph_bottom - graph_top)
        draw.line((LEFT, y, LEFT + PLOT_W, y), fill=(47, 52, 68), width=1)
        draw.text((LEFT - 42, y - 7), f"{value:.2f}", font=tiny_font, fill=(120, 130, 150))
    points = [
        (x_at(row["t"]), graph_bottom - row["luma"] * (graph_bottom - graph_top))
        for row in rows
    ]
    draw.line(points, fill=(255, 196, 70), width=2, joint="curve")
    draw.text((LEFT, graph_top - 24), "brightness / luma", font=label_font, fill=(255, 196, 70))

    # Band graph.
    band_top, band_bottom = 490, 610
    draw.text((LEFT, band_top - 24), "bass / mids / highs", font=label_font, fill=(220, 226, 240))
    for value in (0.0, 0.5, 1.0):
        y = band_bottom - value * (band_bottom - band_top)
        draw.line((LEFT, y, LEFT + PLOT_W, y), fill=(47, 52, 68), width=1)
        draw.text((LEFT - 42, y - 7), f"{value:.1f}", font=tiny_font, fill=(120, 130, 150))
    for band, colour in (("bass", (255, 92, 74)), ("mid", (75, 214, 150)), ("high", (92, 160, 255))):
        points = [
            (x_at(row["t"]), band_bottom - row[band] * (band_bottom - band_top))
            for row in rows
        ]
        draw.line(points, fill=colour, width=2, joint="curve")
    legend_y = 635
    for index, (name, colour) in enumerate(
        (("bass", (255, 92, 74)), ("mids", (75, 214, 150)), ("highs", (92, 160, 255)))
    ):
        x = LEFT + index * 105
        draw.line((x, legend_y + 7, x + 22, legend_y + 7), fill=colour, width=3)
        draw.text((x + 28, legend_y), name, font=small_font, fill=(190, 198, 215))

    # Time axis.
    for seconds in range(0, 231, 10):
        x = x_at(seconds)
        draw.line((x, band_bottom + 6, x, band_bottom + 12), fill=(120, 130, 150), width=1)
        draw.text((x - 13, band_bottom + 16), f"{seconds // 60}:{seconds % 60:02d}", font=tiny_font, fill=(130, 140, 160))

    # Notes.
    zero_runs = sum(1 for pattern, _when in pattern_runs if pattern == "zero_four")
    step_runs = sum(1 for pattern, _when in pattern_runs if pattern == "step_down")
    draw.text(
        (LEFT, HEIGHT - 38),
        f"{white_runs} white clicks (0.05 s) - {zero_runs} 0->4 slam - {step_runs} 4->3->2->1->4 drops - {black_runs} blackout runs (one accent, one final fade)",
        font=small_font,
        fill=(150, 160, 180),
    )

    out.parent.mkdir(parents=True, exist_ok=True)
    image.save(out)
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
