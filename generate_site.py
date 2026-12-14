"""
Zcash Network Health — Static Site Generator
Reads from SQLite, generates index.html with Leaflet map + regional cards + alerts.
"""

import sqlite3
import json
from datetime import datetime, timezone

DB_PATH = "nodes.db"
OUT_PATH = "docs/index.html"


def get_latest_snapshot(conn):
    row = conn.execute(
        "SELECT * FROM snapshots ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if not row:
        return None
    cols = [d[0] for d in conn.execute("SELECT * FROM snapshots LIMIT 0").description]
    return dict(zip(cols, row))


def get_nodes(conn, snapshot_id):
    rows = conn.execute(
        "SELECT * FROM nodes WHERE snapshot_id = ?", (snapshot_id,)
    ).fetchall()
    cols = [d[0] for d in conn.execute("SELECT * FROM nodes LIMIT 0").description]
    return [dict(zip(cols, r)) for r in rows]


def get_regional(conn, snapshot_id):
    rows = conn.execute(
        "SELECT * FROM regional_health WHERE snapshot_id = ?", (snapshot_id,)
    ).fetchall()
    cols = [d[0] for d in conn.execute("SELECT * FROM regional_health LIMIT 0").description]
    return [dict(zip(cols, r)) for r in rows]


AFRICA_CODES = {
    "NG", "ZA", "KE", "GH", "EG", "MA", "TZ", "UG", "ZW", "MZ",
    "SN", "CM", "ET", "RW", "MU", "CI", "CD", "AO", "BJ", "BF",
    "BI", "CV", "CF", "TD", "KM", "CG", "DJ", "GQ", "ER", "SZ",
    "GA", "GM", "GN", "GW", "LS", "LR", "LY", "MG", "MW", "ML",
    "MR", "NA", "NE", "SD", "SS", "ST", "SC", "SL", "SO", "TG",
    "TN", "ZM",
}


def generate_html(snapshot, nodes, regions):
    ts = snapshot["timestamp"][:19] + "Z"
    total = snapshot["active_nodes"]
    countries = snapshot["countries"]
    t24 = snapshot["trend_24h"]
    t7 = snapshot["trend_7d"]
    t30 = snapshot["trend_30d"]

    # Prepare node markers for map
    markers = []
    for n in nodes:
        if n["lat"] and n["lon"]:
            markers.append({
                "lat": n["lat"],
                "lon": n["lon"],
                "client": n["client"] or "Unknown",
                "version": n["version"] or "?",
                "country": n["country"] or "?",
                "isp": n["isp"] or "?",
                "active": n["is_active"],
            })

    # Africa stats
    africa_nodes = [n for n in nodes if n["country_code"] in AFRICA_CODES]
    africa_countries = set(n["country_code"] for n in africa_nodes)

    # Regional cards data
    region_cards = {}
    for r in regions:
        clients = json.loads(r["clients"]) if r["clients"] else {}
        countries_list = json.loads(r["countries"]) if r["countries"] else []
        region_cards[r["region"]] = {
            "count": r["node_count"],
            "countries": len(countries_list),
            "clients": clients,
        }

    # Trend arrows
    def trend_html(val):
        if val is None:
            return "—"
        color = "#4ADE80" if val >= 0 else "#F87171"
        arrow = "&#9650;" if val >= 0 else "&#9660;"
        return f'<span style="color:{color}">{arrow} {abs(val):.1f}%</span>'

    # Build the alerts
    alerts = []
    if len(africa_nodes) < 5:
        alerts.append(f"Africa has only {len(africa_nodes)} node{'s' if len(africa_nodes) != 1 else ''} — {len(africa_countries)} {'country' if len(africa_countries) == 1 else 'countries'} covered out of 54")

    asia_count = region_cards.get("Asia-Pacific", {}).get("count", 0)
    if asia_count < 20:
        alerts.append(f"Asia-Pacific has only {asia_count} nodes")

    if t24 is not None and t24 < -5:
        alerts.append(f"Network dropped {abs(t24):.1f}% in the last 24 hours")

    # No Middle East check
    me_codes = {"AE", "SA", "IL", "QA", "BH", "KW", "OM", "JO", "LB", "TR"}
    me_nodes = [n for n in nodes if n["country_code"] in me_codes]
    if len(me_nodes) == 0:
        alerts.append("Zero nodes in the Middle East")

    markers_json = json.dumps(markers)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Zcash Network Health</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif;
    background: #0a0a0a; color: #e8e8e0; line-height: 1.5;
  }}
  .container {{ max-width: 1200px; margin: 0 auto; padding: 20px; }}

  header {{ padding: 30px 0 20px; }}
  header h1 {{ font-size: 1.8em; font-weight: 600; color: #F4B728; }}
  header p {{ color: #888; font-size: 0.9em; margin-top: 4px; }}

  .stats-bar {{
    display: flex; gap: 24px; padding: 16px 0; border-bottom: 1px solid #222;
    flex-wrap: wrap;
  }}
  .stat {{ }}
  .stat-value {{ font-size: 1.6em; font-weight: 700; color: #fff; }}
  .stat-label {{ font-size: 0.75em; color: #666; text-transform: uppercase; letter-spacing: 0.05em; }}

  #map {{
    height: 420px; border-radius: 8px; margin: 24px 0;
    border: 1px solid #222;
  }}

  .regions {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
    gap: 16px; margin: 24px 0;
  }}
  .region-card {{
    background: #141414; border: 1px solid #222; border-radius: 8px; padding: 20px;
  }}
  .region-card h3 {{ font-size: 1em; color: #F4B728; margin-bottom: 8px; }}
  .region-count {{ font-size: 2em; font-weight: 700; color: #fff; }}
  .region-meta {{ font-size: 0.8em; color: #666; margin-top: 4px; }}
  .region-clients {{ font-size: 0.8em; color: #888; margin-top: 8px; }}

  .africa-card {{
    border-color: #F87171 !important;
  }}

  .alerts {{
    margin: 24px 0;
  }}
  .alert {{
    background: #1a1210; border-left: 3px solid #F87171; padding: 10px 16px;
    margin-bottom: 8px; border-radius: 0 4px 4px 0; font-size: 0.9em;
  }}
  .alert::before {{ content: "⚠ "; }}

  footer {{
    border-top: 1px solid #222; padding: 20px 0; margin-top: 40px;
    font-size: 0.8em; color: #555;
  }}
  footer a {{ color: #F4B728; text-decoration: none; }}
</style>
</head>
<body>
<div class="container">
  <header>
    <h1>Zcash Network Health</h1>
    <p>Last updated: {ts} &middot; Data from ZecBlock API</p>
  </header>

  <div class="stats-bar">
    <div class="stat">
      <div class="stat-value">{total}</div>
      <div class="stat-label">Active Nodes</div>
    </div>
    <div class="stat">
      <div class="stat-value">{countries}</div>
      <div class="stat-label">Countries</div>
    </div>
    <div class="stat">
      <div class="stat-value">{len(africa_nodes)}</div>
      <div class="stat-label">Africa Nodes</div>
    </div>
    <div class="stat">
      <div class="stat-value">{trend_html(t24)}</div>
      <div class="stat-label">24h</div>
    </div>
    <div class="stat">
      <div class="stat-value">{trend_html(t7)}</div>
      <div class="stat-label">7d</div>
    </div>
    <div class="stat">
      <div class="stat-value">{trend_html(t30)}</div>
      <div class="stat-label">30d</div>
    </div>
  </div>

  <div id="map"></div>

  {"".join(f'<div class="alert">{a}</div>' for a in alerts) if alerts else ""}

  <div class="regions">
    {"".join(f'''
    <div class="region-card{' africa-card' if region == 'Africa' else ''}">
      <h3>{region}</h3>
      <div class="region-count">{data["count"]}</div>
      <div class="region-meta">{data["countries"]} countries</div>
      <div class="region-clients">{", ".join(f"{k}: {v}" for k, v in sorted(data["clients"].items(), key=lambda x: -x[1]))}</div>
    </div>''' for region, data in sorted(region_cards.items(), key=lambda x: -x[1]["count"]))}

    <div class="region-card africa-card">
      <h3>Africa (detail)</h3>
      <div class="region-count">{len(africa_nodes)}</div>
      <div class="region-meta">{len(africa_countries)} of 54 countries</div>
      <div class="region-clients">
        {"<br>".join(f"{(n.get('country') or '?')}: {(n.get('client') or '?')} {(n.get('version') or '')}" for n in africa_nodes) if africa_nodes else "No nodes detected"}
      </div>
    </div>
  </div>

  <footer>
    <p>Built by <a href="https://x.com/thezcashdaily">@thezcashdaily</a> &middot;
    Data: <a href="https://zecblock.com">ZecBlock</a> &middot;
    <a href="https://github.com/oolu4236/zcash-network-health">Source</a></p>
  </footer>
</div>

<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
const map = L.map('map', {{
  center: [20, 0],
  zoom: 2,
  zoomControl: true,
  scrollWheelZoom: true,
}});

L.tileLayer('https://{{s}}.basemaps.cartocdn.com/dark_all/{{z}}/{{x}}/{{y}}{{r}}.png', {{
  attribution: '&copy; OSM &copy; CARTO',
  subdomains: 'abcd',
  maxZoom: 19
}}).addTo(map);

const markers = {markers_json};
const clientColors = {{
  'Zebra': '#F4B728',
  'Zakura': '#4ADE80',
  'Seeder': '#60A5FA',
  'Unknown': '#666',
  'Other': '#666',
}};

markers.forEach(m => {{
  const color = clientColors[m.client] || '#666';
  const circle = L.circleMarker([m.lat, m.lon], {{
    radius: 5,
    fillColor: color,
    color: '#000',
    weight: 1,
    opacity: 0.8,
    fillOpacity: 0.8,
  }}).addTo(map);
  circle.bindPopup(
    `<b>${{m.country}}</b><br>${{m.client}} ${{m.version}}<br>${{m.isp}}`
  );
}});

// Legend
const legend = L.control({{position: 'bottomright'}});
legend.onAdd = function() {{
  const div = L.DomUtil.create('div', 'legend');
  div.style.cssText = 'background:#141414;padding:8px 12px;border-radius:4px;font-size:12px;color:#e8e8e0;border:1px solid #333;';
  div.innerHTML = Object.entries(clientColors).map(([k,v]) =>
    `<span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${{v}};margin-right:4px;"></span>${{k}}`
  ).join('<br>');
  return div;
}};
legend.addTo(map);
</script>
</body>
</html>"""

    return html


def main():
    import os
    os.makedirs("docs", exist_ok=True)

    conn = sqlite3.connect(DB_PATH)
    snapshot = get_latest_snapshot(conn)
    if not snapshot:
        print("No snapshots found. Run fetch_nodes.py first.")
        return

    nodes = get_nodes(conn, snapshot["id"])
    regions = get_regional(conn, snapshot["id"])
    conn.close()

    html = generate_html(snapshot, nodes, regions)

    with open(OUT_PATH, "w") as f:
        f.write(html)

    print(f"Generated {OUT_PATH} — {len(nodes)} nodes mapped")


if __name__ == "__main__":
    main()
