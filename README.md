# Serverless URL shortener on AWS

**Result:** a URL shortener with no servers to manage that followed 50 of 50 test links in every one of three timed rounds (median 74, 84 and 76 ms), counts every click once, and emails a weekly report written by an AI model whose numbers matched the real totals in 25 of 25 test summaries. All the testing cost about $0.29 in usage at normal prices, 97% of it the web firewall (WAF). The services on the redirect and click path together cost under 1 cent per 1,000 requests. The whole system also rebuilds from code: 78 resources in one `terraform apply` in 3 min 26 s, removed again in 4 min 7 s.

Built on AWS in ca-central-1. A signed-in user creates short links, anyone can follow them, every click is counted without slowing the redirect, and once a week the system emails the owner a plain-English report on its own traffic. A second email warns when one link gets 20 clicks in 5 minutes.

**Status:** all four phases are finished: the design, the console build with its measurements, the deploy pipeline and the Terraform rebuild. Every number in this repo was measured while the system was running; the AWS resources were then removed to avoid ongoing cost.

## Architecture

![Architecture of the finished system](architecture-as-built.png)

Drawn with the AWS Architecture Icons. There is no VPC on purpose: every service here is regional or edge, and the Lambda functions only talk to AWS services.

| Piece | Job |
|---|---|
| CloudFront and a private S3 bucket | Serve the web page where a signed-in user pastes a link |
| AWS WAF | Blocks one address above 100 requests a minute |
| Cognito | Sign-in. Self sign-up is off. Only signed-in users can create and list links |
| API Gateway (REST) | `POST /links`, `GET /links` (signed in) and `GET /{code}` (public redirect) |
| Lambda (create, list, redirect) | The application logic. Each function has its own IAM role |
| DynamoDB `links` | Short code, long URL, owner, created time, click count. Index `owner-index` lists one user's links |
| SNS `click-events` | Announces each click to two independent consumers |
| SQS and a dead-letter queue | Buffer for the counter. A message that fails 3 times is set aside for 14 days |
| Lambda (counter) and DynamoDB `click-dedupe` | Count each click once, even if a message is delivered twice |
| Firehose and S3 `clicks/` | Archive every click as compressed files sorted by date |
| DynamoDB `click-buckets` and SNS `spike-alerts` | Count clicks per link per 5-minute window and send one email when it reaches 20 |
| EventBridge Scheduler, Lambda (report), Bedrock, SNS `weekly-report` | Every Monday: code counts the week, a model writes a short summary, SNS emails it |
| `evaluation/` scripts | Check the model's summary against the real numbers |

## How it works

**Visitor path (must be fast).** Request, WAF, API Gateway, then the redirect function reads the link from DynamoDB and returns a 302. It publishes a click event to SNS before answering, with a short timeout and one attempt. If SNS is slow or down the person still gets the redirect, and the cost is one uncounted click.

**Click path (after the visitor has left).** SNS delivers each click to the counter queue and to Firehose. The counter records the click ID and adds one to the link's count in one all-or-nothing transaction, so a repeated message changes nothing. Firehose writes the raw clicks to S3: a short code, a time and the referring site name, never an address.

**Weekly path.** The report function reads the last 7 days of click files and counts them in plain code. Only the totals, the top 5 short codes and the top 3 referring site names go to the model, which writes at most 3 sentences. The email is that summary followed by a "numbers" block that code wrote, so the numbers are right even if the summary is not. If the model call fails, the email still arrives with the plain totals.

The rule behind the design: **code does the counting, the model only writes sentences.**

## Measured results

All numbers come from the running system. Full detail and the problems found along the way are in the [build notes](documentation/phase-2-build.md).

| What | Result |
|---|---|
| Redirect time, 3 rounds of 50 sequential requests from CloudShell in the same region | All 50 returned 302 each round. Median 74, 84 and 76 ms. 95th percentile 118, 95 and 95 ms. Fastest 62, 63 and 69 ms. Slowest 1,668, 966 and 293 ms (the slow ones were seen and not explained) |
| Cost of click events on redirect time | Median rose from about 53 ms to about 73 ms, because the redirect waits for the SNS publish |
| Rate limit | One address got exactly 100 requests through and the next 50 were blocked with 403. WAF added about 2 ms to the median |
| Click counting | 5 redirects raised a count from 1 to 6. Two identical messages were counted once. A malformed message ended in the dead-letter queue |
| Spike alert | A burst of 30 sent one email. A second burst in the same window sent none. 19 clicks in the next window sent none and the 20th sent one. The link's count stayed exact (166) |
| Weekly report | Matched the real counts in a manual run, a scheduled run and a dry run. When the model was made to fail, the email still arrived with plain totals |
| AI summary checks | Six code checks caught every deliberately wrong summary. 25 of 25 generated summaries passed all six, and so did the one on real data |

Screenshots of each stage are in [`screenshots/`](documentation/screenshots.md). A few:

![Final redirect timing](screenshots/final-01-redirect-timing-three-rounds.png)

![Weekly report email](screenshots/stage5-03-report-email.png)

![Spike alert emails](screenshots/stage6-04-alert-emails.png)

![AI summary checks](screenshots/stage7-02-scenarios-25-of-25.png)

## Deploy pipeline

Every push to `main` that changes code runs a GitHub Actions pipeline ([`deploy.yml`](.github/workflows/deploy.yml)) of three jobs, each starting only if the one before passed: check the code, deploy to AWS, then smoke-test the live system. The whole run took 47 to 66 seconds. AWS access comes from a role that only this repository's `main` branch can use, with credentials that expire on their own, so no AWS key is stored. The role can only update the five functions, upload the web page and clear the CloudFront cache.

A deliberately broken commit was stopped by the check before it reached AWS, and the fix reached AWS 47 seconds after it was pushed. The smoke test signs in as a dedicated test user, creates a link and follows it. Details, the problems met and the limits are in the [Phase 3 notes](documentation/phase-3-cicd.md).

## Rebuild with Terraform

The whole system is also written as Terraform code in [`terraform/`](terraform), built as a second copy with every name starting `tf-`. Measured in AWS CloudShell:

| What | Result |
|---|---|
| Resources | 78 |
| Build from nothing, one `terraform apply` | 3 min 26 s |
| Remove everything, one `terraform destroy` | 4 min 7 s (CloudFront alone is 3 min 44 s) |
| Check after the rebuild | A smoke-test script passed 4 of 4: sign-in required, link created, redirect correct, click counted once |

The page, the API address and the sign-in settings are wired together by Terraform, so a rebuild gives a working site with no manual step. Details, the problems met and what was not re-tested on the copy are in the [Phase 4 notes](documentation/phase-4-terraform.md).

## Trade-offs

| Decision | Why | What it costs |
|---|---|---|
| REST API instead of the cheaper HTTP API | WAF attaches to REST API stages, and Cognito sign-in is built in | A higher price per request (about $0.0034 per 1,000 measured) |
| DynamoDB instead of a relational database | Every question is a lookup by key, and it costs almost nothing when idle | No ad-hoc SQL on live data. Analysis goes through the S3 click files |
| SNS fan-out to a queue and to Firehose | Counting and history are separate, and either can fail without touching the other | More services than one queue |
| Dead-letter queue and a dedupe table | No click is silently lost and none is counted twice | One more table and a transaction on every click |
| Click event published before the redirect, best effort | One simple path, and a failed publish never blocks the visitor | About 20 ms more on the median, and a click is lost if SNS fails |
| Code counts, the model only writes | Accurate numbers and a tiny AI cost | The summary can only describe what code computed |
| Cheap small model (Amazon Nova Lite) | The job is to restate a few numbers. Checks guard the result | It cannot be trusted without those checks |
| Fixed 5-minute windows for the spike alert | One small counter per link per window, found by key | A burst split across a window edge can stay under the limit in both |
| Alert marker set before the email is sent | Two copies of the function can never both send | If the email fails, that window's alert is lost and logged |
| No VPC | Nothing here needs a private network, and it avoids NAT gateway costs | Functions are not network-isolated. IAM roles per function are the control |
| Short links use the API Gateway address | No domain to buy | The link is longer than a custom domain would give |

## Cost

Usage cost at normal prices from Cost Explorer for the whole test period.

| Day (UTC) | Total | WAF | Everything else |
|---|---|---|---|
| Dec 18 | $0.0016 | none | $0.0016 (mostly a small leftover charge from an earlier project's database) |
| Dec 19 | $0.00 | none | none |
| Dec 20 | $0.0879 | $0.0838 | $0.0041 |
| Dec 21 | $0.1978 | $0.1938 | $0.0041 |
| **Dec 18 to 21** | **$0.2873** | **$0.2776** | **$0.0098** |

- **WAF is 97% of the cost, and it is the only part that charges while nothing is happening.** Dec 20 is a part day, because the firewall was created that afternoon. Dec 21 is the first full day: $0.1938. That is one web ACL at $5 a month plus one rule at $1 a month, spread over December's 31 days ($0.1935 a day), plus $0.0002 for that day's 372 requests. So the firewall costs about $0.19 a day, or about $6 a month, with or without traffic.
- **Per request, the services on the redirect and click path together** (API Gateway, DynamoDB, S3, SNS, Firehose) cost $0.0033 for 372 requests on Dec 21, which is under 1 cent per 1,000. That figure includes everything those services did that day, so it overstates the redirect alone. API Gateway on its own came to about $0.0034 per 1,000 requests on both days measured.
- **One weekly report costs about $0.00002.** On Dec 21 the model's cost was $0.0008 for 6,352 tokens (4,285 in, 2,067 out), and a real report uses about 190 tokens. At one report a week that is about a tenth of a cent a year.
- Lambda, Cognito, CloudFront and SQS showed no cost at this volume.
- At real traffic the per-request lines would grow and WAF would stay the same.

## What changed from the design

The [design document](documentation/phase-1-architecture-design.md) is kept as it was written. Where the build differs:

- The weekly summary uses **Amazon Nova Lite**, not Claude Haiku. Haiku returned "not available for this account" and the cause was not found.
- The evaluation is a **command-line script** run from CloudShell, not a Lambda function.
- The report sends the total, top 5 links and top 3 referring sites. It does **not** include busiest day or change from the previous week, and a check rejects invented trends.
- There are **two email topics** (`weekly-report` and `spike-alerts`), not one.
- **No CloudWatch dashboard or alarms** were built. Logs are in CloudWatch Logs.
- Redriving the dead-letter queue back into the counter was **not tested**. Only the arrival of failed messages in the queue was.

## Security and privacy

- Sign-in is required to create or list links. Self sign-up is off. Redirects are public.
- A WAF rate rule limits each address. Each Lambda function has its own role with one action on one resource (see [`iam/`](iam)).
- The front-end bucket is private and reachable only through CloudFront. The page keeps the sign-in token in memory only.
- Click records hold a random ID, the short code, a time and the referring site name. No IP address, user ID or full address is stored, and none goes to the model.
- Deploys use GitHub's short-lived sign-in. No AWS access key exists, and the deploy role is limited to this repository's `main` branch and to four actions (see [`iam/`](iam)).
- This repository holds no account number, API address, bucket name or email address. Deployment values live in settings, and `frontend/config.js` is not committed (see `config.example.js`).
- A redirector can be abused for phishing. Sign-in, the rate limit and no open sign-up are the mitigations. Disabling a single link is not built.

## Known limits

- The redirect median is about 74 ms from inside the same region. Slow outliers of 0.3 to 1.7 s were seen and not explained.
- The spike alert is approximate near window edges. The click total on each link is exact.
- The `clicks` field was one higher than the report's count (166 against 165), most likely from an early test click that was counted before the archive existed.
- On the Terraform copy, the firewall rule, the spike alert and the scheduled email were created but not tested again. Terraform state is a local file, not a shared store.
- The AI checks cannot catch a wrong claim in words, a number written as a word, or a trend described in unlisted words. See the build notes.

## Phases

- [x] [Phase 1: architecture design](documentation/phase-1-architecture-design.md)
- [x] [Phase 2: build in the console, with measurements](documentation/phase-2-build.md)
- [x] [Phase 3: CI/CD with GitHub Actions](documentation/phase-3-cicd.md)
- [x] [Phase 4: rebuild with Terraform](documentation/phase-4-terraform.md)

## Repository

- `lambda/` the five functions
- `terraform/` the whole system as code, plus a smoke-test script
- `.github/workflows/` the check, deploy and smoke-test pipeline
- `iam/` the permission policy for each function (account number and bucket name are placeholders)
- `frontend/` the web page
- `evaluation/` the checks and the runner for the AI summary
- `documentation/` the design, the build, pipeline and Terraform notes, and the screenshots index
