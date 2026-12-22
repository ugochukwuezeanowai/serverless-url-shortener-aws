# Phase 1: Architecture design

**Status:** this is the design as written before the build. Every number in this file was a target or an estimate. The measured values are in the [build notes](phase-2-build.md), and the [README](../README.md#what-changed-from-the-design) lists where the build differs from this design.

**Goal:** a URL shortener with no servers to manage. It costs close to nothing when idle, redirects quickly, does not lose click data, and emails the owner a plain-English report on its own traffic every week.

## The problem

1. **Long links are awkward.** A link with a long path and tracking parameters breaks when pasted into messages and cannot be typed or printed. People want a short one.
2. **A server running all day wastes money.** Traffic is unpredictable. A server sized for the busy day is idle most of the time, and one sized for the quiet day fails when traffic spikes.
3. **Owners cannot see what is happening.** Raw click data is hard to read, so someone has to turn it into plain words.

## What gets built

1. **Create:** a signed-in user submits a long URL and receives a short link.
2. **Redirect:** anyone who opens the short link is sent to the long URL.
3. **Count:** every click is recorded without slowing the redirect.
4. **Report:** once a week the system emails the owner a short summary of last week's clicks.

Two extras sit on top: a **spike alert** when one link suddenly gets far more clicks than normal, and an **evaluation harness** that checks the weekly summary against the real numbers.

## Architecture

![Architecture](../architecture.png)

The outer box is the AWS Region. There is no VPC, subnet or Availability Zone box on purpose: every service here is a regional or edge service that AWS runs across zones for us, and the Lambda functions are not attached to a VPC. See "No VPC" in the trade-offs.

| Piece | Job |
|---|---|
| CloudFront and S3 | Serve the web page where a user pastes a link |
| AWS WAF | Rate-limit the API so one client cannot flood it |
| Amazon Cognito | Sign-in. Only signed-in users can create and list links |
| API Gateway (REST) | Public entry point for every request |
| Lambda (create, list, redirect) | The application logic |
| DynamoDB `links` | Short code, long URL, owner, created time, click count |
| DynamoDB `click-dedupe` | Remembers recent click IDs so a repeated message is not counted twice |
| SNS `click-events` | Announces each click to several subscribers |
| SQS queue and dead-letter queue | Buffer click messages. Messages that keep failing are set aside |
| Lambda (counter) | Reads the queue and adds one to the link's click count |
| Firehose and S3 `clicks/` | Store every click as batched files, sorted by date |
| EventBridge Scheduler | Starts the weekly report |
| Lambda (report) | Counts last week's clicks in code and asks the AI model to write the summary |
| Amazon Bedrock | Turns the totals into a few readable sentences |
| SNS `reports` | Emails the summary and the spike alerts |
| Lambda (evaluator) | Checks the summary against the totals |
| CloudWatch | Logs, metrics, alarms and a dashboard |
| Terraform, GitHub Actions | Rebuild everything from code and deploy changes |

## The three paths

**Visitor path (must be fast).** Request, then API Gateway, then the redirect Lambda reads the link from DynamoDB and returns a 302 redirect. Before returning, it publishes a click event to SNS. If that publish fails, the redirect still succeeds and the failure is logged. A visitor never waits for analytics.

**Click path (after the visitor has gone).** SNS delivers the event to two subscribers:
- SQS, then the counter Lambda adds one to the link's count. After three failed attempts a message moves to the dead-letter queue, where it can be inspected.
- Firehose, which batches events into date-partitioned files in S3 (`clicks/year=/month=/day=/`). One file per click would be wasteful.

**Weekly path.** EventBridge Scheduler starts the report Lambda once a week. The Lambda reads the week's click files and counts the totals in code: total clicks, top links, busiest day, top referring sites and the change from the previous week. **Only these totals go to the AI model.** The model writes the summary and SNS emails it. If the model call fails, the plain totals are emailed instead, so the report always arrives.

The rule behind this design: **code does the counting and the model only writes sentences.** The numbers stay accurate, and the AI cost stays tiny because the model never sees raw click data.

## Data design

**Table `links`**
- Partition key: `code` (string, 7 random base-62 characters)
- Attributes: `longUrl`, `ownerId`, `createdAt`, `clicks` (number)
- Global secondary index `owner-index`: partition key `ownerId`, sort key `createdAt`, so "list my links" does not scan the table.

**Table `click-dedupe`**
- Partition key: `clickId` (string), with a time-to-live so old entries expire by themselves.

| Question | How it is answered |
|---|---|
| Where does this short code go? | `GetItem` on `links` by `code` |
| Create a link without overwriting another | `PutItem` with the condition that `code` does not exist yet. On a collision, generate a new code and retry |
| List a user's links | `Query` on `owner-index` |
| Count a click | One transaction: write `clickId` to `click-dedupe` (fails if already there) and add one to `clicks` on `links`. A duplicate message therefore changes nothing |

DynamoDB was chosen over a relational database because every question above is a lookup by key, and it costs almost nothing when idle.

## API

| Route | Auth | Purpose |
|---|---|---|
| `POST /links` | Cognito | Create a short link. Validates the URL (http or https only, length limit) |
| `GET /links` | Cognito | List the signed-in user's links |
| `GET /{code}` | Public | Redirect to the long URL, or return 404 |

## Security

- Sign-in is required to create or list links. Redirects stay public.
- Self sign-up is off. Users are created by the owner, which limits who can create links on a public redirector.
- A rate-based WAF rule limits requests from a single client.
- Each Lambda has its own IAM role with only the permissions it needs.
- The functions run outside a VPC, so IAM roles are the main access control between them and the data. Nothing here needs a private subnet.
- The front-end bucket is private and reachable only through CloudFront.
- Click events store the short code, a timestamp and the referring site name. They do not store IP addresses.
- Data sent to the AI model is limited to totals and short codes. No long URLs and no personal data.
- A redirector can be abused for phishing. Requiring sign-in, limiting the rate and the ability to disable a link are the mitigations. The first two are built, and disabling a link is on the next-steps list.

## Region and AI model

Everything runs in **ca-central-1**. For the weekly report, AWS documents that newer Claude models such as Claude Haiku 4.5 are reached from Canada (Central) through a cross-Region inference profile, for example `global.anthropic.claude-haiku-4-5-20251001-v1:0` or the US profile. Data at rest stays in ca-central-1, but the single weekly request may be processed in another Region. The IAM policy has to allow the model in every destination Region of the profile.
Sources: [AWS blog on cross-Region inference for Canada](https://aws.amazon.com/blogs/machine-learning/accelerate-generative-ai-innovation-in-canada-with-amazon-bedrock-cross-region-inference), [AWS guide on Canadian data residency](https://builder.aws.com/content/3EuyyJgS9hWozGI9oUJIU6nCfMk/cross-region-inference-and-canadian-data-residency-a-technical-architecture-guide).

The exact model is chosen in stage 5 after checking what is available and priced at that time.

## Trade-offs

| Decision | Why | What it costs |
|---|---|---|
| API Gateway REST API instead of the cheaper HTTP API | WAF attaches to REST API stages and Cognito authorizers are built in. HTTP APIs do not support WAF directly (to be confirmed in the console in stage 2) | A higher price per request |
| DynamoDB instead of RDS | All access is by key, no idle cost, no server | No ad-hoc SQL on live data. Analytics go through the S3 click files |
| SNS fan-out to SQS and Firehose | Counting and history are separate consumers, and either can fail without touching the other | More services than a single queue |
| Dead-letter queue and dedupe table | No click is silently lost, and a repeated message is not counted twice | One more table and a transaction on every click |
| Code counts, AI only writes | Accurate numbers, tiny AI cost | The summary can only describe what the code computed |
| Firehose batches into S3 | Cheap storage, no batching code | Data appears in S3 after Firehose's buffer interval, not instantly |
| Short links use the API Gateway address | No domain cost | The link is longer than a custom domain would give |
| No VPC: Lambda functions run outside any VPC | They only talk to AWS services (DynamoDB, SNS, S3, Bedrock), so no private network is needed. This avoids NAT gateways, which were the largest cost line in Project 2 | The functions are not network-isolated. Protection comes from per-function IAM roles. If a function later needs a private resource such as a database, it would be attached to a VPC with a DynamoDB gateway endpoint so traffic does not need a NAT gateway |
| Cognito sign-in in version 1 | Authentication is a core skill for a serverless API | Extra setup compared with an open API |

## Cost estimate

These are estimates only. Each is replaced by a Cost Explorer figure after the build.

- Lambda, API Gateway, DynamoDB, SNS, SQS and Firehose should cost pennies at portfolio traffic.
- Cognito and CloudFront are expected to be inside their free allowances at this scale.
- **WAF is the main fixed cost.** It charges for the web ACL and each rule, so the stack is built, measured and destroyed instead of left running.
- The weekly AI call should cost a few cents per run. The price is confirmed in stage 5.

## What will be measured

Only real numbers from the running system:
- Redirect time (median and slowest of a fixed number of requests)
- Cost per 1,000 redirects, from Cost Explorer
- Click loss test: break the counter on purpose and show that every message ends up in the dead-letter queue and can be replayed
- Time from a burst of clicks to the spike alert email
- Weekly report: cost per run, and the share of test reports that match the real totals
- Number of Terraform resources and time to destroy them

## Left out of version 1

- A custom domain (about a yearly fee, and teaches little that the project does not already show)
- Disabling or expiring individual links
- A per-user analytics dashboard

## Build stages

1. Core: create and redirect with DynamoDB
2. Cognito and WAF
3. Front end on S3 and CloudFront
4. Click events: SNS, SQS with dead-letter queue, dedupe, Firehose to S3
5. Weekly AI report
6. Spike alert
7. Evaluation harness
8. Terraform and GitHub Actions
