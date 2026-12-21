# Screenshots

Evidence from the running system, grouped by build stage. Account details, the API address, bucket names and the alert email are covered in every image. All numbers in the captions are the numbers visible in the screenshots.

## Stage 1: create and redirect

![DynamoDB links table](../screenshots/stage1-01-dynamodb-links-table.png)
The `links` table: partition key `code`, on-demand capacity, no sort key.

![Owner index](../screenshots/stage1-02-dynamodb-owner-index.png)
The `owner-index` secondary index (owner, then creation time), used to list one person's links.

![API resources](../screenshots/stage1-03-api-resources.png)
The API has two routes: `GET /{code}` (redirect) and `POST /links` (create).

![IAM role of the create-link function](../screenshots/stage1-04-iam-create-link-role.png)
The create function has only the basic logging policy plus one inline policy that allows writing to the `links` table.

![401 and create](../screenshots/stage1-05-api-401-and-create-link.png)
Creating a link without a token returns 401. With a token, a first attempt using the wrong field name gets a clear error message, and the second attempt creates the link and returns its short code.

![Redirect timing, stage 1](../screenshots/stage1-06-redirect-timing.png)
A new link answers with a 302 to the long address. 50 sequential requests: fastest 0.031 s, median 0.052 s, 95th percentile 0.055 s, slowest 0.193 s.

## Stage 2: WAF rate limit

![WAF rule](../screenshots/stage2-01-waf-rate-limit-rule.png)
The `rate-limit-per-ip` rule inside the `shortener-waf` protection pack.

![WAF blocking](../screenshots/stage2-02-waf-403-and-timing.png)
Later rounds of the rate-limit test: 150 of 150 requests in each round were answered 403. With the WAF attached, 50 normal requests took a median of 0.054 s (fastest 0.034 s, 95th percentile 0.057 s, slowest 1.039 s).

## Stage 3: front end

![Front-end bucket](../screenshots/stage3-01-s3-frontend-bucket.png)
The private S3 bucket that holds the web page.

![CloudFront distribution](../screenshots/stage3-02-cloudfront-distribution.png)
The `shortener-web` CloudFront distribution in front of that bucket.

## Stage 4: click pipeline

![Click-events topic](../screenshots/stage4-01-sns-click-events-topic.png)
The `click-events` topic that every redirect publishes to.

![Counter queue](../screenshots/stage4-02-sqs-click-counter-queue.png)
The `click-counter-queue` queue, with a dead-letter queue enabled.

![Dead-letter queue](../screenshots/stage4-03-sqs-dead-letter-queue.png)
The `click-counter-dlq` queue that receives messages the counter cannot process.

![Firehose subscription](../screenshots/stage4-04-sns-subscription-firehose.png)
First subscription on the topic: the Firehose stream that writes click records to S3 (raw message delivery on).

![Queue subscription](../screenshots/stage4-05-sns-subscription-sqs.png)
Second subscription on the same topic: the counter queue (raw message delivery on).

![Click records in S3](../screenshots/stage4-06-click-records-in-s3.png)
Five redirects moved the link's click count from 1 to 6. One compressed file appeared in S3 under `clicks/year=/month=/day=/`, and its five lines are the five click records.

![Redirect test and timing](../screenshots/stage4-07-redirect-test-and-timing.png)
Redirect timing after the pipeline was added (50 requests): fastest 0.053 s, median 0.073 s, 95th percentile 0.174 s, slowest 0.499 s. A message that is not valid JSON was sent to the counter queue, and the dead-letter queue then showed 1 message.

![Duplicate click test](../screenshots/stage4-08-dedupe-test.png)
The same click ID was published twice. The link's count is 1 and the dedupe table holds 1 item.

![Dedupe table expiry](../screenshots/stage4-09-dedupe-table-ttl.png)
Time to live is on for the `click-dedupe` table (attribute `expiresAt`), so old entries delete themselves.

## Stage 5: weekly report

![Report test run](../screenshots/stage5-01-report-test-run.png)
A dry run of the report function: 165 clicks in the last 7 days, summary written by the model (`ai_summary` true), 124 input and 70 output tokens.

![Report duration and memory](../screenshots/stage5-02-report-duration-and-memory.png)
One report run: duration 1,269.21 ms, billed 1,769 ms (including a 499.17 ms start-up), 128 MB configured, 100 MB used.

![Report email](../screenshots/stage5-03-report-email.png)
The report email: a short summary followed by the plain numbers block.

![Fallback email](../screenshots/stage5-04-report-email-fallback.png)
When the model call fails, the email says the summary was not available and sends the plain totals instead.

![Scheduled run](../screenshots/stage5-05-report-email-scheduled-run.png)
The first email sent by the scheduler on its own.

![Scheduler](../screenshots/stage5-06-scheduler-first-schedule.png)
The EventBridge schedule `weekly-click-report` as first created (this test run fired at 11:20; the live schedule was then moved to Mondays at 08:00).

## Stage 6: spike alert

![Spike settings](../screenshots/stage6-01-spike-settings.png)
The counter function's settings: alert limit 20 clicks (the alert topic address is covered).

![Window counters](../screenshots/stage6-02-click-buckets-items.png)
Two 5-minute window counters in `click-buckets`: 30 and 60 clicks, both marked as already alerted.

![Bursts](../screenshots/stage6-03-bursts-and-click-total.png)
Bursts of 30, 30, 19 and 1 redirects, all answered 302. The link's click count went from 86 to 166.

![Alert emails](../screenshots/stage6-04-alert-emails.png)
Three alert emails, one per 5-minute window that reached 20 clicks (11:55 to 12:00, 12:05 to 12:10 and 12:10 to 12:15 UTC). The second burst in the same window sent no second email.

![One alert email](../screenshots/stage6-05-alert-email.png)
The text of one alert email.

## Stage 7: evaluation of the report summary

![Selftest](../screenshots/stage7-01-selftest.png)
The checks are tested against deliberately wrong summaries first, and every case is caught (`selftest: PASS`).

![Scenarios](../screenshots/stage7-02-scenarios-25-of-25.png)
25 of 25 generated summaries passed every check (5 scenarios, 5 runs each), using 3,545 input and 1,684 output tokens.

![Sample summaries](../screenshots/stage7-03-sample-summaries.png)
Sample summaries from the scenario run.

![Live check](../screenshots/stage7-04-live-check.png)
The same checks on the real data: 165 clicks, one link, two sentences, all six checks pass.

## Final redirect timing

![Final timing](../screenshots/final-01-redirect-timing-three-rounds.png)
Three rounds of 50 sequential redirects through the finished system, all 50 answered 302 each time. Fastest: 62, 63 and 69 ms. Median: 74, 84 and 76 ms. 95th percentile: 118, 95 and 95 ms. Slowest: 1,668, 966 and 293 ms.
