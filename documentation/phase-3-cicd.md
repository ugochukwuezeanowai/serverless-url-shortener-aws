# Phase 3: CI/CD with GitHub Actions

**Result:** every push to `main` that changes code is checked, deployed and tested against the live system by a pipeline that takes about a minute (58 s and 66 s in the two runs that include the smoke test). It signs in to AWS with a short-lived role, so no AWS access key is stored anywhere. A deliberately broken commit was stopped before it reached AWS, and the last good code was back in place 47 seconds after the fix was pushed.

## What the pipeline does

The workflow file is [`.github/workflows/deploy.yml`](../.github/workflows/deploy.yml). It runs on a push to `main` that touches `lambda/`, `frontend/`, `evaluation/` or the workflow file itself, and it can also be started by hand. Three jobs run one after another, and a job only starts if the one before it passed.

| Job | What it does | Typical time |
|---|---|---|
| Check the code | Compiles all five Lambda functions, then runs the AI-report checks' own self-test (`evaluation/evaluate.py selftest`, which needs no AWS) | 7 s |
| Deploy to AWS | Signs in with the GitHub trust link, updates the five functions, uploads the front end, clears the CloudFront cache | 23 to 26 s |
| Smoke test the live system | Sends a request with no sign-in (expects 401), signs in as a dedicated test user, creates a link (expects 201), follows it (expects 302 to the right address) | 6 s |

Only one deploy runs at a time. A second push waits for the first to finish.

## How the sign-in works (no stored keys)

1. AWS has an identity provider for `token.actions.githubusercontent.com` (an OpenID Connect provider).
2. A role, `github-actions-shortener-deploy`, trusts that provider. Its trust rule accepts only the audience `sts.amazonaws.com` and only one subject: this repository, on the `main` branch ([`iam/github-actions-trust-policy.json`](../iam/github-actions-trust-policy.json)). A fork, another repository or another branch is refused.
3. When a job starts, GitHub gives it a signed token that says where it is running. The job trades that token with AWS for credentials that expire on their own.

The role's permissions ([`iam/github-actions-deploy-policy.json`](../iam/github-actions-deploy-policy.json)) allow four things only: update the code of functions whose names start with `shortener-`, list and write the front-end bucket, and clear the CloudFront cache. The pipeline cannot touch the tables, queues, Cognito, the firewall, other roles, or the click-data bucket.

Seven values are kept as GitHub repository secrets, so none of them is in the repository: the role address, the front-end bucket name, the CloudFront distribution ID, the API address, the Cognito app client ID, and the test user's email and password. The test user is a separate account created only for the smoke test, so no personal login is stored.

## Tests of the pipeline

| Test | What was pushed | Result |
|---|---|---|
| Small change | A comment line added to the `list-links` function | Check 7 s, deploy 26 s, 56 s in total. The function's "last modified" time matched the run |
| Deliberate mistake | A line of invalid Python added to the same function | "Check the code" failed in 15 s with `SyntaxError: '(' was never closed`. The deploy and the self-test were skipped, and the function's "last modified" time did not change |
| Rollback | The broken line removed again | Check 8 s, deploy 25 s, 47 s from push to deployed. The function showed as modified 48 s earlier |
| Smoke test added | The third job | 58 s in total, then 66 s on a re-run after the trust rule was tightened. All three jobs green both times |

The rollback is "push the last good code again", not a one-click switch. See the limits below.

## Problems met and how they were fixed

- **"Not authorized to perform sts:AssumeRoleWithWebIdentity".** The role address was correct, but the trust rule did not match. GitHub now puts permanent account and repository ID numbers into the subject it sends (`repo:OWNER@OWNER-ID/REPO@REPO-ID:ref:refs/heads/main`), not the plain `repo:OWNER/REPO:ref:refs/heads/main` that older guides show. AWS gives this same message when the role address is wrong and when the trust rule does not match, so it does not say which. A temporary step printed the subject GitHub was sending, which settled it. The trust rule now holds only the ID form, which also ties the role to the account and repository by number and not only by name. The temporary step was removed.
- **Invalid workflow file (line 84).** The first line of the smoke-test job lost its two leading spaces when it was pasted, so the file was not valid YAML. GitHub then ran nothing and showed no job list, only an annotation naming the line.
- **Node 20 warnings.** The first versions of the checkout, Python and AWS sign-in actions ran on a retired Node version and printed warnings. All three were moved to versions built for Node 24.

## Trade-offs

- **Code is deployed by uploading a zip.** There are no function versions or aliases, so a rollback is a new commit and takes about as long as any deploy (47 s here). Versions and aliases would allow an instant switch back, at the cost of more moving parts.
- **All five functions are updated on every deploy,** even when only one changed. It keeps the workflow short, and the whole deploy is 25 s.
- **The front-end upload leaves out `config.js`.** That file holds the API address and app client ID, is not in the repository, and already sits in the bucket. Without the exclusion the sync would delete it.
- **The smoke test creates one small record per run,** owned by the test user. At one link per deploy that is negligible, and it is never cleaned up.
- **Infrastructure changes are not deployed by this pipeline.** It ships code and the web page only. Tables, queues, the API and the rest are still made by hand until Phase 4.
- **Cost.** GitHub does not charge for standard runners on public repositories. The AWS side adds a handful of requests per run; it was not measured separately and is lost in the totals in the README.

## Known limits

- The smoke test checks the redirect and the sign-in path. It does not check clicks being counted, the weekly report or the spike alert.
- If the smoke test fails, the new code stays deployed. The pipeline reports the failure but does not switch back by itself.
- The workflow was tested from the GitHub web editor, so every change was a direct push to `main`. Pull-request checks were not set up.
