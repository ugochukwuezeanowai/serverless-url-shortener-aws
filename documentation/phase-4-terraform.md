# Phase 4: rebuild with Terraform

**Result:** the whole system, 78 resources, is rebuilt from code with one `terraform apply` in 3 minutes 26 seconds, and removed again with one `terraform destroy` in 4 minutes 7 seconds. After the rebuild a smoke-test script passed all four checks (sign-in required, link created, redirect correct, click counted once) with no manual step in between.

## What was built

A second, separate copy of the system, with every name starting `tf-`, so it can sit next to the copy built by hand in Phase 2 without clashing. Terraform was run from AWS CloudShell. The code is in [`terraform/`](../terraform).

| File | What it holds |
|---|---|
| `versions.tf`, `variables.tf` | Terraform and provider versions, the region, the `tf-` prefix, the Python version, two optional settings (alert email, spike limit) |
| `dynamodb.tf` | The `links` table with its `owner-index` |
| `cognito.tf` | The user pool (self sign-up off) and the web app client |
| `iam.tf` | A role per function, each with one small policy |
| `lambda.tf` | The create, list and redirect functions, zipped straight from `lambda/` |
| `api.tf` | The REST API, the Cognito authorizer, the routes, the CORS answer and the `prod` stage |
| `waf.tf` | The firewall: one rule, 100 requests per minute per address, attached to the API stage |
| `frontend.tf` | The private page bucket, CloudFront with origin access control, the bucket policy, and the upload of the page and of a `config.js` written from the new API and sign-in values |
| `clicks.tf` | The click-events topic, the counting queue and dead-letter queue, the dedupe and window tables, the spike-alert topic, Firehose, the archive bucket and their roles |
| `count-clicks.tf` | The counter function, its role and its queue trigger |
| `report.tf` | The weekly-report topic, the report function and its role, and the Monday 08:00 (Africa/Lagos) schedule |
| `smoke-test.sh` | One command that checks the finished copy end to end |

The 78 resources by kind: IAM 22 (8 roles, 9 policies, 5 attachments), API Gateway 16, Lambda 9 (5 functions, 3 invoke permissions, 1 queue trigger), S3 7, CloudWatch log groups 5, SNS 5 (3 topics, 2 subscriptions), DynamoDB 3, SQS 3, Cognito 2, WAF 2, CloudFront 2, Firehose 1, EventBridge Scheduler 1.

## Measurements

The copy was built in four steps while it was being written, and then rebuilt in one.

| What | Result |
|---|---|
| Build in four steps | 37 resources in 1 m 15 s, 9 in 3 m 0 s (CloudFront took 2 m 38 s of that), 23 plus 1 changed in 1 m 52 s, 9 in 54 s. 421 s in all |
| Destroy, everything | 78 resources in 4 m 7 s. CloudFront took 3 m 44 s of that |
| Rebuild from nothing in one `terraform apply` | 78 resources in 3 m 26 s, with no retry and no error. Faster than the four steps added together, because Terraform builds independent pieces at the same time |
| Smoke test after the rebuild | 4 of 4 checks passed |
| Resources counted | 78 (80 blocks in the files, minus 2 optional email subscriptions that stay off unless an address is given) |

CloudFront is the slowest part both ways: 2 m 38 s to create and 3 m 44 s to delete in the runs above.

## Tests on the copy

| Test | Result |
|---|---|
| Create a link with no token | `401` |
| Sign in and create a link | `201` and a short code |
| Follow the short link | `302` to the right address |
| Open the CloudFront page, sign in, create a link and follow it | Worked. The page found its API and sign-in values with no manual step, because Terraform wrote `config.js` |
| 5 redirects with a referring site set | Five `302`. The link's count went to exactly 5 and the dedupe table held 5 |
| Archive | 5 lines reached S3 about a minute later, each with a click ID, the short code, a time and the site name only (the test request carried a path and a query string) |
| Weekly report, dry run | Total 5, one link, one referring site. The model was used (112 tokens in, 58 out) and its 3 sentences matched the counts |
| Smoke test, after destroy and one-command rebuild | 4 of 4 passed: no token refused, link created, redirect correct, click counted once. The first redirect after the rebuild took 0.93 s, which is a cold function and not a typical time |

## Design choices

- **A prefix on every name.** One variable, `prefix`, is put in front of every name. That is why the copy could run beside the hand-built system, and why a second environment would be a second set of values and not a rewrite.
- **One role per function, one small policy each.** Same rule as the console build. The counter's role holds the transaction permissions on the two tables, the queue and the spike topic, and nothing else.
- **Log groups are created by Terraform.** Otherwise Lambda creates them on first use, Terraform does not know about them, and `destroy` leaves them behind with no end date.
- **The page works with no manual step.** Terraform uploads `index.html` and writes `config.js` from the API address and the app client ID, so a rebuild gives a working site and not an empty one.
- **Buckets get a generated suffix and `force_destroy`.** Names must be unique worldwide, and `destroy` should empty a bucket and not stop on it.
- **The firewall's window is set to 60 seconds.** The provider's default window is 5 minutes, which would have been a different rule from the 1-minute one built by hand.
- **Alert emails are optional and never in the repository.** The address is a variable with an empty default. With none, no email subscription is created. With one, it is passed in when running and confirmed from the inbox.
- **The Lambda code is zipped from `lambda/`.** There is one copy of the code, used by the console build, the pipeline and Terraform. The counter's table names became settings (with the old names as defaults) so the copy could use its own tables.

## Problems and fixes

- **`terraform init` failed while installing the AWS provider.** CloudShell's permanent storage is 1 GB, it was 99% full (890 MB used), and the AWS provider is several hundred MB. Pointing Terraform's plugin folder at the temporary area (`export TF_DATA_DIR=/tmp/tfdata`) fixed it. The setting lasts only for one CloudShell session, so it has to be set again and `terraform init` run again in a new one.
- **Two deprecation warnings** (`hash_key` and `range_key` on the DynamoDB table and its index; the provider now prefers `key_schema`). The configuration is valid and applied cleanly, so the warnings were left as they are.

## Limits

- The firewall rule, the spike alert and the scheduled weekly email were created on the copy but **not tested again there**. They were tested on the hand-built copy in Phase 2. On the Terraform copy the report was checked with a dry run only.
- State is kept in a local file in CloudShell, not in a shared remote store with locking. That is fine for one person building and removing a copy. A team would put it in S3.
- CloudShell's storage is deleted after a long period of inactivity, which would lose the state file for a copy that was still running.
- The Terraform copy has no CI/CD pipeline of its own. The Phase 3 pipeline deploys to the hand-built copy.
- The cost of the second firewall was not separated from the first in Cost Explorer.
