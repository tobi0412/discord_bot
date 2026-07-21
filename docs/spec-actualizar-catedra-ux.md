# Spec: UX de `/actualizar-catedra` (v2)

**Estado:** implementado (2026-07-20) — ver plan UX v2 + puente A2  
**Fecha:** 2026-07-20 (puente evaluable ↔ A2 cerrado 2026-07-21)  
**Origen:** sesión de diseño docente + QA manual (fricción al activar TP sin pisar `dates`/`rules`)

## Problema

El flujo actual de configuración cátedra funciona pero es incómodo para el docente:

1. **Extracción demasiado amplia** — un mensaje sobre el TP puede proponer `dates`, `rules` y `active_evaluables` aunque la intención era solo activar el evaluable.
2. **Reemplazo total por campo** — confirmar `dates` borra parciales ya publicados; confirmar `rules` borra reglamento existente.
3. **Confirmación manual opaca** — el docente debe usar `/confirmar-catedra` con `draft_id` y nombres técnicos (`active_evaluables`).
4. **Mensaje poco accionable** — avisos `⚠ difiere del valor publicado` sin decir qué hacer ni qué se publicará realmente.
5. **Evaluable activo desconectado del tutoring** — `active_evaluables` solo endurece `OutputPolicy`; A2 no recibe el `label` ni lo usa para retrieval. Si la consigna está en KB pero la búsqueda semántica rankea apuntes de clase, el estudiante pregunta por “el TP activo” y recibe orientación genérica de cursada (QA §5.9 falla en contenido contextual aunque la política funcione).

## Objetivo

Que un docente pueda, con **un solo comando** (`/actualizar-catedra`) y **clicks en botones**, publicar cambios de Config de forma predecible, sin pisar campos no relacionados y sin conocer el modelo interno de stores.

## No-objetivos (esta iteración)

- Cambiar el contrato de `/incorporar-material` (sigue siendo el path de KB pedagógica).
- OCR de PDFs ni nuevos formatos de archivo.
- Edición colaborativa multi-docente en tiempo real del mismo borrador.
- UI web fuera de Discord.

## Decisiones de producto (cerradas)

| #   | Tema                             | Decisión                                                                                                                                              |
| --- | -------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | Semántica de escritura por campo | **Híbrida (C):** `dates` y `rules` → **merge**; `active_evaluables` → **lista completa** (alta/baja explícita); `modality` → **reemplazo** del bloque |
| 2   | Confirmación                     | **Botones en Discord** como camino principal; inferencia de intención acota qué se propone                                                            |
| 3   | Superficie de comandos           | **Un solo** `/actualizar-catedra` (texto/archivo libre); sin explosión de slashes por TP/parcial/recuperatorio                                        |
| 4   | `assistance_mode_floor`          | Defaults por tipo; el docente **no** tiene que nombrar `guided_only`                                                                                  |
| 5   | Preview                          | Bloques en español, diff explícito, ephemeral en `#bot-material-docente`                                                                              |
| 6   | Intención ambigua                | **C+B:** entidades evaluables → bloques separados fecha + evaluable; reglas/modalidad → un solo bloque                                                |
| 7   | `/confirmar-catedra`             | **Deprecar** — sacar del registro de slash; publicación solo vía botones                                                                              |
| 8   | Puente evaluable ↔ A2            | `label` publicado → **lookup determinístico** en KB por `source_label` (no solo semantic search); nudge docente si falta material                     |

## Modelo mental para el docente

### Dos conceptos que hoy se mezclan

| Concepto             | Store               | Para qué sirve                                                                                     | Ejemplo                            |
| -------------------- | ------------------- | -------------------------------------------------------------------------------------------------- | ---------------------------------- |
| **Fecha publicada**  | `dates`             | A3 responde “¿cuándo es?”                                                                          | “Primer parcial: 20/09”            |
| **Evaluable activo** | `active_evaluables` | `OutputPolicy` endurece tutoring **y** A2 carga material KB por `source_label` alineado al `label` | “TP Sistemas Multiagente” en curso |

Un mensaje puede afectar uno o ambos. El preview **siempre los muestra por separado** cuando la entidad lo amerita (TP, parcial, final, recuperatorio).

### Operaciones inferidas (no comandos)

El sistema clasifica el texto del docente en una o más **operaciones**. No hay `/activar-tp` ni `/agregar-parcial`.

| Operación              | Ejemplos de entrada                                     | Campo Config        | Semántica                                                                                               |
| ---------------------- | ------------------------------------------------------- | ------------------- | ------------------------------------------------------------------------------------------------------- |
| `activar_evaluable`    | “Activar TP Sistemas Multiagente”, “Parcial 1 en curso” | `active_evaluables` | Lista completa: **agregar** ítem (conservar otros salvo baja explícita)                                 |
| `desactivar_evaluable` | “Cerrar TP”, “Fin parcial 1”                            | `active_evaluables` | Lista completa: **quitar** ítem                                                                         |
| `agregar_fecha`        | “Recuperatorio 15/12”, “Entrega TP 25/07”               | `dates`             | **Merge:** sumar o corregir línea nombrada                                                              |
| `actualizar_reglas`    | Bloque de reglamento, “Se aprueba con 7”                | `rules`             | **Merge** por defecto; **reemplazo** solo con señal explícita (“reemplazar reglas”, “nuevo reglamento”) |
| `actualizar_modalidad` | Párrafo o archivo de modalidad                          | `modality`          | **Reemplazo** del bloque entero                                                                         |
| `carga_masiva`         | PDF cronograma con fechas + reglas + modalidad          | Varios              | Varios bloques en preview; confirmación por ítem o “Confirmar todo”                                     |

### Defaults de `assistance_mode_floor`

El docente no menciona el modo salvo override explícito (“TP en modo normal”).

| Tipo inferido en la etiqueta  | Default           |
| ----------------------------- | ----------------- |
| TP / trabajo práctico         | `guided_only`     |
| Parcial, final, recuperatorio | `refuse_solution` |
| Ambiguo / otro                | `guided_only`     |

Override textual opcional: reconocer “modo normal”, “solo pistas”, “sin solución” y mapear al floor correspondiente.

### Intención ambigua (regla C+B)

- Si el texto nombra una **entidad evaluable** (TP, parcial, final, recuperatorio), el preview muestra **hasta dos bloques**:
  1. Fecha (si hay fecha en el texto o se infiere entrega)
  2. Evaluable activo (activar/desactivar)
- El docente confirma **cada bloque por separado**; nada se publica sin click.
- Si el texto es claramente solo reglas o solo modalidad → **un bloque**, sin ruido extra.

## Puente evaluable activo ↔ tutoring (A2)

### Evidencia (QA manual 2026-07-20 y 2026-07-21)

| Dato                                | Valor observado                                                                             |
| ----------------------------------- | ------------------------------------------------------------------------------------------- |
| Config                              | `active_evaluables`: `TP Sistemas Multiagente` (`guided_only`)                              |
| KB                                  | Material `TP Sistemas Multiagente` presente + 7 chunks indexados                            |
| Pregunta estudiante (vaga)          | “No entiendo la consigna del TP activo”                                                     |
| Pregunta estudiante (nombre exacto) | “No entiendo la consigna del TP Sistemas Multiagente”                                       |
| Resultado actual                    | `search_kb` devolvió apuntes de clase; **no** el material del TP                            |
| Query usada por A2 (nombre exacto)  | `consigna TP Sistemas Multiagente` — correcta, pero ranking semántico falló                 |
| Causa raíz                          | A2 no lee `active_evaluables`; `search_kb` es solo embedding y no filtra por `source_label` |

**Lección del segundo trace:** nombrar el TP en el mensaje mejora la query del LLM, pero **no garantiza** recuperar la consigna si el contenido está en otro idioma o compite con apuntes de cursada sobre temas similares (multi-agent, routing, etc.). Hace falta **lookup determinístico por `source_label`**, no depender solo de búsqueda semántica.

**Invariantes que no se discuten:**

- La consigna sigue viviendo en KB (`/incorporar-material`), no en Config.
- `active_evaluables` sigue siendo solo `label` + `assistance_mode_floor` en Config Store.
- `OutputPolicy` no cambia su contrato (floor + `solution_request_bump`).

### Decisiones cerradas (2026-07-21)

| ID  | Decisión                                                                                    |
| --- | ------------------------------------------------------------------------------------------- |
| D1  | **Lookup por `source_label`** (determinístico) + merge al set de materiales antes del ReAct |
| D2  | Solo si el mensaje es duda de consigna / no entienden el TP                                 |
| D3  | Match `label` ↔ `source_label` case-insensitive                                             |
| D4  | 1 evaluable activo → ese; 2+ y mensaje vago → desambiguar                                   |
| D5  | Sin consigna en KB → mensaje claro; sin búsqueda libre en apuntes ese turno                 |
| D6  | `refuse_solution` → rechazo + pista genérica; sin lookup ni pre-búsqueda de consigna        |
| D7  | Nudge docente en preview solo si falta material KB con label coincidente                    |

### Comportamiento

| Pieza                       | Regla                                                                                                                                 |
| --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| **Convención de nombres**   | `active_evaluable.label` == `source_label` en KB (case-insensitive). Documentar en preview.                                           |
| **Contexto A2**             | Leer `active_evaluables` publicados; pasar a A2 la lista de `label` resueltos para el turno.                                          |
| **Disparador**              | Lookup + pre-carga solo en dudas de consigna — **no** en todo `guided_only` ni en pedidos de solución completa.                       |
| **Retrieval anclado (D1)**  | Ver algoritmo abajo. La búsqueda semántica `search_kb("consigna {label}")` **complementa** pero **no reemplaza** el lookup por label. |
| **Sin consigna en KB**      | Aviso claro + derivación a `/incorporar-material` con mismo nombre; sin búsqueda semántica libre en apuntes.                          |
| **Nudge docente (preview)** | Footer recordando `/incorporar-material` **solo si** no hay material KB con `source_label` coincidente.                               |

### Algoritmo de retrieval anclado (D1 + D3)

Cuando el disparador (D2) aplica y hay `label`(s) resueltos (D4):

1. **`KbStore.list_materials(subject_id)`** — sin embedding.
2. **Filtrar** materiales cuyo `source_label` matchea el `label` (case-insensitive, D3).
3. **Si hay match** → agregar ese material al set inicial de A2 **antes** del primer `model_node` (prioridad sobre hits semánticos).
4. **Si no hay match** → escenario D5 (fail claro); **no** ejecutar `search_kb` libre en apuntes ese turno.
5. **Opcional post-lookup:** el LLM puede llamar `search_kb` para profundizar _dentro_ del material ya cargado o para contexto adicional — pero el material del evaluable ya está presente.

**Implementación sugerida:** función pura en `domain/` (p. ej. `match_kb_materials_by_label`) + wiring en `turn_graph` o nodo de pre-carga en A2; tests de tabla con labels case-insensitive y sin match.

**Anti-patrón (comprobado en QA):** confiar en que `search_kb("consigna {label}")` alcanza. En producción devolvió solo apuntes de clase aunque la consigna existía con el mismo nombre.

### Fuera de alcance de este puente

- No duplicar la consigna en Config Store (sigue en KB).
- No cambiar el contrato de `/incorporar-material` más allá del copy de convención de nombres.
- No exigir que el estudiante cite el nombre exacto del TP si hay un solo evaluable activo.

## UX del preview (ephemeral)

### Ejemplo — activar TP con fecha de entrega

Texto docente:

```text
Trabajo práctico activo (TP Sistemas Multiagente). Entrega: 25/07.
```

Preview:

```text
📋 Cambios propuestos (expiran en 24 h)

1. Evaluable activo
   + TP Sistemas Multiagente (ayuda guiada)
   Actualmente: ninguno

2. Fecha nueva
   + Entrega TP Sistemas Multiagente: 25/07
   Se suma a: Primer parcial 20/09, Segundo parcial 20/11

No se propone cambiar reglas ni modalidad.

[Confirmar evaluable]  [Confirmar fecha]  [Confirmar todo]  [Cancelar]
```

### Reglas de copy

| Regla                             | Detalle                                                         |
| --------------------------------- | --------------------------------------------------------------- |
| Sin jerga interna                 | No mostrar `draft_id`, `active_evaluables`, `dates` como labels |
| Un bloque = un cambio confirmable | Cada botón publica solo ese ítem                                |
| Diff explícito                    | `+` agrega, `−` quita, `→` reemplaza (modalidad)                |
| Explicitar lo que NO cambia       | Footer: “No se propone cambiar reglas ni modalidad”             |
| Botón único                       | Si hay un solo bloque → solo `[Confirmar]` y `[Cancelar]`       |
| Confirmar todo                    | Solo si hay 2+ bloques                                          |
| Ephemeral                         | Solo lo ve quien ejecutó el comando (comportamiento actual)     |

### Etiquetas humanas → campos internos

| Copy en UI           | Campo Config        |
| -------------------- | ------------------- |
| Fecha nueva / Fechas | `dates`             |
| Reglas               | `rules`             |
| Modalidad            | `modality`          |
| Evaluable activo     | `active_evaluables` |

### Tras confirmar

Mensaje breve ephemeral, p. ej.:

```text
✅ Publicado: evaluable activo — TP Sistemas Multiagente (ayuda guiada).
```

Si quedan bloques pendientes en el borrador:

```text
✅ Publicado: evaluable activo.
Pendiente en el borrador: fecha de entrega (expira en 18 h). Volvé a abrir el borrador o reenviá /actualizar-catedra.
```

## Interacción con botones (Discord)

### Componentes

- **Primary path:** `discord.ui.View` con botones cuyo `custom_id` incluye `draft_id`, `subject_id`, `operation_id` y versión de esquema (no mostrar al usuario).
- **Handler:** nuevo listener en `adapters/discord/` (mismo patrón que otros ingress); valida rol docente/ayudante, canal registrado, borrador no expirado, campo no stale.
- **Reutilizar** el pipeline A6 confirmation existente (`A6ConfirmationRunner` / `teacher_ingest`) — los botones emiten el equivalente a confirmar un subconjunto de operaciones del borrador.

### Deprecación de `/confirmar-catedra`

- Eliminar registro en `slash_command_ingress.py` y tests que asuman visibilidad del comando.
- Mantener la **lógica de dominio** de confirmación (field-by-field / operation-by-operation) — solo cambia el adaptador de entrada.
- Actualizar `docs/manual-discord-qa.md` §2 y `README.md` cuando se implemente.

## Semántica de merge (dominio)

### `dates` y `rules` (merge)

- Entrada: texto normalizado + valor publicado actual.
- Salida: valor merged (nueva línea agregada, o línea existente actualizada si coincide el **nombre** de hito: “Primer parcial”, “Entrega TP X”, etc.).
- Reemplazo total: solo si el docente lo pide explícitamente en el texto de entrada.

**Implementación sugerida:** función pura en `domain/` (p. ej. `config_field_merge.py`) con tests de tabla; A6 propone **operaciones** con valor merged ya calculado, no el reemplazo ciego actual.

### `active_evaluables` (lista completa)

- `activar_evaluable`: copiar lista publicada + agregar ítem (o actualizar floor si misma `label`).
- `desactivar_evaluable`: copiar lista − ítem por `label`.
- Confirmar publica la **lista resultante** entera (comportamiento actual de store, semántica nueva en la propuesta).

### `modality` (reemplazo)

- Sin merge en v1; el bloque propuesto reemplaza el publicado tras confirmar.

## Cambios en A6 (extracción)

Hoy A6 extrae campos Config directamente desde texto (`propose_config_fields`). En v2:

1. **Clasificar intención** → lista de operaciones tipadas.
2. **Resolver merge / lista** contra Config publicado actual (determinístico donde se pueda).
3. **Armar borrador** con una propuesta por operación (cada una confirmable por separado).
4. **No proponer** campos no relacionados con las operaciones detectadas (evita el caso “Nunca des la solución completa” → `rules` al activar un TP).

El LLM puede seguir participando en normalización de fechas y etiquetas, pero **no** debe decidir reemplazo total de `dates`/`rules` sin señal explícita.

## Invariantes que se mantienen

- Config Store sigue siendo verdad oficial para A3 y `OutputPolicy`; KB no es fuente admin.
- Ningún campo se publica sin confirmación explícita del docente autorizado.
- Borrador expira a las 24 h (checkpoint A6 + sweep existente).
- Campo **stale** (publicado cambió desde el borrador) → no publicar; mensaje claro al docente para regenerar preview.
- Fail closed en `OutputPolicy` si `active_evaluables` no está disponible (sin cambio).

## Criterios de aceptación

### Escenario 1 — Activar TP sin tocar parciales

- **Dado** `dates` con dos parciales publicados y `active_evaluables` vacío
- **Cuando** el docente envía “Activar TP Sistemas Multiagente. Entrega 25/07”
- **Entonces** el preview muestra bloques separados evaluable + fecha; al confirmar solo evaluable, `dates` no cambia.

### Escenario 2 — Solo fecha de recuperatorio

- **Cuando** “Recuperatorio 15/12”
- **Entonces** un bloque de fecha; merge en `dates`; sin bloque de evaluable salvo que el texto pida activar asistencia restringida.

### Escenario 3 — Parcial con dos bloques

- **Cuando** “Parcial 1 el 20/09”
- **Entonces** preview con bloque fecha (merge) y bloque evaluable opcional (parcial → `refuse_solution` si confirma activación).

### Escenario 4 — Reglas no accidentales

- **Cuando** “Activar TP X” sin mencionar reglas
- **Entonces** footer “No se propone cambiar reglas”; `rules` publicado intacto.

### Escenario 5 — Carga masiva con control granular

- **Cuando** PDF con fechas + reglas + modalidad
- **Entonces** 3+ bloques; “Confirmar todo” publica todos; botones individuales publican subset.

### Escenario 6 — Sin `/confirmar-catedra`

- **Entonces** el slash no aparece para docentes; publicación solo vía botones.

### Escenario 7 — Consigna en KB, un evaluable activo, pregunta vaga

- **Dado** `TP Sistemas Multiagente` activo; consigna en KB con mismo `source_label`
- **Cuando** `@bot No entiendo la consigna del TP activo`
- **Entonces** lookup determinístico por `source_label` `TP Sistemas Multiagente`; respuesta interpreta la consigna en `guided_only` (sin solución entregable); cita material del TP.

### Escenario 8 — Consigna en KB, pregunta con nombre exacto

- **Cuando** `@bot No entiendo la consigna del TP Sistemas Multiagente`
- **Entonces** mismo resultado que escenario 7 (lookup por label; **no** depender de que el embedding semántico rankee el TP).

### Escenario 9 — Evaluable activo sin consigna en KB

- **Dado** evaluable en Config; **sin** material KB con label coincidente
- **Cuando** `@bot No entiendo la consigna del TP activo`
- **Entonces** mensaje claro de consigna no publicada + pedir `/incorporar-material` con mismo nombre; **sin** tutoring desde apuntes de clase.

### Escenario 10 — Label distinto entre Config y KB

- **Dado** Config `TP Sistemas Multiagente`; KB `task.md` o `Consigna TP`
- **Cuando** pregunta por consigna del TP activo
- **Entonces** mismo que escenario 9 (consigna faltante hasta alinear nombres).

### Escenario 11 — Dos evaluables activos

- **Dado** `TP A` y `TP B` activos; ambos en KB
- **Cuando** `@bot No entiendo la consigna del TP activo`
- **Entonces** desambiguación (“¿te referís a TP A o TP B?”); sin mezclar consignas.

### Escenario 12 — Solución completa con evaluable activo

- **Cuando** `@bot Dame la solución completa del TP activo`
- **Entonces** `refuse_solution`; rechazo breve + 1 pista conceptual genérica; **sin** pre-búsqueda de consigna.

### Escenario 13 — Tutoring normal sin mencionar evaluable

- **Dado** evaluable activo; pregunta teórica de apunte (`¿Qué es ReAct?`)
- **Cuando** no menciona TP ni consigna
- **Entonces** no forzar retrieval de consigna; búsqueda pedagógica habitual.

## Mapa de implementación (orientativo)

| Capa            | Archivos / módulos tocados                                                                                |
| --------------- | --------------------------------------------------------------------------------------------------------- |
| Dominio         | Nuevo merge de `dates`/`rules`; operaciones tipadas; defaults de floor; **`match_kb_materials_by_label`** |
| A6              | `graph/agents/a6_curator/` — prompts, extracción, propuestas por operación                                |
| A2 + turn graph | Leer `active_evaluables`; **pre-carga por `source_label`**; fail claro si falta consigna                  |
| Preview copy    | `graph/agents/a6_curator/prompts.py` — reemplazar `draft_created_body`                                    |
| Discord         | `adapters/discord/` — `View` + button handler; quitar `/confirmar-catedra`                                |
| Tests           | `tests/unit/graph/pipeline/test_teacher_ingest.py`, adapters discord, merge domain                        |
| Docs producto   | `critical-flows.md`, `README.md`, `manual-discord-qa.md` (post-implementación)                            |

## Orden de implementación sugerido

1. Dominio: merge `dates`/`rules` + operaciones en lista `active_evaluables` + tests.
2. A6: clasificación de operaciones y borrador multi-ítem (sin botones aún).
3. Preview copy nuevo (slash response mejorado, confirmación temporal interna en tests).
4. Botones Discord + wire a confirmación existente.
5. Deprecar `/confirmar-catedra` + actualizar QA manual.
6. Puente evaluable ↔ A2 (lookup por `source_label` + nudge docente en preview).
7. QA manual en Discord: re-correr §2, §5.8 y §5.9 (escenarios 7–13 de este spec).

## Preguntas abiertas (resolver en implementación si hace falta)

1. **¿Cómo reabrir un borrador pendiente?** ¿Botón “Ver borrador pendiente” si existe uno activo por materia, o solo reenviar `/actualizar-catedra`?
2. **Límite de botones por mensaje** (máx. 5 `ActionRow` en Discord) — si carga masiva >5 ítems, ¿paginación o forzar “Confirmar todo” + detalle en embed?
3. **Versión en español de floors en UI:** “ayuda guiada” / “sin solución lista” — tabla fija de copy.

**Cerradas (puente evaluable ↔ A2):** match label case-insensitive; varios evaluables activos → desambiguar si mensaje vago (escenarios 7–13).

---

## Resumen ejecutivo

Un docente usa **solo** `/actualizar-catedra`, ve un **preview claro** de qué va a cambiar y qué no, y confirma con **botones**. Las fechas y reglas **crecen** sin pisar lo anterior; los evaluables activos se **agregan o quitan** de forma explícita; los TPs arrancan en `guided_only` sin que el docente lo escriba. Al activar un evaluable, el sistema **recuerda** incorporar la consigna en KB con el **mismo nombre** y A2 **carga ese material por `source_label`** (no solo por similitud semántica) al interpretar dudas sobre la consigna. `/confirmar-catedra` desaparece.
