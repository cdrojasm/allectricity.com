resource "aws_iam_role" "github_frontend_publisher" {
  for_each             = local.environments
  name                 = "allectricity-github-frontend-publisher-${each.key}"
  assume_role_policy   = local.github_apply_trust[each.key]
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "github_frontend_publisher" {
  for_each = local.environments
  name     = "allectricity-github-frontend-publisher-${each.key}"
  role     = aws_iam_role.github_frontend_publisher[each.key].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ListOnlyEnvironmentFrontendBucket"
        Effect   = "Allow"
        Action   = "s3:ListBucket"
        Resource = "arn:${data.aws_partition.current.partition}:s3:::allectricity-${each.key}-frontend"
      },
      {
        Sid    = "PublishOnlyEnvironmentFrontendAssets"
        Effect = "Allow"
        Action = [
          "s3:DeleteObject",
          "s3:GetObject",
          "s3:PutObject",
        ]
        Resource = "arn:${data.aws_partition.current.partition}:s3:::allectricity-${each.key}-frontend/*"
      },
      {
        Sid      = "InvalidateEnvironmentFrontendDistribution"
        Effect   = "Allow"
        Action   = ["cloudfront:CreateInvalidation", "cloudfront:GetDistribution"]
        Resource = "arn:${data.aws_partition.current.partition}:cloudfront::${data.aws_caller_identity.current.account_id}:distribution/*"
      },
    ]
  })
}

output "github_frontend_publisher_role_arns" {
  description = "Set each value as AWS_FRONTEND_PUBLISH_ROLE_ARN in its matching GitHub environment."
  value       = { for environment, role in aws_iam_role.github_frontend_publisher : environment => role.arn }
}
