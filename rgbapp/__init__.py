"""LapRGB - a modern controller for CLEVO/Tongfang single-zone RGB keyboards."""

from __future__ import annotations

import os

# NumPy's bundled OpenBLAS reserves a large private commit for its worker
# threads just from being imported (measured at ~400 MB on a 12-core machine).
# This app only uses small 1-D FFTs and array filters; it never needs a BLAS
# thread pool.  Keep the library single-threaded so Task Manager shows a normal
# memory footprint and the effect/audio threads stay responsive.
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"

__version__ = "2.0.0"
