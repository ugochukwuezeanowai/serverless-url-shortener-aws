import json
import os
import re
import uuid
from datetime import datetime, timezone
from urllib.parse import urlparse

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

TABLE = boto3.resource("dynamodb").Table(os.environ.get("TABLE_NAME", "links"))
CODE_PATTERN = re.compile(r"^[A-Za-z0-9]{7}$")

# The click event is sent on a best-effort basis: short timeouts and a single
# attempt, so a slow or failing SNS can never hold up or break the redirect.
SNS = boto3.client(
    "sns",
    config=Config(connect_timeout=1, read_timeout=2, retries={"max_attempts": 1}),
)
CLICK_TOPIC_ARN = os.environ.get("CLICK_TOPIC_ARN", "")


def not_found():
    return {
        "statusCode": 404,
        "headers": {"Content-Type": "text/plain"},
        "body": "Link not found",
    }


def referrer_site(headers):
    """Site name only (for example example.com). No path, no query, no IP."""
    for name, value in (headers or {}).items():
        if name.lower() == "referer" and value:
            host = urlparse(value).hostname
            if host:
                return host[:100]
    return "direct"


def publish_click(code, headers):
    if not CLICK_TOPIC_ARN:
        return
    event = {
        "clickId": str(uuid.uuid4()),
        "code": code,
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "referrer": referrer_site(headers),
    }
    try:
        # The trailing newline keeps records on separate lines in the S3 files.
        SNS.publish(TopicArn=CLICK_TOPIC_ARN, Message=json.dumps(event) + "\n")
    except (ClientError, BotoCoreError) as error:
        print("Click event not sent:", error)


def lambda_handler(event, context):
    code = (event.get("pathParameters") or {}).get("code", "")
    if not CODE_PATTERN.match(code):
        return not_found()

    try:
        response = TABLE.get_item(
            Key={"code": code},
            ProjectionExpression="longUrl",
            ConsistentRead=True,
        )
    except ClientError as error:
        print("DynamoDB error:", error)
        return {
            "statusCode": 500,
            "headers": {"Content-Type": "text/plain"},
            "body": "Something went wrong",
        }

    item = response.get("Item")
    if not item:
        return not_found()

    publish_click(code, event.get("headers"))

    return {
        "statusCode": 302,
        "headers": {"Location": item["longUrl"]},
        "body": "",
    }
