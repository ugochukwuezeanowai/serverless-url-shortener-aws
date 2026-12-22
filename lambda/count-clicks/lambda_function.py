import json
import logging
import os
import time
from datetime import datetime, timezone

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

log = logging.getLogger()
log.setLevel(logging.INFO)

client = boto3.client("dynamodb")
sns = boto3.client(
    "sns",
    config=Config(connect_timeout=2, read_timeout=3, retries={"max_attempts": 2}),
)

# Table names are settings so a second copy of the system can use its own tables.
# With no setting, the original names are used.
LINKS_TABLE = os.environ.get("LINKS_TABLE", "links")
DEDUPE_TABLE = os.environ.get("DEDUPE_TABLE", "click-dedupe")
DEDUPE_TTL_SECONDS = 24 * 60 * 60

# Spike alert settings. With no topic configured, the alert step is skipped
# and the function only counts clicks, as before.
BUCKETS_TABLE = os.environ.get("BUCKETS_TABLE", "click-buckets")
BUCKET_SECONDS = 5 * 60
BUCKET_TTL_SECONDS = 60 * 60
SPIKE_TOPIC_ARN = os.environ.get("SPIKE_TOPIC_ARN", "")
SPIKE_THRESHOLD = int(os.environ.get("SPIKE_THRESHOLD", "20"))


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


def check_spike(code, now=None):
    """Add 1 to this link's counter for the current 5-minute window. When the
    counter reaches the limit, send one alert for that window. Never raises:
    a failure here must not stop the click from being counted."""
    if not SPIKE_TOPIC_ARN:
        return
    try:
        now = int(now if now is not None else time.time())
        start = now - now % BUCKET_SECONDS
        resp = client.update_item(
            TableName=BUCKETS_TABLE,
            Key={"bucketKey": {"S": f"{code}#{start}"}},
            UpdateExpression="ADD clicks :one SET expiresAt = if_not_exists(expiresAt, :exp)",
            ExpressionAttributeValues={
                ":one": {"N": "1"},
                ":exp": {"N": str(start + BUCKET_TTL_SECONDS)},
            },
            ReturnValues="UPDATED_NEW",
        )
        count = int(resp["Attributes"]["clicks"]["N"])
        if count < SPIKE_THRESHOLD:
            return
        try:
            # Only the first call to get here for this window passes this check.
            client.update_item(
                TableName=BUCKETS_TABLE,
                Key={"bucketKey": {"S": f"{code}#{start}"}},
                UpdateExpression="SET alerted = :t",
                ConditionExpression="attribute_not_exists(alerted)",
                ExpressionAttributeValues={":t": {"BOOL": True}},
            )
        except ClientError as err:
            if err.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return
            raise
        begin = datetime.fromtimestamp(start, timezone.utc).strftime("%H:%M")
        end = datetime.fromtimestamp(start + BUCKET_SECONDS, timezone.utc).strftime("%H:%M")
        sns.publish(
            TopicArn=SPIKE_TOPIC_ARN,
            Subject=f"Click spike on link {code}",
            Message=(
                f"Link {code} reached {count} clicks between {begin} and {end} UTC "
                f"(alert limit: {SPIKE_THRESHOLD} clicks in 5 minutes).\n"
                "You get one alert per link per 5-minute window."
            ),
        )
        log.info("spike alert sent for %s", code)
    except (ClientError, BotoCoreError, KeyError, ValueError) as err:
        log.error("spike check failed: %s", type(err).__name__)


def lambda_handler(event, context):
    failures = []
    for record in event["Records"]:
        message_id = record["messageId"]
        try:
            body = json.loads(record["body"])
            count_click(body)
            check_spike(body["code"])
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
