"""AI Analysis Engine: reads prompt configs from S3, runs Bedrock analysis, synthesizes results."""

import json
import os
import re
from datetime import date
from decimal import Decimal

import boto3
import context_manager


def _sanitize_for_dynamo(obj):
    """Recursively convert floats to Decimals for DynamoDB."""
    if isinstance(obj, float):
        return Decimal(str(obj))
    if isinstance(obj, dict):
        return {k: _sanitize_for_dynamo(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_for_dynamo(i) for i in obj]
    return obj

ANALYSIS_TABLE = os.environ["ANALYSIS_TABLE"]
CONCALL_TABLE = os.environ["CONCALL_TABLE"]
DATA_BUCKET = os.environ["DATA_BUCKET"]
PROMPTS_PREFIX = os.environ.get("PROMPTS_PREFIX", "prompts/")

dynamodb = boto3.resource("dynamodb")
s3 = boto3.client("s3")
bedrock = boto3.client("bedrock-runtime")
analysis_table = dynamodb.Table(ANALYSIS_TABLE)
concall_table = dynamodb.Table(CONCALL_TABLE)


def handler(event, context):
    """Analyze one or more stocks using the extensible prompt system."""
    symbols = event.get("symbols", [])
    analysis_date = event.get("date") or str(date.today())
    results = {}
    for symbol in symbols:
        try:
            results[symbol] = analyze(symbol, event.get("stock_meta", {}).get(symbol, {}), analysis_date)
        except Exception as e:
            results[symbol] = {"error": str(e)}
    return results


def analyze(symbol, meta, analysis_date=None):
    """Run all active prompts then synthesizer for a single stock."""
    today = analysis_date or str(date.today())

    # Load prompt config
    config = _load_json_from_s3(f"{PROMPTS_PREFIX}_config.json")
    active_prompts = config.get("active_prompts", [])
    default_model = config.get("default_model", "anthropic.claude-3-sonnet-20240229-v1:0")
    overrides = config.get("prompt_overrides", {})

    # Load collected data from DynamoDB
    stock_data = _get_stock_data(symbol, today)
    concall_data = _get_concall_data(symbol)

    # Determine data completeness
    data_completeness = stock_data.get("dataCompleteness", {})
    has_concall = bool(concall_data["latest"] and len(concall_data["latest"]) > 500)
    has_announcements = bool(stock_data.get("announcements")) or data_completeness.get("announcements", False)

    # Process concall: structured extraction instead of raw transcript
    if has_concall:
        concall_data = _process_concall(concall_data, symbol, meta, config)

    # Build template variables
    variables = _build_variables(symbol, meta, stock_data, concall_data)

    # Load and inject accumulated context
    sector = meta.get("industry", "Unknown")
    accumulated_context = context_manager.build_context_injection(symbol, sector)
    variables["accumulated_context"] = accumulated_context

    # Inject investor profile (full + prompt-specific excerpts)
    full_investor_profile = _load_investor_profile()
    variables["investor_profile"] = full_investor_profile

    # Inject company profile (valuation model + research)
    company_profile = _load_company_profile(symbol)
    variables["company_profile"] = _format_company_profile(company_profile) if company_profile else "No company profile uploaded."

    # Run each active prompt — skip prompts with insufficient data
    prompt_results = {}
    skipped_prompts = {}
    for prompt_id in active_prompts:
        # Check if we have the data this prompt needs
        skip_reason = _should_skip_prompt(prompt_id, has_concall, has_announcements)
        if skip_reason:
            skipped_prompts[prompt_id] = skip_reason
            continue

        try:
            prompt_cfg = _load_json_from_s3(f"{PROMPTS_PREFIX}{prompt_id}.json")
            model = overrides.get(prompt_id, {}).get("model") or prompt_cfg.get("model") or default_model
            variables["investor_profile"] = _get_profile_excerpt(full_investor_profile, prompt_id)
            filled = _fill_template(prompt_cfg["prompt_template"], variables)
            response = _invoke_bedrock(model, filled)
            prompt_results[prompt_id] = response
        except Exception as e:
            prompt_results[prompt_id] = {"alert_level": "green", "summary": f"Error: {e}", "details": ""}

    # Run synthesizer (gets full investor profile)
    variables["investor_profile"] = full_investor_profile
    synth_id = config.get("synthesizer", "synthesizer")
    synth_cfg = _load_json_from_s3(f"{PROMPTS_PREFIX}{synth_id}.json")
    synth_vars = {
        **variables,
        "all_prompt_results": json.dumps(prompt_results, indent=2),
        "skipped_prompts": json.dumps(skipped_prompts) if skipped_prompts else "None",
        "data_completeness": json.dumps({
            "price_data": True,
            "announcements": has_announcements,
            "concall": has_concall,
            "valuation": bool(stock_data.get("valuationData")),
        }),
    }
    synth_filled = _fill_template(synth_cfg["prompt_template"], synth_vars)
    synth_model = synth_cfg.get("model") or default_model
    synth_result = _invoke_bedrock(synth_model, synth_filled)

    # Second pass: valuation + confidence enrichment
    try:
        synth_result = _enrich_valuation_confidence(
            synth_result, symbol, meta, variables, prompt_results,
            has_concall, has_announcements, stock_data, synth_model,
        )
        print(f"Enrichment OK for {symbol}: keys={list(synth_result.keys())}, has_cb={'confidence_breakdown' in synth_result}, has_va={'valuation_analysis' in synth_result}")
    except Exception as e:
        import traceback
        print(f"Enrichment failed for {symbol}: {e}\n{traceback.format_exc()}")

    # Store results in DynamoDB
    overall_alert = synth_result.get("overall_alert_level", "green")
    analysis_table.update_item(
        Key={"PK": f"STOCK#{symbol}", "SK": f"DATE#{today}"},
        UpdateExpression="SET overallAlertLevel = :al, summary = :s, actionRecommendation = :ar, promptResults = :pr, skippedPrompts = :sp, dataCompleteness = :dc, synthesizerResult = :sr",
        ExpressionAttributeValues={
            ":al": overall_alert,
            ":s": synth_result.get("summary", ""),
            ":ar": synth_result.get("action_recommendation", ""),
            ":pr": _sanitize_for_dynamo(prompt_results),
            ":sp": skipped_prompts or None,
            ":dc": {
                "price": True,
                "announcements": has_announcements,
                "concall": has_concall,
                "valuation": bool(stock_data.get("valuationData")),
            },
            ":sr": _sanitize_for_dynamo(synth_result),
        },
    )

    # Update persistent context memory
    try:
        ctx_model = config.get("context_extraction_model", "us.anthropic.claude-3-5-haiku-20241022-v1:0")
        context_manager.update_stock_context(symbol, meta, prompt_results, overall_alert, ctx_model, stock_data=stock_data)
    except Exception:
        pass

    return {
        "symbol": symbol,
        "overallAlertLevel": overall_alert,
        "summary": synth_result.get("summary", ""),
        "promptResults": prompt_results,
        "skippedPrompts": skipped_prompts or None,
    }



def _enrich_valuation_confidence(synth_result, symbol, meta, variables, prompt_results, has_concall, has_announcements, stock_data, model_id):
    """Second-pass: focused call for valuation analysis and calibrated confidence."""
    sector = meta.get("industry", "Unknown")
    vd = stock_data.get("valuationData", {})
    scores = synth_result.get("signal_scores", {})

    # Count signal conflicts
    score_vals = [s.get("score", 0) for s in scores.values() if isinstance(s, dict)]
    pos = sum(1 for s in score_vals if float(s) > 0)
    neg = sum(1 for s in score_vals if float(s) < 0)
    conflicts = min(pos, neg)

    # Compute confidence via formula
    data_sources = sum([True, has_announcements, has_concall, bool(vd)])
    data_score = 0.30 if data_sources == 4 else 0.20 if data_sources == 3 else 0.10
    alignment_score = 0.40 if conflicts == 0 else 0.30 if conflicts == 1 else 0.20 if conflicts == 2 else 0.10
    ctx = variables.get("accumulated_context", "")
    context_score = 0.15 if "No prior context" in ctx else 0.30 if "↑" in ctx or "↓" in ctx else 0.20
    confidence = round(data_score + alignment_score + context_score, 2)

    synth_result["confidence"] = confidence
    synth_result["confidence_breakdown"] = {
        "data_score": str(data_score),
        "alignment_score": str(alignment_score),
        "context_score": str(context_score),
        "calculation": f"{data_score} + {alignment_score} + {context_score} = {confidence}",
    }

    # Focused valuation call — ALWAYS run to ensure correct method + calculation
    vd = stock_data.get("valuationData", {})
    # Extract richer guidance from concall results
    concall_guidance = ""
    concall_pr = prompt_results.get("concall_comparison", {})
    if isinstance(concall_pr, dict):
        for gk in ["guidance_status", "summary"]:
            if concall_pr.get(gk):
                concall_guidance += str(concall_pr[gk])[:300] + "\n"
        # Also extract key_changes and focus_areas for guidance context
        kc = concall_pr.get("key_changes", [])
        if isinstance(kc, list) and kc:
            concall_guidance += "Key changes: " + "; ".join(str(c) for c in kc[:5]) + "\n"
        mgmt_tone = concall_pr.get("management_tone", {})
        if isinstance(mgmt_tone, dict) and mgmt_tone.get("current"):
            concall_guidance += f"Management tone: {mgmt_tone['current']}\n"

    # Also check announcement results for order/guidance info
    ann_pr = prompt_results.get("announcement_check", {})
    if isinstance(ann_pr, dict):
        ann_summary = ann_pr.get("summary", "")
        if ann_summary:
            concall_guidance += f"Announcements: {str(ann_summary)[:300]}\n"

    val_facts = []

    # Use screener TTM as primary source (more current than yfinance)
    fd = stock_data.get("fundamentalsData", {})
    ttm = fd.get("ttm", {}) if fd else {}

    if ttm.get("revenue"):
        val_facts.append(f"TTM Revenue (screener): ₹{float(ttm['revenue']):.0f} Cr")
    elif vd.get("totalRevenue") is not None:
        val_facts.append(f"TTM Revenue (yfinance): ₹{float(vd['totalRevenue'])/10000000:.0f} Cr")

    if ttm.get("net_profit"):
        val_facts.append(f"TTM Net Profit (screener): ₹{float(ttm['net_profit']):.0f} Cr")
    elif vd.get("marketCap") and vd.get("trailingPE") and float(vd["trailingPE"]) > 0:
        val_facts.append(f"TTM Net Profit (derived): ₹{float(vd['marketCap'])/float(vd['trailingPE'])/10000000:.0f} Cr")

    if ttm.get("ebitda"):
        val_facts.append(f"TTM EBITDA (screener): ₹{float(ttm['ebitda']):.0f} Cr")
    elif vd.get("ebitda") is not None:
        val_facts.append(f"TTM EBITDA (yfinance): ₹{float(vd['ebitda'])/10000000:.0f} Cr")

    if ttm.get("opm_pct"):
        val_facts.append(f"OPM: {ttm['opm_pct']}%")
    if ttm.get("profit_margin_pct"):
        val_facts.append(f"Profit Margin: {ttm['profit_margin_pct']}%")
    elif vd.get("profitMargins") is not None:
        val_facts.append(f"Profit Margin (yfinance): {float(vd['profitMargins'])*100:.1f}%")

    # These only come from yfinance
    if vd.get("trailingPE") is not None: val_facts.append(f"Trailing PE: {float(vd['trailingPE']):.1f}")
    if vd.get("forwardPE") is not None: val_facts.append(f"Forward PE: {float(vd['forwardPE']):.1f}")
    if vd.get("priceToBook") is not None: val_facts.append(f"P/B: {float(vd['priceToBook']):.2f}")
    if vd.get("enterpriseToEbitda") is not None: val_facts.append(f"EV/EBITDA: {float(vd['enterpriseToEbitda']):.1f}")
    if vd.get("debtToEquity") is not None:
        de_pct = float(vd['debtToEquity'])
        de_ratio = de_pct / 100  # yfinance returns D/E as percentage, convert to ratio
        val_facts.append(f"D/E ratio: {de_ratio:.2f}x (i.e., {de_pct:.1f}%)")
    if vd.get("revenueGrowth") is not None: val_facts.append(f"Revenue Growth: {float(vd['revenueGrowth'])*100:.1f}%")
    if vd.get("earningsGrowth") is not None: val_facts.append(f"Earnings Growth: {float(vd['earningsGrowth'])*100:.1f}%")
    if vd.get("returnOnEquity") is not None: val_facts.append(f"ROE: {float(vd['returnOnEquity'])*100:.1f}%")
    if vd.get("marketCap") is not None: val_facts.append(f"Market Cap: ₹{float(vd['marketCap'])/10000000:.0f} Cr")

    ctx = context_manager.load_stock_context(symbol)
    val_history = ctx.get("valuation_snapshots", [])
    hist_str = ""
    if val_history:
        hist_str = "Historical valuations:\n" + "\n".join(
            f"  {s.get('date','?')}: PE={s.get('pe','?')} fwdPE={s.get('forward_pe','?')} EV/EBITDA={s.get('ev_ebitda','?')} PB={s.get('pb','?')}"
            for s in val_history[-4:] if isinstance(s, dict))

    kr = fd.get("keyRatios", {}) if fd else {}
    median_str = ""
    if kr.get("medianPE"): median_str += f"Median PE (3-year): {kr['medianPE']}\n"
    if kr.get("medianEVEBITDA"): median_str += f"Median EV/EBITDA (3-year): {kr['medianEVEBITDA']}\n"

    # Get company profile for investor's own projections
    company_profile = variables.get("company_profile", "")

    # Compute dynamic FY labels based on current date
    today_date = date.today()
    # Indian FY: April to March. If we're in Jan-Mar, current FY ends this March. If Apr-Dec, current FY ends next March.
    if today_date.month <= 3:
        current_fy = today_date.year  # e.g., Jan 2027 → FY27 (Apr 2026 - Mar 2027)
    else:
        current_fy = today_date.year + 1  # e.g., Apr 2026 → FY27 (Apr 2026 - Mar 2027)
    next_fy = current_fy + 1
    next_next_fy = current_fy + 2
    fy_current = f"FY{current_fy % 100}"
    fy_next = f"FY{next_fy % 100}"
    fy_next2 = f"FY{next_next_fy % 100}"

    # Get quarterly results for FY26 estimation
    qr = fd.get("quarterlyResults", []) if fd else []
    qr_str = ""
    if isinstance(qr, list) and qr:
        qr_lines = []
        for q in qr[:8]:
            if isinstance(q, dict) and q.get("quarter"):
                parts = [f"{q['quarter']}:"]
                if q.get("revenue"): parts.append(f"Rev={q['revenue']}")
                if q.get("net_profit"): parts.append(f"PAT={q['net_profit']}")
                if q.get("operating_profit"): parts.append(f"OP={q['operating_profit']}")
                if q.get("opm_pct"): parts.append(f"OPM={q['opm_pct']}%")
                qr_lines.append(" ".join(parts))
        if qr_lines:
            qr_str = "Quarterly Results (latest first):\n  " + "\n  ".join(qr_lines)

    val_prompt = f"""Use ONLY the numbers below. Do NOT invent any numbers.

{meta.get('companyName', symbol)} ({symbol}) | {sector} | Price: ₹{variables.get('current_price', 'N/A')}

ACTUAL DATA (TTM from screener.in):
{chr(10).join(val_facts)}
{median_str}{hist_str}
{qr_str}
{('Concall/announcement guidance: ' + concall_guidance) if concall_guidance else 'No management guidance available from concalls.'}

CRITICAL DATE CONTEXT: Today is {str(today_date)}. Indian financial year: April to March.
- {fy_current} = April {current_fy-1} to March {current_fy}. This FY JUST ENDED but Q4 (Jan-Mar {current_fy}) results are likely NOT out yet.
- {fy_next} = April {current_fy} to March {next_fy}. This FY just STARTED.
- {fy_next2} = April {next_fy} to March {next_next_fy}.

WARNING: TTM from screener = last 4 reported quarters. This is NOT {fy_current} full year.
Example: If Q4 {fy_current} results are not out, TTM = Q4 of PREVIOUS FY + Q1+Q2+Q3 of {fy_current}.
You MUST check the quarterly data to see which quarters are available.

TASK: Produce a 3-YEAR VALUATION ({fy_current}, {fy_next}, {fy_next2}).

STEP 1 — ESTIMATE {fy_current} FULL YEAR:
- Look at the quarterly results data. Identify which quarters belong to {fy_current} (Apr {current_fy-1} to Mar {current_fy}).
- Indian quarter mapping: Q1=Jun, Q2=Sep, Q3=Dec, Q4=Mar
- Count how many {fy_current} quarters are available in the data.

ADAPTIVE ESTIMATION BASED ON QUARTERS AVAILABLE:

IF 4 QUARTERS AVAILABLE (all actual):
  Sum directly. Label: "4Q actual"

IF 3 QUARTERS AVAILABLE (Q4 missing — typically Apr-Jun):
  Estimate Q4 using this priority:
  1. Management full-year guidance: Q4 = guidance - 3Q actual
  2. Sequential trend: if clear uptrend (Q3 > Q2), Q4 = Q3. If downtrend, Q4 = Q3 × 0.9. If any Q was negative but recovering, Q4 = avg of positive quarters.
  3. YoY: Q4 = last year Q4 × (3Q this year / 3Q last year). Skip if last year Q4 was negative or growth < 0.5x.
  Label: "3Q actual + Q4 estimated (method used)"

IF 2 QUARTERS AVAILABLE (Q3+Q4 missing — typically Jul-Sep):
  Rely MORE on management guidance:
  1. If management guided full-year number: use it directly.
  2. If management guided growth rate: previous FY actual × (1 + guided growth). Apply 20% haircut.
  3. Fallback: annualize 2Q: (Q1+Q2) / 2 × 4 with 20% haircut.
  Label: "2Q actual + 2Q from guidance/annualized — MEDIUM CONFIDENCE"

IF 1 QUARTER AVAILABLE (Q2+Q3+Q4 missing — typically Oct-Dec):
  Rely PRIMARILY on management guidance:
  1. If management guided full-year number: use it with 10% haircut.
  2. If management guided growth rate: previous FY actual × (1 + guided growth × 0.8).
  3. Fallback: previous FY actual × 1.1 (assume modest growth).
  Label: "1Q actual + 3Q from guidance — LOW CONFIDENCE"

IF 0 QUARTERS AVAILABLE (FY just started):
  Use management guidance entirely:
  1. If guidance available: use it with 20% haircut.
  2. If no guidance: previous FY actual with trailing growth rate × 0.8.
  Label: "Fully estimated from guidance — LOW CONFIDENCE"

- Do NOT use TTM as {fy_current}. Calculate from actual quarterly data.
- State clearly: how many quarters are actual, how remaining were estimated, which method.

STEP 2 — ESTIMATE {fy_next} and {fy_next2}:
- Use management guidance as BASE for growth rate
- Apply 20% haircut on guidance (multiply growth by 0.8) — conservative approach
- If management consistently delivers on guidance: apply 10% haircut instead
- If no guidance available: use {fy_current} growth rate over previous FY with 20% haircut
- {fy_next}: Apply conservative growth to {fy_current} estimate
- {fy_next2}: Apply same conservative growth to {fy_next}

STEP 2 — SELECT VALUATION METHOD (use D/E RATIO as the PRIMARY decision factor):
1. Banks/NBFCs/insurance/housing finance → P/B (by ROE)
2. D/E ratio > 0.5x (check the "D/E ratio: X.XXx" value in data) → EV/EBITDA (high debt distorts PE)
   Examples: hospitals, telecom, infra, airlines, real estate with D/E > 0.5x
3. D/E ratio ≤ 0.5x → PE (debt is manageable, earnings are clean)
   This includes: manufacturing, electrical equipment, consumer, IT, FMCG, pharma

IMPORTANT: The D/E ratio is shown as "D/E ratio: 0.05x (i.e., 5.5%)" — use the RATIO (0.05x), NOT the percentage.
- QPOWER D/E=0.05x → PE (negligible debt)
- RISHABH D/E=0.15x → PE (low debt)
- APOLLOHOSP D/E=0.84x → EV/EBITDA (high debt)

STEP 3 — CALCULATE FAIR VALUE FOR EACH YEAR:
For PE: Fair Value = Estimated EPS × Fair PE multiple
For EV/EBITDA: Fair EV = Estimated EBITDA × Fair EV/EBITDA → minus net debt → per share
For P/B: Fair Value = Estimated Book Value × Fair P/B

Return ONLY JSON:
{{
  "method": "PE|PB|EV_EBITDA",
  "method_reason": "why this method for THIS company",
  "fair_multiple": "Xx (source: 3-year median / framework)",
  "current_price": "₹{variables.get('current_price', 'N/A')}",
  "management_guidance": {{
    "revenue": "management's revenue guidance if available, else empty string",
    "ebitda_margin": "margin guidance if available, else empty string",
    "pat_growth": "profit growth guidance if available, else empty string",
    "capex": "capex plans if mentioned, else empty string",
    "other": "any other forward guidance, else empty string",
    "source": "which concall quarter or announcement this came from",
    "reliability": "high (consistently delivers) | medium | low (often misses) | unknown"
  }},
  "ttm_fy26": {{
    "metric_value": "₹X Cr ({fy_current} full year PAT/EBITDA)",
    "quarters_actual": 3,
    "quarters_estimated": 1,
    "quarters_used": "Q1(Jun)=₹A (actual) + Q2(Sep)=₹B (actual) + Q3(Dec)=₹C (actual) + Q4(Mar)=₹D (estimated via [method])",
    "estimation_method": "mgmt guidance | sequential trend | YoY growth | annualized | fully from guidance",
    "confidence": "HIGH (3-4Q actual) | MEDIUM (2Q actual) | LOW (0-1Q actual)"
  }},
  "fy27": {{
    "estimated_metric": "₹X Cr",
    "metric_reasoning": "{fy_current}=₹Y, mgmt guidance=Z%, with 20% haircut=W%, so {fy_next}=₹X",
    "fair_value_per_share": "₹X",
    "upside_downside": "+X%/-X%"
  }},
  "fy28": {{
    "estimated_metric": "₹X Cr",
    "metric_reasoning": "{fy_next}=₹Y, growth=Z%, with 20% haircut=W%, so {fy_next2}=₹X",
    "fair_value_per_share": "₹X",
    "upside_downside": "+X%/-X%"
  }},
  "verdict": "undervalued|fairly_valued|overvalued",
  "summary": "One-line: Current price ₹CMP vs {fy_next} fair ₹X (+Y%) and {fy_next2} fair ₹Z (+W%)"
}}

CRITICAL RULES:
- You MUST include "fy27" and "fy28" objects. Non-negotiable. These represent {fy_next} and {fy_next2}.
- You MUST include "ttm_fy26" with quarters_actual, quarters_estimated, quarters_used (showing each quarter as actual/estimated), and confidence level.
- Do NOT use TTM directly as {fy_current}. Calculate from actual quarterly data.
- You MUST include "management_guidance" with whatever guidance is available.
- Base ALL forward estimates on management guidance with 20% haircut, NOT on any investor-uploaded model.
- If no management guidance exists, use trailing growth with 20% haircut and state it.
- ALWAYS label each quarter as (actual) or (estimated via method) in quarters_used."""

    val_result = _invoke_bedrock(model_id, val_prompt)
    if isinstance(val_result, dict) and not val_result.get("_parse_error"):
        synth_result["valuation_analysis"] = val_result

        # Sync top-level fields with enrichment valuation (single source of truth)
        fy27 = val_result.get("fy27", {})
        if isinstance(fy27, dict) and fy27.get("fair_value_per_share"):
            synth_result["valuation_view"] = val_result.get("summary", synth_result.get("valuation_view", ""))
            td = synth_result.get("trade_decision", {})
            if isinstance(td, dict):
                td["target_price"] = fy27.get("fair_value_per_share", td.get("target_price", ""))
                synth_result["trade_decision"] = td

    # Cross-validation summary
    concall_alert = prompt_results.get("concall_comparison", {}).get("alert_level", "")
    tech_alert = prompt_results.get("technical_analysis", {}).get("alert_level", "")
    ann_alert = prompt_results.get("announcement_check", {}).get("alert_level", "")
    cross_checks = []
    if concall_alert == "green" and tech_alert == "red":
        cross_checks.append("CONFLICT: Concall bullish but technicals bearish — prioritizing capital preservation")
    if concall_alert == "red" and tech_alert == "green":
        cross_checks.append("CONFLICT: Fundamentals deteriorating but chart looks good — high risk of delayed repricing")
    if not cross_checks:
        cross_checks.append(f"Signals broadly aligned: concall={concall_alert}, tech={tech_alert}, ann={ann_alert}")
    synth_result["cross_validation"] = "; ".join(cross_checks)

    return synth_result

def _should_skip_prompt(prompt_id, has_concall, has_announcements):
    """Return skip reason if prompt lacks required data, else None."""
    if prompt_id == "concall_comparison" and not has_concall:
        return "No concall transcript available for this stock"
    if prompt_id == "announcement_check" and not has_announcements:
        return "No announcements found for this stock"
    if prompt_id == "policy_impact" and not has_announcements:
        return "No announcement/policy data available"
    return None


def _get_stock_data(symbol, today):
    """Fetch today's analysis record from DynamoDB."""
    resp = analysis_table.get_item(Key={"PK": f"STOCK#{symbol}", "SK": f"DATE#{today}"})
    return resp.get("Item", {})


def _get_concall_data(symbol):
    """Fetch the two most recent concalls from DynamoDB."""
    resp = concall_table.query(
        KeyConditionExpression=boto3.dynamodb.conditions.Key("PK").eq(f"STOCK#{symbol}"),
        ScanIndexForward=False,
        Limit=2,
    )
    items = resp.get("Items", [])
    latest_text = _load_text_from_s3(items[0]["s3Key"]) if items else ""
    previous_text = _load_text_from_s3(items[1]["s3Key"]) if len(items) > 1 else ""
    return {
        "latest": latest_text,
        "previous": previous_text,
        "latest_quarter": items[0].get("quarter", "") if items else "",
        "previous_quarter": items[1].get("quarter", "") if len(items) > 1 else "",
    }


def _process_concall(concall_data, symbol, meta, config):
    """Extract structured intelligence from raw concall transcripts via chunked extraction."""
    model = config.get("context_extraction_model", "us.anthropic.claude-3-5-haiku-20241022-v1:0")
    for key in ("latest", "previous"):
        raw = concall_data.get(key, "")
        if not raw or len(raw) < 500:
            continue
        # 3-window chunking: opening (mgmt commentary), middle (segment details), closing (Q&A)
        if len(raw) > 25000:
            chunk = raw[:10000] + "\n\n--- SEGMENT DETAILS (MIDDLE) ---\n\n" + raw[len(raw)//2 - 4000:len(raw)//2 + 4000] + "\n\n--- Q&A SECTION ---\n\n" + raw[-8000:]
        elif len(raw) > 15000:
            chunk = raw[:8000] + "\n\n--- MIDDLE ---\n\n" + raw[len(raw)//2 - 3000:len(raw)//2 + 3000] + "\n\n--- Q&A ---\n\n" + raw[-6000:]
        else:
            chunk = raw

        prompt = f"""Extract structured intelligence from this earnings call transcript for {meta.get('companyName', symbol)} ({symbol}).

TRANSCRIPT:
{chunk[:20000]}

Return a JSON object with these fields (use empty string or [] if not found):
{{
  "revenue_guidance": "management's forward revenue guidance with specific numbers",
  "margin_guidance": "EBITDA/operating margin guidance",
  "revenue_growth_stated": "stated YoY revenue growth %",
  "ebitda_margin_stated": "stated EBITDA margin %",
  "profit_growth_stated": "stated YoY PAT/net profit growth %",
  "order_book": "current order book size and pipeline",
  "capex_plan": "capital expenditure plans and timeline",
  "demand_outlook": "management's view on demand",
  "management_tone": "bullish/cautiously_optimistic/neutral/cautious/bearish",
  "tone_evidence": "specific quotes or language that indicate the tone",
  "key_positives": ["list of positive highlights with numbers where available"],
  "key_concerns": ["list of concerns or risks raised"],
  "guidance_vs_previous": "upgraded/maintained/downgraded/not_comparable",
  "red_flags": ["any contradictions, evasive answers, or hidden risks"],
  "strategic_initiatives": ["new products, markets, or plans mentioned"],
  "working_capital_commentary": "any mention of cash flow or working capital",
  "segment_performance": "brief summary of how each business segment performed",
  "debt_commentary": "any mention of debt levels, repayment, or leverage targets",
  "competitive_positioning": "any mention of market share, competitive advantages"
}}

Return ONLY valid JSON."""

        try:
            result = _invoke_bedrock(model, prompt)
            if isinstance(result, dict) and not result.get("_parse_error"):
                concall_data[f"{key}_structured"] = json.dumps(result, indent=2)
        except Exception:
            pass
    return concall_data


def _build_variables(symbol, meta, stock_data, concall_data):
    """Build the template variable dict from all collected data."""
    td = stock_data.get("technicalData", {})
    vd = stock_data.get("valuationData", {})
    fd = stock_data.get("fundamentalsData", {})
    announcements = stock_data.get("announcements", [])

    # Format announcements with content for richer prompt input
    formatted_announcements = []
    for ann in announcements:
        entry = f"[{ann.get('date', '')}] [{ann.get('type', 'general')}] {ann.get('headline', '')}"
        if ann.get('summary'):
            entry += f"\n  Summary: {ann['summary']}"
        if ann.get('content'):
            entry += f"\n  Content: {ann['content'][:3000]}"
        formatted_announcements.append(entry)

    # Format valuation data
    valuation_str = "No valuation data available"
    if vd:
        parts = []
        field_labels = {
            "trailingPE": "Trailing PE", "forwardPE": "Forward PE", "priceToBook": "P/B",
            "marketCap": "Market Cap", "enterpriseValue": "EV", "enterpriseToEbitda": "EV/EBITDA",
            "revenueGrowth": "Revenue Growth", "earningsGrowth": "Earnings Growth",
            "profitMargins": "Profit Margin", "operatingMargins": "Operating Margin",
            "returnOnEquity": "ROE", "debtToEquity": "D/E", "totalRevenue": "Revenue",
            "ebitda": "EBITDA", "freeCashflow": "Free Cash Flow",
        }
        for k, label in field_labels.items():
            v = vd.get(k)
            if v is not None:
                if k in ("revenueGrowth", "earningsGrowth", "profitMargins", "operatingMargins", "returnOnEquity"):
                    parts.append(f"{label}: {float(v)*100:.1f}%")
                elif k in ("marketCap", "enterpriseValue", "totalRevenue", "ebitda", "freeCashflow"):
                    parts.append(f"{label}: ₹{float(v)/10000000:.0f} Cr")
                else:
                    parts.append(f"{label}: {float(v):.2f}")
        valuation_str = " | ".join(parts) if parts else "No valuation data available"

    # Format technical extras
    tech_extras = ""
    if td.get("dma50"):
        tech_extras += f"\n- 50 DMA: ₹{td['dma50']}"
    if td.get("support"):
        tech_extras += f"\n- Nearest Support: ₹{td['support']}"
    if td.get("resistance"):
        tech_extras += f"\n- Nearest Resistance: ₹{td['resistance']}"
    if td.get("supportLevels"):
        levels = td["supportLevels"]
        if isinstance(levels, list) and levels:
            tech_extras += f"\n- Support Levels (S1→S3): {', '.join('₹' + str(s) for s in levels)}"
    if td.get("resistanceLevels"):
        levels = td["resistanceLevels"]
        if isinstance(levels, list) and levels:
            tech_extras += f"\n- Resistance Levels (R1→R3): {', '.join('₹' + str(r) for r in levels)}"
    if td.get("atr"):
        tech_extras += f"\n- ATR (14): {td['atr']}"
    if td.get("relativeStrength"):
        tech_extras += f"\n- Relative Strength vs Nifty: {td['relativeStrength']}"
    if td.get("volumeAtBreak"):
        tech_extras += f"\n- Volume at Support Break: {td['volumeAtBreak']}"
    te = stock_data.get("technicalEvents", [])
    if te:
        tech_extras += f"\n- Recent Events: {', '.join(str(e) for e in te)}"

    # Use structured concall if available, else raw
    # Format fundamentals data
    fundamentals_str = "No fundamentals data available"
    if fd:
        parts = []
        sh = fd.get("shareholding", {})
        if sh:
            sh_parts = []
            if sh.get("promoter_pct") is not None:
                sh_parts.append(f"Promoter: {sh['promoter_pct']}%")
            if sh.get("fii_pct") is not None:
                sh_parts.append(f"FII: {sh['fii_pct']}%")
            if sh.get("dii_pct") is not None:
                sh_parts.append(f"DII: {sh['dii_pct']}%")
            if sh.get("public_pct") is not None:
                sh_parts.append(f"Public: {sh['public_pct']}%")
            if sh_parts:
                parts.append("Shareholding: " + " | ".join(sh_parts))
        qr = fd.get("quarterlyResults", [])
        if qr:
            parts.append("Quarterly Results (recent first):")
            for q in qr[:4]:
                line = f"  {q.get('quarter','?')}: Rev={q.get('revenue','?')} | OP={q.get('operating_profit','?')} | PAT={q.get('net_profit','?')} | OPM={q.get('opm_pct','?')}%"
                parts.append(line)
        ins = fd.get("insiderTrades", [])
        if ins:
            parts.append("Recent Insider/Bulk Deals:")
            for t in ins[:3]:
                parts.append(f"  [{t.get('type','')}] {t.get('headline','')}")
        kr = fd.get("keyRatios", {})
        if kr:
            kr_parts = []
            if kr.get("medianPE") is not None:
                kr_parts.append(f"Median PE (3yr): {kr['medianPE']}")
            if kr.get("medianEVEBITDA") is not None:
                kr_parts.append(f"Median EV/EBITDA (3yr): {kr['medianEVEBITDA']}")
            if kr.get("stockPE") is not None:
                kr_parts.append(f"Stock PE: {kr['stockPE']}")
            if kr.get("roe") is not None:
                kr_parts.append(f"ROE: {kr['roe']}%")
            if kr.get("roce") is not None:
                kr_parts.append(f"ROCE: {kr['roce']}%")
            if kr_parts:
                parts.append("Key Ratios: " + " | ".join(kr_parts))
        fundamentals_str = "\n".join(parts) if parts else "No fundamentals data available"

    latest_concall = concall_data.get("latest_structured") or concall_data["latest"][:50000] or "No concall data available"
    previous_concall = concall_data.get("previous_structured") or concall_data["previous"][:50000] or "No previous concall data available"

    return {
        "stock_symbol": symbol,
        "company_name": meta.get("companyName", symbol),
        "sector": meta.get("industry", "Unknown"),
        "current_price": str(td.get("currentPrice", "N/A")),
        "dma_200": str(td.get("dma200", "N/A")),
        "rsi": str(td.get("rsi", "N/A")),
        "volume_avg": str(td.get("volumeAvg30d", "N/A")),
        "volume_today": str(td.get("volumeToday", "N/A")),
        "days_below_200dma": str(td.get("daysBelowDma200", "0")),
        "stage": str(td.get("stage", "unknown")),
        "tech_extras": tech_extras,
        "valuation_data": valuation_str,
        "fundamentals_data": fundamentals_str,
        "announcements": "\n\n".join(formatted_announcements) if formatted_announcements else "No announcements available",
        "latest_concall": latest_concall if isinstance(latest_concall, str) else json.dumps(latest_concall, indent=2),
        "previous_concall": previous_concall if isinstance(previous_concall, str) else json.dumps(previous_concall, indent=2),
        "latest_quarter": concall_data["latest_quarter"] or "Latest",
        "previous_quarter": concall_data["previous_quarter"] or "Previous",
    }


def _fill_template(template, variables):
    """Fill prompt template placeholders with variable values."""
    result = template
    for key, value in variables.items():
        result = result.replace(f"{{{key}}}", str(value))
    return result


def _invoke_bedrock(model_id, prompt):
    """Call Bedrock model and parse JSON response."""
    if "anthropic." in model_id:
        payload = {
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": 8192,
            "system": "You are a financial analyst. Return ONLY a single valid JSON object with ALL fields from the requested schema. No markdown.",
            "messages": [
                {"role": "user", "content": prompt},
                {"role": "assistant", "content": "{"},
            ],
        }
    else:
        payload = {
            "inferenceConfig": {"maxTokens": 8192},
            "messages": [{"role": "user", "content": [{"text": prompt}]}],
        }

    resp = bedrock.invoke_model(modelId=model_id, body=json.dumps(payload), contentType="application/json")
    resp_body = json.loads(resp["body"].read())

    if "anthropic." in model_id:
        text = "{" + resp_body.get("content", [{}])[0].get("text", "}")
    else:
        text = resp_body.get("output", {}).get("message", {}).get("content", [{}])[0].get("text", "{}")

    return _extract_json(text)


def _extract_json(text):
    """Robustly extract JSON object from LLM response text."""
    # 1. Direct parse
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # 2. Markdown code block
    match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass

    # 3. Find outermost { } using brace counting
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

    return {"alert_level": "yellow", "summary": text[:1000], "details": "", "_parse_error": True}


def _load_json_from_s3(key):
    """Load and parse a JSON file from S3."""
    resp = s3.get_object(Bucket=DATA_BUCKET, Key=key)
    return json.loads(resp["Body"].read())



def _load_company_profile(symbol):
    """Load company profile from S3 if it exists."""
    try:
        resp = s3.get_object(Bucket=DATA_BUCKET, Key=f"profiles/{symbol}.json")
        return json.loads(resp["Body"].read())
    except Exception:
        return None


def _format_company_profile(profile):
    """Format company profile for prompt injection — selective, compact."""
    if not profile:
        return ""
    parts = []

    # Valuation model
    val = profile.get("valuation", {})
    if val:
        parts.append("INVESTOR'S VALUATION MODEL:")
        for metric in ["sales", "net_profit", "opm", "pe", "share_price", "pat_growth"]:
            data = val.get(metric, {})
            if data:
                items = [f"{y}:{v}" for y, v in sorted(data.items()) if v is not None]
                if items:
                    label = metric.replace("_", " ").title()
                    parts.append(f"  {label}: {' | '.join(items)}")

    # Buying table
    bt = profile.get("buying_table", {})
    if bt:
        parts.append("  Buying prices: " + ", ".join(f"₹{v} at {k}" for k, v in bt.items() if v))

    # Guidance
    guidance = profile.get("guidance", {})
    notes = profile.get("notes", {})
    mg = notes.get("management_guidance", {})
    if mg:
        if mg.get("short_term"):
            parts.append(f"  FY26 Guidance: {mg['short_term']}")
        if mg.get("long_term"):
            parts.append(f"  Long-term Guidance: {mg['long_term']}")

    # Capex and acquisitions
    capex = notes.get("capex_plans", [])
    if capex:
        parts.append("  Capex: " + "; ".join(str(c) if isinstance(c, str) else c.get("name", str(c)) if isinstance(c, dict) else str(c) for c in capex[:3]))
    acq = notes.get("acquisitions", [])
    if acq:
        parts.append("  Acquisitions: " + "; ".join(
            f"{a['name']} ({a.get('value','?')})" if isinstance(a, dict) else str(a) for a in acq[:3]
        ))

    # Key assumptions
    assumptions = notes.get("key_assumptions", [])
    if assumptions:
        parts.append("  Key assumptions: " + "; ".join(str(a) for a in assumptions[:3]))

    # Research profile sections
    biz = profile.get("business", {})
    if biz.get("overview"):
        parts.append(f"\nBUSINESS: {biz['overview']}")
    segs = profile.get("segments", [])
    if segs:
        parts.append("SEGMENTS: " + " | ".join(f"{s.get('name','?')} ({s.get('revenue_share','?')})" for s in segs[:5]))
    triggers = profile.get("growth_triggers", [])
    if triggers:
        parts.append("GROWTH TRIGGERS: " + "; ".join(triggers[:4]))
    thesis = profile.get("investment_thesis", "")
    if thesis:
        parts.append(f"INVESTOR THESIS: {thesis}")
    advantages = profile.get("competitive_advantages", [])
    if advantages:
        parts.append("MOAT: " + "; ".join(advantages[:3]))
    track = profile.get("management_track_record", "")
    if track:
        parts.append(f"MGMT TRACK RECORD: {track}")

    return "\n".join(parts)[:3000] if parts else ""

def _get_profile_excerpt(full_profile, prompt_id):
    """Return prompt-specific investor profile excerpt to reduce noise."""
    if prompt_id == "policy_impact":
        # Policy only needs: investment style, core filters, alert mapping
        lines = full_profile.split("\n")
        keep = []
        skip_sections = {"## Stage-Based Entry/Exit System", "## Hard Stop-Loss Rule", "## Re-Entry Rules", "## Valuation Framework", "## Profit Booking"}
        skipping = False
        for line in lines:
            if any(line.startswith(s) for s in skip_sections):
                skipping = True
                continue
            if line.startswith("## ") and skipping:
                skipping = False
            if not skipping:
                keep.append(line)
        return "\n".join(keep)
    if prompt_id == "technical_analysis":
        # Technical gets nothing (not injected in template anyway)
        return ""
    # announcement_check, concall_comparison: full profile
    return full_profile


def _load_investor_profile():
    """Load investor profile from S3."""
    try:
        resp = s3.get_object(Bucket=DATA_BUCKET, Key="prompts/investor-profile.md")
        return resp["Body"].read().decode("utf-8")
    except Exception:
        return "No investor profile configured."


def _load_text_from_s3(key):
    """Load text content from S3."""
    try:
        resp = s3.get_object(Bucket=DATA_BUCKET, Key=key)
        return resp["Body"].read().decode("utf-8")
    except Exception:
        return ""
# updated Sun Apr  5 15:03:25 IST 2026
# deploy Sun Apr  5 16:32:26 IST 2026
# deploy Sun Apr  5 16:35:48 IST 2026
# force Tue Apr  7 00:36:56 IST 2026
