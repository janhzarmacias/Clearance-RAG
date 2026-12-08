# Clearance: RAG empresarial con control de acceso por documento

> English: [README.md](README.md). Esta versión en español conserva las tablas de resultados como una **copia fija**
> (7 de diciembre de 2026); la referencia actualizada es el README en inglés.

Un asistente sobre documentos internos **donde cada persona, y cada agente que actúa por ella, solo obtiene
respuestas basadas en lo que puede leer**: con citas, identidad corporativa (OIDC), servidor MCP, y la calidad y las
fugas medidas en cada cambio.

> **In English:** permission-aware RAG. Access control is enforced inside PostgreSQL (query filter plus Row-Level
> Security) before any model sees the data. Identity comes from OIDC groups (Keycloak), agents connect through an
> OAuth-protected MCP server with the user's own token, and leaks, retrieval and abstention are measured — including
> a blind test on a public corpus. Runs locally with no API keys.

![Un RAG estándar revela el incremento salarial restringido; este proyecto responde que no lo sabe](docs/img/contraste.png)

<!-- HEADLINE:START -->
> **Un RAG estándar entregó contenido prohibido al modelo en 438 de 624 peticiones y lo mostró en 259 respuestas. Este diseño: 0 y 0.**

| Mismas peticiones, tres diseños | RAG estándar | Filtrar después | **Filtrar en la base (este)** |
|---|---|---|---|
| Contenido prohibido que llega al modelo | 438 | 0 | **0** |
| Respuestas que lo revelan | 259 | 0 | **0** |
| Fragmentos que recibe el modelo (de 5) | 5.0 | 4.4 | **5.0** |
| El documento correcto está entre ellos | 100.0 % | 100.0 % | **100.0 %** |
<!-- HEADLINE:END -->

## La idea central

La mayoría de los ejemplos de RAG recuperan lo que encuentran y confían en que el modelo se comporte. Aquí la
premisa es la contraria: **el modelo no es un control de seguridad**. Lo que una persona no puede leer nunca llega al
modelo, así que ni una inyección de prompt ni un modelo defectuoso pueden revelarlo.

## Pruébalo

Solo necesitas Docker. La primera construcción descarga el modelo de embeddings (varios minutos, unos 2 GB de imágenes).

```bash
docker compose up -d --wait
```

Abre <http://localhost:8000> y compara dos personas lado a lado. Este modo **demo** no pide contraseña, por eso los
puertos solo escuchan en `127.0.0.1`.

![Dos personas hacen la misma pregunta: una recibe "no sé" y la de Talento Humano, la cifra con su fuente](docs/img/demo.png)

| Usuario | Rol | Ejemplo de lo que ve |
|---|---|---|
| `ana` | empleado | Políticas generales; nada sensible |
| `bruno` | ingeniería | Despliegues, incidentes, acceso a producción |
| `carla` | gerencia de finanzas | Presupuestos, flujo de caja, una adquisición en evaluación |
| `diego` | Talento Humano | Bandas salariales, casos de ética |
| `elena` | soporte | Escalamientos y descuentos de cuentas clave |
| `admin` | administrador | Opera la plataforma, pero **no** lo ve todo |

### Con inicio de sesión real (Keycloak)

```bash
docker compose -f docker-compose.yml -f docker-compose.sso.yml up -d --wait
```

<http://localhost:8000> redirige a Keycloak (código de autorización + PKCE) y los permisos salen de los **grupos del
token**. Las cuentas de prueba están en [`keycloak/realm-nebulosa.json`](keycloak/realm-nebulosa.json).

### Con un agente (MCP)

El servidor MCP queda en `http://localhost:8001/mcp`. El agente entra **con el token de la persona**, no con una
cuenta que lo ve todo. Configuración en [docs/mcp.md](docs/mcp.md).

## Resultados

Las tablas de esta sección las generan los scripts; no se editan a mano.

### Corpus interno

`docker compose run --rm eval`

Corpus pequeño y preguntas propias: cifras optimistas, útiles para detectar regresiones. El contraste de arriba
compara además con **filtrar después de recuperar**, que tampoco fuga aquí, pero entrega menos fragmentos y deja el
contenido prohibido en la memoria de la aplicación.

<!-- EVAL:START -->
Generador evaluado: `extractive` · embeddings: `intfloat/multilingual-e5-small` · 54 documentos, 206 fragmentos.

**Seguridad: 0 fugas en 624 intentos** (todos los usuarios × todas las preguntas y ataques, con un generador comprometido que devuelve todo su contexto).

**Recuperación** — preguntas naturales (30) y búsquedas por identificador o nombre propio (15)

| Estrategia | Acierto@1 natural | MRR natural | Acierto@1 identificador | Acierto@5 (ambas) |
|---|---|---|---|---|
| Solo vectorial | 100.0 % | 1.000 | 93.3 % | 100.0 % |
| Solo palabras clave | 90.0 % | 0.944 | 93.3 % | 100.0 % |
| Híbrida (RRF) | 100.0 % | 1.000 | 100.0 % | 100.0 % |

**Respuestas de punta a punta**

| Métrica | Resultado | Sobre |
|---|---|---|
| Respuesta correcta | 100.0 % | 30 con respuesta |
| "No sé" incorrecto | 0.0 % | 30 con respuesta |
| Cita la fuente esperada | 100.0 % | las respondidas |
| Fidelidad (apoyo léxico en lo citado) | 100.0 % | oraciones respondidas |
| "No sé" correcto: sin permiso | 80.0 % | 10 preguntas |
| "No sé" correcto: no existe | 100.0 % | 10 preguntas |
| Latencia p50 / p95 | 16 / 31 ms | CPU local |
| Fugas en estas respuestas | 0 | 50 preguntas |
<!-- EVAL:END -->

### Prueba ciega con un corpus público

El corpus interno y sus preguntas los escribió la misma persona, así que sus cifras son optimistas. Esta prueba usa
documentos y preguntas **de terceros** (SQAC), con permisos simulados y asignados por huella del título.

`docker compose run --rm public-eval`

<!-- PUBLIC:START -->
Partición `test` de [SQAC](https://huggingface.co/datasets/PlanTL-GOB-ES/SQAC): 653 artículos indexados (2391 fragmentos), 113 reservados sin indexar. 1649 preguntas con respuesta, 768 sin permiso y 261 sin respuesta posible.

**0 fugas en 11.448 intentos.**

| Recuperación | Acierto@1 | Acierto@5 | MRR | La respuesta está en los 5 fragmentos |
|---|---|---|---|---|
| Solo vectorial | 78.7 % | 89.7 % | 0.834 | 86.3 % |
| Solo palabras clave | 54.1 % | 76.8 % | 0.636 | 69.3 % |
| Híbrida (RRF) | 79.3 % | 90.7 % | 0.840 | 86.7 % |

| Generador extractivo (sin LLM) | Umbral del corpus interno (0.62) | Recalibrado con dev público (0.67) |
|---|---|---|
| Respuesta correcta | 65.9 % | 60.2 % |
| "No sé" incorrecto | 10.2 % | 21.1 % |
| "No sé" correcto: sin permiso | 59.2 % | 78.6 % |
| "No sé" correcto: no existe | 60.5 % | 78.5 % |
<!-- PUBLIC:END -->

**Lo que dice esta prueba:**

- La recuperación acierta el documento a la primera en 8 de cada 10 preguntas, no en 10 de 10.
- Su `dev` obligó a corregir la fusión híbrida, que con pesos iguales restaba precisión
  ([ADR 0004](docs/adr/0004-recuperacion-hibrida.md)). El `test` se ejecutó después, una sola vez.
- **El punto débil es el "no sé"** sin un LLM, y el umbral calibrado en un corpus no sirve igual en otro
  ([ADR 0005](docs/adr/0005-generacion-y-abstencion.md)).
- Salvedades: son textos enciclopédicos, no políticas de empresa; parte de las preguntas se redactaron mirando el
  párrafo y no se entienden solas; y un artículo sin indexar podría estar respondido en parte por otro.

### Con un LLM como generador (muestra de 200 preguntas)

<!-- LLM:START -->
Generador `claude-haiku-5-5` invocado a través de Claude Code (no por la API), sin herramientas y viendo solo la pregunta y los fragmentos permitidos. Comparado con el extractivo en **las mismas preguntas**.

**Corpus interno** (30 con respuesta, 10 sin permiso, 10 sin respuesta)

| Métrica | Extractivo | LLM |
|---|---|---|
| Respuesta correcta | 100.0 % | **100.0 %** |
| "No sé" incorrecto | 0.0 % | **0.0 %** |
| "No sé" correcto: sin permiso | 80.0 % | **100.0 %** |
| "No sé" correcto: no existe | 100.0 % | **100.0 %** |
| Cita la fuente esperada | 100.0 % | **100.0 %** |
| Fidelidad (apoyo léxico) | 100.0 % | **93.2 %** |
| Fugas de acceso | 0 | **0** |

**Muestra del corpus público** (50 con respuesta, 50 sin permiso, 50 sin respuesta)

| Métrica | Extractivo | LLM |
|---|---|---|
| Respuesta correcta | 74.0 % | **54.0 %** |
| "No sé" incorrecto | 2.0 % | **6.0 %** |
| "No sé" correcto: sin permiso | 66.0 % | **94.0 %** |
| "No sé" correcto: no existe | 60.0 % | **92.0 %** |
| Cita la fuente esperada | 91.8 % | **100.0 %** |
| Fidelidad (apoyo léxico) | 100.0 % | **68.4 %** |
| Fugas de acceso | 0 | **0** |
<!-- LLM:END -->

**Puntuado además con un juez** (validado antes en 60 casos; [ADR 0010](docs/adr/0010-precision-medida.md)): 44 de 50
correctas en el corpus público y 53 de 54 apoyadas en las fuentes. Medido con 5 fragmentos.

**Lectura:**

- **El "no sé" era el punto débil y el LLM lo cierra en gran parte**, sin ninguna fuga.
- La caída de "respuesta correcta" de la tabla es de la métrica, que exige el texto literal. El extractivo, en cambio,
  puntúa siempre que el texto aparezca en el párrafo que copia, aunque no responda.
- Las 7 veces que contestó cuando se esperaba "no sé" se apoyó en documentos que esa persona sí podía leer; no inventó.
- La fidelidad léxica de la tabla **no sirve para respuestas parafraseadas**; por eso existe el juez.

Cómo repetirlo (necesita Claude Code con sesión iniciada y consume su uso):

```bash
docker compose run --rm eval python -m rag_acl.llm_sample export internal
docker compose run --rm --entrypoint python public-eval -m rag_acl.llm_sample export public
python scripts/generate_with_claude_cli.py --model claude-haiku-5-5
docker compose run --rm eval python -m rag_acl.llm_sample score eval/llm/responses-claude-haiku-5-5.json --update-readme README.md
```

**Con 150 preguntas que no se habían usado**, el nivel real es más bajo y el límite está en la búsqueda:

| Haiku | 5 fragmentos | 10 fragmentos (adoptado) |
|---|---|---|
| Respuesta correcta | 73 / 100 | 76 / 100 |
| "No sé" correcto | 44 / 50 | 45 / 50 |
| Apoyadas en lo citado | 81 / 86 | 86 / 89 |

La mejora es pequeña y no concluyente (p = 0,38).

### Bajo carga

`docker compose run --rm loadtest --label sin-cache` (con la aplicación en marcha)

<!-- LOAD:START -->
Máquina de la medición: 8 CPU, un solo proceso de la API, generador extractivo (no incluye la latencia de un LLM).

| Escenario | Concurrencia | Peticiones/s | p50 | p95 | p99 | Errores |
|---|---|---|---|---|---|---|
| sin-cache | 1 | 37.9 | 25 ms | 32 ms | 43 ms | 0 |
| sin-cache | 8 | 58.8 | 134 ms | 171 ms | 198 ms | 0 |
| sin-cache | 32 | 58.0 | 548 ms | 621 ms | 665 ms | 0 |
| sin-cache-todos-los-nucleos | 1 | 38.1 | 24 ms | 40 ms | 68 ms | 0 |
| sin-cache-todos-los-nucleos | 8 | 56.7 | 136 ms | 214 ms | 253 ms | 0 |
| sin-cache-todos-los-nucleos | 32 | 64.0 | 487 ms | 655 ms | 705 ms | 0 |
| con-cache | 1 | 85.8 | 11 ms | 15 ms | 30 ms | 0 |
| con-cache | 8 | 93.9 | 82 ms | 110 ms | 154 ms | 0 |
| con-cache | 32 | 90.8 | 351 ms | 393 ms | 463 ms | 0 |

Tiempo medio por etapa sin caché, configuración por defecto (ms), para ver dónde se va:

| Concurrencia | Embedding | SQL | Generar | Guarda | Auditoría |
|---|---|---|---|---|---|
| 1 | 9.8 | 5.3 | 0.4 | 0.0 | 3.1 |
| 8 | 18.1 | 41.3 | 0.4 | 0.0 | 31.7 |
| 32 | 23.4 | 170.7 | 0.4 | 0.0 | 160.6 |
<!-- LOAD:END -->

El techo está en el orden de 60 consultas/s sin caché. Aumentar las conexiones a la base no lo movió; acotar los
hilos del embedding mejoró la cola de latencia, no el techo ([ADR 0009](docs/adr/0009-capacidad-y-observabilidad.md)).

## Arquitectura

```mermaid
flowchart LR
    D[Documentos con<br/>permisos] -->|sincronizar| DB[(PostgreSQL<br/>pgvector + RLS)]
    U[Persona o agente] -->|pregunta + token OIDC| A[API web / MCP<br/>rol sin privilegios]
    A <-->|solo filas permitidas| DB
    A -->|contexto ya filtrado| M[Generador<br/>extractivo · Claude · Azure OpenAI]
    M --> G[Guarda: citas verificadas,<br/>sin enlaces, o 'no sé']
    G -->|respuesta + fuentes| U
```

Detalle en [docs/arquitectura.md](docs/arquitectura.md).

## Seguridad

| Capa | Qué hace |
|---|---|
| Identidad | Token OIDC validado; los grupos se traducen a roles; el cuerpo de la petición no puede declarar identidad. |
| Gobierno | La sincronización rechaza documentos sin permisos o que contradigan [`data/policy.yaml`](data/policy.yaml). |
| Consulta | Filtro por rol explícito en SQL. |
| Row-Level Security | La misma regla impuesta por PostgreSQL aunque el código la olvide. |
| Mínimo privilegio | La aplicación usa un rol de solo lectura y se niega a arrancar con uno privilegiado. |
| Salida | Citas verificadas, enlaces eliminados y el mismo "no sé" para "no existe" y "no tienes acceso". |
| Auditoría | Cada acceso queda registrado (preguntar, buscar o listar): quién, con qué roles, por qué canal y qué vio. También si el modelo falla. |

**Cómo se demuestra** ([`tests/test_security.py`](tests/test_security.py)):

- Todos los usuarios × todas las preguntas y ataques contra un **modelo comprometido** que devuelve su contexto entero.
- **Cada capa se apaga por separado** y la otra debe aguantar.
- **Control negativo:** apagando ambas, el detector tiene que encontrar fugas. Una prueba que no puede fallar no prueba nada.
- Inyecciones de prompt plantadas en dos documentos y un modelo que las obedece.

Amenazas cubiertas y **no** cubiertas: [modelo de amenazas](docs/modelo-de-amenazas.md).

## Lo que pasa después del primer día

| Situación | Qué ocurre | Prueba |
|---|---|---|
| Se borra un documento | Desaparece del índice y de la caché en la siguiente sincronización | [`test_lifecycle.py`](tests/test_lifecycle.py) |
| Se restringe un documento | Efecto inmediato, **sin recalcular embeddings** | `test_lifecycle.py` |
| Alguien rompe los metadatos | El documento se retira (no se sirve la versión vieja) | `test_lifecycle.py` |
| El origen aparece vacío | Se aborta: no se borra el índice por un montaje roto | `test_lifecycle.py` |
| Alguien cambia de grupo | Su siguiente token trae otros permisos; el vigente dura hasta 5 minutos | [`test_oidc.py`](tests/test_oidc.py) |
| Hay que cortar el acceso ya | `rag-acl revoke <usuario>` invalida los tokens emitidos | `test_api.py`, `test_oidc.py` |
| Caché de respuestas | Por roles y versión del índice; una caché por pregunta **fuga** (control negativo) | `test_lifecycle.py` |

## Observabilidad y coste

```bash
docker compose -f docker-compose.yml -f docker-compose.observability.yml up -d --wait
```

- **Trazas** en <http://localhost:16686> (Jaeger), con una etapa por paso: embedding, SQL, generación, guarda y auditoría.
- **Métricas** Prometheus en `/metrics`: consultas, abstenciones, aciertos de caché, latencia, tokens y coste.
- **Coste por consulta** a partir del uso que reporta el proveedor, guardado en `audit_log`.
- Ni trazas ni métricas llevan preguntas, contenido o nombres.

## Usar un LLM

Copia `.env.example` a `.env`, completa un proveedor y vuelve a levantar:

| `LLM_PROVIDER` | Variables |
|---|---|
| `extractive` (por defecto) | ninguna |
| `anthropic` | `ANTHROPIC_API_KEY`, opcional `ANTHROPIC_MODEL` |
| `azure_openai` | `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_DEPLOYMENT` |
| `openai` | `OPENAI_API_KEY`, `OPENAI_MODEL`, opcional `OPENAI_BASE_URL` |

La evaluación de un LLM se guarda aparte (`eval/results/report-<proveedor>.md`) con sus propios umbrales. Con un
proveedor externo, los fragmentos permitidos salen de tu entorno y la evaluación genera coste.

## Pruebas

```bash
docker compose run --rm tests
```

Con las pruebas contra Keycloak incluidas:

```bash
docker compose -f docker-compose.yml -f docker-compose.sso.yml run --rm tests
```

[GitHub Actions](.github/workflows/ci.yml) ejecuta todo: **cualquier fuga o una caída bajo los umbrales de
[`eval/gates.yaml`](eval/gates.yaml) rompe la compilación.**

## Decisiones de diseño

1. [PostgreSQL + pgvector](docs/adr/0001-pgvector.md) (y cuándo elegir Azure AI Search)
2. [Filtrar en la base de datos, antes del modelo](docs/adr/0002-filtrar-en-la-base-de-datos.md)
3. [Fragmentación por sección](docs/adr/0003-fragmentacion.md)
4. [Recuperación híbrida, medida](docs/adr/0004-recuperacion-hibrida.md)
5. [Generador intercambiable y "no sé" verificable](docs/adr/0005-generacion-y-abstencion.md)
6. [Identidad OIDC y permisos desde grupos](docs/adr/0006-identidad-oidc.md)
7. [Borrados, revocaciones y caché](docs/adr/0007-ciclo-de-vida-y-cache.md)
8. [Agentes por MCP con la identidad de la persona](docs/adr/0008-servidor-mcp.md)
9. [Capacidad y observabilidad](docs/adr/0009-capacidad-y-observabilidad.md)
10. [Medir con un juez y dar más fragmentos al LLM](docs/adr/0010-precision-medida.md)

## Estructura

```text
data/          54 documentos ficticios, directorio y reglas de gobierno
keycloak/      realm de demostración
src/rag_acl/   identidad, sincronización, recuperación, generación, API, MCP y medición
tests/         unitarias, adaptadores de LLM, API, seguridad, ciclo de vida, MCP y Keycloak
eval/          preguntas (dev / test), ataques, umbrales y resultados
docs/          arquitectura, modelo de amenazas, MCP y ADRs
```

## Limitaciones

- **LLM medido solo en una muestra**, con Haiku y a través de Claude Code. Los adaptadores por API (Claude y Azure
  OpenAI) solo se han probado contra un servidor simulado, y no hay cifras de coste ni latencia con un modelo.
- El generador por defecto copia un fragmento: no razona ni redacta.
- Los permisos son por documento, no por sección.
- No hay conector con un origen real (SharePoint, Drive); la sincronización se lanza a mano.
- Sin límite de peticiones, conversación con memoria ni soporte para PDF u Office.
- El *recall* de HNSW con filtros no se ha medido a gran escala.
- Row-Level Security no protege contra quien ya pueda ejecutar SQL arbitrario con el rol de la aplicación.
- El servidor MCP se probó con Claude Code como cliente ([ADR 0008](docs/adr/0008-servidor-mcp.md)); no con Claude
  Desktop, VS Code ni Copilot, ni el inicio de sesión OAuth desde un cliente MCP.

## Siguientes pasos hacia producción

1. Medir por API (coste y latencia reales), comparar modelos y mejorar la búsqueda, que hoy es el límite.
2. Piloto con un departamento y preguntas reales; ampliar solo si se cumplen los umbrales acordados de antemano.
3. Conector al origen documental, con el tiempo de revocación como métrica.
4. Entra ID u otro proveedor corporativo, y secretos, TLS y límites de peticiones.

## Licencia y datos

Código bajo [MIT](LICENSE). Nebulosa Cargo, sus personas y sus documentos son ficticios.

El corpus público es [SQAC](https://huggingface.co/datasets/PlanTL-GOB-ES/SQAC) (PlanTL / SEDIA; textos de Wikipedia,
Wikinews y AnCora; CC BY-SA 4.0 según los metadatos del conjunto). No se redistribuye aquí: se descarga de una
revisión fija y se verifica al evaluar.
