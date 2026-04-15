import json
import boto3

dynamodb = boto3.resource("dynamodb")


def api_response(status_code, body):
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET,POST,DELETE,OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type",
        },
        "body": json.dumps(body, default=str),
    }


def put_item(table_name, item):
    dynamodb.Table(table_name).put_item(Item=item)


def delete_item(table_name, key):
    dynamodb.Table(table_name).delete_item(Key=key)


def query_items(table_name, pk_value):
    resp = dynamodb.Table(table_name).query(
        KeyConditionExpression=boto3.dynamodb.conditions.Key("PK").eq(pk_value)
    )
    return resp.get("Items", [])
