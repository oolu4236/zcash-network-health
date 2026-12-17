"""
Zcash Network Health — Node Data Fetcher
Pulls node data from ZecBlock API, stores in SQLite for time-series tracking.
"""

import urllib.request
import json
import sqlite3
from datetime import datetime, timezone

API_BASE = "https://api.zecblock.com/v1/network"
DB_PATH = "nodes.db"


def fetch_json(path):
    url = f"{API_BASE}{path}"
    req = urllib.request.Request(url, headers={"User-Agent": "ZcashNetworkHealth/1.0"})
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.loads(res.read())


def init_db(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            total_nodes INTEGER,
            active_nodes INTEGER,
            countries INTEGER,
            trend_24h REAL,
            trend_7d REAL,
            trend_30d REAL
        );

        CREATE TABLE IF NOT EXISTS nodes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_id INTEGER NOT NULL,
            node_id TEXT,
            client TEXT,
            version TEXT,
            protocol_version INTEGER,
            country TEXT,
            country_code TEXT,
            lat REAL,
            lon REAL,
            isp TEXT,
            is_tor INTEGER,
            ping_ms REAL,
            is_active INTEGER,
            first_seen TEXT,
            last_seen TEXT,
            FOREIGN KEY (snapshot_id) REFERENCES snapshots(id)
        );

        CREATE TABLE IF NOT EXISTS regional_health (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_id INTEGER NOT NULL,
            region TEXT NOT NULL,
            node_count INTEGER,
            lightwalletd_count INTEGER,
            clients TEXT,
            countries TEXT,
            FOREIGN KEY (snapshot_id) REFERENCES snapshots(id)
        );

        CREATE INDEX IF NOT EXISTS idx_nodes_snapshot ON nodes(snapshot_id);
        CREATE INDEX IF NOT EXISTS idx_nodes_country ON nodes(country_code);
        CREATE INDEX IF NOT EXISTS idx_regional_snapshot ON regional_health(snapshot_id);
    """)


# Region mapping — EMEA, Americas, Asia-Pacific
REGION_MAP = {
    # Africa
    "NG": "EMEA", "ZA": "EMEA", "KE": "EMEA", "GH": "EMEA", "EG": "EMEA",
    "MA": "EMEA", "TZ": "EMEA", "UG": "EMEA", "ZW": "EMEA", "MZ": "EMEA",
    "SN": "EMEA", "CM": "EMEA", "ET": "EMEA", "RW": "EMEA", "MU": "EMEA",
    # Middle East
    "AE": "EMEA", "SA": "EMEA", "IL": "EMEA", "QA": "EMEA", "BH": "EMEA",
    "KW": "EMEA", "OM": "EMEA", "JO": "EMEA", "LB": "EMEA", "TR": "EMEA",
    # Europe
    "GB": "EMEA", "DE": "EMEA", "FR": "EMEA", "NL": "EMEA", "CH": "EMEA",
    "SE": "EMEA", "NO": "EMEA", "DK": "EMEA", "FI": "EMEA", "ES": "EMEA",
    "PT": "EMEA", "IT": "EMEA", "AT": "EMEA", "BE": "EMEA", "IE": "EMEA",
    "PL": "EMEA", "CZ": "EMEA", "RO": "EMEA", "BG": "EMEA", "GR": "EMEA",
    "HU": "EMEA", "HR": "EMEA", "RS": "EMEA", "UA": "EMEA", "LT": "EMEA",
    "LV": "EMEA", "EE": "EMEA", "SK": "EMEA", "SI": "EMEA", "LU": "EMEA",
    "IS": "EMEA", "MT": "EMEA", "CY": "EMEA", "MD": "EMEA", "BY": "EMEA",
    "RU": "EMEA",
    # Americas
    "US": "Americas", "CA": "Americas", "BR": "Americas", "MX": "Americas",
    "AR": "Americas", "CL": "Americas", "CO": "Americas", "PE": "Americas",
    "VE": "Americas", "EC": "Americas", "UY": "Americas", "PY": "Americas",
    "BO": "Americas", "CR": "Americas", "PA": "Americas", "DO": "Americas",
    "GT": "Americas", "HN": "Americas", "SV": "Americas", "NI": "Americas",
    "PR": "Americas", "JM": "Americas", "TT": "Americas", "BS": "Americas",
    # Asia-Pacific
    "JP": "Asia-Pacific", "KR": "Asia-Pacific", "CN": "Asia-Pacific",
    "HK": "Asia-Pacific", "TW": "Asia-Pacific", "SG": "Asia-Pacific",
    "AU": "Asia-Pacific", "NZ": "Asia-Pacific", "IN": "Asia-Pacific",
    "ID": "Asia-Pacific", "TH": "Asia-Pacific", "VN": "Asia-Pacific",
    "PH": "Asia-Pacific", "MY": "Asia-Pacific", "BD": "Asia-Pacific",
    "PK": "Asia-Pacific", "LK": "Asia-Pacific", "MM": "Asia-Pacific",
    "KH": "Asia-Pacific", "LA": "Asia-Pacific", "NP": "Asia-Pacific",
}


def get_region(country_code):
    return REGION_MAP.get(country_code, "Other")


def fetch_and_store():
    conn = sqlite3.connect(DB_PATH)
    init_db(conn)

    now = datetime.now(timezone.utc).isoformat()

    # Fetch stats
    print("Fetching network stats...")
    stats_response = fetch_json("/nodes/stats")
    stats_data = stats_response.get("data", stats_response) if isinstance(stats_response, dict) else {}
    stats = stats_data.get("stats", stats_data)
    trends = stats_data.get("trends", {})

    snapshot_id = conn.execute(
        """INSERT INTO snapshots (timestamp, total_nodes, active_nodes, countries,
           trend_24h, trend_7d, trend_30d)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            now,
            stats.get("totalNodes", 0),
            stats.get("activeNodes", 0),
            stats.get("countries", 0),
            trends.get("change24h", 0),
            trends.get("change7d", 0),
            trends.get("change30d", 0),
        ),
    ).lastrowid

    # Fetch node list
    print("Fetching node list...")
    nodes_response = fetch_json("/nodes/list?limit=1000")

    if isinstance(nodes_response, dict) and "data" in nodes_response:
        node_list = nodes_response["data"].get("nodes", [])
    elif isinstance(nodes_response, dict):
        node_list = nodes_response.get("nodes", [])
    elif isinstance(nodes_response, list):
        node_list = nodes_response
    else:
        node_list = []

    print(f"  Got {len(node_list)} nodes")

    # Regional aggregation
    regions = {}

    for n in node_list:
        cc = n.get("countryCode", "??")
        region = get_region(cc)
        client = n.get("client", "Unknown")

        if region not in regions:
            regions[region] = {"count": 0, "clients": {}, "countries": set()}
        regions[region]["count"] += 1
        regions[region]["clients"][client] = regions[region]["clients"].get(client, 0) + 1
        regions[region]["countries"].add(cc)

        conn.execute(
            """INSERT INTO nodes (snapshot_id, node_id, client, version,
               protocol_version, country, country_code, lat, lon, isp,
               is_tor, ping_ms, is_active, first_seen, last_seen)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                snapshot_id,
                n.get("id"),
                client,
                n.get("version"),
                n.get("protocolVersion"),
                n.get("country"),
                cc,
                n.get("lat"),
                n.get("lon"),
                n.get("isp"),
                1 if n.get("isTor") else 0,
                n.get("pingMs"),
                1 if n.get("isActive") else 0,
                n.get("firstSeen"),
                n.get("lastSeen"),
            ),
        )

    # Store regional health
    for region, data in regions.items():
        conn.execute(
            """INSERT INTO regional_health (snapshot_id, region, node_count,
               lightwalletd_count, clients, countries)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                snapshot_id,
                region,
                data["count"],
                0,  # lightwalletd count filled separately from Nodus API
                json.dumps(data["clients"]),
                json.dumps(sorted(c for c in data["countries"] if c)),
            ),
        )

    conn.commit()

    # Print summary
    print(f"\n{'='*50}")
    print(f"Zcash Network Health Snapshot — {now[:19]}Z")
    print(f"{'='*50}")
    print(f"Active nodes: {stats.get('activeNodes', '?')}")
    print(f"Countries: {stats.get('countries', '?')}")
    print(f"Trend: {trends.get('change24h', '?')}% (24h) | "
          f"{trends.get('change7d', '?')}% (7d) | "
          f"{trends.get('change30d', '?')}% (30d)")
    print()

    # Regional breakdown
    print(f"{'Region':<15} {'Nodes':>6} {'Countries':>10}  Clients")
    print("-" * 60)
    for region in sorted(regions, key=lambda r: regions[r]["count"], reverse=True):
        d = regions[region]
        clients_str = ", ".join(f"{k}:{v}" for k, v in sorted(d["clients"].items(), key=lambda x: -x[1]))
        print(f"{region:<15} {d['count']:>6} {len(d['countries']):>10}  {clients_str}")

    # Africa-specific
    africa_nodes = [n for n in node_list if get_region(n.get("countryCode", "")) == "EMEA"
                    and n.get("countryCode") in (
                        "NG", "ZA", "KE", "GH", "EG", "MA", "TZ", "UG", "ZW",
                        "MZ", "SN", "CM", "ET", "RW", "MU")]
    if africa_nodes:
        print(f"\n{'--- Africa Detail ---'}")
        for n in africa_nodes:
            print(f"  {(n.get('country') or '?'):<20} {(n.get('client') or '?'):<10} "
                  f"{(n.get('isp') or '?'):<30} ping: {n.get('pingMs') or '?'}ms")
    else:
        print(f"\n⚠️  No African nodes detected in this snapshot")

    conn.close()
    print(f"\nStored snapshot #{snapshot_id} in {DB_PATH}")


if __name__ == "__main__":
    fetch_and_store()
