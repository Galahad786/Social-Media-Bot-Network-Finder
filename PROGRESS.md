# Progress

- [x] Inspect environment (Windows, w64devkit GCC 16.2.0 w/ OpenMP, MS-MPI SDK + `mpiexec`, Python 3.11 + matplotlib/numpy, Git Bash; 4 physical / 8 logical cores; no WSL/networkx installed — `draw_group.py` includes a clean spring-layout fallback).
- [x] Write `generate.py`, `common.hpp`, `bots_omp.cpp`, `bots_mpi.cpp`.
- [x] Write `evaluate.py`, `rpc_server.py`, `client_lookup.py`, `client_report.py`, `draw_group.py`.
- [x] Write `Makefile` and `run_all.sh`.
- [x] Build and test on `N = 10000` (all 11 `k` values matched byte-for-byte between OpenMP and MPI).
- [x] Run full `run_all.sh` across `N = 10000, 100000, 500000` (CSVs saved in `results/`, `bot_group.png` generated, concurrent RPC clients + invalid-ID fault verified).
- [x] Write `REPORT.md` and update `README.md` using measured CSV numbers only.
