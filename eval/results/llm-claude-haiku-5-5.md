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
