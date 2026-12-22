# Weekly report: a schedule wakes the report function every Monday at 08:00 (Africa/Lagos).
# The function counts the week's clicks from the archive, asks the model for a short summary
# and publishes the email through an SNS topic.

locals {
  model_id = "ca.amazon.nova-lite-v1:0" # Amazon Nova Lite through the Canada inference profile
}

resource "aws_sns_topic" "weekly_report" {
  name = "${var.prefix}weekly-report"
}

# Created only when an address is given. The owner must click the confirmation email.
resource "aws_sns_topic_subscription" "report_email" {
  count     = var.alert_email == "" ? 0 : 1
  topic_arn = aws_sns_topic.weekly_report.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

data "archive_file" "weekly_report" {
  type        = "zip"
  source_dir  = "${path.module}/../lambda/weekly-report"
  output_path = "${path.module}/build/weekly-report.zip"
}

resource "aws_cloudwatch_log_group" "weekly_report" {
  name              = "/aws/lambda/${var.prefix}shortener-weekly-report"
  retention_in_days = 14
}

resource "aws_iam_role" "weekly_report" {
  name               = "${var.prefix}shortener-weekly-report"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_iam_role_policy_attachment" "weekly_report_logs" {
  role       = aws_iam_role.weekly_report.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "weekly_report" {
  name = "read-clicks-bedrock-sns"
  role = aws_iam_role.weekly_report.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Action    = "s3:ListBucket"
        Resource  = aws_s3_bucket.clicks.arn
        Condition = { StringLike = { "s3:prefix" = "clicks/*" } }
      },
      {
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = "${aws_s3_bucket.clicks.arn}/clicks/*"
      },
      {
        Effect = "Allow"
        Action = "bedrock:InvokeModel"
        Resource = [
          "arn:aws:bedrock:${var.region}:*:inference-profile/${local.model_id}",
          "arn:aws:bedrock:ca-central-1::foundation-model/amazon.nova-lite-v1:0",
          "arn:aws:bedrock:ca-west-1::foundation-model/amazon.nova-lite-v1:0"
        ]
      },
      {
        Effect   = "Allow"
        Action   = "sns:Publish"
        Resource = aws_sns_topic.weekly_report.arn
      }
    ]
  })
}

resource "aws_lambda_function" "weekly_report" {
  function_name    = "${var.prefix}shortener-weekly-report"
  role             = aws_iam_role.weekly_report.arn
  runtime          = var.lambda_runtime
  architectures    = ["arm64"]
  handler          = "lambda_function.lambda_handler"
  filename         = data.archive_file.weekly_report.output_path
  source_code_hash = data.archive_file.weekly_report.output_base64sha256
  timeout          = 60

  environment {
    variables = {
      CLICKS_BUCKET    = aws_s3_bucket.clicks.id
      REPORT_TOPIC_ARN = aws_sns_topic.weekly_report.arn
      MODEL_ID         = local.model_id
    }
  }

  depends_on = [aws_cloudwatch_log_group.weekly_report, aws_iam_role_policy_attachment.weekly_report_logs]
}

# --- The schedule, and the role it uses to start the function ---
data "aws_iam_policy_document" "scheduler_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "scheduler" {
  name               = "${var.prefix}weekly-report-scheduler"
  assume_role_policy = data.aws_iam_policy_document.scheduler_trust.json
}

resource "aws_iam_role_policy" "scheduler" {
  name = "start-weekly-report"
  role = aws_iam_role.scheduler.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "lambda:InvokeFunction"
      Resource = aws_lambda_function.weekly_report.arn
    }]
  })
}

resource "aws_scheduler_schedule" "weekly_report" {
  name                         = "${var.prefix}weekly-click-report"
  schedule_expression          = "cron(0 8 ? * MON *)"
  schedule_expression_timezone = "Africa/Lagos"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.weekly_report.arn
    role_arn = aws_iam_role.scheduler.arn
    input    = jsonencode({ days = 7 })

    retry_policy {
      maximum_retry_attempts       = 2
      maximum_event_age_in_seconds = 86400
    }
  }
}
