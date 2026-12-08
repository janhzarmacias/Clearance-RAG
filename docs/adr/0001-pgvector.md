# ADR 0001 · PostgreSQL con pgvector como almacén

**Estado:** aceptada

## Contexto
Hace falta búsqueda vectorial y por palabras clave, con permisos por documento que se puedan demostrar, y que
cualquiera pueda ejecutar gratis.

## Decisión
PostgreSQL 16 con la extensión pgvector.

| Opción | A favor | En contra |
|---|---|---|
| **PostgreSQL + pgvector** | Permisos, metadatos, texto y vectores en un solo motor y una sola transacción; RLS | El ajuste de recall y escala corre por nuestra cuenta |
| Azure AI Search | Híbrida y reordenamiento semántico gestionados; control de acceso por documento integrado | Requiere suscripción; no se puede levantar en local ni en CI sin coste |
| Base vectorial dedicada | Rendimiento a gran escala | Otro sistema que sincronizar: los permisos pueden quedar desfasados |

## Consecuencias
- Revocar un permiso es un `UPDATE` que surte efecto al confirmar la transacción.
- Con filtros muy selectivos, un índice HNSW puede devolver menos resultados de los pedidos; se activa
  `hnsw.iterative_scan`. Con ~200 fragmentos esto **no se ha medido a escala**.

## Cuándo reconsiderar (variante Azure, no implementada)
Si el contenido ya vive en SharePoint o ADLS, o si el equipo no quiere operar la base, Azure AI Search es el
candidato. El equivalente al filtro de este proyecto son los
[filtros de seguridad](https://learn.microsoft.com/azure/search/search-security-trimming-for-azure-search):

```text
allowed_roles/any(r: search.in(r, 'empleado,rrhh', ','))
```

Diferencias que habría que resolver:
- El filtro lo construye la aplicación: se pierde la segunda capa que aquí da RLS. Alternativa: el
  [control de acceso nativo basado en el token del usuario](https://learn.microsoft.com/azure/search/search-document-level-access-overview).
- La frescura de los permisos depende de la sincronización del índice; hay que medirla.
