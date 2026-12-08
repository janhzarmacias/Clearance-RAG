# ADR 0005 · Generador intercambiable y "no sé" verificable

**Estado:** aceptada

## Contexto
El proyecto debe correr sin claves, no depender de un proveedor y preferir "no sé" antes que inventar.

## Decisión
- Un contrato mínimo (`generate(pregunta, fragmentos) → {sufficient, answer, citations}`) con tres adaptadores:
  extractivo (por defecto), Claude, y Azure OpenAI / compatibles con OpenAI.
- Los LLM usan salida estructurada. Un rechazo, una salida cortada o un JSON inválido cuentan como "no sé".
- La guarda exige al menos una cita a un fragmento realmente entregado.
- El modo extractivo se abstiene si `0,5 · similitud + 0,5 · cobertura de términos < 0,62`.

## Calibración
El umbral sale de `python -m rag_acl.evaluation --calibrate`, que usa **solo** las preguntas `dev`
(exactitud balanceada 96,4 %). Las cifras publicadas se miden con `test`.

## ¿Se transfiere el umbral a otro corpus?
No del todo. En la prueba ciega con el corpus público:

| `test` público | Umbral interno (0,62) | Recalibrado con `dev` público (0,67) |
|---|---|---|
| Respuesta correcta | 65,9 % | 60,2 % |
| "No sé" incorrecto | 10,2 % | 21,1 % |
| "No sé" correcto (sin permiso / no existe) | 59,2 % / 60,5 % | 78,6 % / 78,5 % |

Subir el umbral compra abstenciones correctas al precio de responder menos. **Un umbral es una decisión de producto
y hay que recalibrarlo por corpus.**

## Con un LLM (Haiku, muestra)
En 200 preguntas, a través de Claude Code, el "no sé" correcto del corpus público pasó de 66 % a 94 % (sin permiso)
y de 60 % a 92 % (sin respuesta), con 6 % de "no sé" incorrectos y ninguna fuga. Detalle y salvedades en el
[README](../../README.md#con-un-llm-como-generador-muestra-de-200-preguntas). Confirma que la abstención no se
resuelve con un umbral de similitud, y que las métricas de texto literal no sirven para puntuar a un LLM.

## Consecuencias
- El modo extractivo es una línea base, no un asistente: copia un fragmento y no razona. Un umbral no distingue
  "habla de un tema parecido" de "responde la pregunta". Con textos reales contesta algo irrelevante (pero
  permitido) en una de cada cinco a dos de cada cinco preguntas que debían terminar en "no sé". Es el hueco que
  cierra en gran parte un LLM (sección anterior).
- Su fidelidad del 100 % es trivial por construcción (copia la fuente). La métrica cobra sentido con un LLM.
- La fidelidad léxica detecta cifras y términos que no están en la fuente, pero no negaciones ni inversiones de
  sentido. Un juez LLM sería el siguiente paso.
