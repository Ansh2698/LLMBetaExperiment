"""Profile processor: parses uploaded CSV valuation + research docs into structured company profiles."""

import csv
import hashlib
import io
import json
import os
import re
from decimal import Decimal

import boto3

DATA_BUCKET = os.environ.get("DATA_BUCKET", "")
s3 = boto3.client("s3")
bedrock = boto3.client("bedrock-runtime")


def handler(event, context):
    """Handle profile GET (read) and POST (upload)."""
    method = event.get("httpMethod", "POST")
    if method == "GET":
        path_params = event.get("pathParameters") or {}
        symbol = (path_params.get("symbol") or "").upper()
        if not symbol:
            return _resp(400, {"error": "symbol required"})
        profile = load_profile(symbol)
        if not profile:
            return _resp(404, {"error": f"No profile for {symbol}"})
        profile.pop("_last_hash", None)
        return _resp(200, profile)

    body = json.loads(event.get("body", "{}"))
    symbol = body.get("symbol", "").upper()
    doc_type = body.get("type", "valuation")
    content = body.get("content", "")

    if not symbol or not content:
        return _resp(400, {"error": "symbol and content required"})

    # Skip if same content was already uploaded
    content_hash = hashlib.md5(f"{symbol}:{doc_type}:{content}".encode()).hexdigest()
    existing_profile = load_profile(symbol)
    if existing_profile and existing_profile.get("_last_hash") == content_hash:
        return _resp(200, {"message": f"Profile unchanged for {symbol} — skipped reanalysis", "type": doc_type})

    if doc_type == "valuation":
        profile = parse_valuation_csv(symbol, content)
    else:
        profile = extract_research_profile(symbol, _strip_html(content))

    # Merge with existing profile
    if existing_profile:
        if doc_type == "valuation":
            existing_profile["valuation"] = profile.get("valuation", {})
            existing_profile["guidance"] = profile.get("guidance", {})
            existing_profile["notes"] = profile.get("notes", {})
            existing_profile["buying_table"] = profile.get("buying_table", {})
            profile = existing_profile
        else:
            existing_profile["business"] = profile.get("business", {})
            existing_profile["segments"] = profile.get("segments", [])
            existing_profile["growth_triggers"] = profile.get("growth_triggers", [])
            existing_profile["management_track_record"] = profile.get("management_track_record", "")
            existing_profile["competitive_advantages"] = profile.get("competitive_advantages", [])
            existing_profile["investment_thesis"] = profile.get("investment_thesis", "")
            profile = existing_profile

    profile["_last_hash"] = content_hash

    # Save to S3 and trigger reanalysis only if content changed
    s3.put_object(
        Bucket=DATA_BUCKET,
        Key=f"profiles/{symbol}.json",
        Body=json.dumps(profile, indent=2, default=str),
    )

    # Trigger single-stock reanalysis with updated profile
    _trigger_single_stock_analysis(symbol)

    return _resp(200, {"message": f"Profile saved for {symbol} — reanalysis triggered", "type": doc_type, "keys": list(profile.keys())})


def parse_valuation_csv(symbol, csv_text):
    """Parse valuation spreadsheet CSV into structured data — NO AI for numbers."""
    rows = list(csv.reader(io.StringIO(csv_text), delimiter="\t"))
    if not rows or max(len(r) for r in rows) <= 1:
        rows = list(csv.reader(io.StringIO(csv_text)))

    profile = {"symbol": symbol, "valuation": {}, "guidance": {}, "notes": {}, "buying_table": {}}

    years = []
    financials = {}
    buying_prices = {}
    notes_text = []
    share_counts = {}
    buying_col = None  # column index for "Buying Price" side table

    for row in rows:
        if not row or not any(cell.strip() for cell in row):
            continue

        label = row[0].strip().lower() if row else ""
        cells = [c.strip() for c in row]

        # Detect year headers and side-table columns
        if label in ("valuation", "") and any(re.match(r"20\d{2}", c) for c in cells):
            years = []
            for c in cells[1:]:
                if re.match(r"20\d{2}", c):
                    years.append(c)
                else:
                    break
            # Detect "Buying Price" side table column
            for idx, c in enumerate(cells):
                if "buying price" in c.lower():
                    buying_col = idx
                    break
            continue

        # Parse financial rows
        if years and len(cells) > 1:
            values = []
            for c in cells[1:len(years) + 1]:
                values.append(_parse_num(c))

            # Extract buying price side table (price, CAGR% on same row)
            if buying_col and buying_col < len(cells):
                price = _parse_num(cells[buying_col])
                cagr = cells[buying_col + 1].strip() if buying_col + 1 < len(cells) else ""
                if price and cagr and "%" in cagr:
                    buying_prices[cagr] = price

            if "sales" in label and "growth" not in label:
                financials["sales"] = dict(zip(years, values))
            elif "sales growth" in label:
                financials["sales_growth"] = dict(zip(years, values))
            elif "opm" in label or "operating margin" in label:
                financials["opm"] = dict(zip(years, values))
            elif "operating profit" in label:
                financials["operating_profit"] = dict(zip(years, values))
            elif "net profit" in label or label == "pat":
                financials["net_profit"] = dict(zip(years, values))
            elif label == "pe":
                financials["pe"] = dict(zip(years, values))
            elif "market cap" in label:
                financials["market_cap"] = dict(zip(years, values))
            elif "share price" in label:
                financials["share_price"] = dict(zip(years, values))
            elif "pat growth" in label:
                financials["pat_growth"] = dict(zip(years, values))
            elif "interest" in label:
                financials["interest"] = dict(zip(years, values))
            elif "depreciation" in label or "depriciation" in label:
                financials["depreciation"] = dict(zip(years, values))
            elif "tax" in label and "%" in label:
                financials["tax_rate"] = dict(zip(years, values))
            elif "pbt" in label:
                financials["pbt"] = dict(zip(years, values))

        # Buying price table
        if "buying price" in label:
            for c in cells[1:]:
                v = _parse_num(c)
                if v:
                    buying_prices["buying_price"] = v
        if "expected cagr" in label and len(cells) > 1:
            cagr_val = cells[1].strip()
            if "%" in str(cells[-1]) if len(cells) > 1 else "":
                pass
            # Parse buying price rows: price | CAGR%
            for i, c in enumerate(cells):
                v = _parse_num(c)
                if v and i > 0:
                    next_c = cells[i + 1].strip() if i + 1 < len(cells) else ""
                    if "%" in next_c:
                        buying_prices[next_c] = v

        # Share counts
        if re.match(r"20\d{2}", label):
            for c in cells[1:]:
                v = _parse_num(c)
                if v:
                    share_counts[label] = v
                    break

        # Collect free-text notes (capex, guidance, tracking)
        text = " ".join(c for c in cells if c.strip())
        if any(kw in text.lower() for kw in ["capex", "guidance", "acquisition", "track", "live by", "topline", "opm", "aspiration", "export", "tax rate", "asset turn"]):
            if len(text) > 10:
                notes_text.append(text)

    profile["valuation"] = financials
    profile["buying_table"] = buying_prices
    if share_counts:
        profile["valuation"]["share_count"] = share_counts

    # Use AI ONLY for the free-text notes extraction
    if notes_text:
        profile["notes"] = _extract_notes_with_ai(symbol, notes_text)
    else:
        profile["notes"] = {}

    # Extract guidance from notes
    for row in rows:
        cells = [c.strip() for c in row]
        text = " ".join(cells).lower()
        if "fy26 guidance" in text or "fy27 guidance" in text:
            profile["guidance"]["raw"] = " ".join(cells)
        if "3-4 year" in text or "post all capex" in text:
            profile["guidance"]["long_term_raw"] = " ".join(cells)

    return profile


def _extract_notes_with_ai(symbol, notes_lines):
    """Use AI ONLY for structuring free-text notes — not for numbers."""
    notes_text = "\n".join(notes_lines)
    prompt = f"""Extract structured notes from this investor's analysis of {symbol}.
These are free-text notes from a valuation spreadsheet.

NOTES:
{notes_text[:3000]}

Return JSON with:
{{
  "capex_plans": ["list of capex/expansion plans with timelines"],
  "acquisitions": ["list of acquisitions with details"],
  "management_guidance": {{"short_term": "FY26 guidance", "long_term": "3-4 year guidance"}},
  "tracking_items": ["items being tracked"],
  "tax_notes": "any tax structure notes",
  "export_trend": "export mix trend if mentioned",
  "key_assumptions": ["key assumptions underlying the valuation"]
}}
Return ONLY valid JSON."""

    try:
        payload = {
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": 1024,
            "system": "Return ONLY valid JSON.",
            "messages": [
                {"role": "user", "content": prompt},
                {"role": "assistant", "content": "{"},
            ],
        }
        resp = bedrock.invoke_model(
            modelId="us.anthropic.claude-3-5-haiku-20241022-v1:0",
            body=json.dumps(payload),
            contentType="application/json",
        )
        text = "{" + json.loads(resp["body"].read()).get("content", [{}])[0].get("text", "}")
        start = text.find("{")
        if start != -1:
            depth = 0
            for i in range(start, len(text)):
                if text[i] == "{": depth += 1
                elif text[i] == "}": depth -= 1
                if depth == 0:
                    return json.loads(text[start:i + 1])
    except Exception:
        pass
    return {"raw_notes": notes_lines[:10]}


def extract_research_profile(symbol, text):
    """Extract structured company profile from research document using AI."""
    prompt = f"""Extract a structured company profile from this research document for {symbol}.

DOCUMENT:
{text[:15000]}

Return JSON with:
{{
  "business": {{
    "overview": "2-3 line description of what the company does",
    "founded": "year if mentioned",
    "headquarters": "location if mentioned"
  }},
  "segments": [
    {{"name": "segment name", "revenue_share": "X%", "growth_driver": true/false, "notes": "brief"}}
  ],
  "growth_triggers": ["specific catalysts"],
  "competitive_advantages": ["moat factors"],
  "management_track_record": "how well they deliver on guidance",
  "key_risks": ["persistent risks"],
  "investment_thesis": "core thesis for owning this stock",
  "historical_concall_insights": [
    {{"quarter": "Q1FY25", "key_takeaway": "brief"}}
  ]
}}
Return ONLY valid JSON."""

    try:
        payload = {
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": 2048,
            "system": "Return ONLY valid JSON.",
            "messages": [
                {"role": "user", "content": prompt},
                {"role": "assistant", "content": "{"},
            ],
        }
        resp = bedrock.invoke_model(
            modelId="us.anthropic.claude-3-7-sonnet-20250219-v1:0",
            body=json.dumps(payload),
            contentType="application/json",
        )
        text_resp = "{" + json.loads(resp["body"].read()).get("content", [{}])[0].get("text", "}")
        start = text_resp.find("{")
        if start != -1:
            depth = 0
            for i in range(start, len(text_resp)):
                if text_resp[i] == "{": depth += 1
                elif text_resp[i] == "}": depth -= 1
                if depth == 0:
                    result = json.loads(text_resp[start:i + 1])
                    result["symbol"] = symbol
                    return result
    except Exception:
        pass
    return {"symbol": symbol, "business": {"overview": "Extraction failed"}}


def load_profile(symbol):
    """Load existing profile from S3."""
    try:
        resp = s3.get_object(Bucket=DATA_BUCKET, Key=f"profiles/{symbol}.json")
        return json.loads(resp["Body"].read())
    except Exception:
        return None


def _parse_num(s):
    """Parse number from CSV cell."""
    if not s:
        return None
    s = s.strip().replace(",", "").replace("%", "").replace("₹", "")
    try:
        return float(s)
    except (ValueError, TypeError):
        return None


def _strip_html(text):
    """Strip HTML tags and decode entities to readable plain text."""
    import re
    # Remove everything before <body> and after </body>
    body_match = re.search(r'<body[^>]*>(.*)</body>', text, re.DOTALL | re.IGNORECASE)
    if body_match:
        text = body_match.group(1)
    # Remove script/style blocks
    text = re.sub(r'<(script|style|template)[^>]*>.*?</\1>', '', text, flags=re.DOTALL | re.IGNORECASE)
    # Replace block tags with newlines
    text = re.sub(r'<(?:p|div|br|h[1-6]|li|tr|hr)[^>]*/?>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'</(?:p|div|h[1-6]|li|tr|td|th)>', '\n', text, flags=re.IGNORECASE)
    # Add tab between table cells
    text = re.sub(r'<td[^>]*>', '\t', text, flags=re.IGNORECASE)
    # Strip remaining tags
    text = re.sub(r'<[^>]+>', '', text)
    # Decode HTML entities
    import html
    text = html.unescape(text)
    # Clean up whitespace
    lines = text.split('\n')
    return '\n'.join(line.strip() for line in lines if line.strip())


def _trigger_single_stock_analysis(symbol):
    """Invoke analyzer Lambda directly for just this stock."""
    fn_name = os.environ.get("ANALYZER_FUNCTION_NAME")
    if not fn_name:
        return
    try:
        lam = boto3.client("lambda")
        lam.invoke(
            FunctionName=fn_name,
            InvocationType="Event",  # async — don't block the upload response
            Payload=json.dumps({"symbols": [symbol]}),
        )
    except Exception:
        pass  # Don't fail profile upload if trigger fails


def _resp(code, body):
    return {
        "statusCode": code,
        "headers": {"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"},
        "body": json.dumps(body, default=str),
    }
