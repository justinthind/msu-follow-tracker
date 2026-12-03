#!/usr/bin/env python3
"""
One-off check that the X API returns a following list newest-first.

1. From an X account you control, follow 3 accounts, one at a time, and note the order.
2. Wait a few minutes, then run:
       X_BEARER_TOKEN=... python order_test.py YOUR_TEST_HANDLE
3. The 3 accounts should be at positions 1-3, with the last one you followed at #1.
   Run it again ~24 hours later to confirm nothing shifted.

Cost: $0.01 (lookup) + $0.01 x 20 (follows) = about $0.21 per run.
"""
import os
import sys

from tracker import lookup_users, newest_following

if len(sys.argv) != 2:
    sys.exit("usage: python order_test.py HANDLE")
token = os.environ.get("X_BEARER_TOKEN") or sys.exit("X_BEARER_TOKEN is not set")
handle = sys.argv[1].lstrip("@")
u = lookup_users([handle], token).get(handle.lower()) or sys.exit(f"@{handle} not found")
print(f"@{u['username']} follows {u['public_metrics']['following_count']} accounts. Newest 20 per API:")
for i, f in enumerate(newest_following(u["id"], 20, token), 1):
    print(f"  {i:>2}. @{f['username']}  ({f.get('name', '')})")
