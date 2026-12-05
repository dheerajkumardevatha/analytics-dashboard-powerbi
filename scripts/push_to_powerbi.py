"""
push_to_powerbi.py
------------------
Reads the CSV files produced by refresh_data.py and pushes rows to a
Power BI Push Dataset via the REST API.

Requires:
    POWERBI_TENANT_ID, POWERBI_CLIENT_ID, POWERBI_CLIENT_SECRET — Azure AD app
    POWERBI_DATASET_ID — ID of the Push Dataset in Power BI service

If credentials are absent the script runs in dry-run mode and exits 0,
so a CI pipeline without credentials doesn't break.

Usage:
    python scripts/push_to_powerbi.py
"""

import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Optional

import pandas as pd
import requests
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

DATA_DIR = Path(__file__).parent.parent / "data"

POWERBI_API_BASE = "https://api.powerbi.com/v1.0/myorg"
MSAL_SCOPE = ["https://analysis.windows.net/powerbi/api/.default"]

# Rate-limit handling
MAX_RETRIES = 5
RETRY_BASE_SLEEP = 2  # seconds; doubles each attempt


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------

def get_access_token() -> Optional[str]:
    """
    Acquire an OAuth2 access token using MSAL client-credentials flow.
    Returns None if credentials are not configured (dry-run mode).
    """
    tenant_id = os.environ.get("POWERBI_TENANT_ID", "")
    client_id = os.environ.get("POWERBI_CLIENT_ID", "")
    client_secret = os.environ.get("POWERBI_CLIENT_SECRET", "")

    if not all([tenant_id, client_id, client_secret]):
        log.info("Power BI credentials not set — running in dry-run mode")
        return None

    try:
        import msal
    except ImportError as e:
        log.error("msal package not installed: %s", e)
        return None

    authority = f"https://login.microsoftonline.com/{tenant_id}"
    app = msal.ConfidentialClientApplication(
        client_id=client_id,
        client_credential=client_secret,
        authority=authority,
    )

    result = app.acquire_token_for_client(scopes=MSAL_SCOPE)

    if "access_token" in result:
        log.info("MSAL token acquired (expires in %s s)", result.get("expires_in"))
        return result["access_token"]

    log.error("MSAL token acquisition failed: %s", result.get("error_description", result))
    return None


# ---------------------------------------------------------------------------
# API calls
# ---------------------------------------------------------------------------

def _api_post(url: str, payload: dict[str, Any], token: str, attempt: int = 1) -> requests.Response:
    """POST with exponential backoff on 429 (rate limit) responses."""
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    response = requests.post(url, headers=headers, json=payload, timeout=30)

    if response.status_code == 429 and attempt <= MAX_RETRIES:
        retry_after = int(response.headers.get("Retry-After", RETRY_BASE_SLEEP * (2 ** attempt)))
        log.warning("Rate limited (429) — retrying in %d s (attempt %d/%d)", retry_after, attempt, MAX_RETRIES)
        time.sleep(retry_after)
        return _api_post(url, payload, token, attempt + 1)

    return response


def push_dataset_rows(dataset_id: str, table_name: str, rows: list[dict[str, Any]], token: str) -> bool:
    """
    Push rows to a Power BI Push Dataset table.

    Power BI Push Dataset API accepts batches of up to 10,000 rows.
    This function chunks automatically.

    Returns True on success, False on failure.
    """
    url = f"{POWERBI_API_BASE}/datasets/{dataset_id}/tables/{table_name}/rows"
    chunk_size = 10_000
    total = len(rows)

    for i in range(0, total, chunk_size):
        chunk = rows[i : i + chunk_size]
        payload = {"rows": chunk}
        response = _api_post(url, payload, token)

        if response.status_code == 200:
            log.info("Pushed rows %d–%d of %d to %s", i + 1, i + len(chunk), total, table_name)
        else:
            log.error(
                "Failed to push to %s (status %d): %s",
                table_name,
                response.status_code,
                response.text[:500],
            )
            return False

    return True


def trigger_dataset_refresh(dataset_id: str) -> bool:
    """
    Trigger an on-demand refresh of a Power BI dataset (non-push datasets).
    For Push Datasets the data is live; this is useful for Import datasets
    that connect to the same Snowflake source.

    Returns True on success.
    """
    token = get_access_token()
    if token is None:
        log.info("No token — skipping dataset refresh trigger")
        return False

    url = f"{POWERBI_API_BASE}/datasets/{dataset_id}/refreshes"
    headers = {"Authorization": f"Bearer {token}"}
    response = requests.post(url, headers=headers, timeout=30)

    if response.status_code == 202:
        log.info("Dataset refresh triggered (202 Accepted)")
        return True

    log.error("Refresh trigger failed (status %d): %s", response.status_code, response.text[:300])
    return False


# ---------------------------------------------------------------------------
# Data loading helpers
# ---------------------------------------------------------------------------

def csv_to_rows(path: Path) -> list:
    """Read a CSV and return a list of dicts, with NaN replaced by None."""
    df = pd.read_csv(path)
    return json.loads(df.where(pd.notnull(df), None).to_json(orient="records"))


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    dataset_id = os.environ.get("POWERBI_DATASET_ID", "")

    token = get_access_token()

    if token is None or not dataset_id:
        log.info("Dry-run mode: would push data to dataset '%s'", dataset_id or "(not set)")
        for f in ["ggr_daily.csv", "login_funnel.csv", "active_players.csv"]:
            path = DATA_DIR / f
            if path.exists():
                rows = csv_to_rows(path)
                log.info("  [dry-run] %s → %d rows", f, len(rows))
            else:
                log.warning("  [dry-run] %s not found — run refresh_data.py first", f)
        return

    table_map = {
        "ggr_daily.csv": "GGRDaily",
        "login_funnel.csv": "LoginFunnel",
        "active_players.csv": "ActivePlayers",
    }

    all_ok = True
    for filename, table_name in table_map.items():
        path = DATA_DIR / filename
        if not path.exists():
            log.warning("%s not found — skipping %s", path, table_name)
            continue

        rows = csv_to_rows(path)
        if not rows:
            log.warning("%s is empty — skipping %s", filename, table_name)
            continue

        log.info("Pushing %d rows to Power BI table '%s'...", len(rows), table_name)
        ok = push_dataset_rows(dataset_id, table_name, rows, token)
        if not ok:
            all_ok = False

    if all_ok:
        log.info("All tables pushed successfully")
    else:
        log.error("One or more tables failed to push")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
