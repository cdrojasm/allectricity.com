output "ecr_repository_url" {
  value = aws_ecr_repository.api.repository_url
}

output "function_name" {
  value = var.enabled ? aws_lambda_function.api[0].function_name : null
}

output "api_url" {
  value = var.enabled ? aws_apigatewayv2_api.api[0].api_endpoint : null
}
