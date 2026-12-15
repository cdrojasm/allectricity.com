locals {
  repository_name = "${var.name}-agent-worker"
  function_name   = "${var.name}-agent-worker"
  image_uri       = "${aws_ecr_repository.worker.repository_url}:${var.image_tag}"
  worker_buckets  = [for key in ["quarantine", "documents", "designs", "templates"] : var.buckets[key]]
}

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

resource "aws_ecr_repository" "worker" {
  name                 = local.repository_name
  image_tag_mutability = "IMMUTABLE"
  force_delete         = false

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "AES256"
  }
}

resource "aws_ecr_lifecycle_policy" "worker" {
  repository = aws_ecr_repository.worker.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Retain the 20 most recent immutable worker images"
      selection = {
        tagStatus   = "any"
        countType   = "imageCountMoreThan"
        countNumber = 20
      }
      action = { type = "expire" }
    }]
  })
}

resource "aws_ecr_repository_policy" "worker" {
  count      = var.enabled ? 1 : 0
  repository = aws_ecr_repository.worker.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "LambdaImagePull"
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"]
      Condition = {
        StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id }
        ArnLike      = { "aws:SourceArn" = "arn:aws:lambda:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:function:${local.function_name}" }
      }
    }]
  })
}

resource "aws_cloudwatch_log_group" "worker" {
  count             = var.enabled ? 1 : 0
  name              = "/aws/lambda/${local.function_name}"
  retention_in_days = 14
}

resource "aws_iam_role" "worker" {
  count       = var.enabled ? 1 : 0
  name        = "${local.function_name}-execution"
  description = "${var.environment == "staging" ? "Staging" : "Production"} SQS agent worker Lambda execution role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

data "aws_iam_policy_document" "worker_runtime" {
  count = var.enabled ? 1 : 0

  statement {
    sid       = "WriteWorkerLambdaLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["arn:aws:logs:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:log-group:/aws/lambda/${local.function_name}:log-stream:*"]
  }

  statement {
    sid       = "ReadStagingAppAndDatabaseSecrets"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [var.app_secrets_arn, var.database_secret_arn]
  }

  statement {
    sid = "UseStagingAuroraDataApi"
    actions = [
      "rds-data:BatchExecuteStatement",
      "rds-data:BeginTransaction",
      "rds-data:CommitTransaction",
      "rds-data:ExecuteStatement",
      "rds-data:RollbackTransaction",
    ]
    resources = [var.cluster_arn]
  }

  statement {
    sid       = "ReadStagingObjects"
    actions   = ["s3:ListBucket"]
    resources = [for bucket in local.worker_buckets : "arn:aws:s3:::${bucket}"]
  }

  statement {
    sid       = "ReadStagingObjectContents"
    actions   = ["s3:GetObject"]
    resources = [for bucket in local.worker_buckets : "arn:aws:s3:::${bucket}/*"]
  }

  statement {
    sid       = "ConsumeAgentTasks"
    actions   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
    resources = [var.queue_arns["agent"]]
  }

  statement {
    sid       = "DispatchFollowUpTasks"
    actions   = ["sqs:SendMessage"]
    resources = [var.queue_arns["agent"], var.queue_arns["calculations"]]
  }
}

resource "aws_iam_policy" "worker_runtime" {
  count       = var.enabled ? 1 : 0
  name        = "${local.function_name}-runtime"
  description = "Scoped permissions for ${var.environment} agent SQS Lambda"
  policy      = data.aws_iam_policy_document.worker_runtime[0].json
}

resource "aws_iam_role_policy_attachment" "worker_runtime" {
  count      = var.enabled ? 1 : 0
  role       = aws_iam_role.worker[0].name
  policy_arn = aws_iam_policy.worker_runtime[0].arn
}

resource "aws_lambda_function" "worker" {
  count         = var.enabled ? 1 : 0
  function_name = local.function_name
  role          = aws_iam_role.worker[0].arn
  package_type  = "Image"
  image_uri     = local.image_uri
  architectures = ["x86_64"]
  memory_size   = var.memory_size
  timeout       = var.timeout

  ephemeral_storage {
    size = 1024
  }

  image_config {
    command = [var.handler]
  }

  environment {
    variables = {
      SPAT_RUNTIME                    = "aws"
      SPAT_ENVIRONMENT                = var.environment
      SPAT_STORAGE_BACKEND            = "s3"
      SPAT_KNOWLEDGE_GRAPH_BACKEND    = "postgres"
      SPAT_APP_SECRETS_ARN            = var.app_secrets_arn
      AURORA_CLUSTER_ARN              = var.cluster_arn
      AURORA_SECRET_ARN               = var.database_secret_arn
      AURORA_DATABASE_NAME            = var.database_name
      S3_QUARANTINE_BUCKET            = var.buckets.quarantine
      S3_DOCUMENTS_BUCKET             = var.buckets.documents
      S3_DESIGNS_BUCKET               = var.buckets.designs
      S3_TEMPLATES_BUCKET             = var.buckets.templates
      SPAT_SQS_QUEUE_URL_AGENT        = var.queue_urls.agent
      SPAT_SQS_QUEUE_URL_DOCUMENTS    = var.queue_urls.documents
      SPAT_SQS_QUEUE_URL_CALCULATIONS = var.queue_urls.calculations
      SPAT_SQS_QUEUE_URL_OPTIMIZER    = var.queue_urls.optimizer
      SPAT_SQS_QUEUE_URL_MAIL         = var.queue_urls.mail
      SPAT_SQS_QUEUE_URL_BILLING      = var.queue_urls.billing
      SPAT_SQS_QUEUE_URL_RENDER       = var.queue_urls.render
      SPAT_SQS_QUEUE_URL_OUTBOX       = var.queue_urls.outbox
      SPAT_SQS_QUEUE_URL_DEFAULT      = var.queue_urls.default
    }
  }

  lifecycle {
    precondition {
      condition     = can(regex("^[0-9a-f]{7,40}$", var.image_tag))
      error_message = "Enable the agent worker only with an immutable Git commit SHA image tag already pushed to ECR."
    }
    precondition {
      condition     = trimspace(var.app_secrets_arn) != ""
      error_message = "Enable the agent worker only after the JSON app secret is created in Secrets Manager."
    }
  }

  depends_on = [
    aws_iam_role_policy_attachment.worker_runtime,
    aws_ecr_repository_policy.worker,
  ]
}

resource "aws_lambda_event_source_mapping" "agent_queue" {
  count                   = var.enabled ? 1 : 0
  event_source_arn        = var.queue_arns["agent"]
  function_name           = aws_lambda_function.worker[0].arn
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]
  scaling_config { maximum_concurrency = var.maximum_concurrency }
  enabled = true
}

resource "aws_cloudwatch_event_rule" "prewarm" {
  count               = var.enabled ? 1 : 0
  name                = "${local.function_name}-prewarm"
  description         = "Keep the ${var.environment} agent worker Lambda environment warm."
  schedule_expression = "rate(5 minutes)"
}

resource "aws_cloudwatch_event_target" "prewarm" {
  count     = var.enabled ? 1 : 0
  rule      = aws_cloudwatch_event_rule.prewarm[0].name
  target_id = "${local.function_name}-prewarm"
  arn       = aws_lambda_function.worker[0].arn
  input     = jsonencode({ source = "allectricity.lambda.prewarm" })
}

resource "aws_lambda_permission" "allow_prewarm" {
  count         = var.enabled ? 1 : 0
  statement_id  = "AllowEventBridgePrewarm"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.worker[0].function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.prewarm[0].arn
}
