#!/usr/bin/env python3
"""
MSU follow tracker.

Each run:
  1. Looks up following_count for every account in the requested tier (1 paid read per account).
  2. For an account seen for the first time: reads its newest 20 follows and saves them as the
     snapshot. No alerts on this first read.
  3. For an account whose following_count went UP by d: reads the newest min(20, d + 2) follows,
     reports any not already in the snapshot, and updates the snapshot (kept at 20).
  4. Accounts whose count did not go up are not read.

Reads are never more than 20 follows per account.

Usage:
  python tracker.py --tier all     # every account (daily run)
  python tracker.py --tier high    # only tier "high" accounts (extra runs)
  python tracker.py --tier all --dry-run   # show what would be read, no paid calls

Env:
  X_BEARER_TOKEN       required  (X API app bearer token)
  DISCORD_WEBHOOK_URL  optional  (posts new follows to a Discord channel)
"""
import argparse
import csv
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
ACCOUNTS_FILE = os.path.join(ROOT, "accounts.json")
STATE_FILE = os.path.join(ROOT, "data", "state.json")
LOG_FILE = os.path.join(ROOT, "data", "new_follows.csv")
SUMMARY_FILE = os.path.join(ROOT, "data", "last_run_summary.md")

API = "https://api.x.com/2"
MAX_READ = 20      # hard cap on follows read per account, per run
BUFFER = 2         # extra follows read beyond the count increase
USER_FIELDS = "username,name,description,location,public_metrics,verified"

LOG_HEADER = [
    "detected_at_utc", "coach_handle", "coach_label",
    "followed_handle", "followed_name", "followed_bio", "followed_location",
    "followed_followers", "followed_url", "note",
]


# ---------------------------------------------------------------- X API
def api_get(path, params, token, _retries=3):
    url = f"{API}{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 429 and _retries > 0:
            reset = int(e.headers.get("x-rate-limit-reset", time.time() + 60))
            wait = max(5, reset - int(time.time()) + 2)
            print(f"  rate limited; waiting {wait}s", file=sys.stderr)
            time.sleep(min(wait, 900))
            return api_get(path, params, token, _retries - 1)
        body = e.read().decode(errors="replace")
        raise RuntimeError(f"X API {e.code} on {path}: {body}") from None


def lookup_users(handles, token):
    """One call for up to 100 handles. Returns {handle_lower: user_obj}."""
    out = {}
    for i in range(0, len(handles), 100):
        chunk = handles[i:i + 100]
        data = api_get("/users/by", {"usernames": ",".join(chunk),
                                     "user.fields": "public_metrics,protected"}, token)
        for u in data.get("data", []):
            out[u["username"].lower()] = u
        for err in data.get("errors", []):
            print(f"  lookup error: {err.get('value')}: {err.get('detail')}", file=sys.stderr)
    return out


def newest_following(user_id, n, token):
    data = api_get(f"/users/{user_id}/following",
                   {"max_results": max(1, min(n, MAX_READ)), "user.fields": USER_FIELDS}, token)
    return data.get("data", [])


# ---------------------------------------------------------------- state / output
def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=2, sort_keys=True)


def append_log(rows):
    os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
    new_file = not os.path.exists(LOG_FILE)
    with open(LOG_FILE, "a", newline="") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(LOG_HEADER)
        w.writerows(rows)


def post_discord(text):
    url = os.environ.get("DISCORD_WEBHOOK_URL")
    if not url:
        return
    for i in range(0, len(text), 1900):  # Discord 2000-char limit
        req = urllib.request.Request(url, data=json.dumps({"content": text[i:i + 1900]}).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=15)
        except Exception as e:  # alerts should never break the run
            print(f"  discord post failed: {e}", file=sys.stderr)


# ---------------------------------------------------------------- main
def run(tier, dry_run=False, token=None):
    accounts = load_json(ACCOUNTS_FILE, {})["accounts"]
    if tier != "all":
        accounts = [a for a in accounts if a["tier"] == tier]
    state = load_json(STATE_FILE, {})
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M")

    if dry_run:
        print(f"[dry run] tier={tier}: {len(accounts)} count lookups "
              f"(${len(accounts) * 0.01:.2f}); new accounts get a 20-follow snapshot "
              f"(${MAX_READ * 0.01:.2f} each)")
        for a in accounts:
            s = state.get(a["handle"].lower())
            print(f"  @{a['handle']:<16} {'snapshot exists' if s else 'FIRST READ (20)'}")
        return []

    users = lookup_users([a["handle"] for a in accounts], token)
    alerts, log_rows, reads = [], [], 0

    for a in accounts:
        key = a["handle"].lower()
        u = users.get(key)
        if not u:
            print(f"@{a['handle']}: not found or suspended - skipped")
            alerts.append((a, [], "SKIPPED: account not found or suspended (handle changed?)"))
            continue
        if u.get("protected"):
            print(f"@{a['handle']}: account is private - skipped")
            alerts.append((a, [], "SKIPPED: account is private; its follows can't be read"))
            continue
        count = u["public_metrics"]["following_count"]
        s = state.get(key)
        try:
            reads += process_account(a, u, count, s, state, key, now, token, alerts, log_rows)
        except RuntimeError as e:
            print(f"@{a['handle']}: error - {e}", file=sys.stderr)
            alerts.append((a, [], f"SKIPPED: X API error this run ({str(e)[:120]})"))

    finish(state, log_rows, alerts, accounts, reads, now, tier)
    return alerts


def process_account(a, u, count, s, state, key, now, token, alerts, log_rows):
    """Returns the number of follows read (for the cost estimate)."""
    reads = 0
    if s is None:  # first read -> snapshot only
        follows = newest_following(u["id"], MAX_READ, token)
        reads += len(follows)
        state[key] = {"id": u["id"], "following_count": count,
                      "snapshot": [f["id"] for f in follows], "snapshot_at": now}
        print(f"@{a['handle']}: snapshot saved ({len(follows)} follows)")
        return reads

    delta = count - s["following_count"]
    if delta <= 0:
        s["following_count"] = count  # track unfollows so the next increase is measured right
        print(f"@{a['handle']}: no increase ({delta:+d})")
        return reads

    n = min(MAX_READ, delta + BUFFER)
    follows = newest_following(u["id"], n, token)
    reads += len(follows)
    known = set(s["snapshot"])
    new = [f for f in follows if f["id"] not in known]
    notes = []
    if delta > MAX_READ - BUFFER:
        notes.append(f"count +{delta}; only newest {MAX_READ} checked")
    if len(new) < min(delta, MAX_READ):
        # Count rose more than the new follows found in the newest reads: either unfollows
        # happened alongside, or the API did not return follows newest-first. Flag it.
        notes.append(f"MISMATCH: count +{delta} but {len(new)} new found in newest {len(follows)}")
    note = "; ".join(notes)

    for f in new:
        pm = f.get("public_metrics", {})
        log_rows.append([now, a["handle"], a["label"], f["username"], f.get("name", ""),
                         (f.get("description") or "").replace("\n", " "),
                         f.get("location", ""), pm.get("followers_count", ""),
                         f"https://x.com/{f['username']}", note])
    if not new and note:
        log_rows.append([now, a["handle"], a["label"], "", "", "", "", "", "", note])
    if new or note:
        alerts.append((a, new, note))

    # snapshot = newest reads first, then older snapshot entries, trimmed to 20
    merged = [f["id"] for f in follows] + [i for i in s["snapshot"] if i not in {f["id"] for f in follows}]
    s.update(following_count=count, snapshot=merged[:MAX_READ], snapshot_at=now)
    print(f"@{a['handle']}: count +{delta}, read {len(follows)}, {len(new)} new")
    return reads


def finish(state, log_rows, alerts, accounts, reads, now, tier):
    save_json(STATE_FILE, state)
    if log_rows:
        append_log(log_rows)

    cost = len(accounts) * 0.01 + reads * 0.01
    lines = [f"**MSU follow tracker** - {now} UTC - tier `{tier}` - est. cost ${cost:.2f}"]
    for a, new, note in alerts:
        lines.append(f"\n**@{a['handle']}** ({a['label']}) followed {len(new)}"
                     + (f" - _{note}_" if note else "") + (":" if new else ""))
        for f in new:
            loc = f" - {f['location']}" if f.get("location") else ""
            lines.append(f"- [@{f['username']}](https://x.com/{f['username']}) {f.get('name', '')}{loc}")
    summary = "\n".join(lines)
    with open(SUMMARY_FILE, "w") as f:
        f.write(summary + "\n")
    print("\n" + summary)
    if alerts:
        post_discord(summary)
    return alerts


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--tier", choices=["all", "high", "daily"], default="all")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    tok = os.environ.get("X_BEARER_TOKEN")
    if not tok and not args.dry_run:
        sys.exit("X_BEARER_TOKEN is not set")
    found = run(args.tier, args.dry_run, tok)
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a") as f:
            f.write(f"new_follows={sum(len(n) for _, n, _ in found)}\n")
            f.write(f"alert={'1' if found else '0'}\n")
