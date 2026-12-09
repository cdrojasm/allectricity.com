# API Lambda runtime IAM policy

**Status: pending scope review; do not attach or apply the generated baseline.**

IAM Policy Autopilot produced a baseline for the API runtime, but the result is too
broad for deployment: it contains an S3 resource scope of `s3:::*` and an Aurora
cluster wildcard. Keep `api_lambda_enabled = false` until those resources are
scoped to the environment's Terraform outputs and the policy has been reviewed.

The generated JSON was not available in this worktree when this note was written,
so it is intentionally not reconstructed here. Once the exact artifact is copied
into this file or a restricted review artifact, scope it and retain the original
baseline separately for audit. Do not publish secrets with either artifact.

The Terraform module has no hand-written runtime permissions policy. It requires
`api_lambda_runtime_policy_arn` and blocks API Lambda creation unless that reviewed
policy ARN, the app secret ARN, and an immutable image SHA are supplied.
The app secret's `AUTH_RESET_URL` must be an HTTPS URL; validate it when the
handler loads the JSON secret, without logging the secret values.
