"""Upload handler: accepts concall PDF via API Gateway, stores in S3, extracts text."""

import base64
import json
import os
from datetime import date

import boto3

from helpers import api_response

CONCALL_TABLE = os.environ["CONCALL_TABLE"]
DATA_BUCKET = os.environ["DATA_BUCKET"]

dynamodb = boto3.resource("dynamodb")
s3 = boto3.client("s3")
textract = boto3.client("textract")
table = dynamodb.Table(CONCALL_TABLE)


def handler(event, context):
    """Handle PDF upload: store in S3, extract text, save to DynamoDB."""
    try:
        body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return api_response(400, {"error": "Invalid JSON"})

    symbol = body.get("symbol", "").upper().strip()
    quarter = body.get("quarter", "").strip()
    file_data = body.get("file", "")

    if not symbol or not file_data:
        return api_response(400, {"error": "symbol and file (base64) are required"})

    pdf_bytes = base64.b64decode(file_data)
    today = str(date.today())
    s3_key = f"concalls/{symbol}/{today}_uploaded.pdf"

    # Store PDF in S3
    s3.put_object(Bucket=DATA_BUCKET, Key=s3_key, Body=pdf_bytes, ContentType="application/pdf")

    # Extract text via Textract
    extracted_text = _extract_text(pdf_bytes)

    # Store text version in S3
    text_key = f"concalls/{symbol}/{today}_uploaded.txt"
    s3.put_object(Bucket=DATA_BUCKET, Key=text_key, Body=extracted_text)

    # Save to DynamoDB
    table.put_item(Item={
        "PK": f"STOCK#{symbol}",
        "SK": f"CONCALL#{today}",
        "quarter": quarter or "Unknown",
        "source": "uploaded",
        "s3Key": text_key,
    })

    # Auto-trigger analysis for this stock after concall upload
    _trigger_analysis(symbol)

    return api_response(200, {
        "message": f"Uploaded concall for {symbol} — analysis triggered",
        "s3Key": s3_key,
        "textLength": len(extracted_text),
    })


def _trigger_analysis(symbol):
    """Start Step Functions pipeline for the uploaded stock."""
    sfn_arn = os.environ.get("STATE_MACHINE_ARN")
    if not sfn_arn:
        return
    try:
        sfn_client = boto3.client("stepfunctions")
        from datetime import datetime
        sfn_client.start_execution(
            stateMachineArn=sfn_arn,
            name=f"upload-{symbol}-{datetime.utcnow().strftime('%Y%m%d-%H%M%S')}",
            input="{}",
        )
    except Exception:
        pass  # Don't fail upload if trigger fails


def _extract_text(pdf_bytes):
    """Extract text from PDF bytes using Textract."""
    try:
        resp = textract.detect_document_text(Document={"Bytes": pdf_bytes})
        lines = [
            block["Text"]
            for block in resp.get("Blocks", [])
            if block["BlockType"] == "LINE"
        ]
        return "\n".join(lines)
    except Exception:
        return ""
# deploy Sun Apr  5 16:32:26 IST 2026
# deploy Sun Apr  5 16:35:48 IST 2026
