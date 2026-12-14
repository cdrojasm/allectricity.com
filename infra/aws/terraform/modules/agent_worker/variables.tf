variable "name" {
  type = string
}

variable "environment" {
  type = string
}

variable "enabled" {
  description = "Create the agent SQS worker and event source mapping after its image and app secret exist."
  type        = bool
  default     = false
}

variable "image_tag" {
  description = "Immutable Git commit SHA tag already pushed to this environment's worker ECR repository."
  type        = string
  default     = ""
  validation {
    condition     = var.image_tag == "" || can(regex("^[0-9a-f]{7,40}$", var.image_tag))
    error_message = "image_tag must be empty or a short/full lowercase Git commit SHA."
  }
}

variable "handler" {
  type    = string
  default = "src.infrastructure.entrypoint.aws.sqs_worker.lambda_handler"
}

variable "cluster_arn" {
  type = string
}

variable "database_name" {
  type = string
}

variable "database_secret_arn" {
  type = string
}

variable "app_secrets_arn" {
  description = "JSON Secrets Manager secret loaded by the worker at cold start."
  type        = string
  default     = ""
}

variable "buckets" {
  description = "Application S3 buckets keyed by purpose."
  type        = map(string)
}

variable "queue_urls" {
  type = map(string)
}

variable "queue_arns" {
  type = map(string)
}

variable "memory_size" {
  type    = number
  default = 2048
}

variable "timeout" {
  description = "Lambda timeout; agent tasks can run up to 600 seconds."
  type        = number
  default     = 900
}

variable "maximum_concurrency" {
  description = "SQS event source mapping concurrency; AWS requires at least 2."
  type        = number
  default     = 2
  validation {
    condition     = var.maximum_concurrency >= 2
    error_message = "maximum_concurrency must be at least 2 for Lambda SQS mappings."
  }
}
