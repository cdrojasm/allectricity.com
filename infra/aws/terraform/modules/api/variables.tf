variable "name" {
  type = string
}

variable "environment" {
  type = string
}

variable "enabled" {
  description = "Create the Lambda and HTTP API only after a deployable image and app secrets exist."
  type        = bool
  default     = false
}

variable "image_tag" {
  description = "Immutable Git commit SHA tag present in the API ECR repository."
  type        = string
}

variable "handler" {
  description = "Python handler target in the Lambda image."
  type        = string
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
  description = "JSON Secrets Manager secret consumed by the API handler at cold start."
  type        = string
  default     = ""
}

variable "runtime_policy_arn" {
  description = "Reviewed IAM policy ARN for API runtime access; required before enabling the Lambda."
  type        = string
  default     = ""
}

variable "buckets" {
  description = "Application S3 bucket names keyed by purpose."
  type        = map(string)
}

variable "queue_urls" {
  type = map(string)
}

variable "allowed_origins" {
  type = list(string)
}

variable "throttle_rate" {
  type    = number
  default = 10
}

variable "throttle_burst" {
  type    = number
  default = 20
}

variable "memory_size" {
  description = "Lambda memory in MB; tune after measuring API latency."
  type        = number
  default     = 1024
}
