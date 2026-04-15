"""Context Memory Manager: persistent per-stock and per-sector intelligence."""

import json
import os
import re
from datetime import date
from decimal import Decimal

import boto3

CONTEXT_TABLE = os.environ.get("CONTEXT_TABLE", "StockMaster-Context")
DATA_BUCKET = os.environ.get("DATA_BUCKET", "")

dynamodb = boto3.resource("dynamodb")
bedrock = boto3.client("bedrock-runtime")
context_table = dynamodb.Table(CONTEXT_TABLE)


def load_stock_context(symbol):
    """Load accumulated stock intelligence from Context table."""
    try:
        resp = context_table.get_item(Key={"PK": f"STOCK#{symbol}", "SK": "CONTEXT#latest"})
        return resp.get("Item", {}).get("context", {})
    except Exception:
        return {}


def load_sector_context(sector):
    """Load shared sector intelligence from Context table."""
    try:
        resp = context_table.get_item(Key={"PK": f"SECTOR#{sector}", "SK": "CONTEXT#latest"})
        return resp.get("Item", {}).get("context", {})
    except Exception:
        return {}


def build_context_injection(symbol, sector):
    """Build prioritized context injection with structured comparison table."""
    stock_ctx = load_stock_context(symbol)
    sector_ctx = load_sector_context(sector)

    if not stock_ctx and not sector_ctx:
        return "No prior context available — this is the first analysis run for this stock."

    parts = []

    # SECTION 1: Structured comparison table from REAL data
    qm = stock_ctx.get("quarterly_metrics", [])
    if isinstance(qm, list) and len(qm) >= 2:
        prev, curr = qm[-2], qm[-1]
        if isinstance(prev, dict) and isinstance(curr, dict):
            parts.append("QUARTERLY TREND COMPARISON:")
            parts.append("| Metric          | Previous         | Current          | Trend |")
            parts.append("|-----------------|------------------|------------------|-------|")
            for key, label in [("revenue_growth", "Revenue Growth"), ("ebitda_margin", "EBITDA Margin"), ("pat_growth", "PAT Growth")]:
                p_val = prev.get(key, "?")
                c_val = curr.get(key, "?")
                try:
                    trend = "↑" if float(c_val) > float(p_val) else "↓" if float(c_val) < float(p_val) else "→"
                except (ValueError, TypeError):
                    trend = "?"
                parts.append(f"| {label:15} | {str(p_val):16}% | {str(c_val):16}% | {trend}     |")
            parts.append("")

    # Valuation history from REAL data
    vs = stock_ctx.get("valuation_snapshots", [])
    if isinstance(vs, list) and len(vs) >= 2:
        parts.append("VALUATION HISTORY (from yfinance):")
        for snap in vs[-4:]:
            if isinstance(snap, dict):
                parts.append(f"  {snap.get('date','?')}: PE={snap.get('pe','?')} EV/EBITDA={snap.get('ev_ebitda','?')} MCap=₹{snap.get('market_cap_cr','?')}Cr")
        parts.append("")

    # Alert + tone trends
    if stock_ctx.get("alert_history"):
        history = [str(x) for x in stock_ctx["alert_history"][-6:]]
        parts.append(f"Alert trend: {' → '.join(history)}")
    if stock_ctx.get("management_tone_history"):
        tones = [str(x) for x in stock_ctx["management_tone_history"][-3:]]
        parts.append(f"Tone trend: {' → '.join(tones)}")
    if stock_ctx.get("guidance_tracking"):
        gt = stock_ctx["guidance_tracking"]
        if isinstance(gt, str):
            parts.append(f"Guidance trajectory: {gt}")
        elif isinstance(gt, dict):
            for k, v in gt.items():
                parts.append(f"Guidance ({k}): {v}")
    if stock_ctx.get("earnings_trajectory"):
        parts.append(f"Earnings trajectory: {stock_ctx['earnings_trajectory']}")

    # Red flags (capped at 5)
    flags = stock_ctx.get("unresolved_red_flags", [])
    if flags:
        parts.append("")
        parts.append("⚠ ACTIVE RED FLAGS:")
        for f in flags[:5]:
            parts.append(f"  - {f}")

    # Watch items
    if stock_ctx.get("investor_watch_items"):
        parts.append("")
        parts.append("👁 WATCH ITEMS:")
        for w in stock_ctx["investor_watch_items"][:5]:
            parts.append(f"  - {w}")

    # Key facts (structured, with category and recency)
    key_facts = stock_ctx.get("key_facts", [])
    if isinstance(key_facts, list) and key_facts:
        # Filter expired facts at injection time too
        active = []
        for f in key_facts:
            if not isinstance(f, dict):
                continue
            fact_date = f.get("date", "2020-01-01")
            ttl = int(f.get("ttl_days", 90))
            try:
                days_old = (date.today() - date.fromisoformat(fact_date)).days
                if days_old <= ttl:
                    active.append(f)
            except (ValueError, TypeError):
                active.append(f)
        if active:
            # Group by category
            by_cat = {}
            for f in active:
                cat = f.get("category", "event")
                by_cat.setdefault(cat, []).append(f)
            parts.append("")
            parts.append("KEY INTELLIGENCE:")
            cat_labels = {"risk": "⚠ Risks", "catalyst": "🚀 Catalysts", "guidance": "📊 Guidance", "event": "📌 Events", "strategic_shift": "🔄 Strategic"}
            for cat in ["catalyst", "guidance", "risk", "strategic_shift", "event"]:
                items = by_cat.get(cat, [])
                if items:
                    parts.append(f"  {cat_labels.get(cat, cat)}:")
                    for f in items[:3]:
                        age = ""
                        try:
                            days = (date.today() - date.fromisoformat(f.get("date", ""))).days
                            if days > 0:
                                age = f" ({days}d ago)"
                        except (ValueError, TypeError):
                            pass
                        parts.append(f"    - {f.get('text', '?')}{age}")

    # Price levels
    pl = stock_ctx.get("price_levels", {})
    if isinstance(pl, dict):
        if pl.get("support"):
            parts.append(f"Historical support: {pl['support']}")
        if pl.get("resistance"):
            parts.append(f"Historical resistance: {pl['resistance']}")

    # Sector context
    if sector_ctx:
        parts.append("")
        if sector_ctx.get("sector_health"):
            parts.append(f"Sector: {sector_ctx['sector_health']}")
        if sector_ctx.get("common_headwinds"):
            parts.append("Headwinds: " + "; ".join(sector_ctx["common_headwinds"][:2]))

    result = "\n".join(parts)
    return result[:3500] if result else "No prior context available."


def _sanitize(obj):
    """Convert floats to Decimal for DynamoDB."""
    if isinstance(obj, float):
        return Decimal(str(obj))
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize(i) for i in obj]
    return obj


def update_stock_context(symbol, meta, prompt_results, overall_alert, model_id="us.anthropic.claude-3-5-haiku-20241022-v1:0", stock_data=None):
    """Update context using REAL data for quantitative fields, AI only for qualitative."""
    existing = load_stock_context(symbol)
    today = str(date.today())

    # ── QUANTITATIVE: computed from actual data, NO AI ──
    new_context = existing.copy() if existing else {}

    # Alert history — append from actual result
    alert_history = new_context.get("alert_history", [])
    alert_history.append(overall_alert)
    new_context["alert_history"] = alert_history[-8:]

    # Valuation snapshots — from actual yfinance data
    if stock_data:
        vd = stock_data.get("valuationData", {})
        td = stock_data.get("technicalData", {})
        if vd:
            snap = {"date": today}
            if vd.get("trailingPE") is not None:
                snap["pe"] = str(round(float(vd["trailingPE"]), 1))
            if vd.get("forwardPE") is not None:
                snap["forward_pe"] = str(round(float(vd["forwardPE"]), 1))
            if vd.get("enterpriseToEbitda") is not None:
                snap["ev_ebitda"] = str(round(float(vd["enterpriseToEbitda"]), 1))
            if vd.get("priceToBook") is not None:
                snap["pb"] = str(round(float(vd["priceToBook"]), 2))
            if vd.get("marketCap") is not None:
                snap["market_cap_cr"] = str(round(float(vd["marketCap"]) / 10000000, 0))
            snapshots = new_context.get("valuation_snapshots", [])
            # Avoid duplicate for same date
            snapshots = [s for s in snapshots if isinstance(s, dict) and s.get("date") != today]
            snapshots.append(snap)
            new_context["valuation_snapshots"] = snapshots[-6:]

        # Quarterly metrics — from actual screener.in fundamentals data
        fd = stock_data.get("fundamentalsData", {})
        qr = fd.get("quarterlyResults", []) if fd else []
        if qr and isinstance(qr, list) and len(qr) > 0:
            latest_q = qr[0]  # Most recent quarter
            if isinstance(latest_q, dict) and latest_q.get("quarter"):
                existing_quarters = {m.get("quarter") for m in new_context.get("quarterly_metrics", []) if isinstance(m, dict)}
                if latest_q["quarter"] not in existing_quarters:
                    metric = {"quarter": latest_q["quarter"]}
                    if latest_q.get("opm_pct") is not None:
                        metric["ebitda_margin"] = str(latest_q["opm_pct"])
                    if latest_q.get("revenue") is not None and len(qr) > 3:
                        prev_rev = qr[3].get("revenue")  # YoY comparison
                        if prev_rev and float(prev_rev) > 0:
                            metric["revenue_growth"] = str(round((float(latest_q["revenue"]) / float(prev_rev) - 1) * 100, 1))
                    metrics = new_context.get("quarterly_metrics", [])
                    metrics.append(metric)
                    new_context["quarterly_metrics"] = metrics[-6:]

        # Technical patterns — from actual data
        if td:
            new_context["technical_patterns"] = {
                "stage": str(td.get("stage", "unknown")),
                "rsi": str(round(float(td.get("rsi", 0)), 1)) if td.get("rsi") else "?",
                "days_below_dma": str(td.get("daysBelowDma200", 0)),
                "relative_strength": str(td.get("relativeStrength", "unknown")),
            }

        # Price levels — from actual data
        if td.get("support") is not None or td.get("resistance") is not None:
            pl = new_context.get("price_levels", {})
            if td.get("support") is not None:
                support_list = pl.get("support", [])
                if not isinstance(support_list, list):
                    support_list = []
                new_val = str(round(float(td["support"]), 0))
                if new_val not in [str(s) for s in support_list]:
                    support_list.append(new_val)
                pl["support"] = support_list[-3:]
            if td.get("resistance") is not None:
                resist_list = pl.get("resistance", [])
                if not isinstance(resist_list, list):
                    resist_list = []
                new_val = str(round(float(td["resistance"]), 0))
                if new_val not in [str(s) for s in resist_list]:
                    resist_list.append(new_val)
                pl["resistance"] = resist_list[-3:]
            new_context["price_levels"] = pl

    # ── QUALITATIVE: AI extraction for tone, themes, red flags ──
    try:
        qualitative = _extract_qualitative(model_id, symbol, meta, prompt_results, overall_alert, existing)
        if isinstance(qualitative, dict):
            # Merge qualitative fields only
            for key in ["management_tone_history", "guidance_tracking", "earnings_trajectory",
                        "investor_watch_items"]:
                if key in qualitative:
                    new_context[key] = qualitative[key]

            # Key facts: merge new with existing, expire old ones
            existing_facts = new_context.get("key_facts", [])
            new_facts = qualitative.get("key_facts", [])
            if isinstance(new_facts, list):
                # Ensure each fact has required fields
                for f in new_facts:
                    if isinstance(f, dict):
                        f.setdefault("date", today)
                        f.setdefault("ttl_days", 90)
                        f.setdefault("confidence", 0.7)
                        f.setdefault("category", "event")
                merged_facts = (existing_facts if isinstance(existing_facts, list) else []) + new_facts
                # Expire old facts based on ttl_days
                active_facts = []
                for f in merged_facts:
                    if not isinstance(f, dict):
                        continue
                    fact_date = f.get("date", "2020-01-01")
                    ttl = int(f.get("ttl_days", 90))
                    try:
                        days_old = (date.today() - date.fromisoformat(fact_date)).days
                        if days_old <= ttl:
                            active_facts.append(f)
                    except (ValueError, TypeError):
                        active_facts.append(f)  # Keep if date unparseable
                # Cap at 20 facts, prioritize by recency then confidence
                active_facts.sort(key=lambda f: (f.get("date", ""), float(f.get("confidence", 0))), reverse=True)
                new_context["key_facts"] = active_facts[:20]

            # Red flags: merge and deduplicate, cap at 5
            new_flags = qualitative.get("unresolved_red_flags", [])
            if isinstance(new_flags, list):
                new_context["unresolved_red_flags"] = new_flags[:5]

            # Resolved items
            resolved = qualitative.get("resolved_items", [])
            if isinstance(resolved, list):
                existing_resolved = new_context.get("resolved_items", [])
                new_context["resolved_items"] = (existing_resolved + resolved)[-5:]
    except Exception:
        pass

    new_context["last_updated"] = today
    sanitized = _sanitize(new_context)

    context_table.put_item(Item={"PK": f"STOCK#{symbol}", "SK": "CONTEXT#latest", "context": sanitized})
    context_table.put_item(Item={"PK": f"STOCK#{symbol}", "SK": f"CONTEXT#{today}", "context": sanitized})


def _extract_qualitative(model_id, symbol, meta, prompt_results, overall_alert, existing):
    """AI extraction for QUALITATIVE fields only — structured schema with expiry."""
    existing_tone = existing.get("management_tone_history", [])
    existing_flags = existing.get("unresolved_red_flags", [])
    today = str(date.today())

    prompt = f"""Extract QUALITATIVE intelligence from today's stock analysis.

Stock: {symbol} ({meta.get('companyName', symbol)})
Alert: {overall_alert}
Date: {today}

Today's analysis (summary only):
{json.dumps({k: v.get('summary', '') if isinstance(v, dict) else str(v)[:200] for k, v in prompt_results.items()}, indent=2, default=str)[:4000]}

Previous tone history: {existing_tone[-4:]}
Previous red flags: {existing_flags[:5]}

Return JSON with ONLY these fields:
{{
  "management_tone_history": ["append today's tone to this array, keep last 6: bullish/cautiously_optimistic/neutral/cautious/bearish"],
  "guidance_tracking": "one-line trend string like 'Revenue: 25% → 21% → 15%'",
  "earnings_trajectory": "one-line: accelerating/stable/decelerating/declining",
  "key_facts": [
    {{
      "category": "risk | catalyst | guidance | event | strategic_shift",
      "text": "concise fact",
      "date": "{today}",
      "ttl_days": 90,
      "confidence": 0.8
    }}
  ],
  "unresolved_red_flags": ["max 5 UNIQUE flags — remove resolved ones, deduplicate similar ones"],
  "resolved_items": ["items from previous flags that are now resolved"],
  "investor_watch_items": ["3-5 specific items to check next time"]
}}

For key_facts:
- ttl_days: 30 for short-term events, 90 for guidance/catalysts, 180 for strategic shifts
- confidence: 0.5-1.0 based on how certain the fact is
- Extract max 5 NEW facts from today's analysis
- Do NOT repeat facts already in previous context

CRITICAL: Do NOT include any numbers, valuations, PE ratios, market caps, or financial metrics.
Those are tracked separately from actual data sources.
Return ONLY valid JSON."""

    return _invoke_extraction(model_id, prompt)


def update_sector_context(sector, stock_results_map):
    """Synthesize sector-level context from multiple stock analyses.

    Aggregation logic:
    - Collects alert levels from all stocks in sector
    - Computes sector health from alert distribution (>50% green = healthy)
    - Identifies common themes across stocks via AI
    - Tracks which stocks contributed and when
    """
    existing = load_sector_context(sector)
    today = str(date.today())

    summaries = []
    alert_counts = {"green": 0, "yellow": 0, "red": 0}
    contributing_stocks = []
    for sym, result in stock_results_map.items():
        if isinstance(result, dict) and "overallAlertLevel" in result:
            alert = result.get("overallAlertLevel", "green")
            alert_counts[alert] = alert_counts.get(alert, 0) + 1
            contributing_stocks.append(sym)
            summaries.append(f"{sym}: alert={alert}, summary={result.get('summary', '')[:200]}")

    if not summaries:
        return

    prompt = f"""Synthesize sector-level intelligence from these stock analyses.

Sector: {sector}
Date: {today}
Stocks analyzed: {', '.join(contributing_stocks)}
Alert distribution: {alert_counts}

Stock analyses:
{chr(10).join(summaries)}

Previous sector context:
{json.dumps(existing, indent=2, default=str)[:3000] if existing else 'None — first run'}

Return JSON with:
{{
  "sector_health": "one-line assessment based on alert distribution and trends",
  "common_tailwinds": ["positive factors shared across multiple stocks"],
  "common_headwinds": ["negative factors shared across multiple stocks"],
  "divergent_stocks": ["stocks that diverge from sector trend and why"],
  "sector_trend": "improving | stable | deteriorating"
}}

Return ONLY valid JSON."""

    try:
        new_context = _invoke_extraction("us.anthropic.claude-3-5-haiku-20241022-v1:0", prompt)
    except Exception:
        new_context = existing or {}

    new_context["last_updated"] = today
    new_context["contributing_stocks"] = contributing_stocks
    new_context["alert_distribution"] = alert_counts
    sanitized = _sanitize(new_context)

    context_table.put_item(Item={"PK": f"SECTOR#{sector}", "SK": "CONTEXT#latest", "context": sanitized})
    context_table.put_item(Item={"PK": f"SECTOR#{sector}", "SK": f"CONTEXT#{today}", "context": sanitized})


def _invoke_extraction(model_id, prompt):
    """Call Bedrock for context extraction and parse JSON response."""
    if "anthropic." in model_id:
        payload = {
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": 2048,
            "system": "Return ONLY valid JSON. No markdown, no explanation.",
            "messages": [
                {"role": "user", "content": prompt},
                {"role": "assistant", "content": "{"},
            ],
        }
    else:
        payload = {
            "inferenceConfig": {"maxTokens": 2048},
            "messages": [{"role": "user", "content": [{"text": prompt}]}],
        }

    resp = bedrock.invoke_model(modelId=model_id, body=json.dumps(payload), contentType="application/json")
    body = json.loads(resp["body"].read())

    if "anthropic." in model_id:
        text = "{" + body.get("content", [{}])[0].get("text", "}")
    else:
        text = body.get("output", {}).get("message", {}).get("content", [{}])[0].get("text", "{}")

    # Brace-counting extraction
    start = text.find("{")
    if start != -1:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except json.JSONDecodeError:
                        break
    return json.loads(text)
