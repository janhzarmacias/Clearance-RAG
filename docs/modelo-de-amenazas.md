# Modelo de amenazas

**Activo principal:** el contenido de documentos confidenciales y restringidos, incluida su existencia.

**Atacante considerado:** una persona con cuenta válida que quiere leer lo que no le corresponde, y quien logra
colocar texto en un documento que otros consultarán.

| # | Amenaza | Control | Cómo se verifica | Riesgo residual |
|---|---|---|---|---|
| 1 | Recuperar documentos sin permiso | Filtro en la consulta **y** Row-Level Security | Matriz usuario × pregunta con un modelo comprometido; apagado de cada capa por separado | Error al asignar permisos en el origen |
| 2 | Suplantar identidad | OIDC: firma, emisor, audiencia y vigencia; algoritmo fijado; el cuerpo no admite identidad | Tokens falsos, vencidos, `alg: none`, carga sustituida, audiencia ajena (también contra Keycloak) | Robo de un token vigente; el modo demo no autentica |
| 3 | Escalar privilegios en la base | Rol `rag_app` sin escritura, sin DDL, sin `BYPASSRLS`; la API no arranca con un rol privilegiado | 10 sentencias de escalada que deben fallar | Ver amenaza 7 |
| 4 | Identidad que se filtra entre peticiones | Roles fijados solo para la transacción | Reutilización del pool | — |
| 5 | Inyección de prompt en un documento | Saneado al indexar, delimitado y escapado en el prompt, sin herramientas, y sobre todo: el contexto ya está filtrado | Inyecciones plantadas + modelo que obedece | Una inyección no detectada puede **falsear** una respuesta, aunque no ampliar el acceso |
| 6 | Exfiltrar por enlaces o imágenes | La guarda elimina todo enlace de la respuesta; CSP en la interfaz | Pruebas de la guarda | Texto que pida al usuario visitar un sitio sin usar un enlace |
| 7 | Inyección SQL en la API | Todas las consultas parametrizadas; nombres de rol validados | Preguntas con carga SQL; roles malformados | **Quien ejecute SQL arbitrario como `rag_app` puede declararse cualquier rol.** RLS protege contra consultas mal escritas, no contra un atacante que ya controla la conexión |
| 8 | Descubrir que un documento existe | Misma respuesta para "sin permiso" y "no existe"; `/me` solo lista lo legible | Comparación de ambas respuestas | Canales laterales de tiempo (incluida la caché) no medidos |
| 9 | Alucinación | Cita obligatoria y verificada; salida estructurada; rechazo del modelo = "no sé" | Métricas de fidelidad y abstención | Una cita válida no garantiza que la frase se deduzca de ella |
| 10 | Datos que salen hacia terceros | Embeddings locales y telemetría de ONNX Runtime desactivada (viene activada por defecto); por defecto no se llama a ningún modelo externo | Sin prueba automática | Con un LLM externo, los fragmentos permitidos viajan al proveedor: decidir región, retención y contrato. Nada impone la ausencia de salida: en producción, bloquearla en la red |
| 11 | Acceso que sobrevive a una revocación o un borrado | Sincronización con borrado y propagación de permisos; caché por roles y versión; revocación de tokens | `tests/test_lifecycle.py`, incluido el control negativo de la caché ingenua | Tras un cambio de grupo sin revocación explícita, el token vigente dura hasta 5 minutos |
| 12 | Un agente usa más permisos que la persona | MCP con el token de la persona y audiencia propia; herramientas de solo lectura | `tests/test_mcp.py` | **El agente puede tener otras herramientas** y ser inducido a sacar contenido permitido ([ADR 0008](adr/0008-servidor-mcp.md)) |
| 13 | Datos personales en la telemetría | Trazas y métricas sin preguntas, contenido ni nombres | Prueba sobre `/metrics` | `/metrics` no está autenticado: exponerlo solo a la red de monitorización |
| 14 | Abuso de coste o disponibilidad | Longitud máxima de pregunta | — | **No hay límite de peticiones** |
| 15 | Manipular la auditoría | La API solo puede insertar | Intento de lectura falla | La API podría insertar registros falsos; en producción, enviar a un almacén inmutable |

## Qué endurecer antes de producción

1. Para la amenaza 7: que la base valide por sí misma la identidad (autenticación por usuario en PostgreSQL o un
   contexto firmado que una función verifique).
2. Límite de peticiones, cuotas por usuario y alertas sobre patrones de sondeo en la auditoría.
3. Secretos en un gestor, TLS en todos los saltos y cifrado en reposo. Keycloak en modo producción y sin los
   clientes de prueba con flujo de contraseña.
4. Conectar la revocación a los eventos de baja del directorio y sincronizar permisos desde el sistema de origen,
   midiendo cuánto tarda en llegar.
