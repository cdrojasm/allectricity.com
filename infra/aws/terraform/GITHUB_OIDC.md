# Operación: GitHub Actions con AWS OIDC

Esta guía configura la identidad que usa el pipeline de Terraform de `cdrojasm/allectricity.com`. Es distinta del inicio de sesión humano a AWS mediante Google, SAML o IAM Identity Center. El acceso humano abre sesiones interactivas; GitHub Actions solicita a GitHub un token OIDC temporal y lo intercambia por credenciales STS temporales. No se guardan access keys de AWS en GitHub.

El workflow es `.github/workflows/aws-terraform-deploy.yml`: admite `workflow_dispatch`, exige la rama `main`, genera un plan y solo ejecuta `apply` cuando `apply=true`. El job `plan` usa el rol de plan; el job `apply` declara el environment seleccionado (`staging` o `production`) y usa el rol de ese environment.

## 1. Proveedor OIDC de IAM

El bootstrap de `infra/aws/terraform/bootstrap` declara el proveedor OpenID Connect y los tres roles descritos aquí. El bucket, el provider y los roles ya existen en la cuenta AWS `240246764625`; una inspección de solo lectura confirmó sus configuraciones. Las trust policies actuales se alinearon con los subjects inmutables de GitHub para destrabar OIDC. Aún falta importar esos recursos al state local del bootstrap antes de administrar sus cambios con Terraform. El bootstrap se ejecuta por una persona autenticada mediante la federación humana ya configurada; no confundir ese inicio de sesión con el token de workload de GitHub Actions.

- **Provider URL / issuer:** `https://token.actions.githubusercontent.com`
- **Audience / client ID:** `sts.amazonaws.com`

El proveedor es una identidad federada para workloads, no un usuario humano ni el proveedor SAML de Google. El workflow usa `aws-actions/configure-aws-credentials`, cuya audiencia AWS es `sts.amazonaws.com`. Referencias: [GitHub: configurar OIDC con AWS](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws) y [AWS: crear proveedor OIDC](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_providers_create_oidc.html).

## 2. Subjects que deben aceptar los roles

El trust de cada rol debe aceptar únicamente `sts:AssumeRoleWithWebIdentity` desde el proveedor anterior y comparar las claims con `StringEquals`:

```text
token.actions.githubusercontent.com:aud = sts.amazonaws.com
token.actions.githubusercontent.com:sub = <subject(s) específico(s) indicado(s) abajo>
```

Este repositorio tiene habilitados los **immutable subject claims**. GitHub confirmó el prefijo exacto `repo:cdrojasm@52473654/allectricity.com@1467197076`; no se deben usar los subjects clásicos ni wildcards. El rol de plan acepta el subject directo de la rama:

```text
repo:cdrojasm@52473654/allectricity.com@1467197076:ref:refs/heads/main
```

El job de plan usa el GitHub Environment seleccionado para leer sus variables. GitHub cambia el subject cuando un job usa un environment, así que el trust del rol plan también acepta los dos subjects de environment de arriba, pero exige además `token.actions.githubusercontent.com:ref = refs/heads/main`. Esto limita el acceso a ejecuciones de `main` aunque usen variables protegidas de un environment.

El workflow de apply sí usa `environment: staging` o `environment: production`. Crear un rol por environment y aceptar un solo subject en cada trust:

```text
repo:cdrojasm@52473654/allectricity.com@1467197076:environment:staging
repo:cdrojasm@52473654/allectricity.com@1467197076:environment:production
```

El subject de environment no incluye la rama. En **GitHub → Settings → Environments**, restringir ambos environments a la rama `main`; configurar reviewers requeridos para `production`. El guard del workflow es una segunda barrera, no reemplaza esa regla del lado de GitHub.

El bootstrap deriva los subjects de ese prefijo y contiene una precondición Terraform que falla el plan si los IDs, la rama de plan o los environments dejan de coincidir con estos valores exactos. No usar `StringLike` con `*` sobre repo, rama o environment. GitHub documenta los formatos y claims del token [`sub` y `ref`](https://docs.github.com/en/actions/reference/security/oidc).

## 3. Roles y permisos

Usar roles separados para plan y apply. `bootstrap/github_oidc.tf` define el provider OIDC, el rol compartido de plan y dos roles apply separados por environment. Las policies se limitan al bucket de state, y a los recursos VPC, RDS, buckets S3 y colas SQS que declara actualmente el Terraform de staging/production.

### Rol de plan

El ARN se configura como variable de repositorio `AWS_TERRAFORM_PLAN_ROLE_ARN`. El rol de plan no debe crear, actualizar ni borrar recursos de la aplicación. Necesita:

- Acceso al backend S3 compartido: `s3:ListBucket` sin condición de prefijo sobre el bucket dedicado de state, necesario porque `HeadBucket` usa esa acción y no envía `s3:prefix`; un statement separado limita el listado de prefijos a los states. Esto permite enumerar las claves de ese bucket dedicado. `s3:GetObject` y `s3:PutObject` van sobre state; `s3:GetObject`, `s3:PutObject`, `s3:DeleteObject` sobre `<key>.tflock`. Aunque no modifica infraestructura, Terraform crea y elimina el lock durante el plan. HashiCorp documenta los permisos requeridos para [`use_lockfile`](https://developer.hashicorp.com/terraform/language/backend/s3#s3-state-storage).
- Para el bucket bootstrap actual, los prefijos exactos son `allectricity/staging/terraform.tfstate` y `allectricity/production/terraform.tfstate`, con sus respectivos `.tflock`. El rol de plan se comparte por variable de repositorio, por lo que requiere lectura/lock de ambos keys. También lee `GetBucketLocation`, `GetBucketPolicy` y `GetBucketTagging` del bucket state para refrescar metadata.
- Acciones de lectura/describe/list necesarias para refrescar los recursos declarados: actualmente VPC/EC2, Aurora/RDS, S3 y SQS. Limitar ARNs y condiciones donde AWS lo permita; EC2 `Describe` usa `Resource: "*"` condicionado a `aws:RequestedRegion`.

No llamar este rol literalmente “read-only state”: el acceso a infraestructura es de lectura, pero el lockfile S3 se escribe y elimina. La configuración backend usa `use_lockfile=true`.

### Rol de apply

El ARN se configura como variable `AWS_TERRAFORM_ROLE_ARN` dentro de cada GitHub Environment. Es recomendable crear un rol y una policy diferentes para staging y producción. Necesita el acceso S3 al state y lock de su propio environment y las acciones de creación/actualización/lectura requeridas por el Terraform actual: EC2/VPC, RDS/Aurora, S3 y SQS. Limitar acciones y recursos por servicio y entorno; no dar `AdministratorAccess`.

El Terraform actual todavía no declara funciones Lambda, repositorios ECR, roles de ejecución ni despliegue de imágenes. Por eso **no se agregan** permisos `lambda:*`, `ecr:*` ni `iam:PassRole` a apply. Cuando se añadan esos recursos, revisar el plan y la documentación del provider para delimitar:

- Operaciones Lambda de create/update/config/version/alias/event-source-mapping sobre los ARNs de funciones de ese entorno.
- `iam:PassRole` únicamente sobre los roles de ejecución Lambda concretos, con condición `iam:PassedToService=lambda.amazonaws.com`; si Terraform crea esos roles, los permisos IAM de creación/actualización deben limitarse a un path/nombre propio.
- Operaciones ECR para los repositorios concretos. La autorización de push de imágenes requiere además `ecr:GetAuthorizationToken` (acción que requiere `Resource: "*"`) y las operaciones de carga/lectura de capas limitadas a los repositorios.
- Separar el rol que Terraform usa para administrar recursos del rol de CI que compila/publica imágenes y actualiza versiones Lambda. El workflow actual solo aplica Terraform; todavía no existe pipeline AWS de build/push/deploy.

Los permisos se completarán después de definir esos módulos y workflows; no reutilizar automáticamente la policy de apply actual para despliegue de imágenes.

## 4. Variables de GitHub Actions

Crear los siguientes **Actions Variables**, no Secrets. No contienen credenciales:

| Scope | Nombre | Valor |
|---|---|---|
| Repository | `AWS_TF_STATE_BUCKET` | Nombre exacto del bucket de state creado por bootstrap |
| Repository | `AWS_REGION` | Región AWS, actualmente `us-east-1` |
| Repository | `AURORA_ENGINE_VERSION` | Versión Aurora PostgreSQL compatible con la región y configuración |
| Repository | `AWS_TERRAFORM_PLAN_ROLE_ARN` | ARN del rol de plan; trust a subjects inmutables de main y environments, con `ref=refs/heads/main` |
| Environment `staging` | `AWS_TERRAFORM_ROLE_ARN` | ARN del rol apply; trust al subject inmutable `repo:cdrojasm@52473654/allectricity.com@1467197076:environment:staging` |
| Environment `production` | `AWS_TERRAFORM_ROLE_ARN` | ARN del rol apply; trust al subject inmutable `repo:cdrojasm@52473654/allectricity.com@1467197076:environment:production` |

El job `plan` declara el environment dinámico seleccionado, así que recibe las variables `AWS_API_APP_SECRETS_ARN` y `AWS_API_LAMBDA_RUNTIME_POLICY_ARN` del environment correspondiente. El rol plan conserva un ARN de repository scope; el rol apply se resuelve desde el environment dinámico.

## 5. Puesta en marcha y verificación

1. Copiar `terraform.tfvars.example` a `terraform.tfvars`, confirmar el nombre elegido para el bucket state y región; revisar el plan del bootstrap para el provider OIDC y los tres roles. Una persona lo aplica con la federación humana aprobada. Esa sesión no se reutiliza en Actions.
2. Copiar los output ARNs del bootstrap como Actions Variables de repository/environment según la tabla. Configurar `staging` y `production` para permitir deployments desde `main`; añadir reviewers requeridos al environment `production`.
3. Desde `main`, ejecutar `aws-terraform-deploy` con `environment=staging` y `apply=false`. Confirmar que pasa la comprobación de configuración, asume el rol de plan y produce artifact `terraform-plan-staging-<run_id>`.
4. Revisar el summary y el artifact del plan. Solo después iniciar otro dispatch con `apply=true`; apply consume el plan del mismo run y el environment puede requerir aprobación antes de iniciar.
5. Repetir en production únicamente tras revisar staging y aprobar el deployment protegido.

El plan binario debe tratarse como sensible porque puede contener valores de configuración/state. El workflow conserva el artifact un día; mantener restringido el acceso a ejecuciones y artifacts del repositorio.

## Estado observado de la cuenta durante esta migración

La inspección del 10 de diciembre de 2026 confirmó que el bucket de state, el proveedor OIDC y los roles plan/apply existen. El trust del rol plan debe incluir los subjects de environment y limitar el claim `ref` a `main`, porque el job de plan necesita leer variables de ese environment. El state local del bootstrap importa los recursos existentes; administra cambios futuros desde esa configuración y revisa el plan antes de aplicarlo.
