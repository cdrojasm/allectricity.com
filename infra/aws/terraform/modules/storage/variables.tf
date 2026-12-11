variable "name" { type = string }
variable "environment" { type = string }
variable "quarantine_cors_allowed_origins" {
  description = "Browser origins allowed to upload directly to the quarantine bucket."
  type        = list(string)
  default     = ["https://allectricity.com", "https://www.allectricity.com", "https://app.allectricity.com"]
}
