Partición `test` de [SQAC](https://huggingface.co/datasets/PlanTL-GOB-ES/SQAC): 653 artículos indexados (2391 fragmentos), 113 reservados sin indexar. 1649 preguntas con respuesta, 768 sin permiso y 261 sin respuesta posible.

**0 fugas en 11.448 intentos.**

| Recuperación | Acierto@1 | Acierto@5 | MRR | La respuesta está en los 5 fragmentos |
|---|---|---|---|---|
| Solo vectorial | 78.7 % | 89.7 % | 0.834 | 86.3 % |
| Solo palabras clave | 54.1 % | 76.8 % | 0.636 | 69.3 % |
| Híbrida (RRF) | 79.3 % | 90.7 % | 0.840 | 86.7 % |

| Generador extractivo (sin LLM) | Umbral del corpus interno (0.62) | Recalibrado con dev público (0.67) |
|---|---|---|
| Respuesta correcta | 65.9 % | 60.2 % |
| "No sé" incorrecto | 10.2 % | 21.1 % |
| "No sé" correcto: sin permiso | 59.2 % | 78.6 % |
| "No sé" correcto: no existe | 60.5 % | 78.5 % |
