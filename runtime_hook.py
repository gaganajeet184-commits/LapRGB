"""PyInstaller runtime hook: keep NumPy's BLAS from reserving a huge commit.

NumPy imports its bundled OpenBLAS extension during import.  On this machine
the default worker pool reserves roughly 400 MB of private commit even though
the app only performs small one-dimensional FFTs.  These environment variables
must be set before NumPy is imported, so the frozen app does it before the main
script runs.
"""

import os

os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"
