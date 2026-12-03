# MSU Follow Tracker

Tracks new X follows by 17 MSU football accounts and alerts you when any appear.

- **3x/day:** @MSU_Football, @coachfitz51 (~7:23am, 1:23pm, 7:23pm ET)
- **1x/day:** the other 15 (~7:23am ET)
- Never reads more than the **newest 20 follows** per account.
- A list is read only when that account's following count went up.

## Cost (X API pay-per-use, $0.01 per account returned)
- First run: 17 count lookups + 17 × 20 follows = **~$3.57**, one time. This run saves the snapshots and sends no alerts.
- Ongoing: 21 count lookups/day ≈ **$6.40/mo**, plus about $0.01 per new follow (+2 extra read per change).
- Set a spending limit in the X Developer Console as a backstop.

## Setup (about 15 minutes)
1. **X API key:** go to console.x.com and create a project and app. Add credits (about $25 is plenty to start) and set a spending limit. Copy the app's **Bearer Token**.
   - Optional: register the developer account under a separate X account so it isn't tied to your main one.
2. **GitHub repo:** create a new **private** repo and upload every file in this folder, including the `.github/workflows` folder.
3. **Secret:** in the repo, go to Settings → Secrets and variables → Actions → New repository secret:
   - `X_BEARER_TOKEN` = your bearer token
   - (optional) `DISCORD_WEBHOOK_URL` if you also want alerts in a Discord channel
4. **First run:** go to the Actions tab → "Track follows" → Run workflow → tier `all`. This saves the 20-follow snapshots.
5. After that it runs on schedule.

## Web page
Turn on once: repo **Settings** → **Pages** → Source: **Deploy from a branch** → Branch: **main**, folder **/ (root)** → **Save**.
The page is then at `https://justinthind.github.io/msu-follow-tracker/`. It updates a few minutes after each run.
- **New follows:** every follow detected, newest first, filterable by coach and searchable.
- **Current 20:** each account's newest 20 follows as of its last read.
The page is public, like the repo.

## Refresh (current 20 with names)
Actions → Track follows → Run workflow → tier `refresh`. It re-reads the newest 20 for all 17 accounts (~$3.57), reports any new follows the normal way, and replaces each snapshot.

## Where results show up
- **GitHub issue** for each run that finds new follows. GitHub emails you by default.
- `data/new_follows.csv`: running log (time, coach, account followed, name, bio, location, follower count, link).
- `data/state.json`: the current 20-follow snapshot for each coach.
- `data/latest_20.md`: readable list of each account's newest 20.
- `index.html`: the web page (reads `data/feed.json` and `data/latest.json`).

## Editing accounts
Edit `accounts.json`: add or remove handles, and set `"tier": "high"` for 3x/day or `"daily"` for 1x/day. A new account gets a 20-follow snapshot on its first run (~$0.21).

## Order test (do this first, ~$0.21 per run)
`order_test.py` checks that the API lists follows newest-first, which this whole method depends on. Instructions are at the top of the file. You can run it from the Actions tab, or locally with Python 3.

## Mismatch flag
If an account's count goes up by more than the number of new follows found, the alert says `MISMATCH`. That means either unfollows happened at the same time, or the API isn't returning newest-first. Occasional mismatches are normal. Frequent ones mean the ordering assumption is failing.

## Known limits
- If a coach unfollows one account and follows another between checks, the count doesn't change and that follow is missed.
- If an account adds more than 18 follows between checks, only the newest 20 are checked. The alert flags this.
- GitHub can start scheduled runs 5–30 minutes late. Runs shift an hour later during daylight saving time.
- Private (protected) accounts can't be read. If a tracked account goes private, the run skips it and flags it instead of stopping.
