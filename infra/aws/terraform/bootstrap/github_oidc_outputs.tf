output "github_oidc_provider_arn" {
  description = "IAM OIDC provider ARN used by GitHub Actions; not a human SAML/Google identity."
  value       = aws_iam_openid_connect_provider.github.arn
}

output "github_terraform_plan_role_arn" {
  description = "Set as repository Actions variable AWS_TERRAFORM_PLAN_ROLE_ARN."
  value       = aws_iam_role.github_terraform_plan.arn
}

output "github_terraform_apply_role_arns" {
  description = "Set AWS_TERRAFORM_ROLE_ARN separately in each matching GitHub Environment."
  value       = { for environment, role in aws_iam_role.github_terraform_apply : environment => role.arn }
}
