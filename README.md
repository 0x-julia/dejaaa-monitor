# deJAAA Multichain Monitor

On-demand capital markets intelligence for the deJAAA token (DeFi Janus Henderson Anemoy AAA CLO Fund) — tracking wallet-level holder behaviour across Ethereum, Arbitrum, Avalanche, Solana, and Stellar via Telegram.

---

## What This Is

deJAAA is a tokenised AAA CLO fund distributed across multiple blockchains via Centrifuge. This tool tracks who holds it, how much, how long they've held it, and how behaviour is changing over time — delivering the output as a plain-language Telegram report on demand.

Built for capital markets intelligence: understanding fund adoption, monitoring concentration risk, and tracking the entry and exit of institutional wallets.

---

## What It Does

On each run the tool:

- Fetches the current deJAAA holder list across Ethereum, Arbitrum, Avalanche, Solana, and Stellar
- Prices each position using the live NAV pulled directly from Centrifuge's GraphQL API (CoinGecko fallback if unavailable)
- Compares the current snapshot against the previous run to detect behavioural changes
- Classifies each wallet by position size: Whale (>$1M) · Large ($100K–$1M) · Mid ($10K–$100K) · Small ($1K–$10K) · Retail (<$1K)
- Records the entry date and holding duration for each wallet
- Calculates holder concentration (top 1 / 5 / 10 wallet % of tracked supply)
- Logs a summary row to a running history file on every run

---

## Telegram Commands

**`/run`** — concise summary for quick checks:
- Live NAV price and total tracked value
- Holder count by chain
- New entrants, exits, net flow direction
- Concentration snapshot

**`/detail`** — full breakdown:
- Top 10 holders with address, balance, dollar value, wallet profile, and holding duration
- Wallet profile distribution (largest to smallest)
- Behavioural changes vs previous run (adding / reducing / holding)

**`/history`** — trend table across all runs:
- Holder count, total value, concentration, and new entrant/exit counts per run
- Builds automatically over time — no manual input required

---

## How to Run

```bash
# Install dependencies
pip install requests python-dotenv "python-telegram-bot==20.7"

# Copy environment template and fill in credentials
cp .env.example .env

# Start the bot
python3 snapshot.py
```

Then in Telegram: type `/run`, `/detail`, or `/history` to trigger a report. Each run takes approximately 60–90 seconds.

---

## Data Sources

| Data | Source | Cost |
|------|--------|------|
| NAV price | Centrifuge GraphQL API | Free |
| NAV fallback | CoinGecko API | Free |
| Ethereum holders + entry dates | Ethplorer API | Free |
| Arbitrum holders + entry dates | Etherscan V2 API | Free |
| Avalanche holders + entry dates | Routescan API | Free, no key required |
| Solana holders + entry dates | Helius RPC | Free tier |
| Stellar holders | Stellar Horizon API | Free, no key required |

---

## Environment Variables

All credentials are loaded from `.env`. Never commit a populated `.env` file.

| Variable | Description |
|----------|-------------|
| `TELEGRAM_BOT_TOKEN` | Telegram bot token — create via @BotFather |
| `TELEGRAM_CHAT_ID` | Target chat or channel ID |
| `ETHPLORER_API_KEY` | Ethplorer API key (free tier sufficient) — get from ethplorer.io |
| `ETHERSCAN_API_KEY` | Etherscan V2 API key (free tier sufficient) — get from etherscan.io |
| `HELIUS_API_KEY` | Helius RPC key for Solana data — get from helius.xyz |

Routescan (Avalanche) and Stellar Horizon require no API key.

---

## Technical Notes

- Written in Python — single script (`snapshot.py`)
- All data sources are free tier or no-key-required
- Snapshot state stored locally as CSV — no database required
- History log appends one row per run automatically
- NAV sourced from Centrifuge's own API, consistent with Centrifugescan

---

## Current Snapshot (May 2026)

- **30 holders** across 4 chains
- **$8.01M** total tracked value
- **NAV:** $1.031861 per token
- Top 5 wallets hold **97.24%** of tracked supply
- 3 new positions detected including a $1M+ Solana whale entry

---

## Roadmap

**Near term**
- APY tracking — NAV price history is already logged on every run; 7/30-day return calculation is a small addition
- Chart command (`/chart`) — visual trend line of holder growth, concentration, and net flow
- Wallet labelling — known protocol addresses (Grove, Morpho, DAOs) identified and tagged

**Medium term**
- Base coverage when API access allows
- Notion integration — push report data into existing database automatically
- Scheduled runs — automatic daily or weekly snapshots without manual triggering
- Railway deployment — bot runs 24/7 without requiring a local machine
