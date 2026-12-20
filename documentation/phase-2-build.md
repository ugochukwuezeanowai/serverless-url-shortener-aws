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
