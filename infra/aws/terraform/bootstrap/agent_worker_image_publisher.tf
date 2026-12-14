resource "aws_iam_role" "github_agent_worker_image_publisher" {
  for_each             = local.environments
  name                 = "allectricity-github-agent-worker-image-publisher-${each.key}"
  assume_role_policy   = local.github_apply_trust[each.key]
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "github_agent_worker_image_publisher" {
  for_each = local.environments
  name     = "allectricity-github-agent-worker-image-publisher-${each.key}"
  role     = aws_iam_role.github_agent_worker_image_publisher[each.key].id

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
        Sid    = "PushOnlyTheEnvironmentAgentWorkerImage"
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:BatchGetImage",
          "ecr:CompleteLayerUpload",
          "ecr:InitiateLayerUpload",
          "ecr:PutImage",
          "ecr:UploadLayerPart",
        ]
        Resource = local.agent_worker_repository_arns[each.key]
      },
    ]
  })
}

resource "aws_iam_role_policy" "github_agent_worker_image_plan_read" {
  name = "allectricity-github-agent-worker-image-plan-read"
  role = aws_iam_role.github_terraform_plan.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid    = "ReadEnvironmentAgentWorkerEcrRepositories"
      Effect = "Allow"
      Action = [
        "ecr:DescribeRepositories",
        "ecr:GetLifecyclePolicy",
        "ecr:GetRepositoryPolicy",
      ]
      Resource = [
        for environment in local.environments : local.agent_worker_repository_arns[environment]
      ]
    }]
  })
}

output "github_agent_worker_image_publisher_role_arns" {
  description = "Set as AWS_AGENT_WORKER_PUBLISH_ROLE_ARN in each matching GitHub Environment."
  value       = { for environment, role in aws_iam_role.github_agent_worker_image_publisher : environment => role.arn }
}
