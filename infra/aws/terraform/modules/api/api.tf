locals {
  ecr_name      = "${var.name}-api"
  function_name = "${var.name}-api"
  image_uri     = "${aws_ecr_repository.api.repository_url}:${var.image_tag}"
}

resource "aws_ecr_repository" "api" {
  name                 = local.ecr_name
  image_tag_mutability = "IMMUTABLE"
  force_delete         = false

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "AES256"
  }
}

resource "aws_ecr_lifecycle_policy" "api" {
  repository = aws_ecr_repository.api.name

  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Retain the 20 most recent immutable build images"
      selection = {
        tagStatus   = "any"
        countType   = "imageCountMoreThan"
        countNumber = 20
      }
      action = { type = "expire" }
    }]
  })
}

resource "aws_cloudwatch_log_group" "api" {
  count             = var.enabled ? 1 : 0
  name              = "/aws/lambda/${local.function_name}"
  retention_in_days = 14
}

resource "aws_iam_role" "api" {
  count = var.enabled ? 1 : 0
  name  = "${local.function_name}-execution"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "api_runtime" {
  count      = var.enabled && trimspace(var.runtime_policy_arn) != "" ? 1 : 0
  role       = aws_iam_role.api[0].name
  policy_arn = var.runtime_policy_arn
}

resource "aws_lambda_function" "api" {
  count         = var.enabled ? 1 : 0
  function_name = local.function_name
  role          = aws_iam_role.api[0].arn
  package_type  = "Image"
  image_uri     = local.image_uri
  architectures = ["x86_64"]
  memory_size   = var.memory_size
  timeout       = 30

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
      error_message = "Enable the API Lambda only with an immutable Git commit SHA image tag already pushed to ECR."
    }
    precondition {
      condition     = trimspace(var.app_secrets_arn) != ""
      error_message = "Enable the API Lambda only after the JSON app secret is created in Secrets Manager."
    }
    precondition {
      condition     = trimspace(var.runtime_policy_arn) != ""
      error_message = "Enable the API Lambda only after a reviewed, resource-scoped runtime policy has been generated and created."
    }
  }

  # Lambda resolves the image at create/update time; ensure both its runtime
  # permissions and the ECR service-principal pull policy exist first.
  depends_on = [
    aws_iam_role_policy_attachment.api_runtime,
    aws_ecr_repository_policy.api,
  ]
}

resource "aws_cloudwatch_log_group" "http_api" {
  count             = var.enabled ? 1 : 0
  name              = "/aws/apigateway/${var.name}-api"
  retention_in_days = 14
}

resource "aws_apigatewayv2_api" "api" {
  count         = var.enabled ? 1 : 0
  name          = "${var.name}-api"
  protocol_type = "HTTP"

  cors_configuration {
    allow_credentials = true
    allow_headers     = ["authorization", "content-type", "x-request-id"]
    allow_methods     = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    allow_origins     = var.allowed_origins
    max_age           = 3600
  }
}

resource "aws_apigatewayv2_integration" "api" {
  count                  = var.enabled ? 1 : 0
  api_id                 = aws_apigatewayv2_api.api[0].id
  integration_type       = "AWS_PROXY"
  integration_method     = "POST"
  integration_uri        = aws_lambda_function.api[0].invoke_arn
  payload_format_version = "2.0"
  timeout_milliseconds   = 30000
}

resource "aws_apigatewayv2_route" "default" {
  count     = var.enabled ? 1 : 0
  api_id    = aws_apigatewayv2_api.api[0].id
  route_key = "$default"
  target    = "integrations/${aws_apigatewayv2_integration.api[0].id}"
}

resource "aws_apigatewayv2_stage" "default" {
  count       = var.enabled ? 1 : 0
  api_id      = aws_apigatewayv2_api.api[0].id
  name        = "$default"
  auto_deploy = true

  default_route_settings {
    detailed_metrics_enabled = false
    throttling_burst_limit   = var.throttle_burst
    throttling_rate_limit    = var.throttle_rate
  }

  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.http_api[0].arn
    format = jsonencode({
      requestId      = "$context.requestId"
      requestTime    = "$context.requestTime"
      routeKey       = "$context.routeKey"
      status         = "$context.status"
      responseLength = "$context.responseLength"
      sourceIp       = "$context.identity.sourceIp"
    })
  }

  depends_on = [aws_lambda_permission.allow_http_api]
}

resource "aws_lambda_permission" "allow_http_api" {
  count         = var.enabled ? 1 : 0
  statement_id  = "AllowHttpApiInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api[0].function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.api[0].execution_arn}/*/*"
}

resource "aws_cloudwatch_event_rule" "prewarm" {
  count               = var.enabled ? 1 : 0
  name                = "${local.function_name}-prewarm"
  description         = "Keep the ${var.environment} API Lambda environment warm."
  schedule_expression = "rate(5 minutes)"
}

resource "aws_cloudwatch_event_target" "prewarm" {
  count     = var.enabled ? 1 : 0
  rule      = aws_cloudwatch_event_rule.prewarm[0].name
  target_id = "${local.function_name}-prewarm"
  arn       = aws_lambda_function.api[0].arn
  input     = jsonencode({ source = "allectricity.lambda.prewarm" })
}

resource "aws_lambda_permission" "allow_prewarm" {
  count         = var.enabled ? 1 : 0
  statement_id  = "AllowEventBridgePrewarm"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api[0].function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.prewarm[0].arn
}

resource "aws_ecr_repository_policy" "api" {
  repository = aws_ecr_repository.api.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "LambdaImagePull"
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"]
      Condition = {
        StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id }
        ArnLike      = { "aws:SourceArn" = "arn:aws:lambda:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:function:${var.name}-api" }
      }
    }]
  })
}

data "aws_region" "current" {}
data "aws_caller_identity" "current" {}
