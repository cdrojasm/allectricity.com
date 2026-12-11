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
          "s3:GetBucketAcl",
          "s3:GetBucketCORS",
          "s3:GetBucketLocation",
          "s3:GetBucketOwnershipControls",
          "s3:GetBucketPolicy",
          "s3:GetBucketPublicAccessBlock",
          "s3:GetBucketTagging",
          "s3:GetBucketVersioning",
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
          "s3:GetBucketAcl",
          "s3:GetBucketLocation",
          "s3:GetBucketOwnershipControls",
          "s3:GetBucketPolicy",
          "s3:GetBucketPublicAccessBlock",
          "s3:GetBucketTagging",
          "s3:GetBucketVersioning",
          "s3:GetEncryptionConfiguration",
          "s3:GetLifecycleConfiguration",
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
      Statement = [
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
          Sid    = "ReadEnvironmentFrontendBuckets"
          Effect = "Allow"
          Action = [
            "s3:GetBucketAcl",
            "s3:GetBucketLocation",
            "s3:GetBucketOwnershipControls",
            "s3:GetBucketPolicy",
            "s3:GetBucketPublicAccessBlock",
            "s3:GetBucketTagging",
            "s3:GetBucketVersioning",
            "s3:GetEncryptionConfiguration",
            "s3:GetLifecycleConfiguration",
            "s3:ListBucket",
          ]
          Resource = local.frontend_bucket_arns[environment]
        },
        {
          Sid    = "ManageEnvironmentFrontendBuckets"
          Effect = "Allow"
          Action = [
            "s3:CreateBucket",
            "s3:DeleteBucket",
            "s3:DeleteBucketPolicy",
            "s3:PutLifecycleConfiguration",
            "s3:PutBucketOwnershipControls",
            "s3:PutBucketPolicy",
            "s3:PutBucketPublicAccessBlock",
            "s3:PutBucketTagging",
            "s3:PutBucketVersioning",
            "s3:PutEncryptionConfiguration",
          ]
          Resource = local.frontend_bucket_arns[environment]
        },
        {
          Sid    = "ManageEnvironmentCloudFrontDistributions"
          Effect = "Allow"
          Action = [
            "cloudfront:DeleteDistribution",
            "cloudfront:GetDistribution",
            "cloudfront:GetDistributionConfig",
            "cloudfront:ListTagsForResource",
            "cloudfront:TagResource",
            "cloudfront:UntagResource",
            "cloudfront:UpdateDistribution",
            "cloudfront:AllowVendedLogDeliveryForResource",
          ]
          Resource = "arn:${data.aws_partition.current.partition}:cloudfront::${data.aws_caller_identity.current.account_id}:distribution/*"
        },
        {
          Sid    = "CreateEnvironmentCloudFrontResources"
          Effect = "Allow"
          Action = [
            "cloudfront:CreateCachePolicy",
            "cloudfront:CreateDistribution",
            "cloudfront:CreateFunction",
            "cloudfront:CreateOriginAccessControl",
            "cloudfront:ListCachePolicies",
            "cloudfront:ListDistributions",
            "cloudfront:ListFunctions",
            "cloudfront:ListOriginAccessControls",
            "cloudfront:ListOriginRequestPolicies",
            "cloudfront:ListResponseHeadersPolicies",
          ]
          Resource = "*"
        },
        {
          Sid    = "ManageEnvironmentCloudFrontFunctionAndPolicies"
          Effect = "Allow"
          Action = [
            "cloudfront:DeleteCachePolicy",
            "cloudfront:DeleteFunction",
            "cloudfront:DeleteOriginAccessControl",
            "cloudfront:DescribeFunction",
            "cloudfront:GetCachePolicy",
            "cloudfront:GetFunction",
            "cloudfront:GetOriginAccessControl",
            "cloudfront:GetOriginAccessControlConfig",
            "cloudfront:GetOriginRequestPolicy",
            "cloudfront:GetResponseHeadersPolicy",
            "cloudfront:ListTagsForResource",
            "cloudfront:PublishFunction",
            "cloudfront:TagResource",
            "cloudfront:UntagResource",
            "cloudfront:UpdateCachePolicy",
            "cloudfront:UpdateFunction",
            "cloudfront:UpdateOriginAccessControl",
          ]
          Resource = [
            "arn:${data.aws_partition.current.partition}:cloudfront::${data.aws_caller_identity.current.account_id}:cache-policy/*",
            "arn:${data.aws_partition.current.partition}:cloudfront::${data.aws_caller_identity.current.account_id}:function/allectricity-${environment}-frontend-spa-routes",
            "arn:${data.aws_partition.current.partition}:cloudfront::${data.aws_caller_identity.current.account_id}:origin-access-control/*",
            "arn:${data.aws_partition.current.partition}:cloudfront::aws:cache-policy/*",
            "arn:${data.aws_partition.current.partition}:cloudfront::aws:origin-request-policy/*",
            "arn:${data.aws_partition.current.partition}:cloudfront::aws:response-headers-policy/*",
          ]
        },
        {
          Sid    = "ManageEnvironmentCloudFrontAccessLogs"
          Effect = "Allow"
          Action = [
            "logs:CreateDelivery",
            "logs:DeleteDelivery",
            "logs:DeleteDeliveryDestination",
            "logs:DeleteDeliveryDestinationPolicy",
            "logs:DeleteDeliverySource",
            "logs:DescribeConfigurationTemplates",
            "logs:DescribeDeliveries",
            "logs:DescribeDeliveryDestinations",
            "logs:DescribeDeliverySources",
            "logs:GetDelivery",
            "logs:GetDeliveryDestination",
            "logs:GetDeliveryDestinationPolicy",
            "logs:GetDeliverySource",
            "logs:ListTagsForResource",
            "logs:PutDeliveryDestination",
            "logs:PutDeliveryDestinationPolicy",
            "logs:PutDeliverySource",
            "logs:UpdateDeliveryConfiguration",
          ]
          Resource = "*"
          Condition = {
            StringEquals = { "aws:RequestedRegion" = var.aws_region }
          }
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
      ]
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
