# Presupuesto proyectado — pachito en AWS

**Versión:** 7 dic 2026 · **Moneda:** USD · **Región de referencia:** us-east-1 (N. Virginia)

## Resumen

Con la arquitectura acordada y **sin usuarios ni trabajos**, presupuestaría **US$2–8/mes**, más el registro anual del dominio e impuestos. Con uso bajo, reservaría **US$5–25/mes**, antes del consumo variable de OCR, escaneo de malware y transferencia. Son rangos de planeación, no cotización garantizada.

La decisión que hace posible ese costo es aceptar el despertar de la base: **Aurora Serverless v2 se pausa a 0 ACU** y vuelve cuando recibe conexión. AWS indica que el tiempo típico para reanudarla es alrededor de 15 segundos; tras más de 24 horas puede tardar más. La API Lambda también irá bajo demanda, sin Provisioned Concurrency, por lo que puede sumar un cold start propio. El primer acceso podría superar esos 15 segundos en conjunto. [Auto-pausa de Aurora](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html), [precios de Lambda](https://aws.amazon.com/lambda/pricing/)

## Qué medimos en el sistema actual

En Railway, el ciclo 10 nov–10 dic llevaba **US$26.89** al 7 de diciembre, equivalente a aproximadamente **US$29.90** si se extrapola linealmente el gasto acumulado. Los datos persistentes medidos fueron PostgreSQL **232 MB** y MinIO **653 MB**; Neo4j ocupa **93 MB**. Los servicios con mayor gasto son ClamAV, Neo4j y Phoenix, que juntos suman el 56% del costo acumulado del proyecto.

No obtuvimos de Railway cantidad mensual de páginas, trabajos ni peticiones HTTP aprovechable para el cálculo. Los escenarios de uso bajo de abajo son supuestos explícitos que debemos reemplazar con métricas de producción después del piloto.

## Escenarios mensuales

| Escenario | Supuestos | Rango mensual |
|---|---|---:|
| **Reposo** | 0 usuarios y 0 trabajos; Aurora pausada; Lambda/API/SQS sin invocaciones; 0.65 GB en S3; trazas archivadas en S3; sin Phoenix, Neo4j, NAT Gateway ni alta disponibilidad multi-AZ adicional. | **US$2–8** |
| **Uso bajo** | Hasta 50,000 llamadas API; 500 páginas de OCR de texto simple con Textract; 200 archivos / hasta 20 GB escaneados; 1,000 trabajos de cálculo cortos; almacenamiento de objetos menor a 5 GB y tráfico web bajo. | **US$5–25** |
| **Uso bajo con documentos intensivos** | Igual que arriba, pero 10,000 páginas de OCR simple y 100 GB de objetos escaneados con GuardDuty. | **US$25–50** |

El OCR básico de Textract tiene un ejemplo oficial de **US$0.0015 por página** en us-west-2: 500 páginas serían cerca de **US$0.75** y 10,000 páginas cerca de **US$15**, antes de funciones de tablas/formularios, que cuestan más. [Precios de Textract](https://aws.amazon.com/textract/pricing/)

GuardDuty Malware Protection for S3 cobra por GB escaneado y objetos evaluados. Su ejemplo oficial usa **US$0.09/GB** y **US$0.215 por 1,000 objetos**; 100 GB y 200 objetos serían aproximadamente **US$9.04** antes de aplicar la franquicia mensual de 1 GB y 1,000 solicitudes. [Precios de GuardDuty para S3](https://aws.amazon.com/guardduty/pricing/)

## Componentes y tratamiento del costo

| Componente propuesto | En reposo | Supuesto / nota |
|---|---:|---|
| S3 (documentos actuales, unos 0.65 GB) | centavos | Sin replicación entre regiones; cobran almacenamiento, operaciones y recuperación. [S3](https://aws.amazon.com/s3/pricing/) |
| CloudFront + frontend estático | US$0–pocos dólares | Tráfico bajo; depende de solicitudes y transferencia. |
| API Gateway HTTP API + Lambda | casi US$0 | Sin Provisioned Concurrency; API Gateway no tiene cargo mínimo y cobra por llamadas. [API Gateway](https://aws.amazon.com/api-gateway/pricing/) |
| SQS + EventBridge | casi US$0 | Sin mensajes/eventos, costo variable nulo o mínimo. |
| Aurora PostgreSQL Serverless v2 | US$0 de cómputo mientras esté pausada | Se conserva cobro de almacenamiento, I/O, respaldo adicional y componentes del clúster. Conectores y tareas periódicas deben evitar mantener conexiones abiertas. [Aurora](https://aws.amazon.com/rds/aurora/pricing/) |
| Textract + GuardDuty Malware Protection for S3 | US$0 sin archivos nuevos que procesar | Costos variables por páginas, GB y objetos; no se ejecutan en el escenario de reposo. |
| S3 + Athena para trazas; Phoenix apagado | centavos o pocos dólares | Athena cobra por datos consultados; particionar y filtrar por trace ID evita escanear todo el archivo. |
| CloudWatch Logs, ECR, Parameter Store, DNS | US$1–5 aprox. | Depende de retención, tamaño de imágenes y si se crea una zona DNS nueva. Route 53 cobra US$0.50/mes por zona alojada; dominio anual excluido. [Route 53](https://aws.amazon.com/route53/pricing/) |
| PostHog Cloud | US$0 bajo el plan/límites gratuitos | Servicio externo; el plan y consumo deben verificarse al integrarlo. |

## Lo que no incluye

- El costo anual de renovar `allectricity.com`, impuestos y conversión de moneda.
- Cargas de desarrollo/staging encendidas continuamente. El staging debe tener límites y apagado automático.
- Alta disponibilidad con una segunda instancia de base de datos, NAT Gateway, WAF avanzado, soporte pagado o transferencia alta.
- Uso de modelos LLM/OpenRouter: es un costo independiente que ya existe hoy.
- Textract con análisis de tablas, formularios, consultas o funciones especializadas; estas pueden multiplicar el costo por página.
- Crecimiento de almacenamiento, descargas grandes o políticas de respaldos que superen la retención incluida.

## Perfil de latencia elegido

Decisión actual: **scale-to-zero** para minimizar gasto en reposo y aceptar el despertar de la base de hasta aproximadamente 15 segundos en el caso típico. No se provisiona capacidad caliente para Lambda ni para Aurora. Agregaremos reintentos de conexión, límites de espera adecuados y un estado de carga visible en la interfaz. Si las métricas reales muestran que el despertar es demasiado molesto, se puede presupuestar un perfil warm; ese costo no forma parte de los rangos anteriores.

## Próxima validación

Antes del corte de producción, cargar las cantidades reales de región, almacenamiento, requests, páginas, GB/objetos escaneados, logs, retención y transferencias en AWS Pricing Calculator y activar AWS Budgets. Comparar la factura de las primeras cuatro semanas con estos escenarios.
