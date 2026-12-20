import os
import re

import boto3
from botocore.exceptions import ClientError

TABLE = boto3.resource("dynamodb").Table(os.environ.get("TABLE_NAME", "links"))
CODE_PATTERN = re.compile(r"^[A-Za-z0-9]{7}$")


def not_found():
    return {
        "statusCode": 404,
        "headers": {"Content-Type": "text/plain"},
        "body": "Link not found",
    }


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

    return {
        "statusCode": 302,
        "headers": {"Location": item["longUrl"]},
        "body": "",
    }
