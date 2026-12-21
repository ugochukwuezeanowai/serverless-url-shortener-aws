"""Weekly click report.

Reads the click records that Firehose wrote to S3, counts them in plain code,
asks a Bedrock model to write a short summary from those totals, and emails
the result through SNS. If the model call fails, the email still goes out with
the plain totals only.
"""
import gzip
import json
import os
from collections import Counter
from datetime import datetime, timedelta, timezone

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

BUCKET = os.environ["CLICKS_BUCKET"]
TOPIC_ARN = os.environ["REPORT_TOPIC_ARN"]
MODEL_ID = os.environ["MODEL_ID"]
DEFAULT_DAYS = int(os.environ.get("REPORT_DAYS", "7"))
TOP_N = 5

S3 = boto3.client("s3")
SNS = boto3.client("sns")
BEDROCK = boto3.client(
    "bedrock-runtime",
    config=Config(connect_timeout=5, read_timeout=30, retries={"max_attempts": 2}),
)


def day_prefixes(days, now):
    """One S3 prefix per UTC day, today included."""
    out = []
    for i in range(days):
        d = now - timedelta(days=i)
        out.append(f"clicks/year={d:%Y}/month={d:%m}/day={d:%d}/")
    return out


def read_clicks(prefixes):
    """Yield one click dict per line from every gzip file under the prefixes."""
    for prefix in prefixes:
        token = None
        while True:
            kwargs = {"Bucket": BUCKET, "Prefix": prefix}
            if token:
                kwargs["ContinuationToken"] = token
            page = S3.list_objects_v2(**kwargs)
            for obj in page.get("Contents", []):
                body = S3.get_object(Bucket=BUCKET, Key=obj["Key"])["Body"].read()
                for line in gzip.decompress(body).decode("utf-8").splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        yield json.loads(line)
                    except ValueError:
                        print("Skipped unreadable line in", obj["Key"])
            if page.get("IsTruncated"):
                token = page["NextContinuationToken"]
            else:
                break


def summarise(clicks):
    """Plain counting. Duplicate clickIds (SNS can redeliver) count once."""
    seen = set()
    by_code = Counter()
    by_referrer = Counter()
    for c in clicks:
        click_id = c.get("clickId")
        code = c.get("code")
        if not click_id or not code or click_id in seen:
            continue
        seen.add(click_id)
        by_code[code] += 1
        by_referrer[c.get("referrer") or "direct"] += 1
    return {
        "total": sum(by_code.values()),
        "links": len(by_code),
        "top_codes": by_code.most_common(TOP_N),
        "top_referrers": by_referrer.most_common(3),
    }


def facts_text(stats, days):
    lines = [
        f"Total clicks in the last {days} days: {stats['total']}",
        f"Links that were clicked: {stats['links']}",
    ]
    if stats["top_codes"]:
        lines.append("Top links:")
        lines += [f"  {i}. {code} - {n} clicks"
                  for i, (code, n) in enumerate(stats["top_codes"], 1)]
    if stats["top_referrers"]:
        lines.append("Top referrers:")
        lines += [f"  - {ref}: {n}" for ref, n in stats["top_referrers"]]
    return "\n".join(lines)


def build_prompt(stats, days):
    """The exact text sent to the model: only totals, short codes and referrer names."""
    return (
        f"Here are the click statistics for a URL shortener over the last {days} days.\n\n"
        + facts_text(stats, days)
        + "\n\nWrite a summary of at most 3 sentences for the owner. "
          "Use only the numbers above. Name the top link by its short code and "
          "give its click count. Do not invent trends, comparisons or advice."
    )


def ask_model(stats, days):
    """Send the prompt. Returns (text, usage) or (None, None)."""
    prompt = build_prompt(stats, days)
    try:
        resp = BEDROCK.converse(
            modelId=MODEL_ID,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 200, "temperature": 0},
        )
        text = resp["output"]["message"]["content"][0]["text"].strip()
        return text, resp.get("usage", {})
    except (ClientError, BotoCoreError, KeyError, IndexError) as err:
        print("Model call failed:", type(err).__name__, str(err)[:200])
        return None, None


def lambda_handler(event, context):
    event = event or {}
    days = int(event.get("days", DEFAULT_DAYS))
    dry_run = bool(event.get("dry_run"))  # build the report but do not email it
    now = datetime.now(timezone.utc)
    stats = summarise(read_clicks(day_prefixes(days, now)))

    if stats["total"] == 0:
        summary, usage = None, None
        body = f"No clicks were recorded in the last {days} days."
    else:
        summary, usage = ask_model(stats, days) if stats["total"] else (None, None)
        if summary:
            body = f"{summary}\n\n--- The numbers ---\n{facts_text(stats, days)}"
        else:
            body = ("The AI summary was not available this week, "
                    "so here are the plain totals.\n\n" + facts_text(stats, days))

    if not dry_run:
        SNS.publish(
            TopicArn=TOPIC_ARN,
            Subject=f"Weekly click report ({now:%Y-%m-%d})",
            Message=body,
        )
    result = {"total": stats["total"], "ai_summary": bool(summary), "usage": usage}
    print("Report sent:" if not dry_run else "Dry run, nothing sent:", json.dumps(result))
    if dry_run:
        # Returned only for the evaluation harness, never written to the log.
        result = dict(result, summary=summary, days=days, facts=stats)
    return result
