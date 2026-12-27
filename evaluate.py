#!/usr/bin/env python3
"""Evaluate detected bot groups against ground truth.

Rules:
  - A detected group is a label with >= 10 accounts; every account in one is flagged.
  - A bot group counts as found if >= 80% of its members are in one detected group
    AND at least 50% of that detected group comes from this bot group.
  - Reports found/20 and the number of normal accounts flagged.
"""

import argparse
from collections import Counter, defaultdict


def load_truth(path: str):
    bot_to_group = {}
    group_to_bots = defaultdict(set)
    with open(path, "r", encoding="ascii") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            acct = int(parts[0])
            gid = int(parts[1])
            if gid >= 0:
                bot_to_group[acct] = gid
                group_to_bots[gid].add(acct)
    return bot_to_group, group_to_bots


def load_results(path: str):
    label_to_accounts = defaultdict(list)
    total_accounts = 0
    with open(path, "r", encoding="ascii") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            acct = int(parts[0])
            lbl = int(parts[1])
            label_to_accounts[lbl].append(acct)
            total_accounts += 1
    return label_to_accounts, total_accounts


def evaluate(truth_path: str, result_path: str, min_group_size: int = 10):
    bot_to_group, group_to_bots = load_truth(truth_path)
    label_to_accounts, total_accounts = load_results(result_path)

    detected_groups = {
        lbl: accts
        for lbl, accts in label_to_accounts.items()
        if len(accts) >= min_group_size
    }

    total_flagged = 0
    normal_flagged = 0
    bot_flagged = 0

    # For each detected group, count how many members belong to each true bot group.
    det_bot_counts = {}
    for lbl, accts in detected_groups.items():
        total_flagged += len(accts)
        counts = Counter()
        for a in accts:
            gid = bot_to_group.get(a)
            if gid is None:
                normal_flagged += 1
            else:
                bot_flagged += 1
                counts[gid] += 1
        det_bot_counts[lbl] = counts

    num_true_groups = len(group_to_bots)
    found_groups = []
    for gid in sorted(group_to_bots):
        b_size = len(group_to_bots[gid])
        matched = False
        best_recall = 0.0
        best_purity = 0.0
        best_lbl = None
        for lbl, counts in det_bot_counts.items():
            overlap = counts.get(gid, 0)
            if overlap == 0:
                continue
            d_size = len(detected_groups[lbl])
            recall = overlap / b_size
            purity = overlap / d_size
            if recall >= 0.80 and purity >= 0.50:
                matched = True
                if overlap > best_recall * b_size:
                    best_recall = recall
                    best_purity = purity
                    best_lbl = lbl
        if matched:
            found_groups.append((gid, best_lbl, best_recall, best_purity))

    return {
        "total_accounts": total_accounts,
        "total_bots": len(bot_to_group),
        "num_true_groups": num_true_groups,
        "detected_groups": len(detected_groups),
        "found": len(found_groups),
        "total_flagged": total_flagged,
        "bot_flagged": bot_flagged,
        "normal_flagged": normal_flagged,
        "found_details": found_groups,
    }


def main():
    parser = argparse.ArgumentParser(description="Evaluate bot group detection results.")
    parser.add_argument("truth", help="Ground truth file (account bot_group)")
    parser.add_argument("result", help="Detection result file (account group)")
    parser.add_argument("--min-size", type=int, default=10, help="Minimum detected group size (default: 10)")
    parser.add_argument("--csv-row", action="store_true", help="Print a single CSV line: found,total_groups,detected_groups,normal_flagged,bot_flagged,total_flagged")
    args = parser.parse_args()

    res = evaluate(args.truth, args.result, min_group_size=args.min_size)
    if args.csv_row:
        print(
            f"{res['found']},{res['num_true_groups']},{res['detected_groups']},"
            f"{res['normal_flagged']},{res['bot_flagged']},{res['total_flagged']}"
        )
    else:
        print(
            f"Found: {res['found']}/{res['num_true_groups']} | "
            f"Normal flagged: {res['normal_flagged']} | "
            f"Bots flagged: {res['bot_flagged']}/{res['total_bots']} | "
            f"Total flagged: {res['total_flagged']} | "
            f"Detected groups (>={args.min_size}): {res['detected_groups']}"
        )


if __name__ == "__main__":
    main()
