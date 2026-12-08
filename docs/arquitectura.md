# Arquitectura

## Componentes

```mermaid
flowchart LR
    IdP[Keycloak / Entra ID<br/>personas y grupos]
    subgraph Ingesta["Sincronización (rol dueño, proceso aparte)"]
        D[Markdown + metadatos<br/>de permisos] --> V[Validar política] --> S[Sanear] --> C[Fragmentar] --> E1[Embeddings locales]
    end
    subgraph PG["PostgreSQL + pgvector"]
        T[(documents · chunks<br/>con Row-Level Security)]
        R[(token_revocations<br/>index_version)]
        A[(audit_log<br/>solo inserción)]
    end
    subgraph Servicio["Rol rag_app, sin privilegios"]
        API[API web] --> Q[RagService]
        MCP[Servidor MCP] --> Q
        Q --> Cache[(Caché por roles<br/>y versión)]
        Q --> Ret[Recuperación híbrida] --> G[Generador] --> O[Guarda de salida]
    end
    E1 --> T
    Persona -->|token| API
    Agente -->|token de la persona| MCP
    IdP -.->|firma los tokens| Persona
    Ret <-->|solo filas permitidas| T
    G -.->|opcional| LLM[Claude / Azure OpenAI]
    O --> A
    Q -.->|trazas y métricas| Obs[Jaeger · Prometheus]
```

## Una consulta

```mermaid
sequenceDiagram
    actor U as Persona o agente
    participant API as API / MCP
    participant DB as PostgreSQL
    participant M as Generador
    U->>API: pregunta + token
    API->>API: firma, emisor, audiencia, vigencia; grupos → roles
    API->>DB: ¿token revocado? ¿versión del índice?
    alt respuesta en caché para estos roles y esta versión
        API->>API: reutilizar
    else
        API->>DB: BEGIN, set_config('rag.roles', …, local)
        API->>DB: búsqueda vectorial y por palabras clave
        DB-->>API: solo fragmentos permitidos
        API->>DB: COMMIT (los roles se descartan)
        API->>M: pregunta + fragmentos permitidos
        M-->>API: {sufficient, answer, citations}
        API->>API: verificar citas, quitar enlaces, o abstenerse
    end
    API->>DB: auditar (quién, roles, canal, fragmentos, coste)
    API-->>U: respuesta con citas, o "no encontré información suficiente"
```

## Límites de confianza

| Elemento | ¿Se confía en él? | Consecuencia en el diseño |
|---|---|---|
| Cuerpo de la petición y argumentos MCP | No | No admiten usuario ni roles. |
| Contenido de los documentos | No | Se sanea, se escapa en el prompt y no puede ampliar el contexto. |
| Salida del modelo | No | Las citas se verifican contra lo entregado y se eliminan enlaces. |
| Código de la API | Parcialmente | Un `WHERE` olvidado lo cubre RLS. Ver el límite en el [modelo de amenazas](modelo-de-amenazas.md). |
| Proveedor de identidad | Sí | Quien administra grupos decide quién entra a qué. |
| PostgreSQL y sincronización | Sí | Quien escribe metadatos decide los permisos de cada documento. |

## Módulos

| Archivo | Responsabilidad |
|---|---|
| `identity.py` | Token → principal (OIDC y emisor de demo). |
| `schema.sql`, `db.py` | Tablas, triggers, políticas RLS, privilegios y sesiones. |
| `corpus.py` | Carga y reglas de gobierno (`data/policy.yaml`). |
| `ingest.py`, `sanitize.py`, `chunking.py` | Sincronización del índice. |
| `retrieval.py`, `cache.py` | Consultas, fusión de rankings y caché. |
| `providers/`, `guard.py` | Generación y verificación de la respuesta. |
| `service.py`, `telemetry.py` | Orquestación, auditoría, trazas y coste. |
| `api.py`, `mcp_server.py` | Las dos puertas de entrada. |
| `evaluation.py`, `baselines.py`, `public_eval.py`, `loadtest.py` | Medición. |
