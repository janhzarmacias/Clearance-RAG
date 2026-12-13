# Conectar un agente por MCP

El servidor escucha en `http://localhost:8001/mcp` (`docker compose up -d --wait` lo levanta).

> Probado con Claude Code como cliente nativo y con el cliente oficial de Python. Las configuraciones para VS Code y
> el puente de Claude Desktop **no se han probado**: revisa la documentación vigente de tu cliente.

## Claude Code (probado)

Guarda en `mcp.json`, con el token de la sección siguiente:

```json
{
  "mcpServers": {
    "documentos": {
      "type": "http",
      "url": "http://localhost:8001/mcp",
      "headers": { "Authorization": "Bearer PEGA_AQUI_EL_TOKEN" }
    }
  }
}
```

```bash
claude --mcp-config mcp.json --strict-mcp-config
```

No subas ese archivo al repositorio: contiene un token.

## Modo demo (token pegado a mano)

Genera un token para una persona del directorio ficticio (vence en una hora):

```bash
docker compose exec api rag-acl mcp-token ana
```

VS Code (`.vscode/mcp.json`):

```json
{
  "servers": {
    "documentos-internos": {
      "type": "http",
      "url": "http://localhost:8001/mcp",
      "headers": { "Authorization": "Bearer PEGA_AQUI_EL_TOKEN" }
    }
  }
}
```

## Con Keycloak (inicio de sesión real)

Levanta con `docker-compose.sso.yml`. El cliente descubre el proveedor a partir del 401 y de
`/.well-known/oauth-protected-resource/mcp`. En el realm hay un cliente público `rag-mcp` (código de autorización con
PKCE) que debes indicar en el cliente MCP si este lo pide.

Para clientes que solo hablan por entrada y salida estándar, como la configuración local de Claude Desktop, el puente
[`mcp-remote`](https://www.npmjs.com/package/mcp-remote) (de terceros; revísalo antes de usarlo) permite conectar con
un servidor HTTP.

## Tokens delegados de un orquestador

Con `DELEGATION_ISSUER` y `DELEGATION_PUBLIC_KEY_FILE`, el servidor MCP acepta además tokens RS256 de ese emisor, con audiencia `rag-mcp-server`, `act` (el agente), `sub` (la persona) y `groups`. **Ese emisor decide con qué grupos actúa el agente**: su clave es tan sensible como la del proveedor de identidad. La API web no los acepta.

## Herramientas

| Herramienta | Qué devuelve |
|---|---|
| `ask` | Respuesta con citas, o "no sé" |
| `search_documents` | Fragmentos permitidos, para que el agente redacte |
| `list_my_documents` | Qué puede leer la persona conectada |
