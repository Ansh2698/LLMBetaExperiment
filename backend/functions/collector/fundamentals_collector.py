"""Fundamentals collector: scrapes shareholding, insider trades, and quarterly results from screener.in."""

import json
import os
import re
from datetime import date

import boto3
import requests
from bs4 import BeautifulSoup

ANALYSIS_TABLE = os.environ["ANALYSIS_TABLE"]
DATA_BUCKET = os.environ["DATA_BUCKET"]

dynamodb = boto3.resource("dynamodb")
s3 = boto3.client("s3")
table = dynamodb.Table(ANALYSIS_TABLE)

SCREENER_BASE = "https://www.screener.in/company"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}


def handler(event, context):
    symbols = event.get("symbols", [])
    results = {}
    for symbol in symbols:
        try:
            results[symbol] = collect(symbol)
        except Exception as e:
            results[symbol] = {"error": str(e)}
    return results


def collect(symbol):
    """Scrape fundamentals from screener.in company page (consolidated preferred)."""
    # Try consolidated first, fall back to standalone
    url = f"{SCREENER_BASE}/{symbol}/consolidated/"
    resp = requests.get(url, headers=HEADERS, timeout=15)
    if resp.status_code != 200:
        url = f"{SCREENER_BASE}/{symbol}/"
        resp = requests.get(url, headers=HEADERS, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    shareholding = _extract_shareholding(soup)
    quarterly = _extract_quarterly_results(soup)
    insider = _extract_insider_trades(soup)
    ratios = _extract_key_ratios(soup)
    ttm = _extract_ttm_from_annual(soup)

    today = str(date.today())
    fundamentals = {}
    if shareholding:
        fundamentals["shareholding"] = shareholding
    if quarterly:
        fundamentals["quarterlyResults"] = quarterly
    if insider:
        fundamentals["insiderTrades"] = insider
    if ratios:
        fundamentals["keyRatios"] = ratios
    if ttm:
        fundamentals["ttm"] = ttm

    # Store in S3
    s3_key = f"fundamentals/{symbol}/{today}.json"
    s3.put_object(Bucket=DATA_BUCKET, Key=s3_key, Body=json.dumps(fundamentals, default=str))

    # Store in DynamoDB analysis record
    from decimal import Decimal
    def _to_decimal(obj):
        if isinstance(obj, float):
            return Decimal(str(obj))
        if isinstance(obj, dict):
            return {k: _to_decimal(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [_to_decimal(i) for i in obj]
        return obj

    table.update_item(
        Key={"PK": f"STOCK#{symbol}", "SK": f"DATE#{today}"},
        UpdateExpression="SET dataCompleteness = if_not_exists(dataCompleteness, :empty_map)",
        ExpressionAttributeValues={":empty_map": {}},
    )
    table.update_item(
        Key={"PK": f"STOCK#{symbol}", "SK": f"DATE#{today}"},
        UpdateExpression="SET fundamentalsData = :fd, dataCompleteness.fundamentals = :ok",
        ExpressionAttributeValues={":fd": _to_decimal(fundamentals), ":ok": True},
    )

    return {"symbol": symbol, "hasShareholding": bool(shareholding), "hasQuarterly": bool(quarterly), "hasInsider": bool(insider), "hasRatios": bool(ratios)}


def _extract_key_ratios(soup):
    """Extract key ratios including median PE and EV/EBITDA from screener.in."""
    ratios = {}
    try:
        # Top ratios section
        for li in soup.select("#top-ratios li, .company-ratios li, .ratios-table li"):
            name_el = li.select_one(".name")
            val_el = li.select_one(".value, .number")
            if not name_el or not val_el:
                continue
            name = name_el.get_text(strip=True).lower()
            val = val_el.get_text(strip=True).replace(",", "")
            if "stock p/e" in name or name == "stock pe":
                ratios["stockPE"] = _safe_float(val)
            elif "roe" in name and "%" in val:
                ratios["roe"] = _safe_float(val)
            elif "roce" in name and "%" in val:
                ratios["roce"] = _safe_float(val)
            elif "dividend yield" in name:
                ratios["dividendYield"] = _safe_float(val)
            elif "book value" in name:
                ratios["bookValue"] = _safe_float(val)
    except Exception:
        pass

    # Get company ID for chart API
    try:
        company_id_el = soup.find(attrs={"data-company-id": True})
        if company_id_el:
            company_id = company_id_el["data-company-id"]
            medians = _fetch_median_valuations(company_id)
            ratios.update(medians)
    except Exception:
        pass

    return ratios


def _fetch_median_valuations(company_id):
    """Fetch 3-year median PE and EV/EBITDA from screener chart API."""
    result = {}
    headers = {"User-Agent": HEADERS["User-Agent"], "X-Requested-With": "XMLHttpRequest"}
    base = f"https://www.screener.in/api/company/{company_id}/chart/"

    # Median PE
    try:
        resp = requests.get(base, params={"q": "Price to Earning-Median PE-EPS", "days": 1095, "consolidated": "true"}, headers=headers, timeout=10)
        if resp.status_code == 200:
            for ds in resp.json().get("datasets", []):
                if "Median" in ds.get("metric", ""):
                    vals = [v[1] for v in ds.get("values", []) if v[1] is not None]
                    if vals:
                        result["medianPE"] = float(vals[-1])
    except Exception:
        pass

    # Median EV/EBITDA
    try:
        resp = requests.get(base, params={"q": "EV Multiple-Median EV Multiple-EBITDA", "days": 1095, "consolidated": "true"}, headers=headers, timeout=10)
        if resp.status_code == 200:
            for ds in resp.json().get("datasets", []):
                if "Median" in ds.get("metric", ""):
                    vals = [v[1] for v in ds.get("values", []) if v[1] is not None]
                    if vals:
                        result["medianEVEBITDA"] = float(vals[-1])
    except Exception:
        pass

    return result


def _safe_float(s):
    try:
        return float(s.replace("%", "").replace("₹", "").strip())
    except (ValueError, TypeError):
        return None


def _extract_ttm_from_annual(soup):
    """Extract TTM financials from screener's annual P&L table (profit-loss section)."""
    section = soup.find("section", id="profit-loss")
    if not section:
        return None

    tables = section.find_all("table", class_="data-table")
    if not tables:
        return None

    table_el = tables[0]
    headers = [th.get_text(strip=True) for th in table_el.find_all("th")]

    # Find TTM column index
    ttm_idx = None
    for i, h in enumerate(headers):
        if h.upper() == "TTM":
            ttm_idx = i
            break
    if ttm_idx is None:
        return None

    ttm = {}
    for row in table_el.find_all("tr"):
        cells = row.find_all("td")
        if len(cells) < 2:
            continue
        label = cells[0].get_text(strip=True).lower()
        # TTM is always the last column
        ttm_val = cells[-1].get_text(strip=True).replace(",", "")

        v = _parse_num(ttm_val)
        if v is None:
            continue

        if "sales" in label or "revenue" in label:
            ttm["revenue"] = v
        elif label.startswith("operating profit"):
            ttm["operating_profit"] = v
        elif "net profit" in label:
            ttm["net_profit"] = v
        elif "opm" in label:
            ttm["opm_pct"] = _parse_pct(ttm_val)
        elif "profit before tax" in label:
            ttm["pbt"] = v
        elif "interest" in label and "other" not in label:
            ttm["interest"] = v
        elif "depreciation" in label:
            ttm["depreciation"] = v

    # Calculate EBITDA if not directly available
    if "operating_profit" in ttm and "depreciation" in ttm:
        ttm["ebitda"] = ttm["operating_profit"] + ttm.get("depreciation", 0)
    elif "operating_profit" in ttm:
        ttm["ebitda"] = ttm["operating_profit"]

    # Calculate profit margin
    if ttm.get("net_profit") and ttm.get("revenue") and ttm["revenue"] > 0:
        ttm["profit_margin_pct"] = round(ttm["net_profit"] / ttm["revenue"] * 100, 1)

    return ttm if ttm.get("revenue") or ttm.get("net_profit") else None


def _extract_shareholding(soup):
    """Extract shareholding pattern from screener.in."""
    section = soup.find("section", id="shareholding")
    if not section:
        return None

    result = {}
    # Find the table with shareholding data
    table_el = section.find("table")
    if not table_el:
        return None

    headers = [th.get_text(strip=True) for th in table_el.find_all("th")]
    for row in table_el.find_all("tr")[1:]:
        cells = [td.get_text(strip=True) for td in row.find_all("td")]
        if len(cells) < 2:
            continue
        label = cells[0].lower()
        # Get the most recent quarter (last column with data)
        latest = cells[-1] if cells[-1] else cells[-2] if len(cells) > 2 else ""
        pct = _parse_pct(latest)
        if pct is None:
            continue

        if "promoter" in label:
            result["promoter_pct"] = pct
        elif "fii" in label or "foreign" in label:
            result["fii_pct"] = pct
        elif "dii" in label or "domestic" in label:
            result["dii_pct"] = pct
        elif "public" in label or "retail" in label:
            result["public_pct"] = pct

    # Try to get previous quarter for trend
    if len(headers) >= 3:
        result["latest_quarter"] = headers[-1] if headers[-1] else ""
        result["previous_quarter"] = headers[-2] if len(headers) > 2 else ""

    return result if result else None


def _extract_quarterly_results(soup):
    """Extract last 4 quarters of P&L from screener.in."""
    section = soup.find("section", id="quarters")
    if not section:
        return None

    table_el = section.find("table")
    if not table_el:
        return None

    headers = [th.get_text(strip=True) for th in table_el.find_all("th")]
    quarters = headers[1:]  # All available quarters

    data = {}
    for row in table_el.find_all("tr"):
        cells = [td.get_text(strip=True) for td in row.find_all("td")]
        if len(cells) < 2:
            continue
        label = cells[0].lower().strip()
        values = cells[1:]  # All quarter values

        if "sales" in label or "revenue" in label:
            data["revenue"] = [_parse_num(v) for v in values]
        elif "operating profit" in label or "ebitda" in label:
            data["operating_profit"] = [_parse_num(v) for v in values]
        elif "net profit" in label or "pat" in label:
            data["net_profit"] = [_parse_num(v) for v in values]
        elif "opm" in label or "operating margin" in label:
            data["opm_pct"] = [_parse_pct(v) for v in values]
        elif "eps" in label:
            data["eps"] = [_parse_num(v) for v in values]

    if not data:
        return None

    # Structure as array of quarter objects
    result = []
    for i, q in enumerate(quarters):
        entry = {"quarter": q}
        for metric, vals in data.items():
            if i < len(vals):
                entry[metric] = vals[i]
        result.append(entry)

    return result


def _extract_insider_trades(soup):
    """Extract recent insider/bulk deals from screener.in."""
    # Look for bulk/block deals or insider trading section
    trades = []

    # Check announcements for insider trading keywords
    ann_tab = soup.find("div", id="company-announcements-tab")
    if ann_tab:
        for li in ann_tab.find_all("li", class_="overflow-wrap-anywhere")[:20]:
            link = li.find("a")
            if not link:
                continue
            text = link.get_text(strip=True).lower()
            if any(kw in text for kw in ["insider", "bulk deal", "block deal", "acquisition of shares", "disposal of shares", "sast"]):
                trades.append({
                    "headline": link.get_text(strip=True)[:200],
                    "type": "insider" if "insider" in text else "bulk_deal" if "bulk" in text else "block_deal" if "block" in text else "sast",
                })
                if len(trades) >= 5:
                    break

    return trades if trades else None


def _parse_num(s):
    """Parse a number string like '1,234.56' or '1,234'."""
    if not s:
        return None
    try:
        return float(s.replace(",", "").replace("%", "").strip())
    except (ValueError, AttributeError):
        return None


def _parse_pct(s):
    """Parse a percentage string like '45.23%' or '45.23'."""
    if not s:
        return None
    try:
        return float(s.replace(",", "").replace("%", "").strip())
    except (ValueError, AttributeError):
        return None
