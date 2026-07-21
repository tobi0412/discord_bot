# Trace LangSmith — ejemplo de turno (A2)

**Trace:** [abrir en LangSmith](https://smith.langchain.com/public/ff93b315-3d53-4652-b5a3-6fb03a75407b/r/019f859c-a77e-76a3-9b93-3a85cb43865d?start_time=2026-07-21T16%3A57%3A44.062591Z)

**Qué pasó:** un estudiante preguntó *“explicame los fundamentos de los LLMs”* en la materia `programacion-imperativa` (canal público). El bot ruteó a A2 (tutoría teórica), buscó en la KB, redactó con fuentes, pasó critique y publicó.

| Métrica | Valor |
| --- | --- |
| Duración | ~19 s |
| Tokens | ~3786 (prompt ~2985 / completion ~801) |
| Costo aprox. | ~USD 0.016 |
| Modelo | `gpt-5.2` |
| Especialista | `a2` |
| Crisis | `none` |
| Modo asistencia | `refuse_solution` |

---

## Cómo leer LangSmith

| En la UI | Significado |
| --- | --- |
| **Trace / LangGraph (raíz)** | Una ejecución completa del grafo orquestador (A1). |
| **run `chain`** | Nodo del grafo o wrapper LangChain. |
| **run `llm`** | Llamada real al modelo. |
| **run `tool`** | Herramienta (acá: `search_kb`). |
| **run `parser`** | Parseo estructurado de la respuesta del LLM. |
| **Input / Output** | Estado que entra/sale de ese paso. |
| **`Runnable*`** | Cableado interno de LangChain (paralelo, assign, fallbacks). Ruido de infra; no es lógica de producto. |

---

## Flujo del turno (orden real)

```text
LangGraph (A1)
├─ begin_turn
├─ a1_router                    → specialist=a2
├─ safety_node                  → crisis_level=none  (~1.5s, 1 LLM)
├─ gate / gate_route            → continuar tutoría
├─ assistance / fan_out         → refuse_solution + despachar a2
├─ a2 (subgrafo)                (~16s, casi todo el costo)
│  ├─ a2_model                  → tool_call search_kb
│  ├─ a2_tools → search_kb      → 2 materiales de la KB
│  ├─ a2_collect
│  ├─ a2_model                  → redacta draft (~13.5s)
│  ├─ a2_critique               → passed=true
│  └─ a2_finalize               → reply final
├─ worker_join / reroute_route  → fragments; sin re-ruteo
├─ crisis_escalation            → no-op (crisis=none)
├─ publish                      → OutputPolicy + Discord (~1.3s)
└─ update_session_state         → STM actualizado
```

---

## Qué es cada nodo

### Raíz — `LangGraph` (orquestador A1)

Entrada:

- `message`: pregunta del estudiante
- `seed_stm`: `null` (no se inyectó STM forzado)
- metadata útil: `subject_id`, `user_id`, `thread_id`, `origin_visibility=public`

Salida relevante:

- `active_specialist=a2`
- `assistance_mode=refuse_solution` (no dar solución evaluable completa)
- `crisis_level=none`
- `routing` → A2
- `fragments` / `executions` → respuesta armada
- `fail_closed_notified=false` (no hubo cierre de emergencia)

---

### `begin_turn`

Limpia / normaliza el estado del turno (routing, executions, fragments, etc.) antes de decidir.

### `a1_router`

Decide a qué especialista va el mensaje.

En este trace:

```text
specialist: a2
task.target: a2
sub_tasks: []
```

Sin sub-tareas: un solo especialista, no se partió el pedido.

### `safety_node` (~1.5 s)

Clasificador de crisis/seguridad. Internamente: LLM + parser estructurado → `{"level": "none"}`.

Resultado de producto: `crisis_level=none` → sigue tutoría normal.

Los hijos `RunnableSequence` / `ChatOpenAI` / `PydanticToolsParser` son solo el mecanismo de structured output; lo que importa es el `level`.

### `gate` + `gate_route`

Puerta post-seguridad: ¿crisis / fail-closed / terminal, o se sigue a asistencia + especialista? Acá continúa.

### `assistance` + `fan_out`

Fija el modo pedagógico (`assistance_mode=refuse_solution`) y despacha el trabajo al especialista ruteado (`a2`).

---

### `a2` — subgrafo del tutor teórico (~16 s)

Acá está casi todo el tiempo y el costo.

| Paso | Qué hace en este trace |
| --- | --- |
| **`a2_model` (1ª)** | Decide que necesita material; hace tool call a `search_kb` con query enriquecida. |
| **`a2_tools` → `search_kb`** | Busca en el KB Store de la materia; recupera 2 materiales (p. ej. *Fundamentos de los LLMs*). |
| **`a2_collect`** | Guarda `materials` / `search_count` en el estado. |
| **`a2_model` (2ª)** | Con el material, redacta el borrador (~13.5 s, ~2949 tokens). Es el paso más caro. |
| **`a2_critique`** | Revisión de calidad/límites: `passed=true` → no hace revise. |
| **`a2_finalize`** | Empaqueta el `reply` (`body`, topic de memoria, modo, `handoff_required=false`). |

Los `route_after_*` son aristas condicionales del subgrafo (¿tools? ¿revise? ¿finalize?).

---

### `worker_join` + `reroute_route`

Junta la respuesta del especialista en `fragments`. `reroute_route` pregunta si hay que re-derivar a otro agente; acá `rerouted=false`.

### `crisis_escalation`

Camino de escalamiento de crisis. Con `crisis_level=none` no hace nada (`crisis_escalation_result=null`).

### `publish` (~1.3 s)

Política de salida + publicador Discord. **Único lugar que escribe a Discord.**  
`publish_results=[{}]` indica que publicó (el payload en el trace viene mínimo).

### `update_session_state`

Actualiza STM de sesión:

- `active_specialist=a2`
- `active_intent` = topic propuesto (“Fundamentos de los LLMs…”)
- `origin_visibility=public`
- `subject_id=programacion-imperativa`

---

## Resumen en una frase

Pedido teórico → A1 rutea a A2 → safety OK → modo “no solución completa” → A2 busca en KB → redacta con fuentes → critique pasa → se publica → se actualiza memoria corta.
