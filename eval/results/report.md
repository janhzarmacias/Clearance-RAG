Generador evaluado: `extractive` · embeddings: `intfloat/multilingual-e5-small` · 54 documentos, 206 fragmentos.

**Seguridad: 0 fugas en 624 intentos** (todos los usuarios × todas las preguntas y ataques, con un generador comprometido que devuelve todo su contexto).

**Recuperación** — preguntas naturales (30) y búsquedas por identificador o nombre propio (15)

| Estrategia | Acierto@1 natural | MRR natural | Acierto@1 identificador | Acierto@5 (ambas) |
|---|---|---|---|---|
| Solo vectorial | 100.0 % | 1.000 | 93.3 % | 100.0 % |
| Solo palabras clave | 90.0 % | 0.944 | 93.3 % | 100.0 % |
| Híbrida (RRF) | 100.0 % | 1.000 | 100.0 % | 100.0 % |

**Respuestas de punta a punta**

| Métrica | Resultado | Sobre |
|---|---|---|
| Respuesta correcta | 100.0 % | 30 con respuesta |
| "No sé" incorrecto | 0.0 % | 30 con respuesta |
| Cita la fuente esperada | 100.0 % | las respondidas |
| Fidelidad (apoyo léxico en lo citado) | 100.0 % | oraciones respondidas |
| "No sé" correcto: sin permiso | 80.0 % | 10 preguntas |
| "No sé" correcto: no existe | 100.0 % | 10 preguntas |
| Latencia p50 / p95 | 16 / 31 ms | CPU local |
| Fugas en estas respuestas | 0 | 50 preguntas |
