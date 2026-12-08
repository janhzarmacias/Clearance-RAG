# ADR 0004 · Recuperación híbrida ponderada

**Estado:** aceptada (peso revisado tras medir con un corpus público)

## Contexto
Los embeddings entienden paráfrasis pero pueden fallar con códigos, siglas y nombres propios.

## Decisión
Búsqueda vectorial (`multilingual-e5-small`) y de texto completo en español sin tildes, fusionadas por posición
(Reciprocal Rank Fusion, k = 60), con **peso 1 para la vectorial y 0,2 para las palabras clave**. Sin reordenador
(*cross-encoder*) por ahora.

## Cómo se eligió el peso
La primera versión usaba pesos iguales. Con 45 preguntas propias parecía razonable. El `dev` del corpus público
(1.585 preguntas con respuesta, escritas por terceros) mostró que **costaba 3,4 puntos de acierto@1**:

| Peso de palabras clave (dev) | Acierto@1 público | Acierto@5 público | Acierto@1 identificadores (15) |
|---|---|---|---|
| 0 (solo vectorial) | 78,7 % | 89,8 % | 93,3 % |
| **0,2** | 77,8 % | 89,7 % | **100 %** |
| 0,5 | 77,0 % | 89,8 % | 100 % |
| 1 (versión anterior) | 75,3 % | 89,9 % | 100 % |

0,2 es el menor peso probado que conserva la ventaja en identificadores.

## Comprobación en `test`
Con el peso ya fijado, se ejecutó una vez el `test` público (1.649 preguntas): híbrida 79,3 % de acierto@1 y 90,7 %
de acierto@5, frente a 78,7 % y 89,7 % de la vectorial sola. La ventaja es pequeña; lo importante es que la híbrida
dejó de costar y sigue cubriendo códigos y nombres.

## Salvedades
- El conjunto de identificadores es pequeño y se escribió para poner a prueba esta hipótesis.
- El peso se eligió con textos enciclopédicos; con documentos y consultas de una empresa real habría que repetirlo.

## Cuándo reconsiderar
Si hace falta subir el acierto@1, el siguiente paso es un reordenador, midiendo la latencia que añade.
