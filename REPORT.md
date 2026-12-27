# Social Media Bot Network Finder — Report

## Direct Answer

**How many of the 20 bot groups were found, how many normal accounts were flagged, and how does `k` change this?**

- For `k` between **2 and 15**, **20 out of 20** bot groups were found on all three graph sizes (`10,000`, `100,000`, and `500,000` accounts). At `k = 1`, `N = 10,000` dropped to **13/20** because loose edges merged groups into larger blobs (while `N = 100,000` and `500,000` still found 20/20, at the cost of tens of thousands of false positives).
- Raising `k` cuts normal accounts flagged **dramatically** while keeping all 20 bot groups intact up to `k = 15`:
  - At `k = 1`: **5,914** (`10k`), **21,130** (`100k`), and **39,336** (`500k`) normal accounts flagged.
  - At `k = 10`: **136** (`10k`), **190** (`100k`), and **230** (`500k`) normal accounts flagged (20/20 found, 717/717 bots flagged).
  - At `k = 15` (best balance): **64** (`10k`), **93** (`100k`), and **114** (`500k`) normal accounts flagged (**20/20** found, 713–715/717 bots flagged).
- Above `k = 15`, false positives keep falling, but **smaller bot groups start breaking apart** because their members have fewer than `k` shared friends (smallest group has 21 bots, where expected shared friends is roughly `0.9² × 19 ≈ 15.4`). By `k = 20`, found drops to **13/20** (`10k`) and **15/20** (`100k`, `500k`). By `k = 40`, only **5/20** (the largest groups) remain, with 12–22 normal accounts flagged.

---

## Environment & Test Data

- **Hardware:** Intel Core i7-3770 (4 physical cores, **8 logical cores**), Windows 10 (`MINGW64`), GCC 16.2.0 (`-O3`), OpenMP (`libgomp`), MS-MPI (`mpiexec`), Python 3.11.9.
- **Data (`seed = 42`):** Undirected preferential-attachment graphs with 20 hidden bot groups (sizes 21–60, **717 total bots**, internal edge probability 0.9, 1–3 random links per bot to normal accounts) and shuffled IDs:
  - `N = 10,000`: 107,036 edges (avg degree 21.41), generated in 0.21 s
  - `N = 100,000`: 1,007,122 edges (avg degree 20.14), generated in 2.75 s
  - `N = 500,000`: 5,007,092 edges (avg degree 20.03), generated in 11.09 s

---

## Method

1. **Graph loading (`common.hpp`):** Build a Compressed Sparse Row (CSR) graph with sorted neighbor lists (excluded from runtime timing).
2. **Step 1 — Strong edges:** For each undirected edge `u < v`, count shared friends using sorted-list intersection. Keep the edge if shared friends `>= k`.
   - **OpenMP (`bots_omp.cpp`):** Parallel loop over vertices with `schedule(dynamic, 64)`, storing strong edges in a symmetric CSR.
   - **MPI (`bots_mpi.cpp`):** Rank 0 reads the graph and broadcasts sizes and CSR to all ranks; each rank checks edges `u < v` with `u` in its equal contiguous block of accounts.
3. **Step 2 — Label propagation:** Start with `label[v] = v`. Each round, every account takes the minimum of its own label and its strong neighbors' labels (double-buffered in OpenMP with `reduction(+:changes)`; both endpoints updated and combined via `MPI_Reduce(MPI_MIN)` + `MPI_Bcast` in MPI). Stop when no label changes.
4. **Evaluation (`evaluate.py`):** Any label with `>= 10` accounts is a detected group (all its members are flagged). A bot group counts as *found* if `>= 80%` of its members sit in one detected group and `>= 50%` of that detected group comes from that bot group.
5. **Exactness check:** OpenMP (4 threads) and MPI (4 ranks) produced byte-for-byte identical outputs across all 11 values of `k` on `N = 10,000`, and all thread/process counts (1, 2, 4, 8) matched identically at `k = 10` on all three sizes.

---

## `k`-Sweep Results (OpenMP, 8 threads)

| `k` | `10k` Found | `10k` Normal Flagged | `10k` Total (s) | `100k` Found | `100k` Normal Flagged | `100k` Total (s) | `500k` Found | `500k` Normal Flagged | `500k` Total (s) |
|----:|:-----------:|---------------------:|----------------:|:------------:|----------------------:|-----------------:|:------------:|----------------------:|-----------------:|
| 1   | 13/20       | 5,914                | 0.006285        | 20/20        | 21,130                | 0.062822         | 20/20        | 39,336                | 0.411107         |
| 2   | 20/20       | 2,996                | 0.006729        | 20/20        | 5,922                 | 0.067482         | 20/20        | 8,000                 | 0.361741         |
| 4   | 20/20       | 848                  | 0.005903        | 20/20        | 1,229                 | 0.055093         | 20/20        | 1,520                 | 0.335083         |
| 6   | 20/20       | 370                  | 0.005892        | 20/20        | 543                   | 0.049079         | 20/20        | 665                   | 0.304144         |
| 8   | 20/20       | 208                  | 0.006269        | 20/20        | 299                   | 0.044290         | 20/20        | 384                   | 0.265227         |
| 10  | 20/20       | 136                  | 0.005185        | 20/20        | 190                   | 0.041872         | 20/20        | 230                   | 0.226018         |
| 15  | 20/20       | 64                   | 0.003700        | 20/20        | 93                    | 0.026931         | 20/20        | 114                   | 0.140199         |
| 20  | 13/20       | 44                   | 0.003318        | 15/20        | 55                    | 0.018496         | 15/20        | 71                    | 0.096221         |
| 25  | 11/20       | 26                   | 0.003410        | 11/20        | 44                    | 0.017469         | 11/20        | 49                    | 0.075423         |
| 30  | 6/20        | 21                   | 0.003070        | 7/20         | 28                    | 0.014095         | 7/20         | 39                    | 0.097341         |
| 40  | 5/20        | 12                   | 0.002531        | 5/20         | 19                    | 0.010401         | 5/20         | 22                    | 0.047781         |

*Note:* Higher `k` also speeds up Step 1 because edges whose endpoint degrees are below `k` are skipped and intersections exit early once `k` shared friends are found. At `k = 10` on all three sizes, there are 21 detected groups: all 20 bot groups plus 1 tight cluster formed by popular normal hubs (size 136 / 190 / 230).

---

## Parallel Timings and Speedup (`k = 10`, file I/O excluded)

### OpenMP

| `N`     | Threads | Step 1 (s) | Step 2 (s) | Total (s) | Speedup (Total) | Speedup (Step 1) |
|--------:|--------:|-----------:|-----------:|----------:|----------------:|-----------------:|
| 10,000  | 1       | 0.016285   | 0.000291   | 0.016576  | 1.000×          | 1.000×           |
| 10,000  | 2       | 0.008605   | 0.000382   | 0.008988  | 1.844×          | 1.893×           |
| 10,000  | 4       | 0.005383   | 0.000949   | 0.006332  | 2.618×          | 3.025×           |
| 10,000  | 8       | 0.005422   | 0.000384   | 0.005806  | 2.855×          | 3.004×           |
| 100,000 | 1       | 0.237149   | 0.001187   | 0.238337  | 1.000×          | 1.000×           |
| 100,000 | 2       | 0.123074   | 0.000801   | 0.123875  | 1.924×          | 1.927×           |
| 100,000 | 4       | 0.061051   | 0.000681   | 0.061731  | 3.861×          | 3.884×           |
| 100,000 | 8       | 0.040648   | 0.000697   | 0.041345  | 5.765×          | 5.834×           |
| 500,000 | 1       | 1.396335   | 0.003722   | 1.400057  | 1.000×          | 1.000×           |
| 500,000 | 2       | 0.712330   | 0.002710   | 0.715041  | 1.958×          | 1.960×           |
| 500,000 | 4       | 0.385892   | 0.002448   | 0.388340  | 3.605×          | 3.618×           |
| 500,000 | 8       | 0.227798   | 0.002454   | 0.230252  | 6.081×          | 6.130×           |

### MPI

| `N`     | Procs | Bcast (s) | Step 1 (s) | Step 2 (s) | Total (s) | Speedup (Total) | Speedup (Step 1) |
|--------:|------:|----------:|-----------:|-----------:|----------:|----------------:|-----------------:|
| 10,000  | 1     | 0.000005  | 0.016205   | 0.000160   | 0.016370  | 1.000×          | 1.000×           |
| 10,000  | 2     | 0.000529  | 0.012297   | 0.000304   | 0.013130  | 1.247×          | 1.318×           |
| 10,000  | 4     | 0.000945  | 0.007937   | 0.000591   | 0.009473  | 1.728×          | 2.042×           |
| 10,000  | 8     | 0.002053  | 0.006243   | 0.006725   | 0.015022  | 1.090×          | 2.596×           |
| 100,000 | 1     | 0.000005  | 0.232813   | 0.000990   | 0.233809  | 1.000×          | 1.000×           |
| 100,000 | 2     | 0.004030  | 0.179906   | 0.001842   | 0.185779  | 1.259×          | 1.294×           |
| 100,000 | 4     | 0.006644  | 0.116272   | 0.002341   | 0.125258  | 1.867×          | 2.002×           |
| 100,000 | 8     | 0.023147  | 0.081580   | 0.090891   | 0.195618  | 1.195×          | 2.854×           |
| 500,000 | 1     | 0.000005  | 1.439634   | 0.004107   | 1.443747  | 1.000×          | 1.000×           |
| 500,000 | 2     | 0.018174  | 1.109532   | 0.013276   | 1.140982  | 1.265×          | 1.298×           |
| 500,000 | 4     | 0.035311  | 0.663704   | 0.026353   | 0.725368  | 1.990×          | 2.169×           |
| 500,000 | 8     | 0.105783  | 0.379785   | 0.070286   | 0.555854  | 2.597×          | 3.791×           |

*Key takeaway:* OpenMP reached **6.08× speedup** on `N = 500,000` (from 1.400 s down to 0.230 s) because it shares one CSR copy in memory and balances hub work with dynamic scheduling. MPI reached **2.60× total / 3.79× Step 1 speedup** at 8 ranks because of two factors: (1) static contiguous blocks with the `u < v` filter assign far more edges to lower-ID ranks (e.g., with 2 ranks, rank 0 checks ~75% of edges while rank 1 checks ~25%), and (2) broadcasting the full CSR (0.106 s) plus per-round `MPI_Reduce` / `MPI_Bcast` of 500k ints adds communication overhead (and 8 processes contend for 4 physical cores).

---

## RPC Service & Visualization

- **Threaded XML-RPC (`rpc_server.py`):** Loaded all 500,000 accounts from `results/result_500000_k10.txt`. Concurrent runs of `client_lookup.py` (20 rounds) and `client_report.py` (20 rounds, top 10 groups) completed cleanly with no errors. Invalid account ID `999999999` returned `Fault 2: Account id 999999999 not found (loaded 500000 accounts).`
- **Visualization ([bot_group.png](file:///c:/Users/SiliCon/Desktop/Social-Media-Bot-Network-Finder/bot_group.png)):** Shows bot group 15 (label 1131) from `N = 500,000, k = 10` — 33 bots with 477/528 internal edges (density 0.90), 100.0% recall, 100.0% purity, and 12 of its 69 outside normal neighbors.
