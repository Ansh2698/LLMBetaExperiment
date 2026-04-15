"""Analysis results API: list all and get per-symbol analysis with history support."""

import json
import os
from datetime import date, timedelta

import boto3
from boto3.dynamodb.conditions import Key, Attr
from helpers import api_response

ANALYSIS_TABLE = os.environ["ANALYSIS_TABLE"]

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(ANALYSIS_TABLE)


def handler(event, context):
    method = event["httpMethod"]
    path_params = event.get("pathParameters") or {}
    symbol = path_params.get("symbol")
    qs = event.get("queryStringParameters") or {}

    if method == "GET" and symbol:
        if qs.get("history") == "true":
            return get_history(symbol.upper(), int(qs.get("days", "30")))
        return get_analysis(symbol.upper(), qs.get("date"))
    if method == "GET":
        return list_analysis(event)
    return api_response(405, {"error": "Method not allowed"})


def list_analysis(event):
    """Return latest analysis for all stocks on a given date."""
    qs = event.get("queryStringParameters") or {}
    target_date = qs.get("date", str(date.today()))

    # Paginated scan to handle large datasets
    items = []
    scan_kwargs = {
        "FilterExpression": Attr("SK").eq(f"DATE#{target_date}"),
        "ProjectionExpression": "PK, SK, overallAlertLevel, summary, actionRecommendation, technicalData, promptResults, dataCompleteness, skippedPrompts, valuationData, synthesizerResult, collected_at",
    }
    while True:
        resp = table.scan(**scan_kwargs)
        items.extend(resp.get("Items", []))
        if "LastEvaluatedKey" not in resp:
            break
        scan_kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]

    # If no results for target date, find the most recent date with results
    if not items and target_date == str(date.today()):
        items = _find_latest_results()

    results = [_format(item) for item in items]
    results.sort(key=lambda r: {"red": 0, "yellow": 1, "green": 2}.get(r["overallAlertLevel"], 3))

    actual_date = items[0]["SK"].replace("DATE#", "") if items else target_date
    # Find the latest collected_at timestamp across all stocks
    collected_times = [item.get("collected_at", "") for item in items if item.get("collected_at")]
    last_updated = max(collected_times) if collected_times else None
    return api_response(200, {"date": actual_date, "results": results, "lastUpdated": last_updated})


def get_analysis(symbol, target_date=None):
    """Return latest analysis for a specific stock."""
    if target_date:
        resp = table.get_item(Key={"PK": f"STOCK#{symbol}", "SK": f"DATE#{target_date}"})
        item = resp.get("Item")
    else:
        # Get the most recent analysis for this stock
        resp = table.query(
            KeyConditionExpression=Key("PK").eq(f"STOCK#{symbol}"),
            ScanIndexForward=False,
            Limit=1,
        )
        items = resp.get("Items", [])
        item = items[0] if items else None

    if not item:
        return api_response(404, {"error": f"No analysis found for {symbol}"})
    return api_response(200, _format(item))


def get_history(symbol, days=30):
    """Return analysis history for a stock over the last N days."""
    start_date = str(date.today() - timedelta(days=days))
    resp = table.query(
        KeyConditionExpression=Key("PK").eq(f"STOCK#{symbol}") & Key("SK").between(f"DATE#{start_date}", f"DATE#{date.today()}"),
        ScanIndexForward=False,
    )
    items = resp.get("Items", [])
    results = [_format(item) for item in items]
    return api_response(200, {"symbol": symbol, "history": results})


def _find_latest_results():
    """Find the most recent date that has analysis results."""
    for i in range(1, 8):
        d = str(date.today() - timedelta(days=i))
        items = []
        scan_kwargs = {
            "FilterExpression": Attr("SK").eq(f"DATE#{d}"),
            "ProjectionExpression": "PK, SK, overallAlertLevel, summary, actionRecommendation, technicalData, promptResults, dataCompleteness, skippedPrompts, valuationData, synthesizerResult, collected_at",
        }
        while True:
            resp = table.scan(**scan_kwargs)
            items.extend(resp.get("Items", []))
            if "LastEvaluatedKey" not in resp:
                break
            scan_kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
        if items:
            return items
    return []


def _to_number(v):
    """Convert to float if numeric, otherwise return as string."""
    try:
        return float(v)
    except (ValueError, TypeError):
        return v


def _format(item):
    """Format a DynamoDB item for API response."""
    td = item.get("technicalData", {})
    vd = item.get("valuationData", {})
    dc = item.get("dataCompleteness", {})
    sr = item.get("synthesizerResult", {})
    return {
        "symbol": item["PK"].replace("STOCK#", ""),
        "date": item["SK"].replace("DATE#", ""),
        "overallAlertLevel": item.get("overallAlertLevel", "green"),
        "summary": item.get("summary", ""),
        "actionRecommendation": item.get("actionRecommendation", ""),
        "synthesizerResult": {k: _to_number(v) if isinstance(v, (int, float)) else v for k, v in sr.items()} if sr else {},
        "promptResults": item.get("promptResults", {}),
        "technicalData": {k: _to_number(v) for k, v in td.items()} if td else {},
        "valuationData": {k: _to_number(v) for k, v in vd.items()} if vd else {},
        "dataCompleteness": dc if dc else None,
        "skippedPrompts": item.get("skippedPrompts"),
        "pipelineError": item.get("pipelineError"),
    }
# updated Sun Apr  5 15:03:25 IST 2026
