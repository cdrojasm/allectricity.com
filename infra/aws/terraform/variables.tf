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
  default     = ["https://allectricity.com", "https://www.allectricity.com"]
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
