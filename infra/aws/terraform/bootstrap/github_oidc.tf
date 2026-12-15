data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}

locals {
  github_oidc_issuer   = "https://token.actions.githubusercontent.com"
  github_oidc_host     = "token.actions.githubusercontent.com"
  github_oidc_audience = "sts.amazonaws.com"
  github_owner_id      = "52473654"
  github_repository_id = "1467197076"
  # This repository has immutable OIDC subjects enabled. Keep both numeric IDs
  # pinned so renames or repository transfers cannot broaden the trust.
  github_oidc_subject_prefix = "repo:cdrojasm@${local.github_owner_id}/allectricity.com@${local.github_repository_id}"
  environments               = toset(["staging", "production"])
  github_plan_subject        = "${local.github_oidc_subject_prefix}:ref:refs/heads/main"
  github_plan_subjects = concat(
    [local.github_plan_subject],
    [for environment in local.environments : "${local.github_oidc_subject_prefix}:environment:${environment}"]
  )
  state_keys          = ["allectricity/staging/terraform.tfstate", "allectricity/production/terraform.tfstate"]
  app_bucket_suffixes = toset(["quarantine", "documents", "designs", "templates", "prompts", "traces"])
  queue_names         = toset(["documents", "agent", "calculations", "optimizer", "mail", "billing", "render", "outbox", "default"])

  state_object_arns = [for key in local.state_keys : "${aws_s3_bucket.terraform_state.arn}/${key}"]
  state_lock_arns   = [for key in local.state_keys : "${aws_s3_bucket.terraform_state.arn}/${key}.tflock"]

  app_bucket_arns = {
    for environment in local.environments : environment => [
      for suffix in local.app_bucket_suffixes :
      "arn:${data.aws_partition.current.partition}:s3:::allectricity-${environment}-${suffix}"
    ]
  }

  frontend_bucket_arns = {
    for environment in local.environments : environment => [
      "arn:${data.aws_partition.current.partition}:s3:::allectricity-${environment}-frontend",
      "arn:${data.aws_partition.current.partition}:s3:::allectricity-${environment}-frontend-logs",
    ]
  }

  api_repository_arns = {
    for environment in local.environments : environment =>
    "arn:${data.aws_partition.current.partition}:ecr:${var.aws_region}:${data.aws_caller_identity.current.account_id}:repository/allectricity-${environment}-api"
  }

  agent_worker_repository_arns = {
    for environment in local.environments : environment =>
    "arn:${data.aws_partition.current.partition}:ecr:${var.aws_region}:${data.aws_caller_identity.current.account_id}:repository/allectricity-${environment}-agent-worker"
  }

  staging_api_lambda_arn          = "arn:${data.aws_partition.current.partition}:lambda:${var.aws_region}:${data.aws_caller_identity.current.account_id}:function:allectricity-staging-api"
  staging_agent_worker_lambda_arn = "arn:${data.aws_partition.current.partition}:lambda:${var.aws_region}:${data.aws_caller_identity.current.account_id}:function:allectricity-staging-agent-worker"
  staging_agent_worker_role_arn   = "arn:${data.aws_partition.current.partition}:iam::${data.aws_caller_identity.current.account_id}:role/allectricity-staging-agent-worker-execution"
  staging_agent_worker_policy_arn = "arn:${data.aws_partition.current.partition}:iam::${data.aws_caller_identity.current.account_id}:policy/allectricity-staging-agent-worker-runtime"
  staging_api_log_group_arns = [
    "arn:${data.aws_partition.current.partition}:logs:${var.aws_region}:${data.aws_caller_identity.current.account_id}:log-group:/aws/lambda/allectricity-staging-api",
    "arn:${data.aws_partition.current.partition}:logs:${var.aws_region}:${data.aws_caller_identity.current.account_id}:log-group:/aws/apigateway/allectricity-staging-api",
    "arn:${data.aws_partition.current.partition}:logs:${var.aws_region}:${data.aws_caller_identity.current.account_id}:log-group:/aws/lambda/allectricity-staging-agent-worker",
  ]

  queue_arns = {
    for environment in local.environments : environment => flatten([
      for queue_name in local.queue_names : [
        "arn:${data.aws_partition.current.partition}:sqs:${var.aws_region}:${data.aws_caller_identity.current.account_id}:allectricity-${environment}-${queue_name}",
        "arn:${data.aws_partition.current.partition}:sqs:${var.aws_region}:${data.aws_caller_identity.current.account_id}:allectricity-${environment}-${queue_name}-dlq",
      ]
    ])
  }

  rds_resource_arns = {
    for environment in local.environments : environment => [
      "arn:${data.aws_partition.current.partition}:rds:${var.aws_region}:${data.aws_caller_identity.current.account_id}:cluster:allectricity-${environment}-pg",
      "arn:${data.aws_partition.current.partition}:rds:${var.aws_region}:${data.aws_caller_identity.current.account_id}:db:allectricity-${environment}-pg-writer",
      "arn:${data.aws_partition.current.partition}:rds:${var.aws_region}:${data.aws_caller_identity.current.account_id}:subgrp:allectricity-${environment}-aurora",
    ]
  }

  staging_api_apply_statements = [
    {
      Sid      = "DescribeAuroraGlobalClusters"
      Effect   = "Allow"
      Action   = "rds:DescribeGlobalClusters"
      Resource = "*"
    },
    {
      Sid    = "ManageStagingApiExecutionRole"
      Effect = "Allow"
      Action = [
        "iam:CreateRole",
        "iam:DeleteRole",
        "iam:GetRole",
        "iam:UpdateAssumeRolePolicy",
        "iam:TagRole",
        "iam:UntagRole",
        "iam:AttachRolePolicy",
        "iam:DetachRolePolicy",
        "iam:ListAttachedRolePolicies",
        "iam:PassRole",
        "iam:ListInstanceProfilesForRole",
      ]
      Resource = "arn:${data.aws_partition.current.partition}:iam::${data.aws_caller_identity.current.account_id}:role/allectricity-staging-api-execution"
    },
    {
      Sid    = "ManageStagingAgentWorkerExecutionRole"
      Effect = "Allow"
      Action = [
        "iam:CreateRole",
        "iam:DeleteRole",
        "iam:GetRole",
        "iam:UpdateAssumeRolePolicy",
        "iam:TagRole",
        "iam:UntagRole",
        "iam:AttachRolePolicy",
        "iam:DetachRolePolicy",
        "iam:ListAttachedRolePolicies",
        "iam:PassRole",
        "iam:ListInstanceProfilesForRole",
      ]
      Resource = local.staging_agent_worker_role_arn
    },
    {
      Sid    = "ManageStagingAgentWorkerRuntimePolicy"
      Effect = "Allow"
      Action = [
        "iam:CreatePolicy",
        "iam:DeletePolicy",
        "iam:GetPolicy",
        "iam:GetPolicyVersion",
        "iam:ListPolicyVersions",
        "iam:CreatePolicyVersion",
        "iam:DeletePolicyVersion",
        "iam:SetDefaultPolicyVersion",
        "iam:TagPolicy",
        "iam:UntagPolicy",
        "iam:ListEntitiesForPolicy",
      ]
      Resource = local.staging_agent_worker_policy_arn
    },
    {
      # Preserve the already-used API deployment scope; narrow action/resource
      # permissions in a separate change after confirming Terraform's calls.
      Sid      = "EnableAPIAgatewayAndLambdas"
      Effect   = "Allow"
      Action   = ["lambda:*", "apigateway:*", "cloudwatch:*"]
      Resource = "*"
    },
    {
      Sid      = "ManageStagingApiLogGroups"
      Effect   = "Allow"
      Action   = ["logs:CreateLogGroup", "logs:DeleteLogGroup", "logs:PutRetentionPolicy", "logs:DeleteRetentionPolicy", "logs:ListTagsForResource", "logs:TagResource", "logs:UntagResource"]
      Resource = [for arn in local.staging_api_log_group_arns : "${arn}*"]
    },
    {
      Sid      = "DescribeStagingApiLogGroups"
      Effect   = "Allow"
      Action   = "logs:DescribeLogGroups"
      Resource = "*"
    },
    {
      Sid      = "ListStagingApiRoleInlinePolicies"
      Effect   = "Allow"
      Action   = "iam:ListRolePolicies"
      Resource = "arn:${data.aws_partition.current.partition}:iam::${data.aws_caller_identity.current.account_id}:role/allectricity-staging-api-execution"
    },
    {
      Sid      = "ManageStagingApiGatewayLogDelivery"
      Effect   = "Allow"
      Action   = ["logs:CreateLogDelivery", "logs:PutResourcePolicy", "logs:UpdateLogDelivery", "logs:DeleteLogDelivery", "logs:CreateLogGroup", "logs:DescribeResourcePolicies", "logs:GetLogDelivery", "logs:ListLogDeliveries"]
      Resource = "*"
      Condition = {
        StringEquals = { "aws:RequestedRegion" = var.aws_region }
      }
    },
    {
      Sid      = "ReadStagingApiGatewayLogStreams"
      Effect   = "Allow"
      Action   = ["logs:DescribeLogStreams", "logs:GetLogEvents", "logs:FilterLogEvents"]
      Resource = [for arn in local.staging_api_log_group_arns : "${arn}:*"]
    },
  ]

  github_plan_trust = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Condition = {
        StringEquals = {
          "${local.github_oidc_host}:aud" = local.github_oidc_audience
          "${local.github_oidc_host}:sub" = local.github_plan_subjects
          "${local.github_oidc_host}:ref" = "refs/heads/main"
        }
      }
    }]
  })

  github_apply_trust = {
    for environment in local.environments : environment => jsonencode({
      Version = "2012-10-17"
      Statement = [{
        Effect    = "Allow"
        Action    = "sts:AssumeRoleWithWebIdentity"
        Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
        Condition = {
          StringEquals = {
            "${local.github_oidc_host}:aud" = local.github_oidc_audience
            "${local.github_oidc_host}:sub" = "${local.github_oidc_subject_prefix}:environment:${environment}"
          }
        }
      }]
    })
  }

  github_plan_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "HeadTerraformStateBucket"
        Effect   = "Allow"
        Action   = "s3:ListBucket"
        Resource = aws_s3_bucket.terraform_state.arn
      },
      {
        Sid      = "ListOnlyTerraformStatePrefixes"
        Effect   = "Allow"
        Action   = "s3:ListBucket"
        Resource = aws_s3_bucket.terraform_state.arn
        Condition = {
          StringLike = {
            "s3:prefix" = [for key in local.state_keys : "${key}*"]
          }
        }
      },
      {
        Sid      = "ReadAndWriteTerraformStateObjects"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject"]
        Resource = local.state_object_arns
      },
      {
        Sid      = "ManageTerraformStateLocks"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = local.state_lock_arns
      },
      {
        Sid      = "ReadTerraformStateBucketMetadata"
        Effect   = "Allow"
        Action   = ["s3:GetBucketLocation", "s3:GetBucketPolicy", "s3:GetBucketTagging"]
        Resource = aws_s3_bucket.terraform_state.arn
      },
      {
        Sid      = "DescribeAuroraGlobalClusters"
        Effect   = "Allow"
        Action   = "rds:DescribeGlobalClusters"
        Resource = "*"
      },
      {
        Sid      = "ReadApiRepositoryMetadata"
        Effect   = "Allow"
        Action   = ["ecr:DescribeRepositories", "ecr:ListTagsForResource", "ecr:GetLifecyclePolicy", "ecr:GetRepositoryPolicy"]
        Resource = [for environment in local.environments : local.api_repository_arns[environment]]
      },
      {
        Sid      = "ReadAgentWorkerRepositoryMetadata"
        Effect   = "Allow"
        Action   = ["ecr:DescribeRepositories", "ecr:ListTagsForResource", "ecr:GetLifecyclePolicy", "ecr:GetRepositoryPolicy"]
        Resource = [for environment in local.environments : local.agent_worker_repository_arns[environment]]
      },
      {
        Sid    = "ReadCurrentTerraformResources"
        Effect = "Allow"
        Action = [
          "ec2:DescribeAvailabilityZones",
          "ec2:DescribeSecurityGroups",
          "ec2:DescribeSubnets",
          "ec2:DescribeTags",
          "ec2:DescribeVpcAttribute",
          "ec2:DescribeVpcs",
        ]
        Resource = "*"
        Condition = {
          StringEquals = { "aws:RequestedRegion" = var.aws_region }
        }
      },
      {
        Sid    = "ReadCurrentAuroraResources"
        Effect = "Allow"
        Action = [
          "rds:DescribeDBClusters",
          "rds:DescribeDBInstances",
          "rds:DescribeDBSubnetGroups",
          "rds:ListTagsForResource",
        ]
        Resource = flatten([for environment in local.environments : local.rds_resource_arns[environment]])
      },
      {
        Sid    = "ReadCurrentApplicationBuckets"
        Effect = "Allow"
        Action = [
          "s3:GetAccelerateConfiguration",
          "s3:GetBucketAcl",
          "s3:GetBucketCORS",
          "s3:GetBucketLocation",
          "s3:GetBucketOwnershipControls",
          "s3:GetBucketLogging",
          "s3:GetBucketPolicy",
          "s3:GetBucketWebsite",
          "s3:GetBucketPublicAccessBlock",
          "s3:GetBucketTagging",
          "s3:GetBucketVersioning",
          "s3:GetBucketObjectLockConfiguration",
          "s3:GetBucketRequestPayment",
          "s3:GetReplicationConfiguration",
          "s3:GetEncryptionConfiguration",
          "s3:GetLifecycleConfiguration",
          "s3:ListBucket",
        ]
        Resource = flatten([for environment in local.environments : local.app_bucket_arns[environment]])
      },
      {
        Sid    = "ReadCurrentFrontendBuckets"
        Effect = "Allow"
        Action = [
          "s3:GetAccelerateConfiguration",
          "s3:GetBucketAcl",
          "s3:GetBucketCORS",
          "s3:GetBucketLocation",
          "s3:GetBucketLogging",
          "s3:GetBucketObjectLockConfiguration",
          "s3:GetBucketOwnershipControls",
          "s3:GetBucketPolicy",
          "s3:GetBucketPolicyStatus",
          "s3:GetBucketPublicAccessBlock",
          "s3:GetBucketRequestPayment",
          "s3:GetBucketTagging",
          "s3:GetBucketVersioning",
          "s3:GetBucketWebsite",
          "s3:GetEncryptionConfiguration",
          "s3:GetLifecycleConfiguration",
          "s3:GetReplicationConfiguration",
          "s3:ListBucket",
        ]
        Resource = flatten([for environment in local.environments : local.frontend_bucket_arns[environment]])
      },
      {
        Sid    = "ReadCurrentCloudFrontResources"
        Effect = "Allow"
        Action = [
          "cloudfront:GetDistribution",
          "cloudfront:GetDistributionConfig",
          "cloudfront:DescribeFunction",
          "cloudfront:GetFunction",
          "cloudfront:GetCachePolicy",
          "cloudfront:GetOriginAccessControl",
          "cloudfront:GetOriginRequestPolicy",
          "cloudfront:GetResponseHeadersPolicy",
          "cloudfront:ListCachePolicies",
          "cloudfront:ListDistributions",
          "cloudfront:ListFunctions",
          "cloudfront:ListOriginAccessControls",
          "cloudfront:ListOriginRequestPolicies",
          "cloudfront:ListResponseHeadersPolicies",
          "cloudfront:ListTagsForResource",
        ]
        Resource = "*"
      },
      {
        Sid    = "ReadCurrentCloudFrontLogDeliveries"
        Effect = "Allow"
        Action = [
          "logs:DescribeConfigurationTemplates",
          "logs:DescribeDeliveries",
          "logs:DescribeDeliveryDestinations",
          "logs:DescribeDeliverySources",
          "logs:GetDelivery",
          "logs:GetDeliveryDestination",
          "logs:GetDeliveryDestinationPolicy",
          "logs:GetDeliverySource",
          "logs:ListTagsForResource",
        ]
        Resource = "*"
        Condition = {
          StringEquals = { "aws:RequestedRegion" = var.aws_region }
        }
      },
      {
        Sid      = "ReadStagingApiExecutionRoleForPlan"
        Effect   = "Allow"
        Action   = ["iam:GetRole", "iam:ListRolePolicies", "iam:ListAttachedRolePolicies"]
        Resource = "arn:${data.aws_partition.current.partition}:iam::${data.aws_caller_identity.current.account_id}:role/allectricity-staging-api-execution"
      },
      {
        Sid      = "ReadStagingAgentWorkerExecutionRoleForPlan"
        Effect   = "Allow"
        Action   = ["iam:GetRole", "iam:ListRolePolicies", "iam:ListAttachedRolePolicies"]
        Resource = local.staging_agent_worker_role_arn
      },
      {
        Sid      = "ReadStagingAgentWorkerRuntimePolicyForPlan"
        Effect   = "Allow"
        Action   = ["iam:GetPolicy", "iam:GetPolicyVersion", "iam:ListPolicyVersions", "iam:ListEntitiesForPolicy"]
        Resource = local.staging_agent_worker_policy_arn
      },
      {
        Sid      = "ReadStagingApiGatewayForPlan"
        Effect   = "Allow"
        Action   = "apigateway:GET"
        Resource = "arn:${data.aws_partition.current.partition}:apigateway:${var.aws_region}::/apis/*"
      },
      {
        Sid      = "ReadStagingApiLambdaForPlan"
        Effect   = "Allow"
        Action   = ["lambda:GetFunction", "lambda:GetFunctionConfiguration", "lambda:GetPolicy", "lambda:ListTags", "lambda:ListVersionsByFunction"]
        Resource = local.staging_api_lambda_arn
      },
      {
        Sid      = "ReadStagingAgentWorkerLambdaForPlan"
        Effect   = "Allow"
        Action   = ["lambda:GetFunction", "lambda:GetFunctionConfiguration", "lambda:GetPolicy", "lambda:ListTags", "lambda:ListVersionsByFunction"]
        Resource = local.staging_agent_worker_lambda_arn
      },
      {
        Sid      = "ReadStagingAgentWorkerEventSourceMappingForPlan"
        Effect   = "Allow"
        Action   = ["lambda:GetEventSourceMapping"]
        Resource = "arn:${data.aws_partition.current.partition}:lambda:${var.aws_region}:${data.aws_caller_identity.current.account_id}:event-source-mapping:*"
      },
      {
        Sid      = "ReadStagingApiLogGroupsForPlan"
        Effect   = "Allow"
        Action   = "logs:DescribeLogGroups"
        Resource = "*"
      },
      {
        Sid      = "ReadStagingApiLogGroupTagsForPlan"
        Effect   = "Allow"
        Action   = "logs:ListTagsForResource"
        Resource = local.staging_api_log_group_arns
      },
      {
        Sid      = "ReadCurrentQueues"
        Effect   = "Allow"
        Action   = ["sqs:GetQueueAttributes", "sqs:GetQueueUrl", "sqs:ListQueueTags"]
        Resource = flatten([for environment in local.environments : local.queue_arns[environment]])
      },
    ]
  })

  github_apply_policies = {
    for environment in local.environments : environment => jsonencode({
      Version = "2012-10-17"
      Statement = concat([
        {
          Sid      = "HeadTerraformStateBucket"
          Effect   = "Allow"
          Action   = "s3:ListBucket"
          Resource = aws_s3_bucket.terraform_state.arn
        },
        {
          Sid      = "ListOnlyEnvironmentStatePrefix"
          Effect   = "Allow"
          Action   = "s3:ListBucket"
          Resource = aws_s3_bucket.terraform_state.arn
          Condition = {
            StringLike = {
              "s3:prefix" = "allectricity/${environment}/terraform.tfstate*"
            }
          }
        },
        {
          Sid      = "ReadAndWriteEnvironmentState"
          Effect   = "Allow"
          Action   = ["s3:GetObject", "s3:PutObject"]
          Resource = "${aws_s3_bucket.terraform_state.arn}/allectricity/${environment}/terraform.tfstate"
        },
        {
          Sid      = "ManageEnvironmentStateLock"
          Effect   = "Allow"
          Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
          Resource = "${aws_s3_bucket.terraform_state.arn}/allectricity/${environment}/terraform.tfstate.tflock"
        },
        {
          Sid      = "ReadTerraformStateBucketLocation"
          Effect   = "Allow"
          Action   = "s3:GetBucketLocation"
          Resource = aws_s3_bucket.terraform_state.arn
        },
        {
          Sid    = "ManageEnvironmentApiRepository"
          Effect = "Allow"
          Action = [
            "ecr:CreateRepository",
            "ecr:DescribeRepositories",
            "ecr:ListTagsForResource",
            "ecr:TagResource",
            "ecr:PutLifecyclePolicy",
            "ecr:SetRepositoryPolicy",
            "ecr:GetLifecyclePolicy",
            "ecr:GetRepositoryPolicy",
          ]
          Resource = local.api_repository_arns[environment]
        },
        {
          Sid    = "ManageEnvironmentAgentWorkerRepository"
          Effect = "Allow"
          Action = [
            "ecr:CreateRepository",
            "ecr:DescribeRepositories",
            "ecr:ListTagsForResource",
            "ecr:TagResource",
            "ecr:PutLifecyclePolicy",
            "ecr:SetRepositoryPolicy",
            "ecr:GetLifecyclePolicy",
            "ecr:GetRepositoryPolicy",
          ]
          Resource = local.agent_worker_repository_arns[environment]
        },
        {
          Sid    = "ReadEnvironmentNetworkResources"
          Effect = "Allow"
          Action = [
            "ec2:DescribeAvailabilityZones",
            "ec2:DescribeSecurityGroups",
            "ec2:DescribeSubnets",
            "ec2:DescribeTags",
            "ec2:DescribeVpcAttribute",
            "ec2:DescribeVpcs",
          ]
          Resource = "*"
          Condition = {
            StringEquals = { "aws:RequestedRegion" = var.aws_region }
          }
        },
        {
          Sid    = "ManageEnvironmentVpcResources"
          Effect = "Allow"
          Action = [
            "ec2:CreateSecurityGroup",
            "ec2:CreateSubnet",
            "ec2:CreateTags",
            "ec2:CreateVpc",
            "ec2:DeleteSecurityGroup",
            "ec2:DeleteSubnet",
            "ec2:DeleteTags",
            "ec2:DeleteVpc",
            "ec2:ModifyVpcAttribute",
          ]
          Resource = [
            "arn:${data.aws_partition.current.partition}:ec2:${var.aws_region}:${data.aws_caller_identity.current.account_id}:vpc/*",
            "arn:${data.aws_partition.current.partition}:ec2:${var.aws_region}:${data.aws_caller_identity.current.account_id}:subnet/*",
            "arn:${data.aws_partition.current.partition}:ec2:${var.aws_region}:${data.aws_caller_identity.current.account_id}:security-group/*",
          ]
          Condition = {
            StringEquals = { "aws:RequestedRegion" = var.aws_region }
          }
        },
        {
          Sid    = "ReadEnvironmentAuroraResources"
          Effect = "Allow"
          Action = [
            "rds:DescribeDBClusters",
            "rds:DescribeDBInstances",
            "rds:DescribeDBSubnetGroups",
            "rds:ListTagsForResource",
          ]
          Resource = local.rds_resource_arns[environment]
        },
        {
          Sid    = "ManageEnvironmentAuroraResources"
          Effect = "Allow"
          Action = [
            "rds:AddTagsToResource",
            "rds:CreateDBCluster",
            "rds:CreateDBInstance",
            "rds:CreateDBSubnetGroup",
            "rds:DeleteDBCluster",
            "rds:DeleteDBInstance",
            "rds:DeleteDBSubnetGroup",
            "rds:ModifyDBCluster",
            "rds:ModifyDBInstance",
            "rds:ModifyDBSubnetGroup",
            "rds:RemoveTagsFromResource",
          ]
          Resource = local.rds_resource_arns[environment]
        },
        {
          Sid    = "ReadEnvironmentApplicationBuckets"
          Effect = "Allow"
          Action = [
            "s3:GetBucketAcl",
            "s3:GetBucketCORS",
            "s3:GetBucketLocation",
            "s3:GetBucketOwnershipControls",
            "s3:GetBucketPolicy",
            "s3:GetBucketWebsite",
            "s3:GetBucketPublicAccessBlock",
            "s3:GetBucketTagging",
            "s3:GetBucketVersioning",
            "s3:GetEncryptionConfiguration",
            "s3:GetLifecycleConfiguration",
            "s3:ListBucket",
          ]
          Resource = local.app_bucket_arns[environment]
        },
        {
          Sid    = "ManageEnvironmentApplicationBuckets"
          Effect = "Allow"
          Action = [
            "s3:CreateBucket",
            "s3:DeleteBucket",
            "s3:PutBucketCORS",
            "s3:PutBucketOwnershipControls",
            "s3:PutBucketPublicAccessBlock",
            "s3:PutBucketTagging",
            "s3:PutBucketVersioning",
            "s3:PutEncryptionConfiguration",
            "s3:PutLifecycleConfiguration",
          ]
          Resource = local.app_bucket_arns[environment]
        },
        {
          Sid      = "ReadEnvironmentQueues"
          Effect   = "Allow"
          Action   = ["sqs:GetQueueAttributes", "sqs:GetQueueUrl", "sqs:ListQueueTags"]
          Resource = local.queue_arns[environment]
        },
        {
          Sid    = "ManageEnvironmentQueues"
          Effect = "Allow"
          Action = [
            "sqs:CreateQueue",
            "sqs:DeleteQueue",
            "sqs:SetQueueAttributes",
            "sqs:TagQueue",
            "sqs:UntagQueue",
          ]
          Resource = local.queue_arns[environment]
        },
      ], [for statement in local.staging_api_apply_statements : statement if environment == "staging"])
    })
  }
}

resource "aws_iam_openid_connect_provider" "github" {
  url            = local.github_oidc_issuer
  client_id_list = [local.github_oidc_audience]

  # Fail a plan if the repository identity or any accepted subject is changed
  # away from the exact immutable subjects reported by GitHub.
  lifecycle {
    precondition {
      condition = local.github_plan_subject == "repo:cdrojasm@52473654/allectricity.com@1467197076:ref:refs/heads/main" && alltrue([
        for environment in local.environments :
        "${local.github_oidc_subject_prefix}:environment:${environment}" == "repo:cdrojasm@52473654/allectricity.com@1467197076:environment:${environment}"
      ])
      error_message = "GitHub OIDC trust must use exact immutable subjects, main ref, and protected environments."
    }
  }
}

resource "aws_iam_role" "github_terraform_plan" {
  name                 = "allectricity-github-terraform-plan"
  assume_role_policy   = local.github_plan_trust
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "github_terraform_plan" {
  name   = "allectricity-github-terraform-plan"
  role   = aws_iam_role.github_terraform_plan.id
  policy = local.github_plan_policy
}

resource "aws_iam_role" "github_terraform_apply" {
  for_each             = local.environments
  name                 = "allectricity-github-terraform-apply-${each.key}"
  assume_role_policy   = local.github_apply_trust[each.key]
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "github_terraform_apply" {
  for_each = local.environments
  name     = "allectricity-github-terraform-apply-${each.key}"
  role     = aws_iam_role.github_terraform_apply[each.key].id
  policy   = local.github_apply_policies[each.key]
}
