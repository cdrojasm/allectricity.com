variable "aws_region" {
  description = "AWS region; confirm Data API and Aurora auto-pause support before applying."
  type        = string
  default     = "us-east-1"
}

variable "project" {
  description = "Short project identifier used in resource names."
  type        = string
  default     = "allectricity"
}

variable "quarantine_cors_allowed_origins" {
  description = "Frontend origins allowed to upload files directly to S3 quarantine."
  type        = list(string)
  default     = ["https://allectricity.com", "https://www.allectricity.com", "https://app.allectricity.com", "https://*.cloudfront.net"]
}

variable "environment" {
  description = "Isolated deployment environment."
  type        = string
  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment must be staging or production."
  }
}

variable "aurora_engine_version" {
  description = "Aurora PostgreSQL version supporting Data API and 0-ACU auto-pause in aws_region."
  type        = string
}

variable "aurora_min_capacity" {
  description = "0 enables auto-pause; a nonzero value keeps database capacity warm and costs more."
  type        = number
  default     = 0
  validation {
    condition     = var.aurora_min_capacity >= 0
    error_message = "aurora_min_capacity cannot be negative."
  }
}

variable "aurora_max_capacity" {
  description = "Maximum Aurora Serverless v2 capacity; tune after load tests."
  type        = number
  default     = 4
  validation {
    condition     = var.aurora_max_capacity >= 0.5
    error_message = "aurora_max_capacity must be at least 0.5 ACU."
  }
}

variable "aurora_seconds_until_auto_pause" {
  description = "Idle seconds before Aurora auto-pause; only used when min capacity is 0."
  type        = number
  default     = 900
}

variable "monthly_budget_usd" {
  description = "Account budget alert threshold for this environment; notification wiring is completed after owner email is supplied."
  type        = number
  default     = 25
}

variable "api_lambda_enabled" {
  description = "Create the API Lambda and HTTP API only after the image has been published to ECR and app secrets are ready."
  type        = bool
  default     = false
}

variable "frontend_enabled" {
  description = "Create the private S3 + CloudFront frontend after API Gateway and its Lambda are available."
  type        = bool
  default     = false
}

variable "api_image_tag" {
  description = "Immutable Git commit SHA tag already pushed to the API ECR repository."
  type        = string
  default     = ""
  validation {
    condition     = var.api_image_tag == "" || can(regex("^[0-9a-f]{7,40}$", var.api_image_tag))
    error_message = "api_image_tag must be empty or a short/full lowercase Git commit SHA."
  }
}

variable "api_lambda_handler" {
  description = "Python handler module configured in the API Lambda container image."
  type        = string
  default     = "src.infrastructure.entrypoint.aws.api_handler.lambda_handler"
}

variable "api_app_secrets_arn" {
  description = "Secrets Manager secret containing the application's required runtime secrets as JSON."
  type        = string
  default     = ""
}

variable "api_lambda_runtime_policy_arn" {
  description = "Reviewed, resource-scoped runtime permissions policy ARN; required before enabling the API Lambda."
  type        = string
  default     = ""
}

variable "agent_worker_lambda_enabled" {
  description = "Create the agent SQS Lambda worker and queue event source mapping."
  type        = bool
  default     = false
}

variable "agent_worker_image_tag" {
  description = "Immutable Git commit SHA tag already pushed to the agent worker ECR repository."
  type        = string
  default     = ""
  validation {
    condition     = var.agent_worker_image_tag == "" || can(regex("^[0-9a-f]{7,40}$", var.agent_worker_image_tag))
    error_message = "agent_worker_image_tag must be empty or a short/full lowercase Git commit SHA."
  }
}

variable "api_allowed_origins" {
  description = "Browser origins allowed by API Gateway CORS."
  type        = list(string)
  default     = ["https://allectricity.com", "https://www.allectricity.com", "https://app.allectricity.com"]
}

variable "api_throttle_rate" {
  description = "Default API Gateway HTTP API steady-state request limit."
  type        = number
  default     = 10
}

variable "api_throttle_burst" {
  description = "Default API Gateway HTTP API burst request limit."
  type        = number
  default     = 20
}
