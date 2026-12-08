# ADR 0009 · Capacidad medida y observabilidad sin datos personales

**Estado:** aceptada, con el cuello de botella principal **sin resolver**

## Observabilidad
- Trazas OpenTelemetry (Jaeger en local) con una etapa por paso, y métricas Prometheus.
- Ni trazas ni métricas llevan preguntas, contenido o nombres: el detalle por persona vive solo en `audit_log`.
- El coste se calcula con el uso que reporta el proveedor y una tabla de precios configurable. Con el generador
  extractivo es cero: **no hay cifra de coste medida con un LLM**.

## Capacidad
Medido con `rag_acl.loadtest` (400 peticiones por nivel, una máquina de 8 CPU que comparte API, base y generador de
carga). Las cifras están en el [README](../../README.md#bajo-carga).

| Hipótesis | Experimento | Resultado |
|---|---|---|
| Faltan conexiones (pool de 8) | Pool de 32 | **Descartada**: 64 → 60 peticiones/s con 32 concurrentes; el p99 empeoró |
| El embedding se disputa la CPU | 1 y 2 hilos de inferencia | **Parcial**: con 8 concurrentes el p95 baja de 214 a 171 ms; el techo no cambia. Se adoptan 2 hilos |
| Un solo proceso de Python limita | Varios procesos de la API | **No medida**: no había memoria libre para cargar otra copia del modelo |

## Lectura
- El techo ronda las 60 peticiones/s sin caché y 90 con caché caliente en esta máquina.
- Las etapas de SQL y auditoría crecen con la concurrencia mientras la generación no se mueve. Esos tiempos incluyen
  esperar turno para ejecutar, así que no demuestran que PostgreSQL sea lento.
- Un acierto de caché sigue haciendo tres viajes a la base (revocación, versión del índice y auditoría): es el
  precio de que revocar surta efecto al instante.
- Cada cifra viene de una sola ejecución en un portátil con poca memoria libre: sirven para comparar, no como
  capacidad garantizada.

## Siguiente paso
Repetir en una máquina dedicada con varios procesos y réplicas; si la auditoría pesa, escribirla de forma asíncrona
con una cola, sin perder registros. Con un LLM real la latencia la dominará el modelo y esta capa dejará de ser
lo que importa.
