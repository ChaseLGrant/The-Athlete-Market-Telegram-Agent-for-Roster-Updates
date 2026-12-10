# Running everything from GitHub

| Piece | Where it runs | Cost |
|---|---|---|
| Code + history | GitHub repo | free |
| Nightly research (all sports) | GitHub Actions (`.github/workflows/daily.yml`) |
| Daily posts (one per sport) | GitHub Actions (`.github/workflows/publish.yml`, "Daily posts"), started at 6 AM Pacific by Supabase (`db/cron_daily_posts.sql`) | free (private repos get 2,000 min/month; one run takes about 5–40 min) |
| Database | Supabase | free tier |
| Admin dashboard (approve / edit) | Render (`render.yaml`), or run it on your laptop | free tier (it sleeps when idle; the first visit takes about 30 seconds) |
| Review from your phone (optional) | a private chat with your bot: Approve / Reject buttons | free |
| Tests on every push | GitHub Actions (`.github/workflows/tests.yml`) | free |

## Steps

1. **Supabase:** create a project, then SQL Editor → paste `db/schema.sql` → Run. Copy the connection string (URI, Session pooler).
2. **Secrets:** GitHub repo → Settings → Secrets and variables → Actions.
   * **Secrets:** `DATABASE_URL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BASEBALL_CHANNEL_ID` (and `ANTHROPIC_API_KEY` only if you turn on the LLM)
   * **Variables:** `TELEGRAM_JOIN_LINKS` = `baseball=https://t.me/yourchannel`. Leave `DRY_RUN` unset for now.
3. **Check Telegram (optional):** Actions tab → "Daily roster intel" → Run workflow → job `check-telegram`, sport `baseball`. It sends nothing; it confirms the token works, the channel exists and the bot is an admin there.
4. **First run:** Actions tab → "Daily roster intel" → Run workflow → `research`. When it finishes, the opportunities are in your Supabase database.
5. **Dashboard:** render.com → New → Blueprint → pick this repo. Fill in `DATABASE_URL`, `ADMIN_PASSWORD` and the Telegram values. Open the URL Render gives you, then review and approve.
6. **Go live:** add the repository **variable** `DRY_RUN` = `false`, and set `DRY_RUN=false` in Render too. From then on, every morning the workflow posts the best approved item for each sport (at most one per sport per day).

**Current setup:** the workflow is live by default and uses `AUTO_APPROVE=true`: items that pass the approval rules
(disclaimer and wording checks, not LOW confidence) approve themselves, one per sport is posted each morning and the
rest wait in the queue. To post right away: Actions → "Daily posts" → Run workflow (it still posts at most one per
sport per day). To pause posting, add the repository variable `DRY_RUN` = `true`. To approve by hand again,
add `AUTO_APPROVE` = `false`.

## Review from Telegram instead of the dashboard (optional)

New items can come to a private chat with your bot, each with **✅ Approve** and **❌ Reject** buttons.
Approving there follows the same rules as the dashboard (guardrails; LOW confidence still needs the
dashboard), and approved items go out in their sport's normal daily slot.

1. In Telegram, open your bot and press **Start**. It replies with your chat id. (Or run
   `python -m app.cli telegram-whoami` on your computer.)
2. Add the GitHub **secret** `TELEGRAM_ADMIN_CHAT_ID` = that number (and the same value in Render).
3. That's it. After each research run the new items arrive in the chat. Button presses are collected
   right before the morning post.
4. *Instant buttons (optional, needs the Render dashboard):* in Render set `PUBLIC_BASE_URL` to your
   dashboard's `https://…onrender.com` address (`TELEGRAM_WEBHOOK_SECRET` is generated for you), then
   in the Render **Shell** tab run `python -m app.cli telegram-webhook --set`. Also add the repository
   **variable** `TELEGRAM_USE_WEBHOOK` = `true` so the workflow stops polling.

## Turning on another sport

Every sport is built, but only **baseball** has been checked against real live pages. The others
research and show up for review, but they won't post live until they're verified:

1. Actions → "Verify a sport" → Run workflow → pick the sport, e.g. `softball`.
   It reads the real pages of the schools in `config/programs/softball.csv`, writes nothing and posts
   nothing, and prints what it understood for each school with a verdict: **PASS**, **CHECK** or **FAIL**.
2. The pages it read are saved to the branch `captured/softball` in this repo, where Claude Code can read them.
3. If it says PASS, send the zip and the log to Claude Code and ask it to add them as test fixtures and
   mark the sport live-verified. If it says CHECK/FAIL, send the same; the log says what didn't match.
4. Create the sport's Telegram channel, add the bot as admin, and add the secret
   (`TELEGRAM_SOFTBALL_CHANNEL_ID`, `TELEGRAM_MBB_CHANNEL_ID`, `TELEGRAM_WBB_CHANNEL_ID`,
   `TELEGRAM_MSOC_CHANNEL_ID`, `TELEGRAM_WSOC_CHANNEL_ID`, `TELEGRAM_WVB_CHANNEL_ID`, `TELEGRAM_MVB_CHANNEL_ID` or `TELEGRAM_FOOTBALL_CHANNEL_ID`).
   The women's feeds (WBB, WSOC, WVB) have no fallback to the shared men's Basketball/Soccer groups: each needs its
   own channel and secret, or it simply doesn't post. The bot is `@Tam_roster_bot`; give it only "Post Messages".
   Then run "Daily roster intel" → `check-telegram` for that sport.
   Phase 2 sports (2026-11-28), each with its OWN secret and no fallback:

   | Sport key | Secret |
   |---|---|
   | `mens_volleyball` | `TELEGRAM_MVB_CHANNEL_ID` |
   | `mens_lacrosse` | `TELEGRAM_MLAX_CHANNEL_ID` |
   | `womens_lacrosse` | `TELEGRAM_WLAX_CHANNEL_ID` |
   | `mens_ice_hockey` | `TELEGRAM_MHOCKEY_CHANNEL_ID` |
   | `womens_ice_hockey` | `TELEGRAM_WHOCKEY_CHANNEL_ID` |
   | `field_hockey` | `TELEGRAM_FHOCKEY_CHANNEL_ID` |
   | `mens_tennis` | `TELEGRAM_MTEN_CHANNEL_ID` |
   | `womens_tennis` | `TELEGRAM_WTEN_CHANNEL_ID` |

   Tennis and men's volleyball are also Insider Plus research-only sports (`RESEARCH_ONLY_SPORTS`); adding them to
   `ENABLED_SPORTS` is what lets them post to the free channel.
6. Switch it on: add the sport to the repository variable `ENABLED_SPORTS` (empty = the default list in the
   workflows), e.g. `baseball,softball,mens_basketball,mens_soccer,football,womens_basketball,womens_soccer,womens_volleyball`.
   Add the sport to the `TELEGRAM_JOIN_LINKS` variable too, e.g.
   `baseball=https://t.me/tam_baseball,softball=https://t.me/tam_softball`.
5. In `config/programs/<sport>.csv`, set `active` to `true` for the schools that passed.

### Where new schools come from (2026-11-28)
The NCAA member-directory API (web3.ncaa.org) denies our crawler ("Access Denied", robots.txt included), and we never
work around a block. The nightly "Daily roster intel" run now starts with a `directory` job: `refresh-directory`
reads NCAA.com's public school directory (www.ncaa.com/schools-index and /schools/<slug>, allowed by its robots.txt),
adds new schools to the `schools` table (up to 120 new school pages a night), and each sport's `discover` checks
known schools not yet checked for that sport. NCAA.com doesn't list which sports a school sponsors, so a school
without the sport fails its site check (404) and is stored inactive. The per-sport conference is unknown for teams
found this way (`sync-conferences` now changes nothing).

GitHub pauses scheduled workflows after 60 days without a commit to the repo. If the daily
posts stop, open Actions → "Daily roster intel" → **Enable workflow**.

## Which schools are watched

The agent finds schools itself from the NCAA's official member directory. Each school's athletics site is checked
first (same check as `verify`); only sites it can read correctly are added. Every night it checks up to 40 new
schools, then researches the 250 schools it looked at longest ago, so every school is refreshed every few days.
To check the whole directory at once, run the workflow with job **discover** (takes a few hours).
Each morning one qualifying opportunity per sport is picked at random and posted; the rest stay in the queue.
Repository variables to tune this: `PICK_MODE` (`random` or `best`), `RESEARCH_BATCH`, `RESEARCH_WORKERS`.

## 6 AM posts (Supabase starts the workflow)

GitHub's own schedule often starts hours late, so the Supabase database starts "Daily posts" at 5:55 AM Pacific
(backup 6:25). It needs one GitHub key stored in Supabase:

1. GitHub → your profile picture → Settings → Developer settings → Personal access tokens → **Fine-grained tokens**
   → Generate new token. Name: `tam-6am`. Expiration: 1 year. Repository access: **Only select repositories** →
   this repo. Permissions → Repository permissions → **Actions: Read and write**. Generate, copy it.
2. Supabase → your project → **Project Settings → Vault** (or Integrations → Vault) → Add new secret.
   Name: `github_dispatch_token`. Secret: paste the token. Save. (Don't paste it anywhere else.)
3. Done. To check a morning's run: Actions tab → "Daily posts" shows a run started by `workflow_dispatch` around 6 AM.
