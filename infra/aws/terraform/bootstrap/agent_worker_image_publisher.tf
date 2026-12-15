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

resource "aws_iam_policy" "github_agent_worker_image_plan_read" {
  name        = "allectricity-github-agent-worker-image-plan-read"
  description = "Read agent worker resources and ECR repositories for Terraform plans."

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "ReadEnvironmentAgentWorkerEcrRepositories"
        Effect = "Allow"
        Action = ["ecr:DescribeRepositories", "ecr:ListTagsForResource", "ecr:GetLifecyclePolicy", "ecr:GetRepositoryPolicy"]
        Resource = [
          for environment in local.environments : local.agent_worker_repository_arns[environment]
        ]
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
        Sid      = "ReadStagingAgentWorkerLambdaForPlan"
        Effect   = "Allow"
        Action   = ["lambda:GetFunction", "lambda:GetFunctionConfiguration", "lambda:GetPolicy", "lambda:ListTags", "lambda:ListVersionsByFunction"]
        Resource = local.staging_agent_worker_lambda_arn
      },
      {
        Sid      = "ReadStagingAgentWorkerEventSourceMappingForPlan"
        Effect   = "Allow"
        Action   = ["lambda:GetEventSourceMapping", "lambda:ListTags"]
        Resource = "arn:${data.aws_partition.current.partition}:lambda:${var.aws_region}:${data.aws_caller_identity.current.account_id}:event-source-mapping:*"
      },
      {
        Sid      = "ReadStagingAgentWorkerLogGroupTagsForPlan"
        Effect   = "Allow"
        Action   = "logs:ListTagsForResource"
        Resource = local.staging_agent_worker_log_group_arn
      },
    ]
  })
}

resource "aws_iam_role_policy_attachment" "github_agent_worker_image_plan_read" {
  role       = aws_iam_role.github_terraform_plan.name
  policy_arn = aws_iam_policy.github_agent_worker_image_plan_read.arn
}

resource "aws_iam_policy" "github_agent_worker_terraform_apply" {
  for_each    = local.environments
  name        = "allectricity-github-agent-worker-terraform-apply-${each.key}"
  description = "Manage the ${each.key} agent worker Terraform resources."

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([
      {
        Sid    = "ManageEnvironmentAgentWorkerRepository"
        Effect = "Allow"
        Action = [
          "ecr:CreateRepository", "ecr:DescribeRepositories", "ecr:ListTagsForResource", "ecr:TagResource",
          "ecr:PutLifecyclePolicy", "ecr:SetRepositoryPolicy", "ecr:GetLifecyclePolicy", "ecr:GetRepositoryPolicy",
        ]
        Resource = local.agent_worker_repository_arns[each.key]
      },
      {
        Sid    = "ManageEnvironmentLambdaPrewarmRules"
        Effect = "Allow"
        Action = ["events:DeleteRule", "events:DescribeRule", "events:ListTagsForResource", "events:PutRule", "events:TagResource", "events:UntagResource"]
        Resource = [
          "arn:${data.aws_partition.current.partition}:events:${var.aws_region}:${data.aws_caller_identity.current.account_id}:rule/allectricity-${each.key}-api-prewarm",
          "arn:${data.aws_partition.current.partition}:events:${var.aws_region}:${data.aws_caller_identity.current.account_id}:rule/allectricity-${each.key}-agent-worker-prewarm",
        ]
      },
      {
        Sid    = "ManageEnvironmentLambdaPrewarmTargets"
        Effect = "Allow"
        Action = ["events:ListTargetsByRule", "events:PutTargets", "events:RemoveTargets"]
        Resource = [
          "arn:${data.aws_partition.current.partition}:events:${var.aws_region}:${data.aws_caller_identity.current.account_id}:rule/allectricity-${each.key}-api-prewarm",
          "arn:${data.aws_partition.current.partition}:events:${var.aws_region}:${data.aws_caller_identity.current.account_id}:rule/allectricity-${each.key}-agent-worker-prewarm",
        ]
      },
      ], each.key == "staging" ? [
      {
        Sid      = "ManageStagingAgentWorkerExecutionRole"
        Effect   = "Allow"
        Action   = ["iam:CreateRole", "iam:DeleteRole", "iam:GetRole", "iam:UpdateAssumeRolePolicy", "iam:TagRole", "iam:UntagRole", "iam:AttachRolePolicy", "iam:DetachRolePolicy", "iam:ListAttachedRolePolicies", "iam:PassRole", "iam:ListInstanceProfilesForRole"]
        Resource = local.staging_agent_worker_role_arn
      },
      {
        Sid      = "ManageStagingAgentWorkerRuntimePolicy"
        Effect   = "Allow"
        Action   = ["iam:CreatePolicy", "iam:DeletePolicy", "iam:GetPolicy", "iam:GetPolicyVersion", "iam:ListPolicyVersions", "iam:CreatePolicyVersion", "iam:DeletePolicyVersion", "iam:SetDefaultPolicyVersion", "iam:TagPolicy", "iam:UntagPolicy", "iam:ListEntitiesForPolicy"]
        Resource = local.staging_agent_worker_policy_arn
      },
    ] : [])
  })
}

resource "aws_iam_role_policy_attachment" "github_agent_worker_terraform_apply" {
  for_each   = local.environments
  role       = aws_iam_role.github_terraform_apply[each.key].name
  policy_arn = aws_iam_policy.github_agent_worker_terraform_apply[each.key].arn
}

output "github_agent_worker_image_publisher_role_arns" {
  description = "Set as AWS_AGENT_WORKER_PUBLISH_ROLE_ARN in each matching GitHub Environment."
  value       = { for environment, role in aws_iam_role.github_agent_worker_image_publisher : environment => role.arn }
}
