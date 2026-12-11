variable "name" {
  type = string
}

variable "enabled" {
  description = "Create the static frontend and CloudFront distribution after the API is deployed."
  type        = bool
  default     = false
}

variable "api_origin_domain_name" {
  description = "API Gateway execute-api hostname, without scheme or path."
  type        = string
  validation {
    condition     = !var.enabled || trimspace(var.api_origin_domain_name) != ""
    error_message = "Enable the frontend only when an API Gateway origin hostname is available."
  }
}

variable "account_id" {
  type = string
}

variable "region" {
  type = string
}

variable "log_retention_days" {
  description = "Retention for frontend distribution access logs."
  type        = number
  default     = 30
}
