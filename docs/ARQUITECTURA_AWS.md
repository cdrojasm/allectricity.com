# Mapa de infraestructura AWS

Este mapa resume el stack de `infra/aws/terraform` y el estado de staging observado el 14 de diciembre de 2026. Sirve como vista del sistema; Terraform sigue siendo la fuente de verdad para los recursos administrados como código.

## Estado actual y destino

```mermaid
flowchart LR
  user[Usuario]
  gh[GitHub Actions\nOIDC temporal]
  roles[IAM roles\nplan / apply / publicar imagen]
  state[(S3\nTerraform state)]
  ecr[ECR\nimagen API inmutable]

  subgraph outside[Servicios que siguen fuera de AWS]
    dns[Namecheap\nDNS autoritativo]
    railway[Railway\nfrontend y producción actual]
    google[Google Workspace\ncorreo entrante]
    resend[Resend\ncorreo transaccional actual]
  end

  subgraph aws[Cuenta AWS · us-east-1]
    subgraph web[Frontend y DNS · pendiente]
      cf[CloudFront\npendiente de aplicar]
      webbucket[(S3 privado\nassets frontend · pendiente)]
      cf --> webbucket
    end

    subgraph api[API · staging desplegado]
      apigw[API Gateway HTTP API]
      lambda[Lambda API\nimagen desde ECR]
      apigw --> lambda
    end

    subgraph data[Datos y trabajos · recursos desplegados]
      aurora[(Aurora PostgreSQL Serverless v2\nRDS Data API)]
      s3[(S3 privado\nquarantine · documents · designs\ntemplates · prompts · traces)]
      sqs[SQS\n9 colas + 9 DLQ]
      workers[Lambda worker del agente\nstaging activa; otros workers pendientes]
      textract[Textract OCR\npendiente]
      av[Escaneo antivirus\npendiente]
      ses[Amazon SES\npendiente · SCP lo bloquea]
      lambda -->|SQL / conocimiento relacional| aurora
      lambda -->|lectura y escritura de objetos| s3
      lambda -->|tareas asíncronas| sqs
      sqs -->|cola agent| workers
      sqs -. otras colas por conectar .-> workers
      workers -. extracción .-> textract
      s3 -. flujo de cuarentena .-> av
      workers -. correo al migrar el mailer .-> ses
    end

    logs[CloudWatch Logs\nretención configurada]
    apigw --> logs
    lambda --> logs
  end

  user -->|HTTPS · app allectricity.com hoy| railway
  user -->|HTTPS · endpoint staging execute-api| apigw
  user -. futuro HTTPS .-> cf
  cf -. "`/api/*` sin caché" .-> apigw
  dns -->|CNAME app hoy| railway
  dns -. cambiar solo en cutover .-> cf
  user -. futuro dominio API .-> apigw
  dns -->|MX actual| google
  railway -. envío actual .-> resend
  gh --> roles
  roles --> state
  gh -->|build y push SHA| ecr
  ecr -->|pull de imagen| lambda
```

Las líneas discontinuas señalan piezas o conexiones que todavía no forman parte del despliegue funcional. En particular, que una cola exista no significa que su worker consumidor ya esté conectado.

## Inventario resumido

| Componente | Estado | Nota |
|---|---|---|
| GitHub Actions + OIDC | Desplegado/configurado | Roles temporales para plan, apply y publicación separada de imágenes de API y worker. |
| Bucket S3 de Terraform | Desplegado | Estado remoto y lock de Terraform. |
| ECR + imagen de API | Desplegado | Tag inmutable por SHA de Git. |
| ECR + Lambda worker agente | Desplegado y administrado por Terraform en staging | `allectricity-staging-agent-worker`; consume la cola `agent` con lotes de 1 y concurrencia máxima 2. El plan completo no muestra deriva. |
| API Gateway HTTP API + Lambda | Desplegado en staging | API validada; preflight CORS devuelve 204 y configuración pública responde 200. |
| Aurora PostgreSQL Serverless v2 | Desplegado en staging | La API usa RDS Data API; Aurora puede despertar si está auto-pausada. |
| Buckets S3 de aplicación | Desplegados en staging | Incluye bucket de cuarentena con CORS para `https://app.allectricity.com`. |
| Colas SQS y DLQ | Desplegadas en staging | La cola `agent` ya tiene consumidor Lambda; las otras colas siguen pendientes de sus workers. |
| Frontend S3 + CloudFront | Implementado en Terraform; pendiente de aplicar | La rama de migración agrega S3 privado, distribución CloudFront, rutas SPA, proxy `/api/*` sin caché y access logs con retención de 30 días. No cambia DNS. |
| Dominio y TLS | Sigue en Namecheap/Railway | `app.allectricity.com` resuelve a Railway; `api.allectricity.com` no tiene CNAME. La cuenta AWS no tiene zonas Route 53 ni distribuciones CloudFront. Podemos conservar Namecheap y cambiar registros puntualmente durante un cutover revisado. |
| Correo | Google Workspace + Resend actuales | El MX observado es Google (`smtp.google.com`), SPF incluye Google y DMARC está en `p=none`. Preservar MX para no afectar buzones. La app tiene mailer SES v2, pero SES está bloqueado por SCP: se negó `ses:GetAccount`. |
| Textract + antivirus | Pendiente | Recursos/flujo serverless y permisos aún no incluidos en este Terraform. |

## Próximos pasos para dominio y correo

1. Revisar y aplicar el plan de staging para crear S3 + CloudFront. Publicar el frontend detrás de la distribución y validar el proxy `/api/*`; mantener el endpoint actual disponible durante la validación. Las cargas directas a S3 permiten el origen `https://*.cloudfront.net` por CORS, y los objetos siguen privados con URLs prefirmadas.
2. Definir los nombres de host de staging y producción. Crear certificados ACM y registros DNS de staging en Namecheap; no cambiar todavía los registros públicos de producción. No hace falta transferir el registrador ni crear una zona Route 53.
3. Permitir el servicio SES en el SCP regional y añadir permisos IAM estrechos a los roles de plan, apply y envío. Después configurar SES con identidad del dominio y DKIM/SPF/DMARC; solicitar salida del sandbox antes de enviar a usuarios reales. Mantener intactos los MX de Google Workspace. El DNS público consultado muestra Google como MX, `include:_spf.google.com` y DMARC `p=none`; añadir la autenticación de SES sin reemplazar los registros SPF/DMARC existentes.
4. Añadir al Terraform la identidad SES y el permiso de envío mínimo para el worker de correo; probar invitaciones/restablecimiento y notificaciones en staging.
5. Completar los workers/flujo OCR y antivirus, y probar los flujos principales de extremo a extremo.
6. Hacer el cutover de producción con ventana, verificación DNS y rollback. Desactivar Railway solo después de confirmar frontend, API, datos, cargas, correo y pagos en AWS.

### Orden de habilitación del frontend en staging

1. Fusionar el PR de hosting cuando sus validaciones terminen.
2. Desde `infra/aws/terraform/bootstrap`, usar el state local ya existente; ejecutar `terraform init` y `terraform plan`, revisar que no proponga recrear el bucket de state, OIDC provider o roles existentes, y solo entonces aplicar. El bootstrap actualiza las políticas Terraform y crea los roles de publicación de frontend y worker. Si el state no contiene esos recursos, seguir primero las instrucciones de importación de `infra/aws/terraform/bootstrap/README.md`. No versionar `terraform.tfstate` ni sus backups.
3. Copiar el output `github_frontend_publisher_role_arns.staging` a la variable `AWS_FRONTEND_PUBLISH_ROLE_ARN` del entorno GitHub `staging`.
4. Ejecutar `aws-terraform-deploy` para `staging` con `api_lambda_enabled=true` y `frontend_enabled=true`, revisando el plan antes de confirmar `apply`. Reutilizar el tag SHA de la imagen API actualmente desplegada y sus variables ya configuradas.
5. Copiar los outputs `frontend_distribution_id` y `frontend_bucket_name` del apply. Añadir el ID como `AWS_FRONTEND_DISTRIBUTION_ID` en el entorno GitHub `staging`.
6. Ejecutar manualmente `aws-frontend-deploy` para `staging`; el workflow compila, publica a S3 e invalida solo `/index.html`.
7. Probar el URL `frontend_url`: app, landing, páginas de ayuda, login Google, llamadas `/api/*` y carga de archivo (S3 CORS). Todavía no cambia ningún registro de Namecheap.

## Vista automática

Para mantener esta vista junto al código se puede abrir el Mermaid de arriba desde GitHub o el IDE. La opción de terceros que más se parece a un mapa descubierto del entorno es Cloudcraft; requiere conectar permisos de lectura a la cuenta y revisar su plan. AWS Infrastructure Composer dibuja templates CloudFormation/SAM, pero este proyecto se administra con Terraform y Composer no importa directamente este stack de Terraform.
