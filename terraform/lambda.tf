# The code is zipped straight from the lambda/ folder of this repository.

data "archive_file" "create_link" {
  type        = "zip"
  source_dir  = "${path.module}/../lambda/create-link"
  output_path = "${path.module}/build/create-link.zip"
}

data "archive_file" "list_links" {
  type        = "zip"
  source_dir  = "${path.module}/../lambda/list-links"
  output_path = "${path.module}/build/list-links.zip"
}

data "archive_file" "redirect" {
  type        = "zip"
  source_dir  = "${path.module}/../lambda/redirect"
  output_path = "${path.module}/build/redirect.zip"
}

# Log groups are created here, so that destroy removes them too.
resource "aws_cloudwatch_log_group" "create_link" {
  name              = "/aws/lambda/${var.prefix}shortener-create-link"
  retention_in_days = 14
}

resource "aws_cloudwatch_log_group" "list_links" {
  name              = "/aws/lambda/${var.prefix}shortener-list-links"
  retention_in_days = 14
}

resource "aws_cloudwatch_log_group" "redirect" {
  name              = "/aws/lambda/${var.prefix}shortener-redirect"
  retention_in_days = 14
}

resource "aws_lambda_function" "create_link" {
  function_name    = "${var.prefix}shortener-create-link"
  role             = aws_iam_role.create_link.arn
  runtime          = var.lambda_runtime
  architectures    = ["arm64"]
  handler          = "lambda_function.lambda_handler"
  filename         = data.archive_file.create_link.output_path
  source_code_hash = data.archive_file.create_link.output_base64sha256
  timeout          = 10

  environment {
    variables = {
      TABLE_NAME = aws_dynamodb_table.links.name
    }
  }

  depends_on = [aws_cloudwatch_log_group.create_link, aws_iam_role_policy_attachment.create_link_logs]
}

resource "aws_lambda_function" "list_links" {
  function_name    = "${var.prefix}shortener-list-links"
  role             = aws_iam_role.list_links.arn
  runtime          = var.lambda_runtime
  architectures    = ["arm64"]
  handler          = "lambda_function.lambda_handler"
  filename         = data.archive_file.list_links.output_path
  source_code_hash = data.archive_file.list_links.output_base64sha256
  timeout          = 10

  environment {
    variables = {
      TABLE_NAME = aws_dynamodb_table.links.name
    }
  }

  depends_on = [aws_cloudwatch_log_group.list_links, aws_iam_role_policy_attachment.list_links_logs]
}

resource "aws_lambda_function" "redirect" {
  function_name    = "${var.prefix}shortener-redirect"
  role             = aws_iam_role.redirect.arn
  runtime          = var.lambda_runtime
  architectures    = ["arm64"]
  handler          = "lambda_function.lambda_handler"
  filename         = data.archive_file.redirect.output_path
  source_code_hash = data.archive_file.redirect.output_base64sha256
  timeout          = 10

  environment {
    variables = {
      TABLE_NAME      = aws_dynamodb_table.links.name
      CLICK_TOPIC_ARN = aws_sns_topic.click_events.arn
    }
  }

  depends_on = [aws_cloudwatch_log_group.redirect, aws_iam_role_policy_attachment.redirect_logs]
}
