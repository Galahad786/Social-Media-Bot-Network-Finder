#!/usr/bin/env python3
"""Draw one found bot group, its internal links, and a few outside neighbors to bot_group.png.

Uses networkx if installed; otherwise falls back cleanly to a pure-NumPy
spring layout with matplotlib so it works with zero extra dependencies.
"""

import argparse
from collections import defaultdict
import math
import random

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from evaluate import load_results, load_truth

try:
    import networkx as nx
    HAS_NX = True
except ImportError:
    HAS_NX = False


def pick_found_bot_group(truth_path: str, result_path: str, min_group_size: int = 10):
    bot_to_group, group_to_bots = load_truth(truth_path)
    label_to_accounts, _ = load_results(result_path)

    detected = {
        lbl: set(accts)
        for lbl, accts in label_to_accounts.items()
        if len(accts) >= min_group_size
    }

    candidates = []
    for gid, members in sorted(group_to_bots.items()):
        for lbl, d_members in detected.items():
            overlap = len(members & d_members)
            if overlap == 0:
                continue
            recall = overlap / len(members)
            purity = overlap / len(d_members)
            if recall >= 0.80 and purity >= 0.50:
                # Prefer a medium-sized clean group (easy to read visually).
                score = abs(len(members) - 32)
                candidates.append((score, gid, lbl, members, recall, purity))

    if not candidates:
        raise RuntimeError("No found bot group meets the >=80% recall and >=50% purity criteria.")

    candidates.sort(key=lambda item: (item[0], item[1]))
    _, gid, lbl, members, recall, purity = candidates[0]
    return gid, lbl, members, bot_to_group, recall, purity


def extract_subgraph(graph_path: str, members: set, max_outside: int = 12, seed: int = 42):
    internal_edges = []
    outside_edges = []
    outside_candidates = defaultdict(list)

    with open(graph_path, "r", encoding="ascii") as f:
        header = f.readline()
        if not header:
            raise RuntimeError(f"Empty graph file: {graph_path}")
        for line in f:
            parts = line.split()
            if len(parts) < 2:
                continue
            u = int(parts[0])
            v = int(parts[1])
            u_in = u in members
            v_in = v in members
            if u_in and v_in:
                internal_edges.append((u, v))
            elif u_in and not v_in:
                outside_candidates[v].append((u, v))
            elif v_in and not u_in:
                outside_candidates[u].append((u, v))

    rng = random.Random(seed)
    all_outside = sorted(outside_candidates.keys())
    if len(all_outside) > max_outside:
        chosen_outside = set(rng.sample(all_outside, max_outside))
    else:
        chosen_outside = set(all_outside)

    for node in chosen_outside:
        outside_edges.extend(outside_candidates[node])

    return internal_edges, outside_edges, chosen_outside, len(all_outside)


def fallback_spring_layout(nodes, edges, members, seed=42):
    """Simple deterministic Fruchterman-Reingold-inspired layout placing bots in the center."""
    rng = random.Random(seed)
    pos = {}
    bot_list = sorted(n for n in nodes if n in members)
    ext_list = sorted(n for n in nodes if n not in members)

    # Start bots in a circle of radius 0.8 and outside neighbors on an outer ring of radius 1.55.
    for i, n in enumerate(bot_list):
        ang = (2.0 * math.pi * i) / max(1, len(bot_list))
        r = 0.72 + 0.18 * rng.random()
        pos[n] = [r * math.cos(ang), r * math.sin(ang)]
    for i, n in enumerate(ext_list):
        ang = (2.0 * math.pi * i) / max(1, len(ext_list))
        r = 1.48 + 0.12 * rng.random()
        pos[n] = [r * math.cos(ang), r * math.sin(ang)]

    node_list = bot_list + ext_list
    n_count = len(node_list)
    k = 0.58 / math.sqrt(max(1, n_count))
    temp = 0.25

    for _ in range(80):
        disp = {n: [0.0, 0.0] for n in node_list}
        # Repulsion
        for i in range(n_count):
            u = node_list[i]
            ux, uy = pos[u]
            for j in range(i + 1, n_count):
                v = node_list[j]
                dx = ux - pos[v][0]
                dy = uy - pos[v][1]
                dist = math.hypot(dx, dy) + 1e-6
                force = (k * k) / dist
                fx = (dx / dist) * force
                fy = (dy / dist) * force
                disp[u][0] += fx
                disp[u][1] += fy
                disp[v][0] -= fx
                disp[v][1] -= fy

        # Attraction
        for u, v in edges:
            dx = pos[u][0] - pos[v][0]
            dy = pos[u][1] - pos[v][1]
            dist = math.hypot(dx, dy) + 1e-6
            weight = 1.4 if (u in members and v in members) else 0.45
            force = weight * (dist * dist) / k
            fx = (dx / dist) * force
            fy = (dy / dist) * force
            disp[u][0] -= fx
            disp[u][1] -= fy
            disp[v][0] += fx
            disp[v][1] += fy

        # Keep bots gently pulled near origin and outside neighbors further out.
        for n in node_list:
            dx, dy = disp[n]
            if n in members:
                dx -= pos[n][0] * 0.15
                dy -= pos[n][1] * 0.15
            else:
                r = math.hypot(pos[n][0], pos[n][1]) + 1e-6
                target_r = 1.45
                pull = (target_r - r) * 0.25
                dx += (pos[n][0] / r) * pull
                dy += (pos[n][1] / r) * pull
            dlen = math.hypot(dx, dy) + 1e-6
            step = min(dlen, temp)
            pos[n][0] += (dx / dlen) * step
            pos[n][1] += (dy / dlen) * step

        temp *= 0.96

    return pos


def draw(graph_path: str, truth_path: str, result_path: str, out_path: str, max_outside: int = 12):
    gid, lbl, members, bot_to_group, recall, purity = pick_found_bot_group(truth_path, result_path)
    internal_edges, outside_edges, chosen_outside, total_outside = extract_subgraph(
        graph_path, members, max_outside=max_outside
    )

    all_nodes = sorted(members | chosen_outside)
    all_edges = internal_edges + outside_edges

    if HAS_NX:
        G = nx.Graph()
        G.add_nodes_from(all_nodes)
        G.add_edges_from(all_edges)
        pos = nx.spring_layout(G, seed=42, k=0.5 / math.sqrt(max(1, len(all_nodes))), iterations=80)
    else:
        pos = fallback_spring_layout(all_nodes, all_edges, members, seed=42)

    fig, ax = plt.subplots(figsize=(9, 7.5), dpi=150)
    ax.set_facecolor("#fafafa")

    # Draw outside bridge edges first (dashed gray).
    for u, v in outside_edges:
        x1, y1 = pos[u]
        x2, y2 = pos[v]
        ax.plot([x1, x2], [y1, y2], color="#888888", linewidth=0.9, linestyle="--", alpha=0.65, zorder=1)

    # Draw internal bot-to-bot edges (thin crimson).
    for u, v in internal_edges:
        x1, y1 = pos[u]
        x2, y2 = pos[v]
        ax.plot([x1, x2], [y1, y2], color="#c0392b", linewidth=0.6, alpha=0.28, zorder=2)

    # Nodes
    bx = [pos[n][0] for n in sorted(members)]
    by = [pos[n][1] for n in sorted(members)]
    ox = [pos[n][0] for n in sorted(chosen_outside)]
    oy = [pos[n][1] for n in sorted(chosen_outside)]

    ax.scatter(bx, by, s=110, c="#e74c3c", edgecolors="#7b1f16", linewidths=0.9,
               label=f"Bot group {gid} ({len(members)} accounts)", zorder=3)
    if ox:
        ax.scatter(ox, oy, s=90, c="#3498db", edgecolors="#1b4f72", linewidths=0.9, marker="s",
                   label=f"Sample outside neighbors ({len(chosen_outside)} of {total_outside})", zorder=4)

    # Label outside neighbors lightly for readability.
    for n in sorted(chosen_outside):
        x, y = pos[n]
        ax.text(x, y + 0.055, str(n), fontsize=6.5, color="#1b4f72", ha="center", va="bottom", zorder=5)

    ax.margins(0.14)
    n_pairs = len(members) * (len(members) - 1) // 2
    density = len(internal_edges) / max(1, n_pairs)
    ax.set_title(
        f"Detected Bot Group {gid} (label {lbl}) — {len(members)} bots, "
        f"{len(internal_edges)}/{n_pairs} internal edges (density {density:.2f})\n"
        f"Recall: {recall*100:.1f}%  |  Purity: {purity*100:.1f}%  |  "
        f"Layout: {'networkx' if HAS_NX else 'spring fallback'}",
        fontsize=11,
        fontweight="bold",
        pad=12,
    )
    ax.legend(loc="upper right", frameon=True, facecolor="white", framealpha=0.9, fontsize=8.5)
    ax.axis("off")
    plt.tight_layout()
    plt.savefig(out_path, dpi=150)
    plt.close(fig)

    print(
        f"Saved {out_path}: bot_group={gid} label={lbl} size={len(members)} "
        f"internal_edges={len(internal_edges)} density={density:.3f} "
        f"outside_shown={len(chosen_outside)}/{total_outside} "
        f"recall={recall:.2f} purity={purity:.2f}"
    )


def main():
    parser = argparse.ArgumentParser(description="Plot a detected bot group and a few outside neighbors.")
    parser.add_argument("graph", help="Edge list file")
    parser.add_argument("truth", help="Ground truth file")
    parser.add_argument("result", help="Detection result file")
    parser.add_argument("--out", default="bot_group.png", help="Output PNG path (default: bot_group.png)")
    parser.add_argument("--max-outside", type=int, default=12, help="Max outside neighbors to draw")
    args = parser.parse_args()

    draw(args.graph, args.truth, args.result, args.out, max_outside=args.max_outside)


if __name__ == "__main__":
    main()
