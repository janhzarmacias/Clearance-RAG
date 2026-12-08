Máquina de la medición: 8 CPU, un solo proceso de la API, generador extractivo (no incluye la latencia de un LLM).

| Escenario | Concurrencia | Peticiones/s | p50 | p95 | p99 | Errores |
|---|---|---|---|---|---|---|
| sin-cache | 1 | 37.9 | 25 ms | 32 ms | 43 ms | 0 |
| sin-cache | 8 | 58.8 | 134 ms | 171 ms | 198 ms | 0 |
| sin-cache | 32 | 58.0 | 548 ms | 621 ms | 665 ms | 0 |
| sin-cache-todos-los-nucleos | 1 | 38.1 | 24 ms | 40 ms | 68 ms | 0 |
| sin-cache-todos-los-nucleos | 8 | 56.7 | 136 ms | 214 ms | 253 ms | 0 |
| sin-cache-todos-los-nucleos | 32 | 64.0 | 487 ms | 655 ms | 705 ms | 0 |
| con-cache | 1 | 85.8 | 11 ms | 15 ms | 30 ms | 0 |
| con-cache | 8 | 93.9 | 82 ms | 110 ms | 154 ms | 0 |
| con-cache | 32 | 90.8 | 351 ms | 393 ms | 463 ms | 0 |

Tiempo medio por etapa sin caché, configuración por defecto (ms), para ver dónde se va:

| Concurrencia | Embedding | SQL | Generar | Guarda | Auditoría |
|---|---|---|---|---|---|
| 1 | 9.8 | 5.3 | 0.4 | 0.0 | 3.1 |
| 8 | 18.1 | 41.3 | 0.4 | 0.0 | 31.7 |
| 32 | 23.4 | 170.7 | 0.4 | 0.0 | 160.6 |
