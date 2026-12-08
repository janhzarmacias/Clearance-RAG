# ADR 0010 · Medir con un juez y dar más fragmentos al LLM

**Estado:** aceptada, con una mejora pequeña y no concluyente

## Contexto
La métrica de texto literal puntuaba como error las respuestas correctas redactadas con otras palabras. Sin una regla
fiable no se puede saber si un cambio mejora.

## Juez
Un modelo más capaz (Sonnet) puntúa si la respuesta dice lo mismo que la referencia y si se apoya en lo citado.
Antes de usarlo se examinó con 60 casos: coincide con una revisión manual previa (20/20), rechaza una referencia que
no corresponde (20/20) y detecta una frase inventada (20/20). La revisión manual la hizo otro modelo Claude, no una
persona, y el juez y el generador son de la misma familia: es la salvedad principal.

## Qué se probó en la búsqueda (solo `dev` público, 200 preguntas)

| Variante | El texto con la respuesta llega al modelo | Coste |
|---|---|---|
| 5 fragmentos (anterior) | 85,0 % | — |
| **10 fragmentos** | **89,5 %** | Unas dos veces más texto al modelo |
| Reordenador `mmarco-mMiniLMv2` (15 → 5) | 87,5 % | Más de un segundo por pregunta y otro modelo en memoria |

Se descarta el reordenador.

## Confirmación (una vez, 150 preguntas que no se habían usado)

| Haiku como generador | 5 fragmentos | 10 fragmentos |
|---|---|---|
| El texto llega al modelo | 79 / 100 | 84 / 100 |
| Respuesta correcta | 73 / 100 | 76 / 100 |
| "No sé" habiendo respuesta | 20 / 100 | 16 / 100 |
| "No sé" correcto (sin permiso o sin respuesta) | 44 / 50 | 45 / 50 |
| Respuestas apoyadas en lo citado | 81 / 86 | 86 / 89 |

Pareando por pregunta, 4 mejoran y 1 empeora (McNemar exacto, p = 0,38): **la diferencia en respuestas no es
estadísticamente concluyente**. Se adopta porque la ganancia en la búsqueda aparece en los dos conjuntos y no empeora
la abstención.

## Lo que dice de verdad
- Con preguntas nuevas el sistema acierta unas **3 de cada 4**, no las 44 de 50 de la muestra anterior.
- Cuando el texto llega, Haiku acierta alrededor de 9 de cada 10. **El límite está en la búsqueda.**
- Siguiente palanca: un modelo de embeddings mayor o fragmentación distinta; ambos exigen reindexar y más memoria.
