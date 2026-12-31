# Chess Shorts Studio

100% free, automated **Chess YouTube Shorts & Instagram Reels** generator — works both as a **local web app** (`run.bat`) and as a **2×/day hands-free GitHub Actions bot** (`autopost.yml`) that runs even when your PC is off.

## 1. Local Web App (Manual Editing Mode)
1. Drop any `.mp3`/`.wav` songs into `music/` (optional — built-in dark synth beat + chess SFX work automatically).
2. Double-click **`run.bat`** (auto-starts Cloudflare Tunnel + local app).
3. Open **http://127.0.0.1:8000**, paste a PGN, enter a song/theme, preview, and publish.

## 2. 5×/Day GitHub Actions Autopilot (Set Once, Runs Forever)
- **8:30 AM IST** (`03:00 UTC`): Sacrifices
- **11:30 AM IST** (`06:00 UTC`): Opening Traps
- **2:30 PM IST** (`09:00 UTC`): Endgames
- **6:00 PM IST** (`12:30 UTC`): Gambits
- **9:30 PM IST** (`16:00 UTC`): Mixed / Live Lichess Tactical Game
- Fits cleanly inside free quotas: YouTube (`5 × 1,650 = 8,250 / 10,000` units/day), Instagram (`5 / 25–50` posts/day), Gemini (`5` calls/day), and GitHub Actions (`~375 / 2,000` free min/month on private repos, unlimited on public).
- Uses your 18-game curated bank (`data/game_bank.json`) with zero repeats (`data/history.json`), then automatically fetches fresh live tactical games from the **Lichess free public API** forever.

### GitHub Secrets to Add (`Settings → Secrets and variables → Actions`)
- `GEMINI_API_KEY` (from Google AI Studio)
- `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN` (run `.\.venv\Scripts\python.exe get_yt_token.py` locally to print these 3 values)
- `IG_USER_ID` (`17841446112692185` or your numeric IG ID)
- `IG_ACCESS_TOKEN` (your long-lived Meta token)
- *(Optional)* `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` (for post notifications to your phone)

*Note: Instagram Reels upload uses Meta's direct resumable binary upload — no tunnel or public URL needed!*
