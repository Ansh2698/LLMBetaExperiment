"""Concall collector: scrapes transcript PDFs from screener.in → BSE India with robust error handling."""

import io
import json
import os
import re
from datetime import date

import boto3
import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

CONCALL_TABLE = os.environ["CONCALL_TABLE"]
ANALYSIS_TABLE = os.environ.get("ANALYSIS_TABLE", "")
DATA_BUCKET = os.environ["DATA_BUCKET"]

dynamodb = boto3.resource("dynamodb")
s3 = boto3.client("s3")
concall_table = dynamodb.Table(CONCALL_TABLE)

SCREENER_BASE = "https://www.screener.in/company"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}

MONTH_TO_QUARTER = {
    "jan": "Q3", "feb": "Q3", "mar": "Q4",
    "apr": "Q4", "may": "Q1", "jun": "Q1",
    "jul": "Q1", "aug": "Q2", "sep": "Q2",
    "oct": "Q2", "nov": "Q3", "dec": "Q3",
}

MIN_TRANSCRIPT_LENGTH = 500  # Minimum chars for a valid transcript


def handler(event, context):
    symbols = event.get("symbols", [])
    results = {}
    for symbol in symbols:
        try:
            results[symbol] = collect(symbol)
        except Exception as e:
            results[symbol] = {"error": str(e)}
            _update_data_completeness(symbol, False, str(e))
    return results


def collect(symbol):
    """Scrape concall transcript PDFs for a stock via screener.in."""
    today = str(date.today())

    # First check if we already have concalls stored from previous runs
    existing = _get_existing_concalls(symbol)

    url = f"{SCREENER_BASE}/{symbol}/"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
    except Exception as e:
        if existing:
            _update_data_completeness(symbol, True, "Using cached concalls (scrape failed)")
            return {"symbol": symbol, "count": len(existing), "source": "cached", "message": f"Scrape failed: {e}, using cached data"}
        _update_data_completeness(symbol, False, f"Scrape failed: {e}")
        return {"symbol": symbol, "count": 0, "error": f"Scrape failed: {e}"}

    soup = BeautifulSoup(resp.text, "html.parser")
    concalls = _extract_concall_links(soup)

    if not concalls:
        if existing:
            _update_data_completeness(symbol, True, "Using cached concalls (no new found)")
            return {"symbol": symbol, "count": len(existing), "source": "cached", "message": "No new concalls found, using cached"}
        _update_data_completeness(symbol, False, "No concall transcripts found on screener.in")
        return {"symbol": symbol, "count": 0, "concallAvailable": False, "message": "No concall transcripts found"}

    stored = 0
    errors = []

    for i, concall in enumerate(concalls[:2]):
        label = "latest" if i == 0 else "previous"
        text = _download_pdf_text(concall["url"])

        if not text or len(text) < MIN_TRANSCRIPT_LENGTH:
            errors.append(f"{label}: PDF extraction failed or too short ({len(text or '')} chars)")
            continue

        s3_key = f"concalls/{symbol}/{today}_{label}.txt"
        s3.put_object(Bucket=DATA_BUCKET, Key=s3_key, Body=text.encode("utf-8"))

        concall_table.put_item(Item={
            "PK": f"STOCK#{symbol}",
            "SK": f"CONCALL#{concall['date']}#{label}",
            "quarter": concall["quarter"],
            "period": concall["period"],
            "source": "screener_bse",
            "pdfUrl": concall["url"],
            "s3Key": s3_key,
            "charCount": len(text),
        })
        stored += 1

    has_data = stored > 0 or len(existing) > 0
    _update_data_completeness(symbol, has_data, "; ".join(errors) if errors else None)

    return {"symbol": symbol, "count": stored, "errors": errors or None}


def _get_existing_concalls(symbol):
    """Check if we already have concalls from previous runs."""
    try:
        resp = concall_table.query(
            KeyConditionExpression=boto3.dynamodb.conditions.Key("PK").eq(f"STOCK#{symbol}"),
            ScanIndexForward=False,
            Limit=2,
        )
        return resp.get("Items", [])
    except Exception:
        return []


def _update_data_completeness(symbol, has_concall, error_msg=None):
    """Update the analysis record with concall data completeness status."""
    if not ANALYSIS_TABLE:
        return
    try:
        today = str(date.today())
        analysis_table = dynamodb.Table(ANALYSIS_TABLE)
        update_expr = "SET dataCompleteness.concall = :ok"
        expr_vals = {":ok": has_concall}
        # Ensure dataCompleteness map exists
        try:
            analysis_table.update_item(
                Key={"PK": f"STOCK#{symbol}", "SK": f"DATE#{today}"},
                UpdateExpression="SET dataCompleteness = if_not_exists(dataCompleteness, :empty_map)",
                ExpressionAttributeValues={":empty_map": {}},
            )
        except Exception:
            pass
        if error_msg:
            update_expr += ", dataCompleteness.concallError = :err"
            expr_vals[":err"] = error_msg
        analysis_table.update_item(
            Key={"PK": f"STOCK#{symbol}", "SK": f"DATE#{today}"},
            UpdateExpression=update_expr,
            ExpressionAttributeValues=expr_vals,
        )
    except Exception:
        pass


def _extract_concall_links(soup):
    """Extract transcript PDF links from the screener.in concalls section."""
    concalls_div = soup.find("div", class_="concalls")
    if not concalls_div:
        return []

    results = []
    seen_urls = set()

    for li in concalls_div.find_all("li"):
        date_div = li.find("div", class_="ink-600")
        if not date_div:
            continue
        period = date_div.get_text(strip=True)

        transcript_link = li.find("a", title="Raw Transcript")
        if not transcript_link:
            transcript_link = li.find("a", class_="concall-link",
                                      string=re.compile(r"transcript", re.IGNORECASE))
        if not transcript_link or not transcript_link.get("href"):
            continue

        pdf_url = transcript_link["href"].split("#")[0]
        if pdf_url in seen_urls:
            continue
        seen_urls.add(pdf_url)

        quarter = _period_to_quarter(period)
        sort_date = _period_to_sort_date(period)

        results.append({
            "url": pdf_url,
            "period": period,
            "quarter": quarter,
            "date": sort_date,
        })

    return results


def _period_to_quarter(period):
    """Convert 'Feb 2026' → 'Q3 FY26'."""
    match = re.match(r"(\w+)\s+(\d{4})", period)
    if not match:
        return period
    month_str, year = match.group(1).lower(), int(match.group(2))
    q = MONTH_TO_QUARTER.get(month_str[:3], "")
    fy_year = year if month_str[:3] in ("jan", "feb", "mar") else year + 1
    return f"{q} FY{fy_year % 100}" if q else period


def _period_to_sort_date(period):
    """Convert 'Feb 2026' → '2026-02' for DynamoDB sort key ordering."""
    months = {
        "jan": "01", "feb": "02", "mar": "03", "apr": "04",
        "may": "05", "jun": "06", "jul": "07", "aug": "08",
        "sep": "09", "oct": "10", "nov": "11", "dec": "12",
    }
    match = re.match(r"(\w+)\s+(\d{4})", period)
    if not match:
        return str(date.today())
    month_str, year = match.group(1).lower()[:3], match.group(2)
    return f"{year}-{months.get(month_str, '01')}"


def _download_pdf_text(url):
    """Download a PDF and extract text using pypdf."""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=30)
        resp.raise_for_status()
        reader = PdfReader(io.BytesIO(resp.content))
        pages = []
        for page in reader.pages:
            text = page.extract_text()
            if text:
                pages.append(text)
        full_text = "\n\n".join(pages)
        # If pypdf extracted very little text, it's likely a scanned PDF
        if len(full_text) < MIN_TRANSCRIPT_LENGTH and len(reader.pages) > 2:
            return ""  # Signal that Textract would be needed
        return full_text
    except Exception:
        return ""
