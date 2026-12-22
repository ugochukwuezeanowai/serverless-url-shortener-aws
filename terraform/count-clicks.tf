# The counter: reads the queue, counts each click once, and sends a spike alert when a link gets busy.

data "archive_file" "count_clicks" {
  type        = "zip"
  source_dir  = "${path.module}/../lambda/count-clicks"
  output_path = "${path.module}/build/count-clicks.zip"
}

resource "aws_cloudwatch_log_group" "count_clicks" {
  name              = "/aws/lambda/${var.prefix}shortener-count-clicks"
  retention_in_days = 14
}

resource "aws_iam_role" "count_clicks" {
  name               = "${var.prefix}shortener-count-clicks"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_iam_role_policy_attachment" "count_clicks_logs" {
  role       = aws_iam_role.count_clicks.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "count_clicks" {
  name = "dedupe-links-queue"
  role = aws_iam_role.count_clicks.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "dynamodb:PutItem", Resource = aws_dynamodb_table.dedupe.arn },
      { Effect = "Allow", Action = "dynamodb:UpdateItem", Resource = aws_dynamodb_table.links.arn },
      { Effect = "Allow", Action = "dynamodb:UpdateItem", Resource = aws_dynamodb_table.buckets.arn },
      {
        Effect   = "Allow"
        Action   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
        Resource = aws_sqs_queue.counter.arn
      },
      { Effect = "Allow", Action = "sns:Publish", Resource = aws_sns_topic.spike_alerts.arn }
    ]
  })
}

resource "aws_lambda_function" "count_clicks" {
  function_name    = "${var.prefix}shortener-count-clicks"
  role             = aws_iam_role.count_clicks.arn
  runtime          = var.lambda_runtime
  architectures    = ["arm64"]
  handler          = "lambda_function.lambda_handler"
  filename         = data.archive_file.count_clicks.output_path
  source_code_hash = data.archive_file.count_clicks.output_base64sha256
  timeout          = 10

  environment {
    variables = {
      LINKS_TABLE     = aws_dynamodb_table.links.name
      DEDUPE_TABLE    = aws_dynamodb_table.dedupe.name
      BUCKETS_TABLE   = aws_dynamodb_table.buckets.name
      SPIKE_TOPIC_ARN = aws_sns_topic.spike_alerts.arn
      SPIKE_THRESHOLD = tostring(var.spike_threshold)
    }
  }

  depends_on = [aws_cloudwatch_log_group.count_clicks, aws_iam_role_policy_attachment.count_clicks_logs]
}

resource "aws_lambda_event_source_mapping" "count_clicks" {
  event_source_arn        = aws_sqs_queue.counter.arn
  function_name           = aws_lambda_function.count_clicks.arn
  batch_size              = 10
  function_response_types = ["ReportBatchItemFailures"]

  # The role's queue permission must exist before the mapping is created.
  depends_on = [aws_iam_role_policy.count_clicks]
}
