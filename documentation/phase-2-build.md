# Phase 2: Build in the console

This file grows as each stage is finished. Numbers are measured on the running system.

## Stage 1: core create and redirect

**Result:** a link is created and followed through the real API. Over 50 sequential redirects the median was 52 ms and the 95th percentile 55 ms (fastest 31 ms, slowest 193 ms). This is the baseline before click events are added.

**Measured how:** 50 requests one after another from CloudShell in ca-central-1, one new connection per request, total time as reported by `curl`. These times include connection setup, so they describe the whole request and not only the function.

### What was built

| Piece | Detail |
|---|---|
| DynamoDB table `links` | Partition key `code` (string), on-demand capacity |
| Global secondary index `owner-index` | Partition key `ownerId`, sort key `createdAt`, all attributes projected |
| Lambda `shortener-create-link` | Python, arm64. Validates the URL, makes a random 7-character code, saves it only if the code is not already used |
| Lambda `shortener-redirect` | Python, arm64. Looks the code up and returns a 302 redirect, or 404 |
| API Gateway REST API, stage `prod` | `POST /links` and `GET /{code}`, both with Lambda proxy integration |

Each function has its own IAM role with one inline policy for one DynamoDB action on one table (see the `iam/` folder). The account number in those policies is a wildcard, so no account ID appears in this repository.

Not in this stage: sign-in (the owner is recorded as `anonymous`), WAF, the front end and click events. These were added in the stages below. Until sign-in was added the create route was open, so the stage URL is not published.

### Tests

- Each function was first run alone with a saved test event in the Lambda console. Create returned `201` and the item appeared in the table with the expected fields (`clicks` 0, `ownerId` `anonymous`, an ISO timestamp). Redirect returned `302` with the right `Location`.
- Through the API, one command created a link and immediately followed it. The response was `HTTP/2 302` with `location` set to the original URL.

### Problems and fixes

- **First test returned 500 with `ResourceNotFoundException`.** The table had been created as `Links` with a capital L. DynamoDB table names are case-sensitive, so the code looked for `links` and found nothing. The table was empty, so it was deleted and recreated as `links`, with the index added again. No code or permission change was needed.

### Design choices made in this stage

- **Strongly consistent read in the redirect.** A link works the instant it is created, even if DynamoDB has not finished copying the new item everywhere. It costs slightly more per read, which is small for this workload.
- **Conditional write on create.** `attribute_not_exists(code)` means two links can never share a code. On a clash the function tries a new code, up to 5 times.
- **Per-function IAM roles.** The create function can only write and the redirect function can only read.

## Stage 2: sign-in and rate limiting

**Result:** creating a link now needs a signed-in user, and a single address is blocked after 100 requests in a minute. Without a token the create route returned `401`. With a token it returned the new link, stored under the real user ID. A burst from one address got exactly 100 requests through and blocked the next 50 with `403`. WAF added about 2 ms to the median redirect (52 ms before, 54 ms after).

**Measured how:** status codes counted with `curl` from CloudShell in ca-central-1. Latency used the same 50 sequential requests as stage 1, so the two sets of numbers compare directly.

### What was built

| Piece | Detail |
|---|---|
| Cognito user pool | Email sign-in. Self-registration is switched off, so only users created by the owner can sign in |
| App client `shortener-web` | Single-page-app type, no client secret, password sign-in enabled for command-line tests |
| API Gateway authorizer | Cognito authorizer reading the `Authorization` header, attached to `POST /links` and `GET /links` only |
| Lambda `shortener-list-links` | Python, arm64. Returns up to 50 of the caller's links, newest first, using `owner-index` |
| IAM policy for the list function | `dynamodb:Query` on the `owner-index` index only (see `iam/`) |
| WAF protection pack `shortener-waf` | Attached to the `prod` stage. One rate-based rule, `rate-limit-per-ip`: block a source address above 100 requests per 1-minute window |

`GET /{code}`, the redirect, stays public on purpose, because people who click a short link are not signed in.

### Tests

| Test | Result |
|---|---|
| `POST /links` without a token | `401` |
| `POST /links` with a token | `201`, and the stored `ownerId` is the user's Cognito ID, not `anonymous` |
| `GET /links` without a token | `401` |
| `GET /links` with a token | The user's link, with its short URL, original URL, creation time and click count |
| `GET /{code}` without a token | `302` to the original URL |
| 150 requests per round from one address, repeated | Rounds 1 and 2: all `302`. Round 3: 100 `302` then 50 `403`. Rounds 4 to 10: all `403` |

Redirect speed over 50 sequential requests, before and after WAF:

| | Fastest | Median | 95th percentile | Slowest |
|---|---|---|---|---|
| Stage 1, no WAF | 31 ms | 52 ms | 55 ms | 193 ms |
| Stage 2, WAF on | 34 ms | 54 ms | 57 ms | 1,039 ms |

The median moved by about 2 ms. One request out of the 50 took 1,039 ms. It was a single run, so it is reported as seen and not explained away. It would take repeated runs to say whether it is a pattern.

### Problems and fixes

- **The first rate-limit test did not block anything.** 450 requests in about half a minute all returned `302`. WAF rate rules are not instant and a new attachment can take a few minutes to take effect. A longer test run a few minutes later blocked at exactly the configured limit.
- **A HEAD request returned `403`.** The redirect route only has a `GET` method, so API Gateway refuses `HEAD` with a 403. A normal `GET` returned `302`. This is why the redirect checks use `GET`.

### Design choices made in this stage

- **Cognito over a shared API key.** Each link is tied to a real user ID, which the list function uses to return only that user's links.
- **Self-registration off.** The user pool cannot be used by strangers to sign up, which keeps the create route closed to everyone except the owner's users.
- **Authorization checked twice.** API Gateway rejects a missing or invalid token before the function runs, and the list function also refuses a request that has no user ID.
- **WAF pack built by hand, not a bundle.** The console offered bundled rule packs and AWS's own on-screen estimates were about $58 to $59 and $43 to $44 per 10 million requests a month for the two bundles, against about $11 for building the pack from chosen rules. Only a rate limit was needed, so the pack contains that one rule. The real cost of the pack will be measured in Cost Explorer at the end.
- **Limit of 100 per minute per address.** A person clicking links never gets near it, and it is low enough to demonstrate with a short test.

## Stage 3: front end on S3 and CloudFront

**Result:** a signed-in user can create a short link and see their link list from a web page served by CloudFront, with the storage bucket kept fully private. Checked in a browser: sign in, create a link, the list shows it, and the short link redirects.

### What was built

| Piece | Settings |
|---|---|
| S3 bucket | Private, Block Public Access on. Holds `index.html` and `config.js` |
| CloudFront distribution `shortener-web` | Pay-as-you-go plan, origin is the private bucket, access through origin access control (OAC), default root object `index.html`, default cache settings, no WAF on this distribution |
| `frontend/index.html` | One static page, no libraries. Signs in by calling the Cognito endpoint directly, keeps the token in memory only, calls the API with the token in the `Authorization` header |
| `frontend/config.js` | Holds the API address and Cognito app client ID. Not committed. `frontend/config.example.js` shows the shape |
| CORS on `/links` | Allows `GET`, `POST`, `OPTIONS` and the `Content-Type` and `Authorization` headers, deployed to `prod` |

### Tests

| Test | Result |
|---|---|
| Open the CloudFront address with no file name | Sign-in page loads, so the default root object and OAC work |
| Sign in from the page | Succeeds, link list appears |
| Create a link from the page | New link appears in the list |
| Open the new short link | Redirects (`302`) to the original address |
| Click count after a redirect | Still 0, as expected: click counting is stage 4 |

### Problems and fixes

- **The browser needs CORS.** The page and the API are on different addresses, and the page sends an `Authorization` header, so the browser sends a preflight `OPTIONS` request first. CORS had to be enabled on `/links` and the stage redeployed. The Lambda functions already return an `Access-Control-Allow-Origin` header on the real requests.

### Design choices made in this stage

- **Private bucket behind CloudFront (OAC).** The bucket is never public. Only the distribution can read it.
- **No framework, no libraries.** One small file has no dependencies to patch and nothing to build.
- **Token kept in memory only.** It is never written to browser storage, so a page reload signs the user out. That is a deliberate trade for a smaller attack surface.
- **Page text is set with `textContent`, links are checked for http or https, and links open with `rel="noopener noreferrer"`.** This blocks script injection through a stored link and `javascript:` addresses.
- **Config split out of the page.** Deployment-specific values live in `config.js`, which is not committed, so the repo contains no API address or client ID.
- **No WAF on the CloudFront distribution.** The API already has the rate limit. CloudFront's own protection would add a per-request cost for a page that only serves one static file.

## Stage 4: click events

**Result:** every redirect now produces one click event. In tests, 5 redirects raised a link's click count from 1 to 6, two identical messages were counted once, a malformed message landed in the dead-letter queue after its retries, and the raw records reached S3 holding only the short code, a timestamp and the referring site name. The median redirect time rose from about 53 ms to about 73 ms.

### What was built

| Piece | Settings |
|---|---|
| SNS topic `click-events` | Standard. The redirect publishes one message per click |
| SQS queue `click-counter-queue` | Visibility timeout 60 seconds. After 3 failed receives a message moves to the dead-letter queue |
| SQS queue `click-counter-dlq` | Dead-letter queue, messages kept 14 days |
| SNS to SQS subscription | Raw message delivery on, so the counter receives the click data without the SNS wrapper |
| Table `click-dedupe` | Partition key `clickId`, on-demand. TTL attribute `expiresAt` removes each entry after 24 hours |
| Lambda `shortener-count-clicks` | Python, arm64, 10-second timeout. Triggered by the queue, batch size 10, reports failed messages one by one. In one all-or-nothing DynamoDB transaction it records the click ID in `click-dedupe` (refusing a repeat) and adds 1 to `clicks` on the link |
| IAM policy for the counter | `PutItem` on `click-dedupe`, `UpdateItem` on `links`, and receive, delete and read-attributes on the one queue (see `iam/`) |
| Firehose stream `click-events-to-s3` | Direct put, writing to a private S3 bucket under `clicks/year=/month=/day=/`. Buffer 1 MiB or 60 seconds, GZIP |
| SNS to Firehose subscription | Raw message delivery on, through a role that SNS can assume and that may only put records on that one stream (see `iam/`) |
| Redirect Lambda | After a successful lookup it publishes the click event, then returns the `302`. New permission: `sns:Publish` on the one topic |

A click event holds four fields: a random click ID, the short code, a UTC timestamp and the referring site name (host only, or `direct`). It never holds an IP address, the full referring address or a query string.

### Tests

| Test | Result |
|---|---|
| Two identical messages (same click ID) published to the topic | `clicks` went from 0 to 1, and `click-dedupe` held 1 entry |
| 5 redirects with a referring site set | Five `302` responses. `clicks` went from 1 to 6 within 20 seconds |
| Raw records in S3 | One compressed file about a minute later, holding 5 lines. Each line has `clickId`, `code`, `ts` and `referrer`. The referrer was the site name only, although the test request carried a path and a query string |
| Malformed message sent straight to the queue | After the retries it was in the dead-letter queue (1 message) |

Redirect speed over 50 sequential requests, before and after click events (one run each):

| | Fastest | Median | 95th percentile | Slowest |
|---|---|---|---|---|
| Before click events | 37 ms | 53 ms | 59 ms | 742 ms |
| With click events | 53 ms | 73 ms | 174 ms | 499 ms |

The median rose by about 20 ms, because the redirect now waits for the SNS publish before answering. The 95th percentile moved more, but each row is a single run of 50 requests, so it is reported as seen and will be re-measured at the end of the project.

### Problems and fixes

- **Firehose was not available on the free account plan.** Opening the Firehose console sent the account to a setup page that listed free-plan limits. The account was upgraded to a paid plan, and a monthly budget alert was added.
- **The first Firehose attempts failed.** The first one failed because the console had opened in the wrong region (US East) after the upgrade. The second failed with "unable to assume role", because the role Firehose had just created was not usable yet. Waiting a minute and retrying worked.
- **The console could not create the role SNS needs to write to Firehose.** The role was created by hand in IAM with a trust policy for SNS and a policy limited to `PutRecord` and `PutRecordBatch` on the one stream.

### Design choices made in this stage

- **SNS fan-out.** One published event feeds two independent consumers: the counter and the archive. Either can fail or be changed without touching the redirect.
- **Counted once even with repeats.** SQS can deliver a message more than once. The transaction writes the click ID first and refuses a second write, so a repeat changes nothing.
- **Bad messages are kept, not lost.** A message that fails 3 times goes to the dead-letter queue for 14 days, where it can be inspected, and it does not block the rest of the batch.
- **The click event is best-effort.** The redirect uses a 1-second connect timeout, a 2-second read timeout and a single attempt. If SNS is slow or down, the person still gets their redirect, and the cost is one click that goes uncounted. The trade is deliberate: following a link matters more than counting it.
- **A newline after each event.** Firehose joins records together, so each event ends with a line break to keep one record per line in the S3 files.
- **Privacy by what is stored.** Only the site name of the referrer is kept, and no IP address is recorded anywhere.
- **Possible later change.** Moving the publish off the redirect's request path would remove the extra 20 ms, at the cost of another moving part. It is left as is for now.

## Stage 5: weekly AI report

### What was built

| Piece | Details |
|---|---|
| SNS topic `weekly-report` | Standard topic with one email subscription, confirmed from the inbox. The address is not stored in this repository |
| Lambda `shortener-weekly-report` | Python, arm64, 60-second timeout. Reads the last N days of click files from S3, counts them in plain code, asks a model for a short summary, and publishes the email through SNS |
| Settings (environment variables) | `CLICKS_BUCKET`, `REPORT_TOPIC_ARN` and `MODEL_ID`. The values are not stored in this repository |
| IAM policy for the report function | List and read on the `clicks/` part of the one bucket, `bedrock:InvokeModel` on the one inference profile and its model, and `sns:Publish` on the one topic (see `iam/`; the bucket name in the file is a placeholder) |
| Model | Amazon Nova Lite, called through the Canada inference profile `ca.amazon.nova-lite-v1:0`, 200 tokens at most, temperature 0 |
| EventBridge schedule `weekly-click-report` | `cron(0 8 ? * MON *)` in the Africa/Lagos time zone, invoking the function with `{"days": 7}`. Retry policy: 2 retries, 24-hour maximum event age |

How a report is made:

1. The function lists the S3 files for each of the last 7 days (UTC, today included) and reads every line.
2. Plain code counts the clicks. A click ID seen twice is counted once, because the click pipeline can deliver an event more than once.
3. The model receives the total, the number of links clicked, the top 5 short codes with their counts, and the top 3 referring site names. It does not receive full links, user IDs or addresses.
4. The email is the model's summary (at most 3 sentences), then a block headed "The numbers" that code wrote from the same counts. The numbers are therefore right even if the summary is not.
5. If the model call fails for any reason, the email still goes out with a line saying the summary was not available, followed by the same numbers block.

### Tests

| Test | Result |
|---|---|
| Counting logic with stand-in data (9 lines, one a repeat of another click ID) | Counted 8, in the right order. Model call succeeded and failed in turn, and both paths produced an email body. This ran outside AWS with fake clients |
| Manual run with `{"days": 7}` | Succeeded. `total` was 55 (the 50 timing requests plus the 5 requests with a referring site from stage 4). The model was used: 121 input tokens, 60 output tokens. The email arrived at 10:59 |
| The model's summary against the numbers | It said 55 clicks in total, link D3vdLAk with 55, 50 clicks direct and 5 from news.example.org. All match the numbers block |
| Scheduled run | The schedule was first set to fire a few minutes after creation. The email arrived at 11:20, on time. It was then changed to Mondays at 08:00, and the next run shows as Monday 28 December 2026 at 08:00 |
| Model failure, live | `MODEL_ID` was set to a name that does not exist. The function still succeeded, with `ai_summary` false and no token usage. The email arrived at 11:57 starting "The AI summary was not available this week, so here are the plain totals", with the same numbers. The run took 927.64 ms and was billed for 1,228 ms |

The wording of the summary was different between the first manual run and the scheduled run, while the numbers were identical. The summary text cannot be compared word for word, so stage 7 checks the numbers in it and not its phrasing.

### Problems and fixes

- **Claude Haiku 5.5 would not run from this account.** Every call returned "not available for this account". The model's agreement status was `NOT_AVAILABLE`, and creating the agreement from the command line moved it to `AVAILABLE`, but calls still failed. The cause was not found. Amazon Nova Lite through the Canada profile worked on the first try, so the report uses that.
- **The first fallback test failed with `KeyError: 'MODEL_ID'`.** The variable's name had been changed instead of its value, so the function could not find it. The function reads its settings at start-up on purpose, so a missing setting stops the run with a clear error and does not send a report built on a guess. Restoring the name fixed it.

### Design choices made in this stage

- **Code counts, the model only writes.** The model never sees raw data and never does arithmetic. Every number in the email comes from code.
- **Counting from the S3 click files, not from the `clicks` field.** The `clicks` field is a running total with no time window, while the files carry a timestamp for each click, so a 7-day window is possible. The click ID check keeps a repeated event from counting twice.
- **The numbers block is always sent.** It is the part of the email that can be trusted, and the stage 7 checks compare the summary against it.
- **The model name is a setting.** Changing the model is a change to one environment variable, with no code change.
- **A small, cheap model.** The task is to restate a few numbers in a sentence or two. A harness in stage 7 checks the result, so a larger model is not needed for this job. The cost per report will be measured in Cost Explorer and written here at the end of the project. No price is stated until then.
- **Send only what the summary needs.** The model gets counts, short codes and referring site names. Nothing that identifies a person leaves the account.

## Stage 6: real-time spike alert

### What was built

| Piece | Details |
|---|---|
| Table `click-buckets` | Partition key `bucketKey` (the short code, `#`, then the start of a 5-minute window as a Unix time), on-demand. TTL attribute `expiresAt` is set to one hour after the window starts, so old counters remove themselves |
| SNS topic `spike-alerts` | Standard topic with one email subscription, confirmed from the inbox. The address is not stored in this repository |
| Lambda `shortener-count-clicks` (updated) | After a click is counted, the function adds 1 to that link's counter for the current 5-minute window. When the counter reaches the limit, one email is sent for that window |
| Settings (environment variables) | `SPIKE_TOPIC_ARN` and `SPIKE_THRESHOLD`. The limit is set to 20 clicks in 5 minutes. The topic value is not stored in this repository |
| IAM policy for the counter (updated) | Adds `dynamodb:UpdateItem` on `click-buckets` and `sns:Publish` on `spike-alerts` (see `iam/`) |

How an alert is decided:

1. The counter's existing transaction runs first. Only a click that is new, and whose link exists, goes on to the next step, so a repeated click never counts twice.
2. The function adds 1 to the counter `code#window start` and reads the new value back.
3. If the value is below the limit, nothing more happens.
4. If it is at or above the limit, the function tries to set an `alerted` marker on that counter, and only succeeds if no marker exists yet. Only the call that sets the marker sends the email.
5. Any failure in steps 2 to 4 is logged and ignored. The click has already been counted.
6. With no topic configured, steps 2 to 4 are skipped and the function only counts clicks, as in stage 4.

### Tests

| Test | Result |
|---|---|
| Logic with stand-in data (limit set to 3) | Eight checks passed: no alert below the limit; one alert at the limit, even with more clicks in the same window; a repeated click changes nothing; the next window alerts again; another link has its own counter; a failure in the counter table or in SNS does not stop the click from being counted (all 18 clicks counted); with no topic set, only counting happens. This ran outside AWS with fake clients |
| Burst of 30 redirects to one link in one window | Thirty `302` responses. The link's `clicks` total went from 56 to 86, exactly 30 more. One email arrived, "Click spike on link", saying the link reached 20 clicks in its window. The counter item held `clicks` 30, `alerted` true, and an `expiresAt` one hour after the window start |
| A second burst of 30 in the same window | No second email. The counter item for that window held `clicks` 60 and `alerted` true |
| Next window, 19 clicks | No email, and the counter item had no `alerted` marker |
| Next window, the 20th click | One email, saying the link reached 20 clicks between 12:10 and 12:15 UTC. The item held `clicks` 20 and `alerted` true |
| Totals after all the bursts | Three alert emails in the inbox, one per window and no more. The link's `clicks` total was 166: the 86 from before plus 30, 30, 19 and 1. The new code did not change the stage 4 count |

### Design choices made in this stage

- **Fixed 5-minute windows, one counter per link per window.** A counter is one small item, found directly by its key. A burst of clicks that straddles the edge between two windows is split between them, so it could stay under the limit in both. A sliding window would catch that case, at the cost of more writes and more code. The fixed window was chosen as the simpler design.
- **At most one email per link per window.** The marker is set with a condition, so two copies of the function running at once cannot both send. The marker is set before the email is sent. If the email fails, that window's alert is lost and logged, which was chosen over the risk of sending repeats.
- **The alert never stops a click from being counted.** The window counter is updated after the counting transaction, outside it. If the function stopped between the two, a retry would be recognised as a repeat and skipped, so a window counter could be one short. The alert limit is approximate. The `clicks` total on the link stays exact.
- **Counting only new clicks.** Because the window counter sits behind the repeat check, a message delivered twice by the queue does not push a link towards the limit.
- **The limit is a setting.** Changing it needs no code change. It is 20 for this project, because a short test burst of 30 stays under the 100-a-minute WAF limit.
- **Extra cost per click.** Each new click now causes one more DynamoDB write. The effect on the bill will be measured in Cost Explorer at the end of the project.

## Stage 7: evaluation harness for the AI summary

### What was built

| Piece | Details |
|---|---|
| `evaluation/checks.py` | Six checks written in plain code. Each one compares the summary text with the facts that code counted. No model is used in the checks |
| `evaluation/evaluate.py` | A command-line runner with three modes: `selftest`, `scenarios` and `live`. It exits with a failure code if any check fails |
| Report function (updated) | A `dry_run` option. With `{"days": 7, "dry_run": true}` the function builds the report but sends no email, and returns the summary and the counted facts so the harness can check them. A normal run is unchanged and does not return them |
| Report function (refactored) | The prompt is now built by one function, `build_prompt`, which the real report and the harness both use, so the harness tests exactly what the report sends |

The six checks:

| Check | Passes when |
|---|---|
| `total_stated` | the total number of clicks appears in the summary |
| `top_link_named` | the top link's short code appears in the summary |
| `top_link_count_stated` | the top link's click count appears in the summary |
| `no_invented_numbers` | every number in the summary is one of the numbers given to the model |
| `length_ok` | the summary has at most 3 sentences |
| `no_invented_trends` | the summary has none of a list of trend, comparison or advice words (increase, compared, should, `%`, "last week" and similar) |

The three modes:

- `selftest` feeds the checks known-good and known-bad summaries and confirms each check passes or fails exactly as expected. It uses no model and no AWS, so it can also run anywhere, including in a build pipeline.
- `scenarios` asks the model for a summary of five made-up data sets, several times each, and runs the checks on every answer.
- `live` runs the deployed report function as a dry run on the real click data and checks its summary against the real counts.

### Tests

| Test | Result |
|---|---|
| `selftest`: one good summary and five bad ones (wrong total, wrong top link, invented number plus trend wording, too long, advice wording) | All six were judged correctly. Each bad summary failed exactly the checks it should, and the good one failed none. Run on a development machine and again in CloudShell |
| `scenarios`: 5 data sets (one link; three links with a clear leader; a single click; large numbers with thousands separators, 12,450 clicks over 4 links; all clicks direct), 5 runs each | 25 of 25 summaries passed every check. The model used 3,545 input and 1,684 output tokens in total, about 142 in and 67 out per summary |
| `live`: dry run of the deployed function on the real click data | Facts: 165 clicks, 1 link (D3vdLAk, 165 clicks), 160 direct and 5 from news.example.org. The summary was two sentences and passed all six checks |
| Report function after the change | A dry run returned the summary and facts and sent no email. A normal run sent one email and returned no summary field |

The report counts 165 clicks, while the `clicks` field on the link read 166 at the same time. The difference of one was already there in the first report (55 against 56). The most likely cause is a stage 4 test that published two messages with one click ID before the Firehose stream existed: that click was counted in the table and never archived. This was not checked separately. The report's numbers are right for what it measures, the clicks in the S3 files.

### What the checks cannot catch

- A claim in words, such as "the majority of clicks", is not checked, and neither is a number written as a word ("fifty").
- The trend check is a list of words. A different wording of an invented trend could pass.
- Only one model has been tested (Amazon Nova Lite, temperature 0), and no data set had a tie for first place.
- The checks compare the summary with the numbers the report was given. They cannot tell whether those numbers are right. That is covered by the click-counting tests in the earlier stages.

### Design choices made in this stage

- **The checks use no AI.** A check that asked a model whether another model was right would inherit the same kind of error. Plain code gives the same verdict every time.
- **Test the checks first.** Passing summaries prove little unless the checks are known to fail bad ones, so `selftest` comes first and is part of the harness.
- **Digits inside a short code are not numbers.** A code such as D3vdLAk contains a "3". The number finder ignores digits that touch letters, so a code is never mistaken for an invented number.
- **The harness uses the report's own prompt and model call.** It imports the report function's code, so a change to the prompt is tested without a second copy to keep in step.
- **A dry-run option, not a separate test path.** The live check runs the deployed function itself, so what is tested is what runs every Monday.
- **A failure code on any failed check.** This lets the harness run unattended later, for example in the GitHub Actions pipeline of phase 3.

## Close-out: final measurements and cost

### Final redirect timing

Three rounds of 50 sequential requests to one link, 65 seconds apart, from CloudShell in ca-central-1, with every feature on (WAF, click events, spike counter). All 50 requests returned `302` in every round.

| Round | Fastest | Median | 95th percentile | Slowest |
|---|---|---|---|---|
| 1 | 62 ms | 74 ms | 118 ms | 1,668 ms |
| 2 | 63 ms | 84 ms | 95 ms | 966 ms |
| 3 | 69 ms | 76 ms | 95 ms | 293 ms |

The median history across the build was 52 ms (stage 1), 54 ms (with WAF), 73 ms (with click events, one run) and 74 to 84 ms at the end. The slowest requests in rounds 1 and 2 were seen and not explained; a round of 50 is too small to say whether they are a pattern.

### Cost

Source: Cost Explorer, daily, grouped by service, charge type "Usage" only (the cost at normal prices), exact values read from the downloaded CSV. Days are UTC days. AWS marks the most recent days as estimated. Dec 21 was an estimate when first read and was read again on Dec 23, when it was final. Dec 22 is left out: it was still being updated, and it also holds the tests of the Terraform copy (phase 4).

| Day | Total | WAF | API Gateway | DynamoDB | Bedrock | S3 | SNS | Firehose |
|---|---|---|---|---|---|---|---|---|
| Dec 18 | $0.0016 | none | none | none | none | $0.000005 | none | none |
| Dec 19 | $0.00 | none | none | none | none | none | none | none |
| Dec 20 | $0.0879 | $0.0838 | $0.0034 | $0.0001 | none | $0.0001 | none | none |
| Dec 21 | $0.1978 | $0.1938 | $0.0013 | $0.0015 | $0.0008 | $0.0004 | $0.00008 | $0.00005 |

Dec 18 is mostly $0.0014 of database charge from an earlier project, not from this one. Lambda, Cognito, CloudFront and SQS were exactly $0.00 in the export. Other lines that appeared were under a hundredth of a cent each.

Request and token counts for the same days came from CloudWatch metrics:

| Day | API Gateway requests counted | WAF allowed | WAF blocked | Model input tokens | Model output tokens |
|---|---|---|---|---|---|
| Dec 20 | 2,093 | 916 | 1,100 | none | none |
| Dec 21 | 372 | 371 | none | 4,285 | 2,067 |

What these give:

- **API Gateway, about $0.0034 per 1,000 requests.** Dec 21: $0.0012775 for 372 requests. Dec 20: $0.003423 for the 993 requests left after taking out the 1,100 that the WAF blocked from the 2,093 counted. Both days give the same figure.
- **Everything on the redirect and click path except the model** (API Gateway, DynamoDB, S3, SNS, Firehose): $0.0032518 on Dec 21 for 372 requests, which is $0.0087 per 1,000 requests. That day also holds the report runs, the evaluation runs and console browsing, so the true cost of a redirect alone is lower.
- **One weekly report, about $0.00002.** The model's cost on Dec 21 was $0.000803 for 6,352 tokens, an average of about $0.000126 per 1,000 tokens. A real report used 124 input and 59 to 70 output tokens, about 190 in all. The mix of input to output on the day (about 2.1 to 1) is close to a report's (about 1.9 to 1), so the average is a fair estimate. This is a derived figure, not a separate bill line.
- **WAF is $0.2776 of the $0.2873 total for Dec 18 to 21 (97%).** It charges while nothing is happening. The Dec 20 figure covers part of a day, because the firewall was created that afternoon. Dec 21 is the first full day: $0.1938. That equals one web ACL at $5 a month plus one rule at $1 a month spread over December's 31 days ($0.1935 a day), plus $0.0002 for that day's 372 requests at $0.60 per million. So a firewall like this costs about $0.19 a day, or about $6 a month, whatever the traffic.
- **The extra DynamoDB write for the spike counter** (stage 6) cannot be separated from the rest at this volume: DynamoDB was $0.0015 on the day it ran.

### Checked against the plan in the design document

| Planned measurement | Status |
|---|---|
| Redirect time, median and slowest of a fixed number of requests | Done, above |
| Cost per 1,000 redirects | Done for API Gateway and for the whole path, above |
| Click loss test with replay | Partly. A malformed message reached the dead-letter queue (stage 4). Replaying it into the counter was not tested |
| Time from a burst to the spike email | Not measured. The alert emails arrived within the same few minutes, but the burst times were not logged |
| Weekly report cost per run, and share of test reports that match | Done: about $0.00002, and 25 of 25 plus one live summary |
| Number of Terraform resources and time to destroy | Phase 4 |

### Open items

- Final cost after the later phases, with the system running for longer.

