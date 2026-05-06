import requests
import csv
import os
import time
from datetime import datetime, timezone
from dotenv import load_dotenv
import asyncio
from telegram import Bot
from telegram.ext import Application, MessageHandler, filters

load_dotenv()

ETHPLORER_API_KEY = os.getenv("ETHPLORER_API_KEY")
ETHERSCAN_API_KEY = os.getenv("ETHERSCAN_API_KEY")
HELIUS_API_KEY = os.getenv("HELIUS_API_KEY")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

SNAPSHOT_FILE = "holders_snapshot.csv"
HISTORY_FILE = "history_log.csv"
REPORT_FILE = "report.txt"
MIN_BALANCE = 10

PROFILE_ORDER = ["Whale (>1M)", "Large (100K-1M)", "Mid (10K-100K)", "Small (1K-10K)", "Retail (<1K)"]
PROFILE_EMOJIS = {
    "Whale (>1M)": "🐋",
    "Large (100K-1M)": "🦈",
    "Mid (10K-100K)": "🐬",
    "Small (1K-10K)": "🐟",
    "Retail (<1K)": "🦐"
}

CHAINS = {
    "ethereum": {
        "name": "Ethereum",
        "contract": "0xaaa0008c8cf3a7dca931adaf04336a5d808c82cc",
        "decimals": 18,
        "type": "ethplorer",
    },
    "arbitrum": {
        "name": "Arbitrum",
        "contract": "0xaaa0008c8cf3a7dca931adaf04336a5d808c82cc",
        "api_url": "https://api.etherscan.io/v2/api",
        "chain_id": "42161",
        "decimals": 18,
        "type": "etherscan",
    },
    "avalanche": {
        "name": "Avalanche",
        "contract": "0xaaa0008c8cf3a7dca931adaf04336a5d808c82cc",
        "api_url": "https://api.routescan.io/v2/network/mainnet/evm/43114/etherscan/api",
        "chain_id": "43114",
        "decimals": 18,
        "type": "routescan",
    },
    "solana": {
        "name": "Solana",
        "contract": "AAASV2sCaykNGdEQzJ1mMVNfJMsgEtR7PJaqrCuk4bq6",
        "decimals": 6,
        "type": "solana",
    },
    "stellar": {
        "name": "Stellar",
        "contract": "CC64WBDGS6QQP22QTTIACYIXT3WF7BBQEYOQPLTP7GTKYY7PZ74QYGSL",
        "decimals": 7,
        "type": "stellar",
    },
}


def get_nav_price():
    print("Fetching deJAAA NAV price from Centrifuge API...")
    try:
        url = "https://api.centrifuge.io"
        query = """
        query {
            tokens(where: { symbol: "deJAAA" }) {
                items {
                    id
                    name
                    symbol
                    tokenPrice
                }
            }
        }
        """
        response = requests.post(url, json={"query": query}, timeout=10)
        data = response.json()
        items = data.get("data", {}).get("tokens", {}).get("items", [])
        if items and items[0].get("tokenPrice"):
            price = int(items[0]["tokenPrice"]) / (10 ** 18)
            print(f"  deJAAA NAV price: ${price:.6f}")
            return price
        raise Exception("No price returned")
    except Exception as e:
        print(f"  Centrifuge API error: {e}, trying CoinGecko fallback...")
        try:
            url = "https://api.coingecko.com/api/v3/simple/price"
            params = {"ids": "defi-janus-henderson-anemoy-aaa-clo-fund-token", "vs_currencies": "usd"}
            response = requests.get(url, params=params, timeout=10)
            price = float(response.json().get("defi-janus-henderson-anemoy-aaa-clo-fund-token", {}).get("usd", 1.00))
            print(f"  CoinGecko fallback price: ${price}")
            return price
        except:
            print("  All price sources failed, using $1.00")
            return 1.00


def get_first_transfer_ethplorer(address, contract):
    try:
        url = f"https://api.ethplorer.io/getAddressHistory/{address}"
        params = {
            "apiKey": ETHPLORER_API_KEY,
            "token": contract,
            "type": "transfer",
            "limit": 1,
        }
        response = requests.get(url, params=params, timeout=10)
        data = response.json()
        ops = data.get("operations", [])
        if ops:
            ts = ops[-1].get("timestamp")
            if ts:
                dt = datetime.fromtimestamp(ts, tz=timezone.utc)
                return dt.strftime("%Y-%m-%d")
    except:
        pass
    return None


def get_first_transfer_solana(address):
    try:
        url = f"https://api.helius.xyz/v0/addresses/{address}/transactions"
        params = {
            "api-key": HELIUS_API_KEY,
            "type": "TRANSFER",
            "limit": 100,
        }
        response = requests.get(url, params=params, timeout=15)
        txs = response.json()
        if isinstance(txs, list) and txs:
            earliest = txs[-1]
            ts = earliest.get("timestamp")
            if ts:
                dt = datetime.fromtimestamp(ts, tz=timezone.utc)
                return dt.strftime("%Y-%m-%d")
    except:
        pass
    return None


def get_holders_ethplorer(contract):
    print(f"  Fetching via Ethplorer...")
    url = f"https://api.ethplorer.io/getTopTokenHolders/{contract}"
    params = {"apiKey": ETHPLORER_API_KEY, "limit": 1000}
    response = requests.get(url, params=params)
    data = response.json()
    if "holders" not in data:
        print(f"  Ethplorer error: {data}")
        return []
    return [
        {"address": h["address"], "balance": float(h["balance"]) / (10 ** 18)}
        for h in data["holders"]
    ]


def get_holders_etherscan(contract, api_url, chain_id, decimals):
    print(f"  Fetching transfers via Etherscan V2 (chain {chain_id})...")
    balances = {}
    first_seen = {}
    page = 1
    while True:
        params = {
            "module": "account",
            "action": "tokentx",
            "contractaddress": contract,
            "page": page,
            "offset": 1000,
            "sort": "asc",
            "apikey": ETHERSCAN_API_KEY,
            "chainid": chain_id,
        }
        response = requests.get(api_url, params=params)
        data = response.json()
        if data.get("status") != "1":
            if page == 1:
                print(f"  Error: {data.get('result', data.get('message', 'Unknown'))}")
            break
        txs = data["result"]
        for tx in txs:
            value = int(tx["value"]) / (10 ** decimals)
            sender = tx["from"].lower()
            receiver = tx["to"].lower()
            ts = int(tx.get("timeStamp", 0))
            date_str = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d") if ts else None
            balances[sender] = balances.get(sender, 0) - value
            balances[receiver] = balances.get(receiver, 0) + value
            if receiver not in first_seen and date_str:
                first_seen[receiver] = date_str
        if len(txs) < 1000:
            break
        page += 1
    return [
        {"address": addr, "balance": round(bal, 6), "first_seen": first_seen.get(addr)}
        for addr, bal in balances.items()
        if bal >= MIN_BALANCE
    ]


def get_holders_routescan(contract, api_url, decimals):
    print(f"  Fetching transfers via Routescan (free)...")
    balances = {}
    first_seen = {}
    page = 1
    while True:
        params = {
            "module": "account",
            "action": "tokentx",
            "contractaddress": contract,
            "page": page,
            "offset": 1000,
            "sort": "asc",
        }
        try:
            response = requests.get(api_url, params=params, timeout=15)
            data = response.json()
        except Exception as e:
            print(f"  Routescan error: {e}")
            break
        if data.get("status") != "1":
            if page == 1:
                print(f"  Error: {data.get('result', data.get('message', 'Unknown'))}")
            break
        txs = data["result"]
        for tx in txs:
            value = int(tx["value"]) / (10 ** decimals)
            sender = tx["from"].lower()
            receiver = tx["to"].lower()
            ts = int(tx.get("timeStamp", 0))
            date_str = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d") if ts else None
            balances[sender] = balances.get(sender, 0) - value
            balances[receiver] = balances.get(receiver, 0) + value
            if receiver not in first_seen and date_str:
                first_seen[receiver] = date_str
        if len(txs) < 1000:
            break
        page += 1
        time.sleep(0.5)
    return [
        {"address": addr, "balance": round(bal, 6), "first_seen": first_seen.get(addr)}
        for addr, bal in balances.items()
        if bal >= MIN_BALANCE
    ]


def get_holders_solana(contract):
    print(f"  Fetching via Helius...")
    try:
        url = f"https://mainnet.helius-rpc.com/?api-key={HELIUS_API_KEY}"
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getTokenLargestAccounts",
            "params": [contract]
        }
        response = requests.post(url, json=payload, timeout=15)
        data = response.json()
        if "result" not in data:
            print(f"  Solana error: {data}")
            return []
        return [
            {"address": h["address"], "balance": float(h.get("uiAmount") or 0)}
            for h in data["result"]["value"]
            if float(h.get("uiAmount") or 0) >= MIN_BALANCE
        ]
    except Exception as e:
        print(f"  Solana error: {e}")
        return []

def get_holders_stellar(contract):
    print(f"  Stellar: Soroban contract indexing not yet supported, skipping.")
    return []


def classify_wallet(balance):
    if balance >= 1_000_000:
        return "Whale (>1M)"
    elif balance >= 100_000:
        return "Large (100K-1M)"
    elif balance >= 10_000:
        return "Mid (10K-100K)"
    elif balance >= 1_000:
        return "Small (1K-10K)"
    else:
        return "Retail (<1K)"


def enrich_with_entry_dates(holders, previous):
    print("\nFetching entry dates for new wallets...")
    enriched = []
    new_count = 0
    for h in holders:
        key = f"{h['chain']}:{h['address']}"
        if key in previous and previous[key].get("first_seen"):
            h["first_seen"] = previous[key]["first_seen"]
        elif h.get("first_seen"):
            pass
        else:
            new_count += 1
            if h["chain"] == "Ethereum":
                h["first_seen"] = get_first_transfer_ethplorer(
                    h["address"],
                    CHAINS["ethereum"]["contract"]
                )
                time.sleep(0.4)
            elif h["chain"] == "Solana":
                h["first_seen"] = get_first_transfer_solana(h["address"])
                time.sleep(0.2)
            else:
                h["first_seen"] = None
        enriched.append(h)
    if new_count > 0:
        print(f"  Fetched entry dates for {new_count} new wallets")
    else:
        print("  All entry dates loaded from previous snapshot")
    return enriched


def holding_duration(first_seen_str):
    if not first_seen_str:
        return None
    try:
        first = datetime.strptime(first_seen_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        days = (datetime.now(tz=timezone.utc) - first).days
        if days < 30:
            return f"{days}d"
        elif days < 365:
            return f"{days // 30}mo"
        else:
            years = days // 365
            months = (days % 365) // 30
            return f"{years}y {months}mo" if months else f"{years}y"
    except:
        return None


def fetch_all_holders():
    all_holders = []
    for chain_key, chain in CHAINS.items():
        print(f"\nFetching {chain['name']}...")
        if chain["type"] == "ethplorer":
            holders = get_holders_ethplorer(chain["contract"])
        elif chain["type"] == "etherscan":
            holders = get_holders_etherscan(
                chain["contract"], chain["api_url"],
                chain["chain_id"], chain["decimals"]
            )
        elif chain["type"] == "routescan":
            holders = get_holders_routescan(
                chain["contract"], chain["api_url"],
                chain["decimals"]
            )
        elif chain["type"] == "solana":
            holders = get_holders_solana(chain["contract"])
        elif chain["type"] == "stellar":
            holders = get_holders_stellar(chain["contract"])
        else:
            holders = []
        print(f"  Found {len(holders)} holders on {chain['name']}")
        for h in holders:
            all_holders.append({
                "chain": chain["name"],
                "address": h["address"],
                "balance": round(h["balance"], 4),
                "classification": classify_wallet(h["balance"]),
                "first_seen": h.get("first_seen"),
                "timestamp": datetime.now().isoformat()
            })
    return all_holders


def load_previous_snapshot():
    if not os.path.exists(SNAPSHOT_FILE):
        return {}
    previous = {}
    with open(SNAPSHOT_FILE, "r") as f:
        reader = csv.DictReader(f)
        for row in reader:
            key = f"{row['chain']}:{row['address']}"
            previous[key] = row
    print(f"Loaded previous snapshot: {len(previous)} holders across all chains")
    return previous


def save_snapshot(holders):
    with open(SNAPSHOT_FILE, "w", newline="") as f:
        fieldnames = ["chain", "address", "balance", "classification", "first_seen", "timestamp"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(holders)
    print(f"\nSnapshot saved to {SNAPSHOT_FILE}")


def save_history(concentration, current, nav_price, changes, is_first_run):
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    total_value = sum(float(h["balance"]) for h in current) * nav_price
    total_holders = len(current)
    chain_counts = {}
    for h in current:
        chain_counts[h["chain"]] = chain_counts.get(h["chain"], 0) + 1
    new_count = len(changes.get("new", [])) if not is_first_run else 0
    exit_count = len(changes.get("exited", [])) if not is_first_run else 0
    total_prev_bal = sum(float(h["balance"]) for h in current)
    net_flow = 0
    if not is_first_run:
        pass
    row = {
        "timestamp": now,
        "nav_price": round(nav_price, 6),
        "total_holders": total_holders,
        "total_value_usd": round(total_value, 0),
        "top1_pct": concentration.get("top1_pct", 0),
        "top5_pct": concentration.get("top5_pct", 0),
        "top10_pct": concentration.get("top10_pct", 0),
        "new_entrants": new_count,
        "exits": exit_count,
        "ethereum_holders": chain_counts.get("Ethereum", 0),
        "arbitrum_holders": chain_counts.get("Arbitrum", 0),
        "avalanche_holders": chain_counts.get("Avalanche", 0),
        "solana_holders": chain_counts.get("Solana", 0),
    }
    file_exists = os.path.exists(HISTORY_FILE)
    with open(HISTORY_FILE, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=row.keys())
        if not file_exists:
            writer.writeheader()
        writer.writerow(row)
    print(f"History log updated ({HISTORY_FILE})")


def load_history():
    if not os.path.exists(HISTORY_FILE):
        return []
    rows = []
    with open(HISTORY_FILE, "r") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(row)
    return rows


def analyze_changes(previous, current):
    prev_keys = set(previous.keys())
    curr_keys = set(f"{h['chain']}:{h['address']}" for h in current)
    current_by_key = {f"{h['chain']}:{h['address']}": h for h in current}
    changes = {"new": [], "exited": [], "adding": [], "reducing": [], "holding": []}
    for key in curr_keys - prev_keys:
        changes["new"].append(current_by_key[key])
    for key in prev_keys - curr_keys:
        changes["exited"].append(previous[key])
    for key in curr_keys & prev_keys:
        prev_bal = float(previous[key]["balance"])
        curr_bal = float(current_by_key[key]["balance"])
        if curr_bal > prev_bal * 1.02:
            changes["adding"].append(current_by_key[key])
        elif curr_bal < prev_bal * 0.98:
            changes["reducing"].append(current_by_key[key])
        else:
            changes["holding"].append(current_by_key[key])
    return changes


def calculate_concentration(holders):
    if not holders:
        return {}
    balances = sorted([float(h["balance"]) for h in holders], reverse=True)
    total = sum(balances)
    if total == 0:
        return {}
    return {
        "total_holders": len(balances),
        "total_supply_tracked": round(total, 2),
        "top1_pct": round(sum(balances[:1]) / total * 100, 2),
        "top5_pct": round(sum(balances[:5]) / total * 100, 2),
        "top10_pct": round(sum(balances[:10]) / total * 100, 2),
    }


def build_telegram_summary(changes, concentration, current, previous, nav_price):
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    is_first_run = not previous
    total_value = sum(float(h["balance"]) for h in current) * nav_price
    lines = []
    lines.append(f"📊 *deJAAA Monitor* — {now}")
    lines.append(f"💲 NAV: ${nav_price:.4f} | Total tracked: ${total_value:,.0f}")
    lines.append("")
    chain_counts = {}
    for h in current:
        chain_counts[h["chain"]] = chain_counts.get(h["chain"], 0) + 1
    chain_str = " | ".join(f"{c}: {n}" for c, n in sorted(chain_counts.items()))
    lines.append(f"🔗 *Holders:* {chain_str}")
    lines.append(f"📈 Top 5 wallets: {concentration.get('top5_pct', 0)}% of supply")
    lines.append("")
    if is_first_run:
        lines.append("✅ First run — baseline established")
    else:
        new = changes["new"]
        exited = changes["exited"]
        adding = changes["adding"]
        reducing = changes["reducing"]
        if new:
            lines.append(f"🆕 *{len(new)} new position(s):*")
            for w in new:
                val = float(w["balance"]) * nav_price
                lines.append(f"  [{w['chain']}] {w['address'][:8]}... ${val:,.0f} — {w['classification']}")
        else:
            lines.append("🆕 No new positions")
        if exited:
            lines.append(f"🚪 *{len(exited)} exit(s)*")
            for w in exited:
                lines.append(f"  [{w['chain']}] {w['address'][:8]}...")
        else:
            lines.append("🚪 No exits")
        if adding:
            lines.append(f"⬆️ Adding: {len(adding)} wallets")
        if reducing:
            lines.append(f"⬇️ Reducing: {len(reducing)} wallets")
        total_prev = sum(float(previous[k]["balance"]) for k in previous)
        total_curr = sum(float(h["balance"]) for h in current)
        net_flow = total_curr - total_prev
        net_usd = net_flow * nav_price
        arrow = "📈" if net_flow > 0 else "📉"
        direction = "INFLOW" if net_flow > 0 else "OUTFLOW"
        lines.append(f"\n{arrow} Net {direction}: {abs(net_flow):,.0f} tokens (${abs(net_usd):,.0f})")
    lines.append("")
    lines.append("_Full report: /detail | Trend: /history_")
    return "\n".join(lines)


def generate_report(changes, concentration, current, previous, nav_price):
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    is_first_run = not previous
    lines = []
    lines.append(f"📊 deJAAA MULTICHAIN MONITOR")
    lines.append(f"🕐 {now}")
    lines.append(f"💲 NAV: ${nav_price:.6f} per token")
    lines.append("")
    lines.append("━━━ 🔗 HOLDERS BY CHAIN ━━━")
    chain_counts = {}
    chain_values = {}
    for h in current:
        chain = h["chain"]
        chain_counts[chain] = chain_counts.get(chain, 0) + 1
        chain_values[chain] = chain_values.get(chain, 0) + float(h["balance"]) * nav_price
    for chain in sorted(chain_counts.keys()):
        lines.append(f"  {chain}: {chain_counts[chain]} holders — ${chain_values[chain]:,.0f}")
    total_value = sum(float(h["balance"]) for h in current) * nav_price
    lines.append(f"  TOTAL: ${total_value:,.0f}")
    lines.append("")
    if is_first_run:
        lines.append("✅ First run — baseline established")
        lines.append("Run again later to see changes.")
    else:
        lines.append("━━━ 🆕 NEW POSITIONS ━━━")
        if changes["new"]:
            for w in changes["new"]:
                val = float(w["balance"]) * nav_price
                dur = holding_duration(w.get("first_seen"))
                dur_str = f" — in since {w['first_seen']} ({dur})" if w.get("first_seen") and dur else ""
                lines.append(f"  [{w['chain']}] {w['address'][:10]}...")
                lines.append(f"  {float(w['balance']):,.0f} tokens — ${val:,.0f} — {w['classification']}{dur_str}")
        else:
            lines.append("  None")
        lines.append("")
        lines.append("━━━ 🚪 EXITED POSITIONS ━━━")
        if changes["exited"]:
            for w in changes["exited"]:
                val = float(w["balance"]) * nav_price
                lines.append(f"  [{w['chain']}] {w['address'][:10]}...")
                lines.append(f"  Last balance: {float(w['balance']):,.0f} tokens — ${val:,.0f}")
        else:
            lines.append("  None")
        lines.append("")
        lines.append("━━━ 📊 HOLDER BEHAVIOUR ━━━")
        lines.append(f"  ⬆️  Adding:  {len(changes['adding'])} wallets")
        lines.append(f"  ⬇️  Reducing: {len(changes['reducing'])} wallets")
        lines.append(f"  ➡️  Holding:  {len(changes['holding'])} wallets")
        lines.append("")
        total_prev = sum(float(previous[k]["balance"]) for k in previous)
        total_curr = sum(float(h["balance"]) for h in current)
        net_flow = total_curr - total_prev
        net_flow_usd = net_flow * nav_price
        arrow = "📈" if net_flow > 0 else "📉"
        direction = "NET INFLOW" if net_flow > 0 else "NET OUTFLOW"
        lines.append("━━━ 💸 NET FLOW ━━━")
        lines.append(f"  {arrow} {direction}")
        lines.append(f"  {abs(net_flow):,.2f} tokens — ${abs(net_flow_usd):,.0f}")
        lines.append("")
    lines.append("━━━ 🎯 CONCENTRATION ━━━")
    lines.append(f"  Total holders: {concentration.get('total_holders', 0)}")
    lines.append(f"  Top 1:  {concentration.get('top1_pct', 0)}% of supply")
    lines.append(f"  Top 5:  {concentration.get('top5_pct', 0)}% of supply")
    lines.append(f"  Top 10: {concentration.get('top10_pct', 0)}% of supply")
    lines.append("")
    lines.append("━━━ 👛 WALLET PROFILES ━━━")
    classifications = {}
    for h in current:
        c = h["classification"]
        classifications[c] = classifications.get(c, 0) + 1
    for k in PROFILE_ORDER:
        if k in classifications:
            emoji = PROFILE_EMOJIS.get(k, "•")
            lines.append(f"  {emoji} {k}: {classifications[k]} wallets")
    lines.append("")
    lines.append("━━━ 🏆 TOP 10 HOLDERS ━━━")
    sorted_holders = sorted(current, key=lambda x: float(x["balance"]), reverse=True)[:10]
    for i, h in enumerate(sorted_holders, 1):
        val = float(h["balance"]) * nav_price
        dur = holding_duration(h.get("first_seen"))
        since_str = f"since {h['first_seen']} ({dur})" if h.get("first_seen") and dur else "entry date unknown"
        emoji = PROFILE_EMOJIS.get(h["classification"], "•")
        lines.append(f"  {i}. {emoji} [{h['chain']}]")
        lines.append(f"     {h['address'][:12]}...")
        lines.append(f"     {float(h['balance']):,.0f} tokens — ${val:,.0f}")
        lines.append(f"     {h['classification']} — {since_str}")
    lines.append("")
    lines.append("💡 Paste into Claude.ai for full analysis")
    report = "\n".join(lines)
    with open(REPORT_FILE, "w") as f:
        f.write(report)
    return report


def format_history_table(rows):
    if not rows:
        return "No history yet — run /run a few times to build up data."
    lines = []
    lines.append("📈 *deJAAA Trend History*")
    lines.append("")
    lines.append(f"{'Date':<12} {'Holders':>7} {'Value':>10} {'Top5%':>6} {'New':>4} {'Out':>4}")
    lines.append("─" * 48)
    for row in rows[-10:]:
        date = row["timestamp"][:10]
        holders = row["total_holders"]
        value = f"${int(float(row['total_value_usd'])):,}"
        top5 = f"{row['top5_pct']}%"
        new = row["new_entrants"]
        exits = row["exits"]
        lines.append(f"{date:<12} {holders:>7} {value:>10} {top5:>6} {new:>4} {exits:>4}")
    return "\n".join(lines)


async def handle_update(update, context):
    if str(update.effective_chat.id) != str(TELEGRAM_CHAT_ID):
        return
    text = update.message.text.strip().lower()
    if text == "/run":
        await update.message.reply_text("Running deJAAA monitor... give me a minute ⏳")
        try:
            nav_price = get_nav_price()
            previous = load_previous_snapshot()
            is_first_run = not previous
            current = fetch_all_holders()
            if not current:
                await update.message.reply_text("No holders found. Check API keys.")
                return
            current = enrich_with_entry_dates(current, previous)
            changes = analyze_changes(previous, current)
            concentration = calculate_concentration(current)
            generate_report(changes, concentration, current, previous, nav_price)
            save_snapshot(current)
            save_history(concentration, current, nav_price, changes, is_first_run)
            telegram_msg = build_telegram_summary(changes, concentration, current, previous, nav_price)
            await update.message.reply_text(telegram_msg, parse_mode="Markdown")
        except Exception as e:
            await update.message.reply_text(f"Error: {e}")
    elif text == "/detail":
        if not os.path.exists(REPORT_FILE):
            await update.message.reply_text("No report found. Run /run first.")
            return
        with open(REPORT_FILE, "r") as f:
            report = f.read()
        chunks = [report[i:i+4000] for i in range(0, len(report), 4000)]
        for chunk in chunks:
            await update.message.reply_text(f"```\n{chunk}\n```", parse_mode="Markdown")
    elif text == "/history":
        rows = load_history()
        msg = format_history_table(rows)
        await update.message.reply_text(f"```\n{msg}\n```", parse_mode="Markdown")
    elif text == "/help":
        await update.message.reply_text(
            "deJAAA Monitor commands:\n"
            "/run — fetch latest data and send summary\n"
            "/detail — full report with top holders\n"
            "/history — trend table across all runs\n"
            "/help — show this message"
        )


def main():
    print("\ndeJAAA bot is running... type /run in Telegram\n")
    app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_update))
    app.add_handler(MessageHandler(filters.COMMAND, handle_update))
    app.run_polling()


if __name__ == "__main__":
    main()