# Serverless URL shortener on AWS

**Status:** Phase 2 (build in the console) is in progress. Stages 1 to 7 are built and tested: links are created by signed-in users from a web page on CloudFront and followed by anyone, WAF blocks one address above 100 requests a minute, every click is counted once and archived to S3, and each Monday an email report summarises the week's clicks, written by a model from numbers that code counted, with a plain-totals fallback if the model fails, one email alert per link when it gets 20 clicks in 5 minutes, and a test harness that checks the AI summary against the real totals. Measured results are in [the build notes](documentation/phase-2-build.md). The result line for the whole project will be added here when it is finished.

A URL shortener with no servers to manage, built on AWS in ca-central-1. A signed-in user creates short links, anyone can follow them, every click is counted without slowing the redirect, and once a week the system emails the owner a plain-English report on its own traffic.

## What this project will show

- Serverless design: Lambda, API Gateway and DynamoDB, with sign-in through Cognito and rate limiting through WAF
- NoSQL data modelling: key design, a secondary index and conditional writes
- Event-driven design: SNS fan-out, SQS with a dead-letter queue, and safe handling of repeated messages
- A click-history pipeline: Firehose into date-partitioned S3 files
- Using an AI model sensibly: code does the counting, the model only writes the summary, and a test harness checks the summary against the real numbers
- Infrastructure as code with Terraform and deployment from GitHub Actions

## Architecture

![Architecture](architecture.png)

Drawn with the AWS Architecture Icons.

## Phases

- [x] [Phase 1: architecture design](documentation/phase-1-architecture-design.md)
- [ ] [Phase 2: build in the console, stage by stage](documentation/phase-2-build.md) (stages 1 to 7 done, close-out still to do)
- [ ] Phase 3: CI/CD with GitHub Actions
- [ ] Phase 4: rebuild with Terraform

## Trade-offs and cost

The trade-offs are in the [design document](documentation/phase-1-architecture-design.md#trade-offs). Cost is estimated there for now. It will be replaced by a figure measured in Cost Explorer after the build.
