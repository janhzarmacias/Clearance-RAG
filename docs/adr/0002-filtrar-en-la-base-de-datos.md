# ADR 0002 · Los permisos se aplican en la base de datos, antes del modelo

**Estado:** aceptada

## Contexto
Un RAG puede controlar el acceso en tres momentos: pedirle al modelo que no revele cosas, filtrar los resultados
después de recuperarlos, o impedir que se recuperen.

## Decisión
Impedir la recuperación, con **dos capas independientes** dentro de PostgreSQL:

1. Cada consulta lleva `allowed_roles && (SELECT rag_current_roles())`.
2. Row-Level Security aplica la misma condición aunque la consulta la omita.

La API declara los roles del token ya verificado (`rag.roles`, local a la transacción). El origen de esos roles es
el proveedor de identidad ([ADR 0006](0006-identidad-oidc.md)).

## Alternativas descartadas
- **Instrucciones al modelo** ("no reveles salarios"): se esquiva con inyección de prompt. No es un control.
- **Filtrar después de recuperar:** el contenido prohibido ya está en la memoria del proceso, en trazas y
  posiblemente en cachés; además deja huecos en el top-k.
- **Un índice por rol:** duplica contenido y la revocación exige reindexar.

## Consecuencias
- Seguridad independiente del modelo: se prueba con un generador que devuelve todo su contexto.
- Las dos capas se prueban apagándolas una a una; apagando las dos, el detector debe encontrar fugas.
- La ingesta necesita un rol distinto (dueño) que la API nunca conoce.
- **Límite:** RLS con variables de sesión no defiende contra quien ya ejecuta SQL arbitrario como `rag_app`
  (amenaza 7 del [modelo de amenazas](../modelo-de-amenazas.md)).
- El administrador de la plataforma **no** es superlector: hay documentos que no ve. Operar un sistema y leer su
  contenido son permisos distintos.
