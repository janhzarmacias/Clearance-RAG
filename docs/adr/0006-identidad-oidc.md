# ADR 0006 · La identidad pertenece al proveedor; los permisos salen de los grupos del token

**Estado:** aceptada (sustituye la tabla `users` de la primera versión)

## Contexto
La primera versión guardaba usuarios y roles en la propia base. En una empresa eso significa una segunda lista de
personas que se desactualiza: quien cambia de área en el directorio conservaría su acceso en el RAG.

## Decisión
- La API valida un token OIDC (firma RS256 vía JWKS, emisor, audiencia y vigencia). Keycloak en este repo.
- `data/policy.yaml` traduce **grupos** a roles. Un grupo desconocido no concede nada.
- La base recibe los roles del token ya verificado, solo durante la transacción, y no guarda personas.
- El modo `demo` es un emisor local que firma tokens con la misma forma: hay **una sola** ruta de autorización.
- La API web y el servidor MCP exigen **audiencias distintas**.
- Tabla `token_revocations`: `rag-acl revoke <usuario>` invalida al instante lo ya emitido.

## Consecuencias
- Se pierde una propiedad de la versión anterior: ya no es la base quien resuelve los roles. La API es el punto que
  decide la identidad. (La protección anterior era limitada: quien pudiera ejecutar SQL podía declararse otra
  persona.)
- **Ventana de obsolescencia:** tras un cambio de grupo, el token ya emitido conserva los grupos viejos hasta
  vencer (5 minutos en el realm). Medido en `tests/test_oidc.py`. La revocación explícita la cierra, pero alguien
  tiene que invocarla: en producción, conectarla a los eventos de baja del directorio.
- Si el proveedor de identidad no responde, no se pueden validar firmas nuevas: se rechaza (fail closed).

## Si el proveedor es Microsoft Entra ID (no probado aquí)
- El claim `groups` trae identificadores de objeto, no rutas: `group_roles` debe usar esos identificadores, o mejor
  [roles de aplicación](https://learn.microsoft.com/entra/identity-platform/howto-add-app-roles-in-apps).
- Con más de 200 grupos Entra
  [no emite el claim](https://learn.microsoft.com/entra/identity-platform/access-token-claims-reference#payload-claims).
  Aquí eso significa "sin acceso", no "acceso total", pero habría que consultar Microsoft Graph o usar roles de
  aplicación.
