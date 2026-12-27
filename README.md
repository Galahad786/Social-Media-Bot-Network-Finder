# Social Media Bot Network Finder

Detects densely connected bot groups inside large undirected social networks using common-neighbor filtering (`>= k` shared friends) and minimum-label propagation in both **OpenMP** and **MPI**, plus a threaded **Python XML-RPC** query service and visualization script.

## Files

- `generate.py` — linear-time synthetic graph generator (preferential attachment + 20 hidden bot groups + shuffled IDs)
- `common.hpp` — shared CSR loader, sorted-list intersection, and buffered result writer
- `bots_omp.cpp` — OpenMP detector (`graph k threads output`)
- `bots_mpi.cpp` — MPI detector (`graph k output`)
- `evaluate.py` — scores results (`found/20` and normal accounts flagged)
- `rpc_server.py` — threaded XML-RPC server (`check_account`, `largest_groups`)
- `client_lookup.py` — account lookup RPC client
- `client_report.py` — top-groups report RPC client
- `draw_group.py` — plots one found bot group and sample outside neighbors to `bot_group.png`
- `dashboard_server.py` & `frontend/` — zero-dependency interactive web dashboard for exploring bot groups, subgraphs, scaling benchmarks, `k`-sweeps, account lookups, and live OpenMP runs
- `Makefile` — builds `bots_omp` and `bots_mpi` with `-O3` (Linux/WSL OpenMPI and Windows w64devkit + MS-MPI)
- `run_all.sh` — builds, generates data, sweeps `k`, verifies OpenMP/MPI equality, benchmarks 1/2/4/8 workers, draws `bot_group.png`, and tests concurrent RPC clients
- `REPORT.md` — measured results, tables, and summary
- `PROGRESS.md` — completion log

## Build & Run

```bash
make
bash run_all.sh
```

Individual commands:

```bash
python3 generate.py 10000 --seed 42
./bots_omp data/graph_10000.txt 10 4 results/omp.txt
mpirun --oversubscribe -n 4 ./bots_mpi data/graph_10000.txt 10 results/mpi.txt
python3 evaluate.py data/truth_10000.txt results/omp.txt
python3 draw_group.py data/graph_10000.txt data/truth_10000.txt results/omp.txt --out bot_group.png
```

RPC service:

```bash
python3 rpc_server.py results/result_500000_k10.txt --port 8000
python3 client_lookup.py 53 --url http://127.0.0.1:8000
python3 client_report.py 10 --url http://127.0.0.1:8000
```

Interactive Web Dashboard:

```bash
python3 dashboard_server.py --port 8080 --open
```

*Note:* `draw_group.py` uses `networkx` if installed and automatically falls back to a built-in spring layout with `matplotlib`.
