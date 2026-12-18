# Serverless URL shortener on AWS

**Status:** Phase 1 (design) is complete. Nothing is built yet. Measured results will be added here, in a result line at the top, as each stage is finished.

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
- [ ] Phase 2: build in the console, stage by stage
- [ ] Phase 3: CI/CD with GitHub Actions
- [ ] Phase 4: rebuild with Terraform

## Trade-offs and cost

The trade-offs are in the [design document](documentation/phase-1-architecture-design.md#trade-offs). Cost is estimated there for now. It will be replaced by a figure measured in Cost Explorer after the build.
