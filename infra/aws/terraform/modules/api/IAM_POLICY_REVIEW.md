# API Lambda runtime IAM policy

**Status: staging policy scoped, validated, and created in IAM.**

IAM Policy Autopilot 0.4.0 analyzed the API Lambda entrypoint, S3 adapter, Aurora
Data API client, and SQS dispatcher. The unmodified baseline is retained in
`IAM_POLICY_AUTOPILOT_BASELINE_STAGING.json`; **do not attach it**. It includes
unneeded S3 Object Lambda permissions and wildcard KMS/Secrets Manager scopes.

`IAM_RUNTIME_POLICY_STAGING.json` scopes the runtime to the staging Aurora cluster,
the app and Aurora secrets, the four buckets used by the API, the nine staging
work queues, and the API Lambda log group. It excludes KMS access because staging
uses AWS-managed encryption keys, and excludes the prompts/traces buckets because
the API runtime does not access them. The policy contains no secret values.

The managed policy is `arn:aws:iam::240246764625:policy/allectricity-staging-api-runtime`.
It is configured in the GitHub `staging` environment as
`AWS_API_LAMBDA_RUNTIME_POLICY_ARN`. The Terraform module requires this policy ARN,
the app secret ARN, and an immutable image SHA before creating the API Lambda. Keep
the policy file and managed policy in sync when changing resources.
The app secret's `AUTH_RESET_URL` must be an HTTPS URL; validate it when the
handler loads the JSON secret, without logging the secret values.
