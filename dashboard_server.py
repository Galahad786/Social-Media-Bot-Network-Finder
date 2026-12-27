#!/usr/bin/env python3
"""Zero-dependency HTTP server powering the Social Media Bot Network Finder dashboard.

Serves the interactive frontend from ./frontend and exposes JSON APIs over
the project's CSV benchmarks, detection result files, ground-truth labels,
graph adjacency lists, and live OpenMP detector runs.

Usage:
    python dashboard_server.py --port 8080
"""

import argparse
from collections import Counter, defaultdict
import csv
from functools import lru_cache
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import parse_qs, urlparse
import webbrowser

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
RESULTS_DIR = ROOT / "results"
FRONTEND_DIR = ROOT / "frontend"

# Simple in-memory caches keyed by (path_str, mtime_ns) so large files stay snappy.
_RESULT_CACHE = {}
_TRUTH_CACHE = {}
_GRAPH_CACHE = {}


def _read_csv(path: Path):
    if not path.is_file():
        return []
    rows = []
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            parsed = {}
            for k, v in row.items():
                if v is None or v == "":
                    parsed[k] = None
                    continue
                try:
                    parsed[k] = int(v) if re.fullmatch(r"-?\d+", v.strip()) else float(v)
                except ValueError:
                    parsed[k] = v
            rows.append(parsed)
    return rows


def _read_system_info():
    path = RESULTS_DIR / "system_info.txt"
    info = {}
    if not path.is_file():
        return info
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            info[k.strip()] = v.strip()
    return info


def _load_result(path: Path):
    stat = path.stat()
    key = (str(path), stat.st_mtime_ns)
    if key in _RESULT_CACHE:
        return _RESULT_CACHE[key]

    acct_to_group = {}
    group_to_accts = defaultdict(list)
    with path.open("r", encoding="ascii", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            try:
                acct = int(parts[0])
                lbl = int(parts[1])
            except ValueError:
                continue
            acct_to_group[acct] = lbl
            group_to_accts[lbl].append(acct)

    sorted_groups = sorted(
        ((lbl, accts) for lbl, accts in group_to_accts.items()),
        key=lambda item: (-len(item[1]), item[0]),
    )
    data = {
        "acct_to_group": acct_to_group,
        "group_to_accts": dict(group_to_accts),
        "sorted_groups": sorted_groups,
        "num_accounts": len(acct_to_group),
        "num_groups": len(group_to_accts),
    }
    _RESULT_CACHE.clear()
    _RESULT_CACHE[key] = data
    return data


def _load_truth(path: Path):
    stat = path.stat()
    key = (str(path), stat.st_mtime_ns)
    if key in _TRUTH_CACHE:
        return _TRUTH_CACHE[key]

    bot_to_group = {}
    group_to_bots = defaultdict(set)
    with path.open("r", encoding="ascii", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            try:
                acct = int(parts[0])
                gid = int(parts[1])
            except ValueError:
                continue
            if gid >= 0:
                bot_to_group[acct] = gid
                group_to_bots[gid].add(acct)

    data = {
        "bot_to_group": bot_to_group,
        "group_to_bots": dict(group_to_bots),
        "total_bots": len(bot_to_group),
        "num_true_groups": len(group_to_bots),
    }
    _TRUTH_CACHE.clear()
    _TRUTH_CACHE[key] = data
    return data


def _load_graph(path: Path):
    stat = path.stat()
    key = (str(path), stat.st_mtime_ns)
    if key in _GRAPH_CACHE:
        return _GRAPH_CACHE[key]

    # Guard against accidentally loading massive graph files into Python memory.
    if stat.st_size > 25 * 1024 * 1024:
        return None

    adj = defaultdict(list)
    edge_count = 0
    with path.open("r", encoding="ascii", errors="replace") as f:
        first = True
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            u, v = int(parts[0]), int(parts[1])
            if first:
                # Header line is "N M" where N is vertex count and M is edge count.
                first = False
                if len(parts) == 2 and u > 0 and v >= u:
                    continue
            adj[u].append(v)
            adj[v].append(u)
            edge_count += 1

    data = {"adj": dict(adj), "edge_count": edge_count}
    _GRAPH_CACHE[key] = data
    return data


def _infer_n_from_name(name: str, num_accounts: int = None):
    m = re.search(r"(\d{4,7})", name)
    if m:
        val = int(m.group(1))
        if val in (10000, 100000, 500000):
            return val
    if num_accounts in (10000, 100000, 500000):
        return num_accounts
    return num_accounts


def _list_result_files():
    items = []
    if not RESULTS_DIR.is_dir():
        return items
    for p in sorted(RESULTS_DIR.glob("*.txt")):
        if p.name in ("system_info.txt",):
            continue
        # Quick heuristic: valid result files have "<int> <int>" on first non-comment line.
        try:
            with p.open("r", encoding="ascii", errors="replace") as f:
                first = ""
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        first = line
                        break
            parts = first.split()
            if len(parts) != 2:
                continue
            int(parts[0])
            int(parts[1])
        except (OSError, ValueError):
            continue

        n = _infer_n_from_name(p.name)
        has_truth = n is not None and (DATA_DIR / f"truth_{n}.txt").is_file()
        has_graph = (
            n is not None
            and (DATA_DIR / f"graph_{n}.txt").is_file()
            and (DATA_DIR / f"graph_{n}.txt").stat().st_size <= 25 * 1024 * 1024
        )
        items.append(
            {
                "name": p.name,
                "size_bytes": p.stat().st_size,
                "inferred_n": n,
                "has_truth": has_truth,
                "has_graph": has_graph,
            }
        )
    # Prefer canonical result_* files first.
    items.sort(key=lambda x: (0 if x["name"].startswith("result_") else 1, x["name"]))
    return items


def _safe_result_path(name: str):
    if not name or "/" in name or "\\" in name or ".." in name:
        return None
    p = (RESULTS_DIR / name).resolve()
    try:
        p.relative_to(RESULTS_DIR.resolve())
    except ValueError:
        return None
    return p if p.is_file() else None


def _available_datasets():
    sets = []
    if not DATA_DIR.is_dir():
        return sets
    for p in sorted(DATA_DIR.glob("graph_*.txt")):
        m = re.fullmatch(r"graph_(\d+)\.txt", p.name)
        if not m:
            continue
        n = int(m.group(1))
        sets.append(
            {
                "n": n,
                "graph_file": p.name,
                "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
                "has_truth": (DATA_DIR / f"truth_{n}.txt").is_file(),
                "interactive_subgraph": p.stat().st_size <= 25 * 1024 * 1024,
            }
        )
    sets.sort(key=lambda x: x["n"])
    return sets


def _find_omp_binary():
    for candidate in ("bots_omp.exe", "bots_omp"):
        p = ROOT / candidate
        if p.is_file():
            return p
    return None


def _build_groups_payload(result_name: str, min_size: int = 10, limit: int = 100):
    res_path = _safe_result_path(result_name)
    if res_path is None:
        return None, f"Result file not found: {result_name}"

    res = _load_result(res_path)
    n = _infer_n_from_name(res_path.name, res["num_accounts"])
    truth_path = DATA_DIR / f"truth_{n}.txt" if n else None
    truth = _load_truth(truth_path) if truth_path and truth_path.is_file() else None
    graph_path = DATA_DIR / f"graph_{n}.txt" if n else None
    has_graph = bool(
        graph_path and graph_path.is_file() and graph_path.stat().st_size <= 25 * 1024 * 1024
    )

    # Size distribution buckets across ALL groups.
    buckets = Counter()
    for _, accts in res["sorted_groups"]:
        sz = len(accts)
        if sz == 1:
            buckets["1 (isolated)"] += 1
        elif sz <= 4:
            buckets["2–4"] += 1
        elif sz <= 9:
            buckets["5–9"] += 1
        elif sz <= 24:
            buckets["10–24"] += 1
        elif sz <= 49:
            buckets["25–49"] += 1
        elif sz <= 99:
            buckets["50–99"] += 1
        else:
            buckets["100+"] += 1

    bucket_order = ["1 (isolated)", "2–4", "5–9", "10–24", "25–49", "50–99", "100+"]
    size_histogram = [{"bucket": b, "count": buckets.get(b, 0)} for b in bucket_order]

    detected_all = [(lbl, accts) for lbl, accts in res["sorted_groups"] if len(accts) >= min_size]
    total_flagged = sum(len(accts) for _, accts in detected_all)
    bot_flagged = 0
    normal_flagged = 0
    found_true_ids = set()

    groups_out = []
    for lbl, accts in detected_all:
        sz = len(accts)
        entry = {
            "label": lbl,
            "size": sz,
            "sample_accounts": sorted(accts)[:6],
            "bots": None,
            "normal": None,
            "purity": None,
            "recall": None,
            "truth_group": None,
            "matched_found": False,
        }
        if truth is not None:
            counts = Counter()
            b_count = 0
            n_count = 0
            for a in accts:
                gid = truth["bot_to_group"].get(a)
                if gid is None:
                    n_count += 1
                else:
                    b_count += 1
                    counts[gid] += 1
            bot_flagged += b_count
            normal_flagged += n_count
            entry["bots"] = b_count
            entry["normal"] = n_count
            if counts:
                best_gid, overlap = counts.most_common(1)[0]
                true_sz = len(truth["group_to_bots"][best_gid])
                purity = overlap / sz
                recall = overlap / true_sz
                entry["truth_group"] = best_gid
                entry["purity"] = round(purity, 4)
                entry["recall"] = round(recall, 4)
                if recall >= 0.80 and purity >= 0.50:
                    entry["matched_found"] = True
                    found_true_ids.add(best_gid)
            else:
                entry["purity"] = 0.0
                entry["recall"] = 0.0
        groups_out.append(entry)

    # Also return any small groups if caller asks for min_size=1.
    summary = {
        "result_file": res_path.name,
        "inferred_n": n,
        "num_accounts": res["num_accounts"],
        "num_groups_total": res["num_groups"],
        "min_size": min_size,
        "detected_groups": len(detected_all),
        "total_flagged": total_flagged,
        "bot_flagged": bot_flagged if truth else None,
        "normal_flagged": normal_flagged if truth else None,
        "total_bots": truth["total_bots"] if truth else None,
        "num_true_groups": truth["num_true_groups"] if truth else None,
        "found_groups": len(found_true_ids) if truth else None,
        "has_truth": truth is not None,
        "has_graph": has_graph,
    }

    return {
        "summary": summary,
        "size_histogram": size_histogram,
        "groups": groups_out[:limit],
    }, None


def _build_subgraph_payload(result_name: str, group_label: int, max_outside: int = 16):
    res_path = _safe_result_path(result_name)
    if res_path is None:
        return None, f"Result file not found: {result_name}"

    res = _load_result(res_path)
    members = res["group_to_accts"].get(group_label)
    if not members:
        return None, f"Group {group_label} not found in {result_name}."

    n = _infer_n_from_name(res_path.name, res["num_accounts"])
    graph_path = DATA_DIR / f"graph_{n}.txt" if n else None
    if not graph_path or not graph_path.is_file():
        return None, f"Graph file data/graph_{n}.txt not available locally. Generate it with: python generate.py {n} --seed 42"

    graph = _load_graph(graph_path)
    if graph is None:
        return None, f"Graph file data/graph_{n}.txt is too large for interactive in-browser loading (>25 MB)."

    truth_path = DATA_DIR / f"truth_{n}.txt" if n else None
    truth = _load_truth(truth_path) if truth_path and truth_path.is_file() else None
    adj = graph["adj"]

    member_set = set(members)
    # Cap visualization size cleanly if a giant group is selected (e.g. >140 nodes).
    truncated = False
    if len(members) > 140:
        truncated = True
        members_shown = sorted(members, key=lambda u: (-len(adj.get(u, ())), u))[:140]
        shown_set = set(members_shown)
    else:
        members_shown = sorted(members)
        shown_set = member_set

    internal_edges = []
    seen_edges = set()
    outside_counter = Counter()

    for u in shown_set:
        for v in adj.get(u, ()):
            if v in shown_set:
                e = (u, v) if u < v else (v, u)
                if e not in seen_edges:
                    seen_edges.add(e)
                    internal_edges.append({"source": e[0], "target": e[1], "kind": "internal"})
            elif v not in member_set:
                outside_counter[v] += 1

    outside_nodes = [u for u, _ in outside_counter.most_common(max_outside)]
    outside_set = set(outside_nodes)
    external_edges = []
    for u in shown_set:
        for v in adj.get(u, ()):
            if v in outside_set:
                external_edges.append({"source": u, "target": v, "kind": "external"})

    nodes = []
    bot_count = 0
    normal_count = 0
    for u in members_shown:
        gid = truth["bot_to_group"].get(u) if truth else None
        is_bot = gid is not None
        if truth:
            if is_bot:
                bot_count += 1
            else:
                normal_count += 1
        nodes.append(
            {
                "id": u,
                "role": "bot" if is_bot else ("normal_flagged" if truth else "member"),
                "truth_group": gid,
                "degree": len(adj.get(u, ())),
                "internal_degree": sum(1 for v in adj.get(u, ()) if v in shown_set),
                "group": group_label,
            }
        )
    for u in outside_nodes:
        gid = truth["bot_to_group"].get(u) if truth else None
        nodes.append(
            {
                "id": u,
                "role": "outside_bot" if gid is not None else "outside",
                "truth_group": gid,
                "degree": len(adj.get(u, ())),
                "internal_degree": outside_counter[u],
                "group": res["acct_to_group"].get(u),
            }
        )

    m_len = len(members_shown)
    max_possible = m_len * (m_len - 1) / 2 if m_len > 1 else 1
    density = len(internal_edges) / max_possible if m_len > 1 else 0.0

    return {
        "group_label": group_label,
        "total_size": len(members),
        "shown_size": m_len,
        "truncated": truncated,
        "internal_edge_count": len(internal_edges),
        "external_edge_count": len(external_edges),
        "outside_total": len(outside_counter),
        "outside_shown": len(outside_nodes),
        "density": round(density, 4),
        "bots_shown": bot_count if truth else None,
        "normal_shown": normal_count if truth else None,
        "nodes": nodes,
        "edges": internal_edges + external_edges,
    }, None


def _build_account_payload(result_name: str, account_id: int):
    res_path = _safe_result_path(result_name)
    if res_path is None:
        return None, f"Result file not found: {result_name}"

    res = _load_result(res_path)
    if account_id not in res["acct_to_group"]:
        return None, f"Account ID {account_id} not found (loaded {res['num_accounts']} accounts)."

    lbl = res["acct_to_group"][account_id]
    members = res["group_to_accts"][lbl]
    n = _infer_n_from_name(res_path.name, res["num_accounts"])
    truth_path = DATA_DIR / f"truth_{n}.txt" if n else None
    truth = _load_truth(truth_path) if truth_path and truth_path.is_file() else None
    graph_path = DATA_DIR / f"graph_{n}.txt" if n else None
    graph = _load_graph(graph_path) if graph_path and graph_path.is_file() else None

    truth_gid = truth["bot_to_group"].get(account_id) if truth else None
    neighbors = []
    if graph is not None:
        member_set = set(members)
        for v in sorted(graph["adj"].get(account_id, ()))[:24]:
            neighbors.append(
                {
                    "id": v,
                    "same_group": v in member_set,
                    "group": res["acct_to_group"].get(v),
                    "is_bot": (v in truth["bot_to_group"]) if truth else None,
                }
            )

    return {
        "account": account_id,
        "group": lbl,
        "group_size": len(members),
        "flagged": len(members) >= 10,
        "is_true_bot": (truth_gid is not None) if truth else None,
        "truth_group": truth_gid,
        "degree": len(graph["adj"].get(account_id, ())) if graph is not None else None,
        "neighbors_sample": neighbors,
        "peers_sample": [m for m in sorted(members) if m != account_id][:12],
    }, None


class DashboardHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(FRONTEND_DIR), **kwargs)

    def log_message(self, format, *args):
        # Quiet request logs to keep terminal readable.
        pass

    def _send_json(self, payload, status=200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/api/overview":
            results = _list_result_files()
            datasets = _available_datasets()
            default_result = results[0]["name"] if results else None
            payload = {
                "results": results,
                "default_result": default_result,
                "datasets": datasets,
                "system_info": _read_system_info(),
                "has_omp_binary": _find_omp_binary() is not None,
                "static_plots": [
                    name
                    for name in ("bot_group.png", "results/run_bot_group.png")
                    if (ROOT / name).is_file()
                ],
                "k_sweep": _read_csv(RESULTS_DIR / "k_sweep.csv"),
                "timings_omp": _read_csv(RESULTS_DIR / "timings_omp.csv"),
                "timings_mpi": _read_csv(RESULTS_DIR / "timings_mpi.csv"),
            }
            return self._send_json(payload)

        if path == "/api/groups":
            result_name = qs.get("result", [""])[0]
            try:
                min_size = max(1, int(qs.get("min_size", ["10"])[0]))
                limit = max(1, min(500, int(qs.get("limit", ["100"])[0])))
            except ValueError:
                return self._send_json({"error": "Invalid min_size or limit parameter."}, 400)
            data, err = _build_groups_payload(result_name, min_size=min_size, limit=limit)
            if err:
                return self._send_json({"error": err}, 404)
            return self._send_json(data)

        if path == "/api/subgraph":
            result_name = qs.get("result", [""])[0]
            try:
                group_label = int(qs.get("group", [""])[0])
                max_outside = max(0, min(40, int(qs.get("max_outside", ["16"])[0])))
            except ValueError:
                return self._send_json({"error": "Invalid group or max_outside parameter."}, 400)
            data, err = _build_subgraph_payload(result_name, group_label, max_outside=max_outside)
            if err:
                return self._send_json({"error": err}, 404)
            return self._send_json(data)

        if path == "/api/account":
            result_name = qs.get("result", [""])[0]
            try:
                acct_id = int(qs.get("id", [""])[0])
            except ValueError:
                return self._send_json({"error": "Account ID must be an integer."}, 400)
            data, err = _build_account_payload(result_name, acct_id)
            if err:
                return self._send_json({"error": err}, 404)
            return self._send_json(data)

        if path == "/api/static-plot":
            allowed = {
                "bot_group.png": ROOT / "bot_group.png",
                "run_bot_group.png": RESULTS_DIR / "run_bot_group.png",
            }
            name = qs.get("name", ["bot_group.png"])[0]
            p = allowed.get(os.path.basename(name))
            if p is None or not p.is_file():
                return self._send_json({"error": "Plot not found."}, 404)
            raw = p.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(str(p))[0] or "image/png")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        return super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/api/run":
            return self._send_json({"error": "Not found."}, 404)

        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, json.JSONDecodeError):
            return self._send_json({"error": "Invalid JSON payload."}, 400)

        omp_bin = _find_omp_binary()
        if omp_bin is None:
            return self._send_json({"error": "OpenMP binary (bots_omp.exe) not found."}, 404)

        try:
            n = int(body.get("n", 10000))
            k = int(body.get("k", 10))
            threads = int(body.get("threads", 4))
        except (TypeError, ValueError):
            return self._send_json({"error": "n, k, and threads must be integers."}, 400)

        if not (1 <= k <= 100):
            return self._send_json({"error": "k must be between 1 and 100."}, 400)
        if not (1 <= threads <= 16):
            return self._send_json({"error": "threads must be between 1 and 16."}, 400)

        graph_path = DATA_DIR / f"graph_{n}.txt"
        if not graph_path.is_file():
            return self._send_json({"error": f"Dataset data/graph_{n}.txt not found."}, 404)

        out_name = f"live_{n}_k{k}_t{threads}.txt"
        out_path = RESULTS_DIR / out_name
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)

        t0 = time.perf_counter()
        proc = subprocess.run(
            [str(omp_bin), str(graph_path), str(k), str(threads), str(out_path)],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=60,
        )
        wall_s = time.perf_counter() - t0
        if proc.returncode != 0:
            return self._send_json(
                {"error": f"bots_omp failed (code {proc.returncode}): {proc.stderr.strip()}"},
                500,
            )

        stdout = proc.stdout
        metrics = {"wall_s": round(wall_s, 4), "raw_log": stdout.strip()}
        for pat, field, cast in [
            (r"strong_edges=(\d+)", "strong_edges", int),
            (r"M=(\d+)", "edges", int),
            (r"N=(\d+)", "vertices", int),
            (r"Step 1:\s*([\d.]+)", "step1_s", float),
            (r"Step 2:\s*([\d.]+)", "step2_s", float),
            (r"Total:\s*([\d.]+)", "total_s", float),
            (r"Rounds:\s*(\d+)", "rounds", int),
        ]:
            m = re.search(pat, stdout)
            if m:
                metrics[field] = cast(m.group(1))

        groups_data, _ = _build_groups_payload(out_name, min_size=10, limit=50)
        return self._send_json(
            {
                "result_file": out_name,
                "metrics": metrics,
                "summary": groups_data["summary"] if groups_data else None,
            }
        )


def main():
    parser = argparse.ArgumentParser(description="Interactive visualization dashboard server.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="Bind port (default: 8080)")
    parser.add_argument("--open", action="store_true", help="Open dashboard in the default browser")
    args = parser.parse_args()

    if not FRONTEND_DIR.is_dir():
        raise SystemExit(f"Frontend directory missing: {FRONTEND_DIR}")

    server = ThreadingHTTPServer((args.host, args.port), DashboardHandler)
    url = f"http://{args.host}:{args.port}"
    print(f"Bot Network Dashboard running at {url}", flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down dashboard server.", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
