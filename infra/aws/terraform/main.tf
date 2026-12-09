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
