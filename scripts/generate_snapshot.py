"""
generate_snapshot.py
--------------------
Reads the CSV files from data/ and generates a self-contained HTML report.
Writes to snapshots/dashboard_YYYY-MM-DD.html.

Usage:
    python scripts/generate_snapshot.py
    python scripts/generate_snapshot.py --date 2025-01-15
"""

import argparse
import logging
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)-8s  %(message)s")
log = logging.getLogger(__name__)

DATA_DIR = Path(__file__).parent.parent / "data"
SNAPSHOTS_DIR = Path(__file__).parent.parent / "snapshots"
SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)

CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
       background: #f4f5f7; color: #172b4d; padding: 24px; }
h1 { font-size: 1.6rem; font-weight: 700; margin-bottom: 4px; }
.subtitle { color: #6b778c; font-size: 0.9rem; margin-bottom: 32px; }
.section { background: #fff; border-radius: 8px; padding: 24px;
           margin-bottom: 24px; box-shadow: 0 1px 3px rgba(0,0,0,.1); }
.section h2 { font-size: 1.1rem; font-weight: 600; margin-bottom: 16px;
              padding-bottom: 8px; border-bottom: 2px solid #0052cc; color: #0052cc; }
.kpi-row { display: flex; gap: 16px; margin-bottom: 24px; flex-wrap: wrap; }
.kpi { background: #fff; border-radius: 8px; padding: 20px 24px; flex: 1;
       min-width: 160px; box-shadow: 0 1px 3px rgba(0,0,0,.1); text-align: center; }
.kpi .value { font-size: 2rem; font-weight: 700; color: #0052cc; }
.kpi .label { font-size: 0.8rem; color: #6b778c; margin-top: 4px; text-transform: uppercase; letter-spacing: .05em; }
table { width: 100%; border-collapse: collapse; font-size: 0.875rem; }
th { background: #f4f5f7; text-align: left; padding: 10px 12px;
     font-weight: 600; border-bottom: 2px solid #dfe1e6; color: #42526e; }
td { padding: 9px 12px; border-bottom: 1px solid #f4f5f7; }
tr:last-child td { border-bottom: none; }
tr:hover td { background: #f8f9fa; }
.positive { color: #006644; font-weight: 600; }
.negative { color: #bf2600; font-weight: 600; }
.pct-bar-cell { width: 200px; }
.pct-bar { background: #deebff; border-radius: 4px; height: 8px; }
.pct-bar-fill { background: #0052cc; border-radius: 4px; height: 8px; }
.footer { text-align: center; color: #6b778c; font-size: 0.8rem; margin-top: 32px; }
"""


def fmt_eur(value: float) -> str:
    if value >= 1_000_000:
        return f"€{value/1_000_000:.1f}M"
    if value >= 1_000:
        return f"€{value/1_000:.0f}K"
    return f"€{value:.0f}"


def fmt_int(value: float) -> str:
    return f"{int(value):,}"


def pct_bar(value: float, max_value: float) -> str:
    pct = min(value / max_value * 100, 100) if max_value > 0 else 0
    return f'<div class="pct-bar"><div class="pct-bar-fill" style="width:{pct:.1f}%"></div></div>'


def build_ggr_summary(df: pd.DataFrame) -> str:
    total_ggr = df["ggr_eur"].sum()
    total_stake = df["stake_eur"].sum()
    hold_pct = (total_ggr / total_stake * 100) if total_stake > 0 else 0
    unique_players = df["active_players"].sum()

    kpis = f"""
    <div class="kpi-row">
      <div class="kpi"><div class="value">{fmt_eur(total_ggr)}</div><div class="label">Total GGR</div></div>
      <div class="kpi"><div class="value">{fmt_eur(total_stake)}</div><div class="label">Total Stake</div></div>
      <div class="kpi"><div class="value">{hold_pct:.1f}%</div><div class="label">Hold %</div></div>
      <div class="kpi"><div class="value">{fmt_int(unique_players)}</div><div class="label">Active Players</div></div>
    </div>
    """
    return kpis


def build_top_brands_table(df: pd.DataFrame, n: int = 10) -> str:
    grouped = (
        df.groupby("brand")
        .agg(ggr_eur=("ggr_eur", "sum"), stake_eur=("stake_eur", "sum"), active_players=("active_players", "sum"))
        .reset_index()
        .sort_values("ggr_eur", ascending=False)
        .head(n)
    )
    max_ggr = grouped["ggr_eur"].max()
    total_ggr = grouped["ggr_eur"].sum()

    rows = ""
    for _, row in grouped.iterrows():
        share = row["ggr_eur"] / total_ggr * 100 if total_ggr > 0 else 0
        hold = row["ggr_eur"] / row["stake_eur"] * 100 if row["stake_eur"] > 0 else 0
        rows += f"""
        <tr>
          <td><strong>{row['brand']}</strong></td>
          <td>{fmt_eur(row['ggr_eur'])}</td>
          <td>{fmt_eur(row['stake_eur'])}</td>
          <td>{hold:.1f}%</td>
          <td>{fmt_int(row['active_players'])}</td>
          <td>{share:.1f}%</td>
          <td class="pct-bar-cell">{pct_bar(row['ggr_eur'], max_ggr)}</td>
        </tr>"""

    return f"""
    <table>
      <thead>
        <tr>
          <th>Brand</th><th>GGR</th><th>Stake</th><th>Hold %</th>
          <th>Active Players</th><th>GGR Share</th><th></th>
        </tr>
      </thead>
      <tbody>{rows}</tbody>
    </table>"""


def build_funnel_table(df: pd.DataFrame) -> str:
    grouped = (
        df.groupby("platform")
        .agg(
            initiated=("initiated", "sum"),
            authenticated=("authenticated", "sum"),
            session_started=("session_started", "sum"),
        )
        .reset_index()
        .sort_values("initiated", ascending=False)
    )
    grouped["auth_rate"] = grouped["authenticated"] / grouped["initiated"].replace(0, float("nan")) * 100
    grouped["session_rate"] = grouped["session_started"] / grouped["initiated"].replace(0, float("nan")) * 100
    grouped["overall_success"] = grouped["session_started"] / grouped["initiated"].replace(0, float("nan")) * 100

    rows = ""
    for _, row in grouped.iterrows():
        auth_cls = "positive" if row["auth_rate"] >= 90 else "negative"
        sess_cls = "positive" if row["session_rate"] >= 85 else "negative"
        rows += f"""
        <tr>
          <td><strong>{row['platform']}</strong></td>
          <td>{fmt_int(row['initiated'])}</td>
          <td class="{auth_cls}">{row['auth_rate']:.1f}%</td>
          <td class="{sess_cls}">{row['session_rate']:.1f}%</td>
          <td><strong>{row['overall_success']:.1f}%</strong></td>
        </tr>"""

    return f"""
    <table>
      <thead>
        <tr>
          <th>Platform</th>
          <th>Initiated</th>
          <th>→ Authenticated</th>
          <th>→ Session Started</th>
          <th>Overall Success</th>
        </tr>
      </thead>
      <tbody>{rows}</tbody>
    </table>"""


def build_product_mix_table(df: pd.DataFrame) -> str:
    if "product" not in df.columns:
        return "<p>Product column not available.</p>"
    grouped = (
        df.groupby(["brand", "product"])
        .agg(ggr_eur=("ggr_eur", "sum"))
        .reset_index()
        .sort_values("ggr_eur", ascending=False)
        .head(20)
    )
    rows = ""
    for _, row in grouped.iterrows():
        rows += f"<tr><td>{row['brand']}</td><td>{row['product']}</td><td>{fmt_eur(row['ggr_eur'])}</td></tr>"
    return f"""
    <table>
      <thead><tr><th>Brand</th><th>Product</th><th>GGR</th></tr></thead>
      <tbody>{rows}</tbody>
    </table>"""


def generate_snapshot(report_date: date) -> Path:
    # Load data
    ggr_path = DATA_DIR / "ggr_daily.csv"
    funnel_path = DATA_DIR / "login_funnel.csv"

    if not ggr_path.exists():
        # Try sample data
        ggr_path = DATA_DIR / "sample_ggr.csv"
    if not funnel_path.exists():
        funnel_path = DATA_DIR / "sample_login_funnel.csv"

    df_ggr = pd.read_csv(ggr_path) if ggr_path.exists() else pd.DataFrame()
    df_funnel = pd.read_csv(funnel_path) if funnel_path.exists() else pd.DataFrame()

    generated_at = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")

    ggr_summary = build_ggr_summary(df_ggr) if not df_ggr.empty else "<p>No GGR data available.</p>"
    top_brands = build_top_brands_table(df_ggr) if not df_ggr.empty else "<p>No data.</p>"
    funnel_table = build_funnel_table(df_funnel) if not df_funnel.empty else "<p>No login funnel data available.</p>"
    product_mix = build_product_mix_table(df_ggr) if not df_ggr.empty else "<p>No data.</p>"

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Dashboard Snapshot — {report_date}</title>
  <style>{CSS}</style>
</head>
<body>
  <h1>📊 Executive Dashboard Snapshot</h1>
  <p class="subtitle">Report date: <strong>{report_date}</strong> &nbsp;·&nbsp; Generated: {generated_at}</p>

  <div class="section">
    <h2>GGR Summary</h2>
    {ggr_summary}
  </div>

  <div class="section">
    <h2>Top 10 Brands by GGR</h2>
    {top_brands}
  </div>

  <div class="section">
    <h2>Login Funnel by Platform</h2>
    {funnel_table}
  </div>

  <div class="section">
    <h2>GGR by Brand &amp; Product (Top 20)</h2>
    {product_mix}
  </div>

  <p class="footer">
    Generated by <strong>analytics-dashboard-powerbi</strong> GitHub Actions pipeline &nbsp;·&nbsp;
    Sample data only — no real customer data
  </p>
</body>
</html>"""

    out_path = SNAPSHOTS_DIR / f"dashboard_{report_date}.html"
    out_path.write_text(html, encoding="utf-8")
    log.info("Snapshot written to %s", out_path)
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate HTML dashboard snapshot")
    parser.add_argument("--date", default=None, help="Report date (YYYY-MM-DD). Defaults to yesterday.")
    args = parser.parse_args()

    if args.date:
        report_date = datetime.strptime(args.date, "%Y-%m-%d").date()
    else:
        report_date = date.today() - timedelta(days=1)

    out = generate_snapshot(report_date)
    log.info("Done: %s", out)


if __name__ == "__main__":
    main()
