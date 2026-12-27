#!/usr/bin/env python3
"""XML-RPC client to report the largest detected groups."""

import argparse
import sys
import xmlrpc.client


def main():
    parser = argparse.ArgumentParser(description="Report largest detected groups via XML-RPC.")
    parser.add_argument("n", nargs="?", type=int, default=10, help="Number of top groups (default: 10)")
    parser.add_argument("--url", default="http://127.0.0.1:8000", help="Server URL")
    parser.add_argument("--repeat", type=int, default=1, help="Number of times to repeat query")
    args = parser.parse_args()

    proxy = xmlrpc.client.ServerProxy(args.url)

    for r in range(args.repeat):
        try:
            groups = proxy.largest_groups(args.n)
        except xmlrpc.client.Fault as err:
            print(f"[report ERROR] Fault {err.faultCode}: {err.faultString}", flush=True)
            sys.exit(2)
        except Exception as err:
            print(f"[report ERROR] {err}", flush=True)
            sys.exit(1)

        if args.repeat == 1 or r == 0 or r == args.repeat - 1:
            print(f"[report r={r+1}] Top {len(groups)} groups:", flush=True)
            for idx, entry in enumerate(groups, start=1):
                print(f"  {idx:2d}. group={entry['group']} size={entry['size']}", flush=True)


if __name__ == "__main__":
    main()
