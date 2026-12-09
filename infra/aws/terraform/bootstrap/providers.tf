variable "aws_region" {
  description = "Region containing the Terraform state bucket."
  type        = string
  default     = "us-east-1"
}

provider "aws" {
  region = var.aws_region
}
