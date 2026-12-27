#!/usr/bin/env python3
"""Generate a synthetic social network with preferential attachment and hidden bot groups.

Usage:
    python3 generate.py N --seed 42 [--outdir data]

Outputs:
    <outdir>/graph_<N>.txt  - header "N M", then undirected edges "u v" (u < v)
    <outdir>/truth_<N>.txt  - bot accounts "account bot_group" (bot_group in 0..19)
"""

import argparse
import array
import os
import random
import time


def generate_network(n: int, seed: int = 42, num_groups: int = 20, m: int = 10, bot_p: float = 0.9):
    rng = random.Random(seed)

    # 1. Create hidden bot groups with sizes in [20, 60].
    group_sizes = [rng.randint(20, 60) for _ in range(num_groups)]
    total_bots = sum(group_sizes)
    if total_bots >= n - (m + 1):
        raise ValueError(f"N={n} is too small for {num_groups} bot groups ({total_bots} bots) and m={m}.")
    n_normal = n - total_bots

    # 2. Normal accounts via Barabasi-Albert preferential attachment (O(N * m)).
    # Using array('I') keeps memory at ~4 bytes/entry (~40 MB at N=500,000, m=10).
    edges_u = array.array("I")
    edges_v = array.array("I")
    repeated = array.array("I")

    m0 = m + 1
    # Initial small complete graph among 0..m0-1 so all degrees start positive.
    for u in range(m0):
        for v in range(u + 1, m0):
            edges_u.append(u)
            edges_v.append(v)
            repeated.append(u)
            repeated.append(v)

    rep_len = len(repeated)
    randrange = rng.randrange
    r_append = repeated.append
    eu_append = edges_u.append
    ev_append = edges_v.append

    for new_node in range(m0, n_normal):
        chosen = set()
        while len(chosen) < m:
            t = repeated[randrange(rep_len)]
            chosen.add(t)
        for t in chosen:
            eu_append(t)
            ev_append(new_node)
            r_append(t)
            r_append(new_node)
        rep_len += 2 * m

    # 3. Bot groups: dense internal cliques (p=0.9) + a few random links to normal accounts.
    truth = []  # list of (unshuffled_bot_id, group_id)
    cur = n_normal
    for gid, sz in enumerate(group_sizes):
        members = range(cur, cur + sz)
        for b in members:
            truth.append((b, gid))
        # Internal links
        for i in range(cur, cur + sz):
            for j in range(i + 1, cur + sz):
                if rng.random() < bot_p:
                    eu_append(i)
                    ev_append(j)
        # Random links from each bot to normal accounts (1 to 3 links each)
        for b in members:
            k_ext = rng.randint(1, 3)
            ext = set()
            while len(ext) < k_ext:
                ext.add(randrange(n_normal))
            for norm in ext:
                eu_append(norm)
                ev_append(b)
        cur += sz

    # 4. Shuffle all account IDs so hubs and bots are spread throughout [0, N).
    perm = list(range(n))
    rng.shuffle(perm)

    return perm, edges_u, edges_v, truth, group_sizes


def write_outputs(graph_path: str, truth_path: str, n: int, perm, edges_u, edges_v, truth):
    m = len(edges_u)
    os.makedirs(os.path.dirname(graph_path) or ".", exist_ok=True)
    os.makedirs(os.path.dirname(truth_path) or ".", exist_ok=True)

    # Chunked writes keep I/O fast in pure Python for millions of edges.
    chunk_size = 50000
    with open(graph_path, "w", encoding="ascii", buffering=1 << 20) as f:
        f.write(f"{n} {m}\n")
        for start in range(0, m, chunk_size):
            end = min(start + chunk_size, m)
            lines = []
            for idx in range(start, end):
                a = perm[edges_u[idx]]
                b = perm[edges_v[idx]]
                if a < b:
                    lines.append(f"{a} {b}\n")
                else:
                    lines.append(f"{b} {a}\n")
            f.write("".join(lines))

    mapped_truth = sorted((perm[b], g) for b, g in truth)
    with open(truth_path, "w", encoding="ascii") as f:
        for acct, gid in mapped_truth:
            f.write(f"{acct} {gid}\n")


def main():
    parser = argparse.ArgumentParser(description="Generate social network with hidden bot groups.")
    parser.add_argument("n", type=int, help="Total number of accounts")
    parser.add_argument("--seed", type=int, default=42, help="Random seed (default: 42)")
    parser.add_argument("--outdir", type=str, default="data", help="Output directory (default: data)")
    parser.add_argument("--graph", type=str, default=None, help="Explicit edge-list output path")
    parser.add_argument("--truth", type=str, default=None, help="Explicit ground-truth output path")
    args = parser.parse_args()

    t0 = time.perf_counter()
    perm, edges_u, edges_v, truth, group_sizes = generate_network(args.n, seed=args.seed)
    t_gen = time.perf_counter() - t0

    graph_path = args.graph or os.path.join(args.outdir, f"graph_{args.n}.txt")
    truth_path = args.truth or os.path.join(args.outdir, f"truth_{args.n}.txt")

    t1 = time.perf_counter()
    write_outputs(graph_path, truth_path, args.n, perm, edges_u, edges_v, truth)
    t_io = time.perf_counter() - t1

    m = len(edges_u)
    avg_deg = (2.0 * m) / args.n
    print(
        f"Generated N={args.n} M={m} avg_deg={avg_deg:.2f} "
        f"bots={len(truth)} groups={len(group_sizes)} "
        f"size_range={min(group_sizes)}-{max(group_sizes)} "
        f"gen={t_gen:.2f}s io={t_io:.2f}s -> {graph_path}, {truth_path}"
    )


if __name__ == "__main__":
    main()
