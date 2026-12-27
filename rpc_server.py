#!/usr/bin/env python3
"""Threaded XML-RPC server serving bot-detection group results.

Methods:
  check_account(account_id) -> {"account": int, "group": int, "group_size": int}
  largest_groups(n)         -> [{"group": int, "size": int}, ...]
"""

import argparse
from collections import Counter
from socketserver import ThreadingMixIn
import xmlrpc.client
from xmlrpc.server import SimpleXMLRPCRequestHandler, SimpleXMLRPCServer


class ThreadedXMLRPCServer(ThreadingMixIn, SimpleXMLRPCServer):
    daemon_threads = True
    allow_reuse_address = True


class QuietRequestHandler(SimpleXMLRPCRequestHandler):
    rpc_paths = ("/RPC2", "/")

    def log_message(self, format, *args):
        # Keep stdout clean during concurrent benchmarks/tests.
        pass


class BotResultService:
    def __init__(self, result_path: str):
        self.account_to_group = {}
        counts = Counter()

        with open(result_path, "r", encoding="ascii") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split()
                acct = int(parts[0])
                gid = int(parts[1])
                self.account_to_group[acct] = gid
                counts[gid] += 1

        self.group_sizes = dict(counts)
        self.sorted_groups = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        self.num_accounts = len(self.account_to_group)

    def check_account(self, account_id):
        if isinstance(account_id, bool) or not isinstance(account_id, int):
            raise xmlrpc.client.Fault(
                1, f"Invalid account id {account_id!r}: must be an integer."
            )
        if account_id not in self.account_to_group:
            raise xmlrpc.client.Fault(
                2,
                f"Account id {account_id} not found (loaded {self.num_accounts} accounts).",
            )
        gid = self.account_to_group[account_id]
        return {
            "account": account_id,
            "group": gid,
            "group_size": self.group_sizes[gid],
        }

    def largest_groups(self, n):
        if isinstance(n, bool) or not isinstance(n, int) or n <= 0:
            raise xmlrpc.client.Fault(
                3, f"Invalid count {n!r}: n must be a positive integer."
            )
        top = self.sorted_groups[: min(n, len(self.sorted_groups))]
        return [{"group": g, "size": s} for g, s in top]


def main():
    parser = argparse.ArgumentParser(description="Threaded XML-RPC server for bot detection results.")
    parser.add_argument("result_file", help="Path to result file (account group)")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")
    args = parser.parse_args()

    service = BotResultService(args.result_file)
    server = ThreadedXMLRPCServer(
        (args.host, args.port),
        requestHandler=QuietRequestHandler,
        allow_none=False,
    )
    server.register_instance(service)
    print(
        f"RPC server listening on http://{args.host}:{args.port} "
        f"({service.num_accounts} accounts, {len(service.group_sizes)} groups)",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down RPC server.", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
