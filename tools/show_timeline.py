"""Print the rendered Adaptive colour at selected times from a CSV trace."""

from __future__ import annotations

import ast
import csv
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: show_timeline.py trace.csv [seconds ...]")
        return 2
    path = Path(sys.argv[1])
    wanted = [float(value) for value in sys.argv[2:]] or [
        0, 5, 10, 15, 20, 35, 50, 57, 60, 77, 97, 117, 137, 147,
        157, 162, 167, 172, 177, 182, 200, 220, 226,
    ]
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    print(" time   rgb              hue  luma  level  bass  mid  high  white black")
    for want in wanted:
        row = min(rows, key=lambda item: abs(float(item["t"]) - want))
        colour = ast.literal_eval(row["colour"])
        print(
            f"{float(row['t']):6.2f}s {str(colour):16s} "
            f"{float(row['hue']):5.1f} {float(row['luma']):5.2f} "
            f"{float(row['level']):5.2f} {float(row['bass']):5.2f} "
            f"{float(row['mid']):4.2f} {float(row['high']):5.2f} "
            f"{int(colour == (255, 255, 255)):5d} {int(colour == (0, 0, 0)):5d}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
