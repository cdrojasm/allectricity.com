variable "name" { type = string }
variable "environment" { type = string }
variable "engine_version" { type = string }
variable "min_capacity" { type = number }
variable "max_capacity" { type = number }
variable "seconds_until_auto_pause" { type = number }
variable "subnet_ids" { type = list(string) }
variable "database_security_id" { type = string }
