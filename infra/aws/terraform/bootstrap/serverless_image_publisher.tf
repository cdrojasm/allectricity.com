resource "aws_iam_role" "github_api_image_publisher" {
  for_each             = local.environments
  name                 = "allectricity-github-api-image-publisher-${each.key}"
  assume_role_policy   = local.github_apply_trust[each.key]
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "github_api_image_publisher" {
  for_each = local.environments
  name     = "allectricity-github-api-image-publisher-${each.key}"
  role     = aws_iam_role.github_api_image_publisher[each.key].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "AuthenticateToEcr"
        Effect   = "Allow"
        Action   = "ecr:GetAuthorizationToken"
        Resource = "*"
      },
      {
        Sid    = "PushOnlyTheEnvironmentApiImage"
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:BatchGetImage",
          "ecr:CompleteLayerUpload",
          "ecr:InitiateLayerUpload",
          "ecr:PutImage",
          "ecr:UploadLayerPart",
        ]
        Resource = "arn:${data.aws_partition.current.partition}:ecr:${var.aws_region}:${data.aws_caller_identity.current.account_id}:repository/allectricity-${each.key}-api"
      },
    ]
  })
}

resource "aws_iam_role_policy" "github_api_image_plan_read" {
  name = "allectricity-github-api-image-plan-read"
  role = aws_iam_role.github_terraform_plan.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid    = "ReadEnvironmentApiEcrRepositories"
      Effect = "Allow"
      Action = [
        "ecr:DescribeRepositories",
        "ecr:GetLifecyclePolicy",
        "ecr:GetRepositoryPolicy",
      ]
      Resource = [
        for environment in local.environments :
        "arn:${data.aws_partition.current.partition}:ecr:${var.aws_region}:${data.aws_caller_identity.current.account_id}:repository/allectricity-${environment}-api"
      ]
    }]
  })
}

output "github_api_image_publisher_role_arns" {
  description = "Set as AWS_LAMBDA_PUBLISH_ROLE_ARN in each matching GitHub Environment."
  value       = { for environment, role in aws_iam_role.github_api_image_publisher : environment => role.arn }
}
