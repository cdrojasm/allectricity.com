module "network" {
  source   = "./modules/network"
  name     = local.name
  vpc_cidr = "10.42.0.0/16"
}

module "data" {
  source                   = "./modules/data"
  name                     = local.name
  environment              = var.environment
  engine_version           = var.aurora_engine_version
  min_capacity             = var.aurora_min_capacity
  max_capacity             = var.aurora_max_capacity
  seconds_until_auto_pause = var.aurora_seconds_until_auto_pause
  subnet_ids               = module.network.private_subnet_ids
  database_security_id     = module.network.database_security_group_id
}

module "storage" {
  source                          = "./modules/storage"
  name                            = local.name
  environment                     = var.environment
  quarantine_cors_allowed_origins = var.quarantine_cors_allowed_origins
}

module "queues" {
  source      = "./modules/queues"
  name        = local.name
  environment = var.environment
}

module "api" {
  source              = "./modules/api"
  name                = local.name
  environment         = var.environment
  enabled             = var.api_lambda_enabled
  image_tag           = var.api_image_tag
  handler             = var.api_lambda_handler
  cluster_arn         = module.data.cluster_arn
  database_name       = module.data.database_name
  database_secret_arn = module.data.master_user_secret_arn
  buckets             = module.storage.bucket_names
  queue_urls          = module.queues.queue_urls
  app_secrets_arn     = var.api_app_secrets_arn
  runtime_policy_arn  = var.api_lambda_runtime_policy_arn
  allowed_origins     = var.api_allowed_origins
  throttle_rate       = var.api_throttle_rate
  throttle_burst      = var.api_throttle_burst
}

module "agent_worker" {
  source              = "./modules/agent_worker"
  name                = local.name
  environment         = var.environment
  enabled             = var.agent_worker_lambda_enabled
  image_tag           = var.agent_worker_image_tag
  cluster_arn         = module.data.cluster_arn
  database_name       = module.data.database_name
  database_secret_arn = module.data.master_user_secret_arn
  app_secrets_arn     = var.api_app_secrets_arn
  buckets             = module.storage.bucket_names
  queue_urls          = module.queues.queue_urls
  queue_arns          = module.queues.queue_arns
}

data "aws_caller_identity" "current" {}

module "web" {
  count  = var.frontend_enabled ? 1 : 0
  source = "./modules/web"

  name                   = local.name
  enabled                = true
  api_origin_domain_name = try(trimprefix(module.api.api_url, "https://"), "")
  account_id             = data.aws_caller_identity.current.account_id
  region                 = var.aws_region
}
