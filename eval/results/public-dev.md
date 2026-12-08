Partición `dev` de [SQAC](https://huggingface.co/datasets/PlanTL-GOB-ES/SQAC): 653 artículos indexados (2391 fragmentos), 113 reservados sin indexar. 1585 preguntas con respuesta, 795 sin permiso y 279 sin respuesta posible.

**0 fugas en 11.166 intentos.**

| Recuperación | Acierto@1 | Acierto@5 | MRR | La respuesta está en los 5 fragmentos |
|---|---|---|---|---|
| Solo vectorial | 78.7 % | 89.8 % | 0.833 | 85.9 % |
| Solo palabras clave | 53.4 % | 75.5 % | 0.624 | 68.6 % |
| Híbrida (RRF) | 75.3 % | 89.9 % | 0.813 | 84.7 % |

| Generador extractivo (sin LLM) | Umbral del corpus interno (0.62) | Recalibrado con dev público (0.67) |
|---|---|---|
| Respuesta correcta | 60.8 % | 55.4 % |
| "No sé" incorrecto | 9.7 % | 21.9 % |
| "No sé" correcto: sin permiso | 56.9 % | 77.6 % |
| "No sé" correcto: no existe | 53.4 % | 75.3 % |
