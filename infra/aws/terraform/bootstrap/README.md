# Bootstrap del state Terraform

Esta configuración se administra con un state local temporal que no se versiona. El bucket no se destruye (`prevent_destroy`), queda privado, versionado y cifrado. En la cuenta objetivo ya existen el bucket, el provider OIDC y los roles; no ejecutes `apply` desde un state vacío. Primero importa los recursos existentes y revisa el plan.

1. Copiar `terraform.tfvars.example` a `terraform.tfvars` (se crea al empezar la implementación) y poner el nombre globalmente único elegido para el bucket.
2. Ejecutar `terraform init`, `terraform plan` y `terraform apply` con un perfil AWS local del owner.
3. Completar `environments/{staging,production}/backend.hcl` con el bucket creado y ejecutar `terraform init -migrate-state` por entorno.
4. Guardar outputs ARN/nombre en GitHub variables, nunca el state ni credenciales.

El pipeline no aplica bootstrap: requiere sesión inicial del owner y permisos administrativos acotados para crear el bucket inicial, el proveedor OIDC y sus roles.

## Variables de GitHub Actions

En `cdrojasm/allectricity.com`, configura **Actions → Variables** (no Secrets vacíos):

- Repository variables: `AWS_TF_STATE_BUCKET` (nombre del bucket bootstrap), `AWS_REGION` (`us-east-1`), `AURORA_ENGINE_VERSION` (`17.11`) y `AWS_TERRAFORM_PLAN_ROLE_ARN` (rol de solo plan, restringido a `refs/heads/main`).
- Environment variables para cada environment `staging` y `production`: `AWS_TERRAFORM_ROLE_ARN` (rol apply de ese entorno). Configura aprobación requerida para `production`.

El workflow requiere un proveedor IAM OIDC para `token.actions.githubusercontent.com` y roles de plan/apply. El inicio de sesión humano federado (por ejemplo Google mediante IAM Identity Center/SAML) no crea esos roles ni autentica GitHub Actions. Esos recursos ya existen y fueron inspeccionados; el state temporal del bootstrap debe adoptarlos antes de usarlos para cambios futuros.

Los archivos `github_oidc.tf` y `github_oidc_outputs.tf` definen el provider, rol plan y roles apply por environment. Variables de entrada: `state_bucket_name` (reutiliza el bucket ya elegido) y `aws_region` (default `us-east-1`). El rol plan acepta los subjects inmutables exactos de `main` y de los environments `staging`/`production`, y exige también el claim `ref=refs/heads/main`; esto permite al job de plan leer variables del environment sin abrir la trust a otras ramas. Cada rol apply acepta solo el subject inmutable de su environment. Una precondición Terraform valida que esos valores no cambien inadvertidamente. Los outputs IAM se copian a las Actions Variables descritas arriba. El bootstrap conserva state local y no lo aplica el workflow GitHub.

Después del apply inicial, obtener los valores así: `terraform -chdir=infra/aws/terraform/bootstrap output -raw github_terraform_plan_role_arn` → repository variable `AWS_TERRAFORM_PLAN_ROLE_ARN`; `terraform -chdir=infra/aws/terraform/bootstrap output -json github_terraform_apply_role_arns` → variable `AWS_TERRAFORM_ROLE_ARN` en el environment homónimo. `state_bucket_name` y `aws_region` deben coincidir con `AWS_TF_STATE_BUCKET` y `AWS_REGION` del workflow.

Para publicar la imagen del worker del agente, obtener `terraform -chdir=infra/aws/terraform/bootstrap output -json github_agent_worker_image_publisher_role_arns` y guardar cada ARN como `AWS_AGENT_WORKER_PUBLISH_ROLE_ARN` en el GitHub Environment correspondiente. Ese rol solo puede publicar a `allectricity-<environment>-agent-worker`; el workflow manual `aws-agent-worker-image-publish` etiqueta la imagen con el SHA de Git. El rol de Terraform plan/apply incluye lectura y administración acotadas del repositorio ECR, Lambda, event source mapping, logs, rol y política IAM del worker.

Ver [GITHUB_OIDC.md](../GITHUB_OIDC.md) para issuer, audience, subjects exactos, permisos de state/lockfile, scope de policies y pasos de configuración y verificación.
