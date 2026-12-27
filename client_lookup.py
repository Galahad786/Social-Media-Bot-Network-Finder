#!/usr/bin/env python3
"""XML-RPC client to look up group info for one or more accounts."""

import argparse
import sys
import xmlrpc.client


def main():
    parser = argparse.ArgumentParser(description="Look up account group(s) via XML-RPC.")
    parser.add_argument("account_ids", nargs="+", help="One or more account IDs to look up")
    parser.add_argument("--url", default="http://127.0.0.1:8000", help="Server URL")
    parser.add_argument("--repeat", type=int, default=1, help="Number of times to repeat lookups")
    args = parser.parse_args()

    proxy = xmlrpc.client.ServerProxy(args.url)
    had_error = False

    for r in range(args.repeat):
        for raw_id in args.account_ids:
            try:
                acct_id = int(raw_id)
            except ValueError:
                acct_id = raw_id
            try:
                info = proxy.check_account(acct_id)
                if args.repeat == 1 or r == 0 or r == args.repeat - 1:
                    print(
                        f"[lookup r={r+1}] account={info['account']} "
                        f"group={info['group']} group_size={info['group_size']}",
                        flush=True,
                    )
            except xmlrpc.client.Fault as err:
                print(f"[lookup ERROR] id={raw_id!r} -> Fault {err.faultCode}: {err.faultString}", flush=True)
                had_error = True
            except Exception as err:
                print(f"[lookup ERROR] id={raw_id!r} -> {err}", flush=True)
                sys.exit(1)

    if had_error:
        sys.exit(2)


if __name__ == "__main__":
    main()
