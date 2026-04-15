"""Get portfolio: returns stock list for Step Functions pipeline."""

import os
import boto3

PORTFOLIO_TABLE = os.environ["PORTFOLIO_TABLE"]
dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(PORTFOLIO_TABLE)


def handler(event, context):
    # If portfolio already provided in input (single-stock trigger), pass through
    if "portfolio" in event and event["portfolio"].get("symbols"):
        return event["portfolio"]

    resp = table.query(
        KeyConditionExpression=boto3.dynamodb.conditions.Key("PK").eq("USER#default")
    )
    items = resp.get("Items", [])
    symbols = [i["symbol"] for i in items]
    stock_meta = {
        i["symbol"]: {
            "companyName": i.get("companyName", i["symbol"]),
            "industry": i.get("industry", "Unknown"),
        }
        for i in items
    }
    return {"symbols": symbols, "stock_meta": stock_meta}
