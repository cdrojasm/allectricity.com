resource "aws_iam_policy" "github_terraform_frontend_resources" {
  for_each    = local.environments
  name        = "allectricity-github-terraform-frontend-resources-${each.key}"
  description = "Terraform permissions for the ${each.key} frontend S3 and CloudFront resources."

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "ReadEnvironmentFrontendBuckets"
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
        Resource = local.frontend_bucket_arns[each.key]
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
        Resource = local.frontend_bucket_arns[each.key]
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
          "arn:${data.aws_partition.current.partition}:cloudfront::${data.aws_caller_identity.current.account_id}:function/allectricity-${each.key}-frontend-spa-routes",
          "arn:${data.aws_partition.current.partition}:cloudfront::${data.aws_caller_identity.current.account_id}:origin-access-control/*",
          "arn:${data.aws_partition.current.partition}:cloudfront::aws:cache-policy/*",
          "arn:${data.aws_partition.current.partition}:cloudfront::aws:origin-request-policy/*",
          "arn:${data.aws_partition.current.partition}:cloudfront::aws:response-headers-policy/*",
        ]
      },
    ]
  })
}

resource "aws_iam_policy" "github_terraform_frontend_logs" {
  for_each    = local.environments
  name        = "allectricity-github-terraform-frontend-logs-${each.key}"
  description = "CloudFront access log delivery configuration permissions for ${each.key}."

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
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
    }]
  })
}

resource "aws_iam_role_policy_attachment" "github_terraform_frontend_resources" {
  for_each   = local.environments
  role       = aws_iam_role.github_terraform_apply[each.key].name
  policy_arn = aws_iam_policy.github_terraform_frontend_resources[each.key].arn
}

resource "aws_iam_role_policy_attachment" "github_terraform_frontend_logs" {
  for_each   = local.environments
  role       = aws_iam_role.github_terraform_apply[each.key].name
  policy_arn = aws_iam_policy.github_terraform_frontend_logs[each.key].arn
}
