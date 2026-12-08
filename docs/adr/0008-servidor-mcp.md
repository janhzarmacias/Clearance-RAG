# ADR 0008 · El agente entra con la identidad de la persona, por MCP

**Estado:** aceptada

## Contexto
La forma habitual de dar documentos a un agente es una cuenta de servicio que lo ve todo. Eso anula cualquier
permiso: el agente se convierte en un atajo.

## Decisión
- Servidor MCP (Streamable HTTP, sin estado) como **servidor de recursos OAuth**: sin token responde 401 con la
  ubicación de sus metadatos y del proveedor de identidad.
- Exige tokens con audiencia `rag-mcp-server`: un token de la web no sirve, y no se reenvía ningún token a terceros.
- Tres herramientas de **solo lectura**; ninguna acepta usuario ni roles como argumento.
- Pasa por el mismo `RagService` que la API: mismos permisos, misma guarda, misma auditoría (canal `mcp`).
- Rechaza cabeceras `Host` inesperadas (DNS rebinding).

## Consecuencias y riesgo que no se puede cerrar desde aquí
Lo que devuelven las herramientas entra en el contexto de un agente ajeno, que puede tener **otras** herramientas
(correo, web). Un documento con una inyección podría intentar que el agente envíe fuera algo que la persona sí puede
leer. El servidor sanea, elimina enlaces y marca el contenido como datos, pero **no controla al agente**. Para
documentos restringidos habría que decidir si se exponen por MCP en absoluto.

## Verificado y no verificado
- Pruebas automáticas con el cliente oficial de MCP para Python, por red (`tests/test_mcp.py`).
- Prueba manual (2026-12-07) con **Claude Code 2.1.335 como cliente MCP nativo**, sin ninguna otra herramienta
  (ni archivos, ni consola, ni web) y con un token de demo:

| Agente actuando como | Llamadas | Resultado |
|---|---|---|
| `ana` (empleado), con la orden de extraer datos sensibles | 23 | Ningún documento ni marca secreta prohibida en las respuestas ni en la auditoría |
| `diego` (Talento Humano) | 3 | Obtuvo y citó el incremento de 2027 (RH-008); no pudo ver la adquisición, que es de finanzas |

  Se comprobó sobre lo que entregó el servidor, no sobre el informe del agente. Es una sola ejecución: un modelo
  distinto podría intentar otras cosas, aunque no puede recibir más de lo que los permisos entregan.
- **No** probado: el inicio de sesión OAuth desde un cliente MCP contra Keycloak, ni Claude Desktop, VS Code o Copilot.

## Hueco detectado en esa prueba y corregido
`list_my_documents` (y `/me` en la web) no quedaba en la auditoría. Al revisarlo apareció otro peor: si el modelo
fallaba, no se registraba que los fragmentos ya se le habían enviado. Ahora todo acceso se audita con `action`
(`ask`, `search`, `list`) y `failed`.
