# Each function gets its own role, with one small policy for the one thing it does.

data "aws_iam_policy_document" "lambda_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

# --- create-link: write to the links table ---
resource "aws_iam_role" "create_link" {
  name               = "${var.prefix}shortener-create-link"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_iam_role_policy_attachment" "create_link_logs" {
  role       = aws_iam_role.create_link.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "create_link" {
  name = "write-links"
  role = aws_iam_role.create_link.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "dynamodb:PutItem"
      Resource = aws_dynamodb_table.links.arn
    }]
  })
}

# --- list-links: query the owner index ---
resource "aws_iam_role" "list_links" {
  name               = "${var.prefix}shortener-list-links"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_iam_role_policy_attachment" "list_links_logs" {
  role       = aws_iam_role.list_links.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "list_links" {
  name = "query-owner-index"
  role = aws_iam_role.list_links.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "dynamodb:Query"
      Resource = "${aws_dynamodb_table.links.arn}/index/owner-index"
    }]
  })
}

# --- redirect: read the links table ---
resource "aws_iam_role" "redirect" {
  name               = "${var.prefix}shortener-redirect"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_iam_role_policy_attachment" "redirect_logs" {
  role       = aws_iam_role.redirect.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "redirect_read" {
  name = "read-links"
  role = aws_iam_role.redirect.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "dynamodb:GetItem"
      Resource = aws_dynamodb_table.links.arn
    }]
  })
}

# redirect: publish one click event per redirect
resource "aws_iam_role_policy" "redirect_publish" {
  name = "publish-click-events"
  role = aws_iam_role.redirect.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "sns:Publish"
      Resource = aws_sns_topic.click_events.arn
    }]
  })
}
