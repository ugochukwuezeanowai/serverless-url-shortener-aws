# Click path: redirect -> SNS topic -> (SQS queue -> counter) and (Firehose -> S3 archive).

resource "aws_sns_topic" "click_events" {
  name = "${var.prefix}click-events"
}

# --- Counting branch: queue, dead-letter queue, dedupe table, window table ---
resource "aws_sqs_queue" "dlq" {
  name                      = "${var.prefix}click-counter-dlq"
  message_retention_seconds = 1209600 # 14 days
}

resource "aws_sqs_queue" "counter" {
  name                       = "${var.prefix}click-counter-queue"
  visibility_timeout_seconds = 60

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq.arn
    maxReceiveCount     = 3
  })
}

# Only this topic may put messages on the queue.
resource "aws_sqs_queue_policy" "counter" {
  queue_url = aws_sqs_queue.counter.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "sns.amazonaws.com" }
      Action    = "sqs:SendMessage"
      Resource  = aws_sqs_queue.counter.arn
      Condition = { ArnEquals = { "aws:SourceArn" = aws_sns_topic.click_events.arn } }
    }]
  })
}

resource "aws_sns_topic_subscription" "counter" {
  topic_arn            = aws_sns_topic.click_events.arn
  protocol             = "sqs"
  endpoint             = aws_sqs_queue.counter.arn
  raw_message_delivery = true
  depends_on           = [aws_sqs_queue_policy.counter]
}

resource "aws_dynamodb_table" "dedupe" {
  name         = "${var.prefix}click-dedupe"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "clickId"

  attribute {
    name = "clickId"
    type = "S"
  }

  ttl {
    attribute_name = "expiresAt"
    enabled        = true
  }
}

resource "aws_dynamodb_table" "buckets" {
  name         = "${var.prefix}click-buckets"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "bucketKey"

  attribute {
    name = "bucketKey"
    type = "S"
  }

  ttl {
    attribute_name = "expiresAt"
    enabled        = true
  }
}

# --- Spike alerts ---
resource "aws_sns_topic" "spike_alerts" {
  name = "${var.prefix}spike-alerts"
}

# Created only when an address is given. The owner must click the confirmation email.
resource "aws_sns_topic_subscription" "spike_email" {
  count     = var.alert_email == "" ? 0 : 1
  topic_arn = aws_sns_topic.spike_alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

# --- Archive branch: Firehose writes the raw events to a private bucket ---
resource "aws_s3_bucket" "clicks" {
  bucket_prefix = "${var.prefix}shortener-clicks-"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "clicks" {
  bucket                  = aws_s3_bucket.clicks.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

data "aws_iam_policy_document" "firehose_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["firehose.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "firehose" {
  name               = "${var.prefix}click-events-firehose"
  assume_role_policy = data.aws_iam_policy_document.firehose_trust.json
}

resource "aws_iam_role_policy" "firehose" {
  name = "write-click-archive"
  role = aws_iam_role.firehose.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "s3:AbortMultipartUpload",
        "s3:GetBucketLocation",
        "s3:GetObject",
        "s3:ListBucket",
        "s3:ListBucketMultipartUploads",
        "s3:PutObject"
      ]
      Resource = [aws_s3_bucket.clicks.arn, "${aws_s3_bucket.clicks.arn}/*"]
    }]
  })
}

resource "aws_kinesis_firehose_delivery_stream" "clicks" {
  name        = "${var.prefix}click-events-to-s3"
  destination = "extended_s3"

  extended_s3_configuration {
    role_arn            = aws_iam_role.firehose.arn
    bucket_arn          = aws_s3_bucket.clicks.arn
    prefix              = "clicks/year=!{timestamp:yyyy}/month=!{timestamp:MM}/day=!{timestamp:dd}/"
    error_output_prefix = "errors/!{firehose:error-output-type}/year=!{timestamp:yyyy}/month=!{timestamp:MM}/day=!{timestamp:dd}/"
    buffering_size      = 1  # MiB
    buffering_interval  = 60 # seconds
    compression_format  = "GZIP"
  }

  depends_on = [aws_iam_role_policy.firehose]
}

# The role SNS uses to write to the stream: one action pair on one stream.
data "aws_iam_policy_document" "sns_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["sns.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "sns_to_firehose" {
  name               = "${var.prefix}sns-to-firehose"
  assume_role_policy = data.aws_iam_policy_document.sns_trust.json
}

resource "aws_iam_role_policy" "sns_to_firehose" {
  name = "put-click-records"
  role = aws_iam_role.sns_to_firehose.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["firehose:PutRecord", "firehose:PutRecordBatch"]
      Resource = aws_kinesis_firehose_delivery_stream.clicks.arn
    }]
  })
}

resource "aws_sns_topic_subscription" "archive" {
  topic_arn             = aws_sns_topic.click_events.arn
  protocol              = "firehose"
  endpoint              = aws_kinesis_firehose_delivery_stream.clicks.arn
  subscription_role_arn = aws_iam_role.sns_to_firehose.arn
  raw_message_delivery  = true
  depends_on            = [aws_iam_role_policy.sns_to_firehose]
}
