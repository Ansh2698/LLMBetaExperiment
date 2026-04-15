"""Announcement collector: scrapes recent announcements from screener.in and extracts PDF content."""

import io
import json
import os
import re
from datetime import date

import boto3
import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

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

# Announcement types worth downloading full PDF content for
MATERIAL_TYPES = {"financial_results", "acquisition", "corporate_action", "credit_rating", "order_win", "regulatory", "investment"}
NOISE_TYPES = {"board_meeting", "general", "investor_presentation"}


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
    """Scrape announcements from screener.in and extract content from material PDFs."""
    url = f"{SCREENER_BASE}/{symbol}/"
    resp = requests.get(url, headers=HEADERS, timeout=15)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    announcements = _extract_announcements(soup)

    # Filter out noise — only keep material announcements
    announcements = [a for a in announcements if a["type"] not in NOISE_TYPES]

    # Download PDF content — only material announcements, cap at 4
    material = [a for a in announcements if a["type"] in MATERIAL_TYPES]
    to_download = material[:4]

    for ann in to_download:
        if ann.get("pdfUrl"):
            content = _extract_pdf_text(ann["pdfUrl"])
            if content and len(content) > 100:
                ann["content"] = content[:8000]  # Cap per announcement

    today = str(date.today())

    s3_key = f"announcements/{symbol}/{today}.json"
    s3.put_object(
        Bucket=DATA_BUCKET,
        Key=s3_key,
        Body=json.dumps(announcements, default=str),
    )

    # Store enriched announcements (with content) in DynamoDB
    safe_ann = json.loads(json.dumps(announcements[:15], default=str))  # ensure no floats
    # Ensure dataCompleteness map exists
    try:
        table.update_item(
            Key={"PK": f"STOCK#{symbol}", "SK": f"DATE#{today}"},
            UpdateExpression="SET dataCompleteness = if_not_exists(dataCompleteness, :empty_map)",
            ExpressionAttributeValues={":empty_map": {}},
        )
    except Exception:
        pass
    table.update_item(
        Key={"PK": f"STOCK#{symbol}", "SK": f"DATE#{today}"},
        UpdateExpression="SET announcements = :ann, dataCompleteness.announcements = :ok, rawDataS3Keys = list_append(if_not_exists(rawDataS3Keys, :empty), :keys)",
        ExpressionAttributeValues={
            ":ann": safe_ann,
            ":ok": True,
            ":keys": [s3_key],
            ":empty": [],
        },
    )

    return {"symbol": symbol, "count": len(announcements), "withContent": sum(1 for a in announcements if a.get("content")), "s3Key": s3_key}


def _extract_announcements(soup):
    """Extract announcements from the documents section of the company page."""
    tab = soup.find("div", id="company-announcements-tab")
    if not tab:
        return []

    results = []
    for li in tab.find_all("li", class_="overflow-wrap-anywhere"):
        link = li.find("a")
        if not link or not link.get("href"):
            continue

        pdf_url = link["href"]
        texts = list(link.stripped_strings)
        headline = texts[0] if texts else ""

        summary_el = link.find(class_="ink-600")
        summary = summary_el.get_text(strip=True) if summary_el else ""

        ann_date = _parse_date(summary)

        results.append({
            "date": ann_date,
            "headline": headline,
            "summary": summary,
            "pdfUrl": pdf_url,
            "type": _classify(headline),
        })

    return results


def _extract_pdf_text(url):
    """Download PDF and extract text content."""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=10)
        resp.raise_for_status()
        if len(resp.content) > 5_000_000:  # Skip PDFs > 5MB
            return ""
        reader = PdfReader(io.BytesIO(resp.content))
        pages = []
        for page in reader.pages[:5]:  # Cap at 5 pages
            text = page.extract_text()
            if text and _is_valid_text(text):
                pages.append(text)
        return "\n\n".join(pages)
    except Exception:
        return ""


def _is_valid_text(text):
    """Reject text with excessive non-Latin/non-ASCII characters (garbled PDF extraction)."""
    if not text:
        return False
    ascii_printable = sum(1 for c in text if c.isascii() or c in '₹%°')
    return ascii_printable / max(len(text), 1) > 0.5


def _parse_date(summary):
    """Extract date string from summary like '1d - ...' or '25 Mar - ...'."""
    if not summary:
        return ""
    parts = summary.split(" - ", 1)
    return parts[0].strip() if parts else ""


def _classify(headline):
    """Classify announcement type from headline text."""
    text = headline.lower()
    if any(w in text for w in ["financial result", "quarterly", "annual result"]):
        return "financial_results"
    if any(w in text for w in ["order", "contract", "awarded", "bagged", "secured", "received", "won"]):
        return "order_win"
    if any(w in text for w in ["acquisition", "merger", "amalgamation", "investment in", "stake"]):
        return "acquisition"
    if any(w in text for w in ["penalty", "sanction", "sebi order", "adjudication", "debarment", "ban", "fine"]):
        return "regulatory"
    if any(w in text for w in ["dividend", "buyback", "bonus", "split"]):
        return "corporate_action"
    if any(w in text for w in ["rating", "credit", "downgrade", "upgrade"]):
        return "credit_rating"
    if any(w in text for w in ["invest", "subsidiary", "rights issue", "capital", "fundraise", "qip", "preferential"]):
        return "investment"
    if any(w in text for w in ["board meeting", "meeting of board", "intimation"]):
        return "board_meeting"
    if any(w in text for w in ["investor presentation", "investor meet", "analyst meet"]):
        return "investor_presentation"
    if any(w in text for w in ["regulation", "sebi", "compliance", "lodr", "closure"]):
        return "general"  # routine compliance filings = noise
    return "general"
