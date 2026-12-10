output "aurora_cluster_arn" {
  description = "Aurora resource ARN for RDS Data API IAM policies."
  value       = module.data.cluster_arn
}

output "aurora_secret_arn" {
  description = "ARN only; Terraform does not output the database password."
  value       = module.data.master_user_secret_arn
}

output "aurora_database_name" {
  value = module.data.database_name
}

output "bucket_names" {
  description = "Private S3 buckets used by the application."
  value       = module.storage.bucket_names
}

output "queue_urls" {
  description = "Queue URLs; no message contents or credentials."
  value       = module.queues.queue_urls
}

output "api_ecr_repository_url" {
  description = "Private ECR repository for immutable API image tags."
  value       = module.api.ecr_repository_url
}

output "api_lambda_function_name" {
  value = module.api.function_name
}

output "api_endpoint" {
  description = "API Gateway HTTP API endpoint; null until api_lambda_enabled=true."
  value       = module.api.api_url
}
