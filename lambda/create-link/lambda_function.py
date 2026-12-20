import json
import os
import secrets
import string
from datetime import datetime, timezone
from urllib.parse import urlparse

import boto3
from botocore.exceptions import ClientError

TABLE = boto3.resource("dynamodb").Table(os.environ.get("TABLE_NAME", "links"))
ALPHABET = string.ascii_letters + string.digits
CODE_LENGTH = 7
MAX_URL_LENGTH = 2048
MAX_TRIES = 5


def respond(status, body):
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
        },
        "body": json.dumps(body),
    }


def valid_url(value):
    if not isinstance(value, str) or len(value) > MAX_URL_LENGTH:
        return False
    parsed = urlparse(value)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def new_code():
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))


def lambda_handler(event, context):
    try:
        body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return respond(400, {"error": "Body must be JSON"})

    long_url = body.get("url") if isinstance(body, dict) else None
    if not valid_url(long_url):
        return respond(400, {"error": "Send a JSON body like {\"url\": \"https://example.com\"} (http or https, max 2048 characters)"})

    request_context = event.get("requestContext") or {}
    claims = (request_context.get("authorizer") or {}).get("claims") or {}
    owner_id = claims.get("sub", "anonymous")
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    for _ in range(MAX_TRIES):
        code = new_code()
        try:
            TABLE.put_item(
                Item={
                    "code": code,
                    "longUrl": long_url,
                    "ownerId": owner_id,
                    "createdAt": created_at,
                    "clicks": 0,
                },
                ConditionExpression="attribute_not_exists(code)",
            )
        except ClientError as error:
            if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
                continue
            print("DynamoDB error:", error)
            return respond(500, {"error": "Could not save the link"})

        domain = request_context.get("domainName")
        stage = request_context.get("stage")
        short_url = None
        if domain:
            base = f"https://{domain}/{stage}" if "execute-api" in domain and stage else f"https://{domain}"
            short_url = f"{base}/{code}"
        return respond(201, {"code": code, "shortUrl": short_url})

    return respond(500, {"error": "Could not generate a unique code"})
