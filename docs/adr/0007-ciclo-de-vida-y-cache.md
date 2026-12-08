# ADR 0007 · Borrados, revocaciones y una caché que no cruza permisos

**Estado:** aceptada

## Contexto
Los fallos de acceso en producción rara vez ocurren el primer día: aparecen cuando se borra un documento, se
restringe otro, alguien cambia de equipo o se añade una caché para abaratar el LLM.

## Decisión

**Sincronización** (`rag-acl sync`), en una sola transacción:

| Cambio en el origen | Efecto | ¿Recalcula embeddings? |
|---|---|---|
| Documento nuevo o editado | Se indexa | Solo ese |
| Cambian permisos o clasificación | `UPDATE`, propagado por trigger | No |
| Documento borrado | Se eliminan sus fragmentos | No |
| Metadatos inválidos | **Se retira** del índice | No |
| Desaparecería más de la mitad | Se aborta sin tocar nada (`--force` para confirmar) | No |

**Caché de respuestas:** la clave es (pregunta, **roles**, **versión del índice**, generador). Un trigger sube la
versión con cualquier cambio. La versión se lee antes de recuperar, así un cambio a mitad de una petición no deja
una entrada obsoleta.

## Alternativas descartadas
- **Caché por pregunta:** sirve a cualquiera la respuesta de otro. `tests/test_lifecycle.py` la implementa como
  control negativo y comprueba que fuga.
- **Caché por usuario sin versión:** una revocación no la invalida.
- **Caché semántica** (por similitud): "sueldo de gerentes" y "sueldo de pasantes" se parecen demasiado.

## Consecuencias
- Cualquier cambio invalida **toda** la caché. Con un corpus que cambia sin pausa, la tasa de aciertos caería; se
  podría versionar por documento a costa de complejidad.
- La caché vive en cada proceso; la versión, en la base, así que varias réplicas se invalidan a la vez.
- La sincronización se lanza a mano: no hay conector a un origen real ni medición de cuánto tarda en llegar un
  cambio desde, por ejemplo, SharePoint.
