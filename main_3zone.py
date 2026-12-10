"""LapRGB 3-Zone edition entry point.

Set the edition before importing ``main`` so edition-specific paths, mutex,
startup task and UI are selected consistently.
"""

from __future__ import annotations

import multiprocessing
import os


def main() -> int:
    os.environ["LAPRGB_EDITION"] = "3zone"
    from main import main as run

    return run()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
