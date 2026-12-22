output "api_url" {
  description = "Address of the API, ending in /prod."
  value       = aws_api_gateway_stage.prod.invoke_url
}

output "user_pool_id" {
  value = aws_cognito_user_pool.users.id
}

output "app_client_id" {
  value = aws_cognito_user_pool_client.web.id
}

output "site_url" {
  description = "Address of the web page (CloudFront)."
  value       = "https://${aws_cloudfront_distribution.web.domain_name}"
}
