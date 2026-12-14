output "ecr_repository_url" {
  value = aws_ecr_repository.worker.repository_url
}

output "function_name" {
  value = var.enabled ? aws_lambda_function.worker[0].function_name : null
}

output "event_source_mapping_uuid" {
  value = var.enabled ? aws_lambda_event_source_mapping.agent_queue[0].uuid : null
}
