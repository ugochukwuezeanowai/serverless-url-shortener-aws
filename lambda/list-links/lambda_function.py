import json
import os

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

TABLE_NAME = os.environ.get("TABLE_NAME", "links")
table = boto3.resource("dynamodb").Table(TABLE_NAME)


def _response(status, body):
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
        },
        "body": json.dumps(body),
    }


def lambda_handler(event, context):
    ctx = event.get("requestContext", {})
    claims = (ctx.get("authorizer") or {}).get("claims") or {}
    owner = claims.get("sub")
    if not owner:
        return _response(401, {"error": "Not signed in"})

    base = f"https://{ctx.get('domainName')}/{ctx.get('stage')}"

    try:
        result = table.query(
            IndexName="owner-index",
            KeyConditionExpression=Key("ownerId").eq(owner),
            ScanIndexForward=False,
            Limit=50,
        )
    except ClientError:
        return _response(500, {"error": "Could not read links"})

    links = [
        {
            "code": item["code"],
            "shortUrl": f"{base}/{item['code']}",
            "longUrl": item["longUrl"],
            "createdAt": item["createdAt"],
            "clicks": int(item.get("clicks", 0)),
        }
        for item in result.get("Items", [])
    ]
    return _response(200, {"links": links})

# Deployed by the pipeline
this is not valid python (
