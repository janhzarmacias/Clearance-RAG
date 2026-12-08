# ADR 0003 · Fragmentación por sección con encabezado contextual

**Estado:** aceptada

## Contexto
Políticas y manuales ya vienen organizados por secciones. La cita debe señalar un lugar que una persona reconozca.

## Decisión
- Un fragmento por sección de Markdown.
- Las secciones de más de 900 caracteres se dividen por oraciones, repitiendo la última como solape.
- El texto que se vectoriza antepone `Título — Sección`, porque "El plazo es de 30 días" aislado no dice de qué.
- Un fragmento nunca cruza dos documentos, así que hereda exactamente un conjunto de permisos.

## Alternativas
- **Tamaño fijo en tokens:** simple y genérico, pero parte reglas por la mitad y produce citas sin nombre.
- **Fragmentación semántica:** más compleja y sin beneficio esperable en documentos ya estructurados.

## Consecuencias y deudas
- Los documentos de este corpus tienen secciones cortas: la división por tamaño apenas se ejercita fuera de las
  pruebas, y **no se comparó** con otras estrategias.
- Tablas, PDF y documentos sin encabezados necesitarían otro extractor antes de este paso.
