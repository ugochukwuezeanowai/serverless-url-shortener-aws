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

Not in this stage yet: sign-in (the owner is recorded as `anonymous`), WAF, the front end and click events. Until sign-in is added the create route is open, so the stage URL is not published.

### Tests

- Each function was first run alone with a saved test event in the Lambda console. Create returned `201` and the item appeared in the table with the expected fields (`clicks` 0, `ownerId` `anonymous`, an ISO timestamp). Redirect returned `302` with the right `Location`.
- Through the API, one command created a link and immediately followed it. The response was `HTTP/2 302` with `location` set to the original URL.

### Problems and fixes

- **First test returned 500 with `ResourceNotFoundException`.** The table had been created as `Links` with a capital L. DynamoDB table names are case-sensitive, so the code looked for `links` and found nothing. The table was empty, so it was deleted and recreated as `links`, with the index added again. No code or permission change was needed.

### Design choices made in this stage

- **Strongly consistent read in the redirect.** A link works the instant it is created, even if DynamoDB has not finished copying the new item everywhere. It costs slightly more per read, which is small for this workload.
- **Conditional write on create.** `attribute_not_exists(code)` means two links can never share a code. On a clash the function tries a new code, up to 5 times.
- **Per-function IAM roles.** The create function can only write and the redirect function can only read.
