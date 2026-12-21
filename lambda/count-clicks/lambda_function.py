import json
import logging
import time

import boto3
from botocore.exceptions import ClientError

log = logging.getLogger()
log.setLevel(logging.INFO)

client = boto3.client("dynamodb")

LINKS_TABLE = "links"
DEDUPE_TABLE = "click-dedupe"
DEDUPE_TTL_SECONDS = 24 * 60 * 60


def count_click(body):
    click_id = body["clickId"]
    code = body["code"]
    expires_at = int(time.time()) + DEDUPE_TTL_SECONDS
    client.transact_write_items(
        TransactItems=[
            {
                "Put": {
                    "TableName": DEDUPE_TABLE,
                    "Item": {
                        "clickId": {"S": click_id},
                        "expiresAt": {"N": str(expires_at)},
                    },
                    "ConditionExpression": "attribute_not_exists(clickId)",
                }
            },
            {
                "Update": {
                    "TableName": LINKS_TABLE,
                    "Key": {"code": {"S": code}},
                    "UpdateExpression": "ADD clicks :one",
                    "ConditionExpression": "attribute_exists(code)",
                    "ExpressionAttributeValues": {":one": {"N": "1"}},
                }
            },
        ]
    )


def lambda_handler(event, context):
    failures = []
    for record in event["Records"]:
        message_id = record["messageId"]
        try:
            body = json.loads(record["body"])
            count_click(body)
        except ClientError as err:
            error_code = err.response["Error"]["Code"]
            if error_code == "TransactionCanceledException":
                reasons = [r.get("Code") for r in err.response.get("CancellationReasons", [])]
                if reasons[:1] == ["ConditionalCheckFailed"]:
                    log.info("duplicate click skipped")
                    continue
                if reasons[1:2] == ["ConditionalCheckFailed"]:
                    log.info("click for a link that no longer exists, dropped")
                    continue
            log.error("could not count click: %s", error_code)
            failures.append({"itemIdentifier": message_id})
        except (ValueError, KeyError):
            log.error("malformed click message")
            failures.append({"itemIdentifier": message_id})
    return {"batchItemFailures": failures}
