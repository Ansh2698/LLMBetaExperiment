import json
import os
from datetime import date

from helpers import api_response, put_item, delete_item, query_items
from nse_symbols import validate_nse_symbol

TABLE_NAME = os.environ["PORTFOLIO_TABLE"]


def handler(event, context):
    method = event["httpMethod"]
    if method == "GET":
        return list_stocks(event)
    if method == "POST":
        return add_stock(event)
    if method == "DELETE":
        return remove_stock(event)
    return api_response(405, {"error": "Method not allowed"})


def add_stock(event):
    try:
        body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return api_response(400, {"error": "Invalid JSON"})

    symbol = body.get("symbol", "").upper().strip()
    if not symbol:
        return api_response(400, {"error": "symbol is required"})

    stock_info = validate_nse_symbol(symbol)
    if not stock_info:
        return api_response(400, {"error": f"Invalid NSE symbol: {symbol}"})

    item = {
        "PK": "USER#default",
        "SK": f"STOCK#{symbol}",
        "symbol": symbol,
        "companyName": stock_info["name"],
        "industry": stock_info["industry"],
        "addedDate": str(date.today()),
    }
    put_item(TABLE_NAME, item)

    # Trigger full pipeline (collect + analyze) for just this stock
    _trigger_pipeline_for_stock(symbol, stock_info)

    return api_response(200, {"message": f"Added {symbol} — analysis started", "stock": item})


def _trigger_pipeline_for_stock(symbol, stock_info):
    """Start Step Functions pipeline for a single newly added stock."""
    sfn_arn = os.environ.get("STATE_MACHINE_ARN")
    if not sfn_arn:
        return
    try:
        import boto3
        from datetime import datetime
        sfn = boto3.client("stepfunctions")
        # Pass pre-built portfolio so the orchestrator step still works
        # The orchestrator will return all stocks, but that's fine —
        # we start a dedicated execution for the new stock
        sfn.start_execution(
            stateMachineArn=sfn_arn,
            name=f"new-{symbol}-{datetime.utcnow().strftime('%Y%m%d-%H%M%S')}",
            input=json.dumps({
                "portfolio": {
                    "symbols": [symbol],
                    "stock_meta": {
                        symbol: {
                            "companyName": stock_info["name"],
                            "industry": stock_info["industry"],
                        }
                    }
                }
            }),
        )
    except Exception:
        pass  # Don't fail the add if pipeline trigger fails


def remove_stock(event):
    symbol = event.get("pathParameters", {}).get("symbol", "").upper().strip()
    if not symbol:
        return api_response(400, {"error": "symbol is required"})
    delete_item(TABLE_NAME, {"PK": "USER#default", "SK": f"STOCK#{symbol}"})
    return api_response(200, {"message": f"Removed {symbol}"})


def list_stocks(event):
    items = query_items(TABLE_NAME, "USER#default")
    stocks = [
        {
            "symbol": i.get("symbol", ""),
            "companyName": i.get("companyName", ""),
            "industry": i.get("industry", "Unknown"),
            "addedDate": i.get("addedDate", ""),
        }
        for i in items
    ]
    return api_response(200, {"stocks": stocks})
