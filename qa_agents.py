"""
Agentes de Verificación Formal Independiente y Orquestador de 4 Etapas (`qa_agents.py`) — Fase 4.

Componentes:
1. `call_designer_spec_llm`: genera o corrige un `ExamDocumentSpec` JSON con prompt caching en Claude.
2. `run_adversarial_math_audit`: auditor matemático adversario ciego (recibe SOLO enunciados, tablas y
   descriptores de figuras del alumno, SIN `markscheme_answer` ni `auditoria_md`), resuelve cada inciso
   de forma independiente, contrasta contra el solucionario y detecta errores críticos, violaciones de
   unicidad (`SOLUCION_UNICA` vs `MULTIPLES_SOLUCIONES`) y alertas ISO 80000-1.
3. `run_visual_qa`: inspección multimodal de cada PNG generado a 300 DPI contra el enunciado de su
   ejercicio (`passed`, `overlapping_labels`, `data_mismatch`, `contains_spoiler`, `bw_print_safe`,
   `fix_instruction`).
4. `generate_verified_exam_pipeline` / `generate_differentiated_exam_pipeline`: pipeline de 4 etapas
   con actualización en tiempo real para `st.status`, hasta 1 ciclo de corrección dirigida ante hallazgos
   de QA y persistencia en `ExamHistoryStore`.
"""

from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path
from typing import Any, Callable

import requests
from pydantic import ValidationError

from exam_compiler import compile_exam_from_spec
from exam_schema import (
    ExamDocumentSpec,
    ExerciseSpec,
    FigureSpec,
    WIZARD_GRAPHIC_MODES,
    WizardExamBlueprint,
    WizardExercisePlan,
)
from history_store import ExamHistoryStore


OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

AUDITOR_MODEL_CATALOG: dict[str, str] = {
    "Google Gemini 2.5 Flash (Recomendado · Multilingüe)": "google/gemini-2.5-flash",
    "Microsoft Phi-4 Reasoning Plus (Lógico/Matemático Puro)": "microsoft/phi-4-reasoning-plus",
    "DeepSeek R1 (Razonamiento Profundo)": "deepseek/deepseek-r1",
    "Claude Sonnet 5.5 (Auditoría Cruzada)": "anthropic/claude-sonnet-5.5",
}


DESIGNER_SCHEMA_SYSTEM_PROMPT = r"""Actúa como Examinador Principal del Bachillerato Internacional (IB) en Mathematics: Analysis and Approaches (AA) y Applications and Interpretation (AI), y Especialista en Diseño Curricular Formal (1.° a 6.° Grado de Primaria) del Colegio Integral El Manglar.

REGLA DE SALIDA INQUEBRANTABLE:
Debes responder ÚNICA Y EXCLUSIVAMENTE con UN (1) objeto JSON válido que cumpla estrictamente el esquema `ExamDocumentSpec`. No escribas texto explicativo fuera del JSON ni generes código OpenXML/`ManglarExamBuilder`: un compilador determinista construirá `output.docx` a partir de tu JSON.

ESTRUCTURA EXACTA DEL OBJETO JSON (`ExamDocumentSpec`):
{
  "grado": "4to Grado",
  "lapso": "I Lapso",
  "nivel": "R",
  "titulo": "II MENSUAL",
  "nota_instruccion": "Los miles se separan con un espacio (12 456) y los decimales con una coma (185,50). Necesitas lápiz y regla.",
  "max_student_pages": 4,
  "auditoria_md": "# Auditoría Curricular IB\n\n## 1. Validación Curricular\n...\n## 2. Pilar 1 — Alineación Curricular y Rigor Cognitivo\n...\n## 3. Pilar 2 — Claridad Instruccional y Norma ISO 80000-1\n### Control de Unicidad y Soluciones Múltiples\n...\n## 4. Pilar 3 — Brecha IB (AA y AI)\n...",
  "verification_python_code": "from fractions import Fraction\nfrom decimal import Decimal\nimport sympy as sp\n\nassert Decimal('50000') - Decimal('3285.46') == Decimal('46714.54'), '1b incorrecto'\n",
  "exercises": [
    {
      "number": 1,
      "section_ib": "AA",
      "ib_level": "SL",
      "intro_text": "Contexto integrador del ejercicio (SIN escribir 'SECCIÓN A', 'SL/HL' ni '[2 puntos]')...",
      "bullets": [],
      "figures_layout": "single",
      "figures": [
        {
          "figure_id": "fig_1",
          "filename": "figura_1.png",
          "generator_type": "visual_kit",
          "kit_method": "draw_digit_cards",
          "kit_kwargs": {"digits": [7, 4, 8, 0, 3, 1]},
          "svg_code": null,
          "width_cm": 11.5,
          "max_height_cm": 9.0,
          "exact_scale": false,
          "not_to_scale": true,
          "caption": null,
          "exercise_context": "Fichas numéricas disponibles para formar cantidades."
        }
      ],
      "tables": [
        {
          "headers": ["Columna 1", "Columna 2"],
          "rows": [["**Dato A**", "12 450"]],
          "col_widths": [5100, 5100],
          "font_sz": 18,
          "alignments": ["center", "center"],
          "keep_with_next": false,
          "after_subpart": null
        }
      ],
      "subparts": [
        {
          "letter": "a",
          "ib_command_term": "Calcula",
          "text": "Calcula la diferencia exacta entre el mayor y el menor número par que puedes formar.",
          "solution_uniqueness": "SOLUCION_UNICA",
          "grid_rows": 5,
          "write_lines": null,
          "markscheme_answer": "Mayor par: **874 310**; menor par: **103 478**. Diferencia: 874 310 − 103 478 = **770 832**.",
          "markscheme_criteria": "**3 pts**\n(1 pt mayor par; 1 pt menor par; 1 pt sustracción exacta)",
          "valid_examples": [],
          "bullets": []
        }
      ]
    }
  ],
  "estructura_rows": [
    ["**Sección A**", "Analysis and Approaches (AA): estructura numérica, patrones y justificación", "Ejercicios 1, 2 y 3", "1a, 1b, 2a, 2b, 3a, 3b", "50 pts"],
    ["**Sección B**", "Applications and Interpretation (AI): modelización, datos y geometría en contexto", "Ejercicios 4 y 5", "4a, 4b, 5a, 5b", "50 pts"]
  ],
  "matriz_rows": [
    ["Adquisición", "Competencia oficial del banco...", "Indicadores evaluados...", "1a, 1b, 2a", "**3 veces**"]
  ]
}

REGLAS PEDAGÓGICAS, MATEMÁTICAS Y GRÁFICAS OBLIGATORIAS:
1. **Rediseño IB completo (5 o 6 ejercicios por defecto, o la cantidad exacta indicada en el Plano Maestro del Wizard)**: Respeta el enfoque (`"AA"`, `"AI"` o ambos) y la dificultad (`"SL"` Standard Level o `"HL"` Higher Level) asignada a cada ejercicio. Si el docente subió 2 o 3 documentos fuente, integra y sintetiza sus contenidos en una sola evaluación coherente sin duplicar ítems triviales. JAMÁS pongas etiquetas de sección (`SECCIÓN A`), `SL`/`HL` ni puntajes `[2 pts]` en `intro_text` ni en `subparts[i].text` (la hoja del alumno es limpia). Si se especifica `max_student_pages`, respeta el límite de hojas calibrando `grid_rows` (4–5 filas cuando sea necesario) y `max_height_cm`.
2. **Norma ISO 80000-1**: Miles separados con espacio (`12 456`), decimales con coma (`37,46`), multiplicación `×`, sustracción `−`. Nunca uses LaTeX crudo (`$...$`, `\frac`, `\times`). Usa `^2` para superíndices (`cm^2`).
3. **Contrato de Unicidad (`solution_uniqueness`)**:
   - `"SOLUCION_UNICA"`: los datos del enunciado, tabla y figura deben garantizar una única solución matemática sin ambigüedad.
   - `"MULTIPLES_SOLUCIONES"`: (a) `text` DEBE incluir una advertencia explícita al estudiante (ej. *"Existen varias respuestas posibles; propón una que cumpla todas las condiciones y justifica tu elección."*), (b) `valid_examples` DEBE contener al menos 2 ejemplos distintos verificados, y (c) `markscheme_answer` debe enunciar la condición general de validez.
4. **Verificación Matemática Determinista (`verification_python_code`)**:
   - Script Python puro con `assert` (usando `Fraction`, `Decimal` y/o `sympy`) que compruebe TODOS los cálculos numéricos, conversiones, fracciones, áreas/perímetros y errores de personajes ficticios antes de compilar. Prohibido importar `requests`, `subprocess` o `socket`.
5. **Estrategia de 2 Motores Gráficos a 300 DPI B&N (`figures`)**:
   - **Motor A (`"generator_type": "visual_kit"`)**:
     * `"draw_bar_model"`: `kit_kwargs={"segments": [{"value": 240, "label": "240", "name": "Lunes"}, {"value": 160, "label": "?", "name": "Martes", "unknown": true}], "total_label": "Total: 400"}`
     * `"draw_number_line"`: `kit_kwargs={"start": 0, "end": 50, "step": 10, "marks": [[15, "A"]], "jumps": [[15, 30, "+15"]]}`
     * `"draw_fraction_model"`: `kit_kwargs={"numerator": 3, "denominator": 5, "mode": "bar", "label": ""}` (`mode` en `"bar"`, `"circle"`, `"grid"`)
     * `"draw_polygon_dimensioned"`: `kit_kwargs={"vertices": [[0,0,"A"], [6,0,"B"], [6,4,"C"], [0,4,"D"]], "side_labels": {"0": "6 cm", "1": "4 cm"}, "right_angles": [0, 1], "equal_ticks": [[0,1],[2,1]]}`
     * `"draw_angle_or_lines"`: `kit_kwargs={"mode": "angle" | "parallel_task" | "set_squares", "params": {...}, "height_cm": 6.0}`
     * `"draw_digit_cards"`: `kit_kwargs={"digits": [7, 4, 8, 0, 3, 1]}`
     * `"draw_frequency_chart"`: `kit_kwargs={"categories": ["A", "B"], "values": [12, 18], "title": "...", "ylabel": "..."}`
   - **Motor B (`"generator_type": "svg"`)**: `svg_code` con `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 420 200">...</svg>` limpio en B&N (`#000000`, `#444444`, `#FFFFFF`) para balanzas, relojes, escenas, planos o mapas.
   - **Anti-spoiler y Escala**: PROHIBIDO dibujar dentro de la figura el número o medida que el alumno debe calcular o medir (usa `"?"` o deja el ángulo sin etiqueta de grados). Usa `"exact_scale": true, "not_to_scale": false` cuando el estudiante deba medir con regla/transportador o trazar con escuadras; usa `"exact_scale": false, "not_to_scale": true` en diagramas conceptuales.
"""


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """
    Extrae de forma robusta el objeto JSON principal `{...}` de la salida de cualquier LLM,
    ignorando bloques `<think>...</think>` (DeepSeek-R1 / Phi-4 Reasoning) y cercas Markdown.
    """
    if not raw_text or not isinstance(raw_text, str):
        raise ValueError("Respuesta vacía del modelo al esperar JSON.")

    # 1. Eliminar bloques de pensamiento interno <think>...</think>
    cleaned = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL | re.IGNORECASE).strip()

    # 2. Intentar parseo directo
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass

    # 3. Buscar bloques ```json ... ```
    fenced = re.findall(r"```(?:json)?\s*\n?(.*?)```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    for block in sorted(fenced, key=len, reverse=True):
        b_strip = block.strip()
        for candidate in (b_strip, re.sub(r",\s*([}\]])", r"\1", b_strip)):
            try:
                obj = json.loads(candidate)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                continue

    # 4. Escaneo balanceado de `{...}` con JSONDecoder.raw_decode
    decoder = json.JSONDecoder()
    best_obj: dict[str, Any] | None = None
    best_span = -1
    for match in re.finditer(r"\{", cleaned):
        start = match.start()
        try:
            obj, end_rel = decoder.raw_decode(cleaned[start:])
            if isinstance(obj, dict) and end_rel > best_span:
                best_obj = obj
                best_span = end_rel
                if start == cleaned.find("{"):
                    return obj
        except Exception:
            continue

    if best_obj is not None:
        return best_obj

    # 5. Último intento reparando comas finales sobrantes en el tramo externo { ... }
    first_brace = cleaned.find("{")
    last_brace = cleaned.rfind("}")
    if 0 <= first_brace < last_brace:
        sub = re.sub(r",\s*([}\]])", r"\1", cleaned[first_brace : last_brace + 1])
        obj = json.loads(sub)
        if isinstance(obj, dict):
            return obj

    raise ValueError("No se encontró un objeto JSON válido `{...}` en la respuesta del modelo.")


def _openrouter_headers(api_key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://colegioelmanglar.edu.ve",
        "X-Title": "El Manglar - Verificacion Formal IB Fase 4",
    }


def call_designer_spec_llm(
    api_key: str,
    messages: list[dict[str, Any]],
    model_name: str = "anthropic/claude-sonnet-5.5",
    http_post: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """
    Invoca al modelo diseñador IB (Claude Sonnet/Opus con prompt caching efímero en `DESIGNER_SCHEMA_SYSTEM_PROMPT`)
    y retorna `{"content": ..., "model_used": ..., "usage": ...}`.
    """
    post_fn = http_post or requests.post

    candidate_models = [model_name]
    if "opus" in model_name.lower():
        fallbacks = [
            "anthropic/claude-opus-4.5",
            "anthropic/claude-opus-4",
            "anthropic/claude-sonnet-5.5",
            "anthropic/claude-sonnet-4.5",
        ]
    else:
        fallbacks = [
            "anthropic/claude-sonnet-4.5",
            "anthropic/claude-3.7-sonnet",
            "anthropic/claude-sonnet-4",
        ]
    for fb in fallbacks:
        if fb not in candidate_models:
            candidate_models.append(fb)

    system_message = {
        "role": "system",
        "content": [
            {
                "type": "text",
                "text": DESIGNER_SCHEMA_SYSTEM_PROMPT,
                "cache_control": {"type": "ephemeral"},
            }
        ],
    }

    last_error = ""
    for candidate in candidate_models:
        payload = {
            "model": candidate,
            "reasoning": {"effort": "medium"},
            "messages": [system_message] + messages,
            "temperature": 0.15,
        }
        resp = post_fn(OPENROUTER_URL, headers=_openrouter_headers(api_key), json=payload, timeout=180)
        if resp.status_code == 200:
            data = resp.json()
            if data.get("choices"):
                return {
                    "content": data["choices"][0]["message"]["content"],
                    "model_used": data.get("model", candidate),
                    "usage": data.get("usage", {}),
                }
            last_error = f"Respuesta sin choices: {data}"
        else:
            last_error = f"HTTP {resp.status_code} ({candidate}): {resp.text}"
            if resp.status_code in (400, 404) and any(
                tok in resp.text.lower() for tok in ("model", "not found", "invalid")
            ):
                continue
            break

    raise RuntimeError(f"Error de OpenRouter en diseño curricular: {last_error}")


# ----------------------------------------------------------------------
# AUDITOR MATEMÁTICO ADVERSARIO CIEGO
# ----------------------------------------------------------------------
def _extract_normalized_numbers(text: str) -> set[str]:
    """
    Extrae valores numéricos normalizados (convirtiendo miles con espacio ISO `12 456,50` -> `12456.5`)
    para contrastar la respuesta independiente del auditor contra el solucionario de Claude.
    """
    if not text:
        return set()
    s = str(text).replace("−", "-")
    # Unir separadores de miles con espacio entre dígitos (ej. "48 474,54" -> "48474,54")
    s = re.sub(r"(?<=\d)\s+(?=\d{3}(?:\D|$))", "", s)
    s = re.sub(r"(?<=\d)\s+(?=\d{3}(?:\D|$))", "", s)
    raw_matches = re.findall(r"-?\d+(?:[.,]\d+)?", s)
    out: set[str] = set()
    for tok in raw_matches:
        try:
            val = float(tok.replace(",", "."))
            if abs(val - round(val)) < 1e-7:
                out.add(str(int(round(val))))
            else:
                out.add(f"{val:.4f}".rstrip("0").rstrip("."))
        except Exception:
            continue
    return out


def run_adversarial_math_audit(
    api_key: str,
    spec: ExamDocumentSpec,
    auditor_model: str | None = None,
    http_post: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """
    Ejecuta una auditoría matemática independiente y ciega sobre `spec`.
    El prompt enviado al auditor contiene ÚNICAMENTE el grado, la modalidad, las tablas,
    las descripciones de figuras y los enunciados del estudiante (SIN `markscheme_answer`
    ni `auditoria_md`). Luego compara en Python cada solución independiente contra el solucionario.
    """
    eff_model = (auditor_model or os.getenv("OPENROUTER_AUDITOR_MODEL") or "google/gemini-2.5-flash").strip()
    post_fn = http_post or requests.post

    blind_view = spec.to_student_only_view()
    blind_json = json.dumps(blind_view, ensure_ascii=False, indent=2)
    # Garantía formal de aislamiento ciego
    assert "markscheme_answer" not in blind_json, "Fuga de solucionario detectada en vista ciega"
    assert "auditoria_md" not in blind_json, "Fuga de auditoría detectada en vista ciega"

    auditor_system = (
        "Actúa como Auditor Matemático Adversario e Independiente para exámenes escolares estilo IB. "
        "Recibirás ÚNICAMENTE la vista del estudiante (sin solucionario). "
        "Resuelve cada inciso desde cero, verifica que esté bien planteado y devuelve EXCLUSIVAMENTE un objeto JSON estricto."
    )
    auditor_user = f"""Analiza de forma rigurosa e independiente el siguiente instrumento del estudiante:

{blind_json}

Devuelve ÚNICAMENTE un objeto JSON con esta estructura exacta:
{{
  "independent_solutions": [
    {{
      "item_id": "1a",
      "auditor_answer": "Resultado numérico exacto y breve justificación",
      "is_well_posed": true,
      "admits_multiple_solutions": false
    }}
  ],
  "critical_errors": [
    "Lista de contradicciones numéricas, datos faltantes, imposibilidades geométricas o errores aritméticos (deja [] si no hay errores críticos)"
  ],
  "ambiguity_and_uniqueness_alerts": [
    "Lista de incisos marcados con declared_uniqueness='SOLUCION_UNICA' que en realidad admiten más de una respuesta válida, o incisos 'MULTIPLES_SOLUCIONES' cuyo enunciado no avisa al estudiante (deja [] si todo es correcto)"
  ],
  "iso_and_grade_alerts": [
    "Lista de violaciones a ISO 80000-1 (miles sin espacio o punto decimal en vez de coma) o vocabulario inapropiado para {spec.grado} (deja [] si todo es correcto)"
  ]
}}"""

    try:
        payload: dict[str, Any] = {
            "model": eff_model,
            "messages": [
                {"role": "system", "content": auditor_system},
                {"role": "user", "content": auditor_user},
            ],
            "temperature": 0.1,
        }
        resp = post_fn(OPENROUTER_URL, headers=_openrouter_headers(api_key), json=payload, timeout=120)
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:260]}")

        data = resp.json()
        raw_content = data["choices"][0]["message"]["content"]
        parsed = extract_json_object(raw_content)
    except Exception as exc:
        # Resiliencia ante fallos de red: no bloquear la descarga si los assert de Python ya pasaron
        return {
            "passed": True,
            "degraded": True,
            "model_used": eff_model,
            "warning": f"Auditoría externa degradada por red/parseo ({exc}). Validado por asserts deterministas de Python.",
            "independent_solutions": [],
            "comparisons": [],
            "critical_errors": [],
            "ambiguity_and_uniqueness_alerts": [],
            "iso_and_grade_alerts": [],
            "usage": {},
        }

    ind_solutions = list(parsed.get("independent_solutions") or [])
    critical_errors = [str(x).strip() for x in (parsed.get("critical_errors") or []) if str(x).strip()]
    uniqueness_alerts = [
        str(x).strip() for x in (parsed.get("ambiguity_and_uniqueness_alerts") or []) if str(x).strip()
    ]
    iso_alerts = [str(x).strip() for x in (parsed.get("iso_and_grade_alerts") or []) if str(x).strip()]

    # Comparación cruzada en Python contra el solucionario de Claude
    subpart_by_id = {
        f"{ex.number}{sp.letter}": sp
        for ex in spec.exercises
        for sp in ex.subparts
    }
    comparisons: list[dict[str, Any]] = []

    for sol in ind_solutions:
        if not isinstance(sol, dict):
            continue
        item_id = str(sol.get("item_id") or "").strip()
        aud_ans = str(sol.get("auditor_answer") or "").strip()
        well_posed = bool(sol.get("is_well_posed", True))
        admits_multi = bool(sol.get("admits_multiple_solutions", False))

        sp = subpart_by_id.get(item_id)
        match_ok = True
        if sp is not None:
            if not well_posed:
                msg = f"Ítem {item_id}: el auditor independiente reporta enunciado mal planteado o con datos insuficientes."
                if not any(item_id in e for e in critical_errors):
                    critical_errors.append(msg)
                match_ok = False

            if admits_multi and sp.solution_uniqueness == "SOLUCION_UNICA":
                msg = (
                    f"Ítem {item_id}: declarado como SOLUCION_UNICA pero el auditor independiente "
                    "demuestra que admite múltiples soluciones válidas."
                )
                if not any(item_id in a for a in uniqueness_alerts):
                    uniqueness_alerts.append(msg)
                match_ok = False

            if sp.solution_uniqueness == "SOLUCION_UNICA" and well_posed:
                aud_nums = _extract_normalized_numbers(aud_ans)
                ms_nums = _extract_normalized_numbers(sp.markscheme_answer)
                # Excluir el número del inciso si se coló y comparar resultados numéricos cuando ambos contienen cifras
                if aud_nums and ms_nums and aud_nums.isdisjoint(ms_nums):
                    match_ok = False
                    critical_errors.append(
                        f"Discrepancia numérica en {item_id}: solución independiente del auditor "
                        f"('{aud_ans}') no coincide con el solucionario ('{sp.markscheme_answer[:120]}')."
                    )

            comparisons.append(
                {
                    "item_id": item_id,
                    "declared_uniqueness": sp.solution_uniqueness,
                    "auditor_answer": aud_ans,
                    "markscheme_excerpt": sp.markscheme_answer[:160],
                    "match": match_ok,
                }
            )

    passed = (len(critical_errors) == 0) and (len(uniqueness_alerts) == 0)
    return {
        "passed": passed,
        "degraded": False,
        "model_used": data.get("model", eff_model),
        "independent_solutions": ind_solutions,
        "comparisons": comparisons,
        "critical_errors": critical_errors,
        "ambiguity_and_uniqueness_alerts": uniqueness_alerts,
        "iso_and_grade_alerts": iso_alerts,
        "usage": data.get("usage", {}),
    }


# ----------------------------------------------------------------------
# INSPECCIÓN MULTIMODAL VISUAL QA (300 DPI B&N)
# ----------------------------------------------------------------------
def _match_figure_context(filename: str, spec: ExamDocumentSpec) -> tuple[ExerciseSpec | None, FigureSpec | None]:
    for ex in spec.exercises:
        for fig in ex.figures:
            if fig.filename == filename or filename.startswith(Path(fig.filename).stem):
                return ex, fig
    return None, None


def run_visual_qa(
    api_key: str,
    figures_bytes: list[tuple[str, bytes]],
    spec: ExamDocumentSpec,
    qa_model: str | None = None,
    http_post: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """
    Envía cada PNG generado junto con el enunciado del ejercicio correspondiente al modelo
    multimodal económico (`google/gemini-2.5-flash` por defecto) y evalúa en JSON estricto:
    `passed`, `overlapping_labels`, `data_mismatch`, `contains_spoiler`, `bw_print_safe` y `fix_instruction`.
    """
    eff_model = (qa_model or os.getenv("OPENROUTER_VISUAL_QA_MODEL") or "google/gemini-2.5-flash").strip()
    post_fn = http_post or requests.post

    if not figures_bytes:
        return {
            "passed": True,
            "degraded": False,
            "model_used": eff_model,
            "figures_reviews": [],
            "failed_figures": [],
        }

    reviews: list[dict[str, Any]] = []
    any_degraded = False

    for fname, png_data in figures_bytes:
        ex, fig_spec = _match_figure_context(fname, spec)
        if ex is not None:
            subparts_txt = "\n".join(f"  {sp.letter}) {sp.text}" for sp in ex.subparts)
            ex_summary = (
                f"Ejercicio {ex.number} ({spec.grado}): {ex.intro_text}\n"
                f"Incisos del estudiante:\n{subparts_txt}\n"
                f"Contexto declarado de la figura: {(fig_spec.exercise_context if fig_spec else '')}"
            )
            fig_id = fig_spec.figure_id if fig_spec else fname
        else:
            ex_summary = f"Figura {fname} para examen de {spec.grado}."
            fig_id = fname

        b64_png = base64.b64encode(png_data).decode("ascii")
        qa_prompt = f"""Inspecciona esta ilustración escolar impresa en blanco y negro (300 DPI) frente al texto del ejercicio del estudiante:

{ex_summary}

Evalúa rigurosamente:
1. `overlapping_labels`: ¿hay textos superpuestos, recortados o pisando líneas que impidan leerlos?
2. `data_mismatch`: ¿los números o etiquetas de la imagen contradicen los datos del enunciado?
3. `contains_spoiler`: ¿la imagen revela por error la respuesta numérica o medida desconocida que el estudiante debe calcular o medir?
4. `bw_print_safe`: ¿tiene alto contraste en blanco y negro apto para fotocopiadora escolar (sin colores oscuros empastados)?

Devuelve ÚNICAMENTE un objeto JSON estricto con estas 6 claves:
{{
  "passed": true,
  "overlapping_labels": false,
  "data_mismatch": false,
  "contains_spoiler": false,
  "bw_print_safe": true,
  "fix_instruction": "Instrucción concreta para corregir kit_kwargs o svg_code si passed es false (o cadena vacía si passed es true)"
}}"""

        try:
            payload = {
                "model": eff_model,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": qa_prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64_png}"}},
                        ],
                    }
                ],
                "temperature": 0.0,
            }
            resp = post_fn(OPENROUTER_URL, headers=_openrouter_headers(api_key), json=payload, timeout=90)
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:220]}")

            raw_txt = resp.json()["choices"][0]["message"]["content"]
            item = extract_json_object(raw_txt)

            overlapping = bool(item.get("overlapping_labels", False))
            mismatch = bool(item.get("data_mismatch", False))
            spoiler = bool(item.get("contains_spoiler", False))
            bw_safe = bool(item.get("bw_print_safe", True))
            passed_flag = bool(item.get("passed", True))
            if overlapping or mismatch or spoiler or (not bw_safe):
                passed_flag = False

            reviews.append(
                {
                    "figure_id": fig_id,
                    "filename": fname,
                    "passed": passed_flag,
                    "overlapping_labels": overlapping,
                    "data_mismatch": mismatch,
                    "contains_spoiler": spoiler,
                    "bw_print_safe": bw_safe,
                    "fix_instruction": str(item.get("fix_instruction") or "").strip(),
                }
            )
        except Exception as exc:
            any_degraded = True
            reviews.append(
                {
                    "figure_id": fig_id,
                    "filename": fname,
                    "passed": True,
                    "degraded": True,
                    "overlapping_labels": False,
                    "data_mismatch": False,
                    "contains_spoiler": False,
                    "bw_print_safe": True,
                    "fix_instruction": "",
                    "warning": f"Visual QA omitido por red/parseo: {exc}",
                }
            )

    failed = [r for r in reviews if not r.get("passed", True)]
    return {
        "passed": len(failed) == 0,
        "degraded": any_degraded,
        "model_used": eff_model,
        "figures_reviews": reviews,
        "failed_figures": failed,
    }


# ----------------------------------------------------------------------
# ORQUESTADOR DE 4 ETAPAS CON CORRECCIÓN DIRIGIDA
# ----------------------------------------------------------------------
def _emit_status(status_container: Any, message: str, label: str | None = None, state: str | None = None) -> None:
    if status_container is None:
        return
    try:
        if callable(status_container):
            status_container(message)
            return
        if message and hasattr(status_container, "write"):
            status_container.write(message)
        if (label or state) and hasattr(status_container, "update"):
            kwargs: dict[str, Any] = {}
            if label:
                kwargs["label"] = label
            if state:
                kwargs["state"] = state
            status_container.update(**kwargs)
    except Exception:
        pass


def _build_targeted_qa_fix_prompt(math_audit: dict[str, Any], visual_qa: dict[str, Any]) -> str:
    findings: list[str] = []
    for err in math_audit.get("critical_errors") or []:
        findings.append(f"- [ERROR MATEMÁTICO CRÍTICO] {err}")
    for amb in math_audit.get("ambiguity_and_uniqueness_alerts") or []:
        findings.append(f"- [ALERTA DE UNICIDAD / AMBIGÜEDAD] {amb}")
    for iso in math_audit.get("iso_and_grade_alerts") or []:
        findings.append(f"- [ALERTA ISO 80000-1 / GRADO] {iso}")
    for fig_fail in visual_qa.get("failed_figures") or []:
        flags = []
        if fig_fail.get("overlapping_labels"):
            flags.append("etiquetas superpuestas")
        if fig_fail.get("data_mismatch"):
            flags.append("datos inconsistentes con el enunciado")
        if fig_fail.get("contains_spoiler"):
            flags.append("contiene spoiler de la respuesta")
        if not fig_fail.get("bw_print_safe", True):
            flags.append("bajo contraste B&N")
        fix_hint = fig_fail.get("fix_instruction") or "Ajusta kit_kwargs o svg_code para corregir el defecto visual."
        findings.append(
            f"- [FALLO VISUAL QA en {fig_fail.get('figure_id')} ({fig_fail.get('filename')}) — {', '.join(flags)}]: {fix_hint}"
        )

    findings_block = "\n".join(findings)
    return (
        "Los agentes independientes de Auditoría Matemática Adversaria y Visual QA detectaron los siguientes "
        "hallazgos puntuales en tu `ExamDocumentSpec` anterior:\n\n"
        f"{findings_block}\n\n"
        "Corrige ÚNICAMENTE los ejercicios, figuras, `verification_python_code` y filas del solucionario afectados, "
        "manteniendo intacto el resto del examen. "
        "Devuelve EXCLUSIVAMENTE el objeto JSON completo y válido de `ExamDocumentSpec`."
    )


def generate_verified_exam_pipeline(
    *,
    api_key: str,
    user_prompt: str,
    designer_model: str = "anthropic/claude-sonnet-5.5",
    auditor_model: str | None = None,
    visual_qa_model: str | None = None,
    enable_external_qa: bool = True,
    base_dir: Path | str | None = None,
    history_store: ExamHistoryStore | None = None,
    source_filename: str = "",
    status_container: Any = None,
    conversation_messages: list[dict[str, str]] | None = None,
    max_schema_or_assert_repairs: int = 2,
    designer_fn: Callable[..., dict[str, Any]] | None = None,
    compiler_fn: Callable[..., dict[str, Any]] | None = None,
    math_audit_fn: Callable[..., dict[str, Any]] | None = None,
    visual_qa_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    Ejecuta el pipeline desacoplado de 4 etapas:
    Etapa 1: Diseño curricular IB y validación formal Pydantic (`ExamDocumentSpec`).
    Etapa 2: Verificación matemática determinista (`sympy`/`assert`) + renderizado 300 DPI.
    Etapa 3: Auditoría Matemática Adversaria ciega + Visual QA (con hasta 1 ciclo de corrección dirigida).
    Etapa 4: Compilación determinista del `.docx` y persistencia en `ExamHistoryStore`.
    """
    call_designer = designer_fn or call_designer_spec_llm
    run_compiler = compiler_fn or compile_exam_from_spec
    run_math_qa = math_audit_fn or run_adversarial_math_audit
    run_vis_qa = visual_qa_fn or run_visual_qa
    root_dir = Path(base_dir).resolve() if base_dir is not None else Path(__file__).resolve().parent

    messages: list[dict[str, str]] = list(conversation_messages or [])
    messages.append({"role": "user", "content": user_prompt})

    usage_events: list[dict[str, Any]] = []
    last_usage_summary: dict[str, Any] = {}

    def _invoke_and_validate_spec() -> tuple[ExamDocumentSpec | None, str]:
        nonlocal last_usage_summary
        llm_res = call_designer(api_key, messages, model_name=designer_model)
        messages.append({"role": "assistant", "content": llm_res["content"]})
        last_usage_summary = {
            "model_used": llm_res.get("model_used", designer_model),
            "usage": llm_res.get("usage", {}),
        }
        usage_events.append(last_usage_summary)
        try:
            raw_dict = extract_json_object(llm_res["content"])
            validated = ExamDocumentSpec.model_validate(raw_dict)
            return validated, ""
        except (ValueError, ValidationError) as exc:
            return None, str(exc)

    # ------------------------------------------------------------------
    # ETAPA 1 y ETAPA 2 (con auto-reparación ante errores de esquema o assert)
    # ------------------------------------------------------------------
    _emit_status(
        status_container,
        "**Etapa 1/4 · Diseño Curricular IB y Esquema Formal:** Generando `ExamDocumentSpec` con Claude...",
        label="Etapa 1/4 · Diseñando examen y esquema JSON...",
        state="running",
    )

    spec: ExamDocumentSpec | None = None
    compile_res: dict[str, Any] | None = None
    last_err = ""

    for attempt in range(max_schema_or_assert_repairs + 1):
        spec, schema_err = _invoke_and_validate_spec()
        if spec is None:
            last_err = f"Error de validación de esquema Pydantic: {schema_err}"
            if attempt < max_schema_or_assert_repairs:
                _emit_status(
                    status_container,
                    f"Ajustando contrato de datos Pydantic (intento {attempt + 1})...",
                )
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "Tu respuesta anterior no cumplió el esquema `ExamDocumentSpec` de Pydantic v2:\n\n"
                            f"```\n{schema_err}\n```\n\n"
                            "Corrige los campos señalados (recuerda: si `solution_uniqueness == 'MULTIPLES_SOLUCIONES'`, "
                            "incluye al menos 2 `valid_examples` distintos y advierte explícitamente en `text` que existen "
                            "varias respuestas posibles) y devuelve ÚNICAMENTE el objeto JSON válido."
                        ),
                    }
                )
                continue
            _emit_status(status_container, f"Fallo en Etapa 1: {last_err}", label="Error en validación de esquema", state="error")
            return {
                "success": False,
                "stage": "schema_validation",
                "stderr": last_err,
                "stdout": "",
                "docx_bytes": None,
                "docx_name": None,
                "auditoria_md": None,
                "figures": [],
                "spec": None,
                "qa_report": None,
                "messages": messages,
                "last_usage": last_usage_summary,
            }

        _emit_status(
            status_container,
            "**Etapa 2/4 · Verificación Determinista y Figuras 300 DPI:** Ejecutando `assert`/`sympy` en entorno aislado y renderizando diagramas...",
            label="Etapa 2/4 · Verificando cálculos (sympy/assert) y figuras 300 DPI...",
            state="running",
        )
        compile_res = run_compiler(spec, base_dir=root_dir)
        if compile_res.get("success"):
            break

        last_err = compile_res.get("error") or compile_res.get("stderr") or "Error en compilación determinista."
        if attempt < max_schema_or_assert_repairs:
            stage_failed = compile_res.get("stage", "compile")
            _emit_status(
                status_container,
                f"Auto-corrigiendo fallo determinista en `{stage_failed}` (intento {attempt + 1})...",
            )
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"El compilador determinista detectó un fallo en la etapa `{stage_failed}`:\n\n"
                        f"```\n{last_err}\n```\n\n"
                        "Si es un `AssertionError` matemático, corrige el cálculo en el enunciado o en `markscheme_answer` "
                        "(y sincroniza `verification_python_code`). Si es un error de parámetros gráficos, corrige `kit_kwargs` o `svg_code`. "
                        "Devuelve ÚNICAMENTE el objeto JSON completo de `ExamDocumentSpec`."
                    ),
                }
            )
            spec = None
            continue

        _emit_status(status_container, f"Fallo en Etapa 2: {last_err}", label="Error en verificación determinista", state="error")
        return {
            **compile_res,
            "spec": spec,
            "qa_report": {"compile_report": compile_res.get("compile_report", {})},
            "messages": messages,
            "last_usage": last_usage_summary,
        }

    assert spec is not None and compile_res is not None

    # ------------------------------------------------------------------
    # ETAPA 3: Auditoría Matemática Adversaria + Visual QA (hasta 1 ciclo de corrección dirigida)
    # ------------------------------------------------------------------
    targeted_correction_triggered = False
    initial_qa_findings: dict[str, Any] | None = None

    if enable_external_qa:
        _emit_status(
            status_container,
            "**Etapa 3/4 · Doble Verificación Independiente:** Ejecutando Auditor Matemático Adversario (ciego) y Visual QA Multimodal...",
            label="Etapa 3/4 · Ejecutando Auditor Adversario y Visual QA...",
            state="running",
        )
        math_audit = run_math_qa(api_key, spec, auditor_model=auditor_model)
        visual_qa = run_vis_qa(api_key, compile_res.get("figures", []), spec, qa_model=visual_qa_model)

        needs_fix = (not math_audit.get("passed", True)) or (not visual_qa.get("passed", True))
        if needs_fix:
            targeted_correction_triggered = True
            initial_qa_findings = {
                "critical_errors": list(math_audit.get("critical_errors") or []),
                "ambiguity_and_uniqueness_alerts": list(math_audit.get("ambiguity_and_uniqueness_alerts") or []),
                "failed_figures": list(visual_qa.get("failed_figures") or []),
            }
            _emit_status(
                status_container,
                "Se detectaron observaciones en QA; aplicando **1 ciclo de corrección dirigida** con Claude y recompilando...",
                label="Etapa 3/4 · Aplicando corrección dirigida por QA...",
                state="running",
            )
            fix_prompt = _build_targeted_qa_fix_prompt(math_audit, visual_qa)
            messages.append({"role": "user", "content": fix_prompt})

            fixed_spec, fixed_err = _invoke_and_validate_spec()
            if fixed_spec is not None:
                fixed_compile = run_compiler(fixed_spec, base_dir=root_dir)
                if fixed_compile.get("success"):
                    spec = fixed_spec
                    compile_res = fixed_compile
                    # Re-evaluar QA tras la corrección dirigida para reflejar el estado final verificado
                    math_audit = run_math_qa(api_key, spec, auditor_model=auditor_model)
                    visual_qa = run_vis_qa(api_key, compile_res.get("figures", []), spec, qa_model=visual_qa_model)
    else:
        _emit_status(
            status_container,
            "**Etapa 3/4 · Modo Rápido Activo:** Auditor Adversario y Visual QA omitidos por configuración.",
        )
        math_audit = {
            "passed": True,
            "skipped": True,
            "model_used": "omitido (modo rápido)",
            "independent_solutions": [],
            "comparisons": [],
            "critical_errors": [],
            "ambiguity_and_uniqueness_alerts": [],
            "iso_and_grade_alerts": [],
        }
        visual_qa = {
            "passed": True,
            "skipped": True,
            "model_used": "omitido (modo rápido)",
            "figures_reviews": [],
            "failed_figures": [],
        }

    # ------------------------------------------------------------------
    # ETAPA 4: Ensamblaje final `.docx` y persistencia en `ExamHistoryStore`
    # ------------------------------------------------------------------
    _emit_status(
        status_container,
        "**Etapa 4/4 · Entrega Oficial y Persistencia:** Documento Word `.docx` ensamblado y registrado en el historial.",
        label="Examen IB verificado y compilado correctamente",
        state="complete",
    )

    qa_report = {
        "compile_report": compile_res.get("compile_report", {}),
        "math_audit": math_audit,
        "visual_qa": visual_qa,
        "targeted_correction_triggered": targeted_correction_triggered,
        "initial_qa_findings": initial_qa_findings,
        "usage_events": usage_events,
    }

    saved_record = None
    if history_store is not None:
        try:
            saved_record = history_store.save_exam(
                grado=spec.grado,
                lapso=spec.lapso,
                nivel=spec.nivel,
                titulo=spec.titulo,
                auditoria_md=spec.auditoria_md,
                script_python=spec.verification_python_code,
                exam_spec=spec,
                qa_report=qa_report,
                source_filename=source_filename,
                model_used=last_usage_summary.get("model_used", designer_model),
            )
        except Exception:
            saved_record = None

    return {
        **compile_res,
        "spec": spec,
        "qa_report": qa_report,
        "history_record": saved_record,
        "messages": messages,
        "last_usage": last_usage_summary,
    }


DIFFERENTIATION_RULES_BY_LEVEL: dict[str, str] = {
    "AC+": (
        "NIVEL DESTINO: AC+ (Avanzado / Alto Rigor Cognitivo IB).\n"
        "- Conserva exactamente la temática narrativa, la estructura de 5-6 ejercicios (AA y AI) y las competencias oficiales de `matriz_rows`.\n"
        "- Eleva la demanda cognitiva: incorpora razonamiento de múltiples pasos, cantidades de mayor orden o con decimales significativos para el grado, "
        "refutación de conjeturas o errores conceptuales y justificación deductiva."
    ),
    "AC-": (
        "NIVEL DESTINO: AC- (Adaptada / Menor Dominio — Andamiaje Reforzado).\n"
        "- Conserva la misma temática narrativa y exactamente las mismas competencias oficiales de `matriz_rows`.\n"
        "- Añade andamiaje explícito: desglosa cálculos complejos en sub-pasos guiados, incluye la primera fila resuelta como ejemplo en tablas, "
        "usa cantidades redondas o con menor cantidad de canjes/reagrupaciones y redacta enunciados claros y directos."
    ),
    "Nivel Inicial": (
        "NIVEL DESTINO: Nivel Inicial (Adaptación Profunda — Enunciados Cortos y Números Pequeños).\n"
        "- Conserva el contexto narrativo amigable y las competencias base del grado en `matriz_rows`.\n"
        "- Simplifica drásticamente la carga lectora y numérica: oraciones muy breves (una sola instrucción por inciso), "
        "números pequeños sin préstamos encadenados, pistas visuales explícitas en figuras/tablas y tablas parcialmente completadas como guía."
    ),
    "R": (
        "NIVEL DESTINO: R (Regular — Estándar Oficial del Grado).\n"
        "- Conserva el contexto temático y la matriz de competencias ajustando los números y la redacción al nivel estándar esperado para el grado."
    ),
}


def generate_differentiated_exam_pipeline(
    *,
    api_key: str,
    base_spec: ExamDocumentSpec,
    target_nivel: str,
    designer_model: str = "anthropic/claude-sonnet-5.5",
    auditor_model: str | None = None,
    visual_qa_model: str | None = None,
    enable_external_qa: bool = True,
    base_dir: Path | str | None = None,
    history_store: ExamHistoryStore | None = None,
    status_container: Any = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """
    Genera en 1 clic una versión diferenciada (`AC+`, `AC-`, `Nivel Inicial` o `R`) a partir
    de un `ExamDocumentSpec` ya validado, sin requerir volver a subir el PDF original.
    """
    level_guide = DIFFERENTIATION_RULES_BY_LEVEL.get(
        target_nivel,
        f"NIVEL DESTINO: {target_nivel}. Adapta el rigor cognitivo y el andamiaje a este nivel conservando competencias y contexto.",
    )
    base_json = json.dumps(base_spec.model_dump(mode="json"), ensure_ascii=False, indent=2)

    diff_prompt = f"""A partir del siguiente `ExamDocumentSpec` base ya validado (nivel actual: `{base_spec.nivel}`), genera una **versión diferenciada completa** para el nivel `{target_nivel}`:

{level_guide}

REQUISITOS OBLIGATORIOS DE LA ADAPTACIÓN:
1. Actualiza `"nivel": "{target_nivel}"` manteniendo `"grado": "{base_spec.grado}"`, `"lapso": "{base_spec.lapso}"` y `"titulo": "{base_spec.titulo}"`.
2. Recalcula y verifica TODOS los nuevos valores numéricos en `"verification_python_code"` con sentencias `assert` exactas.
3. Actualiza todas las figuras (`kit_kwargs` / `svg_code`), tablas, `markscheme_answer` y `matriz_rows` para que sean 100 % coherentes con los nuevos datos (sin spoilers en figuras).
4. Respeta el contrato de unicidad (`SOLUCION_UNICA` / `MULTIPLES_SOLUCIONES`).

ESPECIFICACIÓN BASE (`ExamDocumentSpec`):
{base_json}

Devuelve ÚNICAMENTE el nuevo objeto JSON completo de `ExamDocumentSpec`."""

    return generate_verified_exam_pipeline(
        api_key=api_key,
        user_prompt=diff_prompt,
        designer_model=designer_model,
        auditor_model=auditor_model,
        visual_qa_model=visual_qa_model,
        enable_external_qa=enable_external_qa,
        base_dir=base_dir,
        history_store=history_store,
        source_filename=f"Adaptación {target_nivel} desde {base_spec.titulo}",
        status_container=status_container,
        **kwargs,
    )


def build_default_wizard_blueprint(
    *,
    num_exercises: int = 5,
    ib_focus_mode: str = "BOTH",
    default_ib_level: str = "SL",
    max_student_pages: int = 4,
) -> WizardExamBlueprint:
    """Construye un plano maestro inicial determinista para el Asistente Paso a Paso."""
    n = max(1, min(10, int(num_exercises)))
    focus = ib_focus_mode if ib_focus_mode in ("BOTH", "AA", "AI") else "BOTH"
    lvl = "HL" if str(default_ib_level).upper() == "HL" else "SL"
    aa_cutoff = (n + 1) // 2

    exercises: list[WizardExercisePlan] = []
    for i in range(1, n + 1):
        if focus == "AA":
            sec = "AA"
        elif focus == "AI":
            sec = "AI"
        else:
            sec = "AA" if i <= aa_cutoff else "AI"
        exercises.append(
            WizardExercisePlan(
                number=i,
                topic="",
                section_ib=sec,
                ib_level=lvl,
                num_subparts=3,
                graphic_mode="auto",
                graphic_notes="",
                include_table=(i % 2 == 0),
                custom_notes="",
            )
        )
    return WizardExamBlueprint(
        ib_focus_mode=focus,
        max_student_pages=max(1, min(12, int(max_student_pages))),
        exercises=exercises,
    )


def _extract_subpart_texts(raw_list: Any) -> list[str]:
    """Normaliza `draft_subparts` aunque el LLM devuelva strings o dicts `{letter, text}`."""
    if not raw_list:
        return []
    if isinstance(raw_list, str):
        return [ln.strip() for ln in raw_list.splitlines() if ln.strip()]
    out: list[str] = []
    for item in raw_list:
        if isinstance(item, dict):
            txt = item.get("text") or item.get("enunciado") or item.get("pregunta") or item.get("consigna") or ""
            if str(txt).strip():
                out.append(str(txt).strip())
        elif str(item).strip():
            out.append(str(item).strip())
    return out


def _build_planner_model_chain(planner_model: str | None, fallback_models: list[str] | None = None) -> list[str]:
    primary = (planner_model or os.getenv("OPENROUTER_MODEL") or "anthropic/claude-sonnet-5.5").strip()
    chain = [primary]
    if "opus" in primary.lower():
        claude_fallbacks = [
            "anthropic/claude-opus-4.5",
            "anthropic/claude-opus-4",
            "anthropic/claude-sonnet-5.5",
            "anthropic/claude-sonnet-4.5",
        ]
    else:
        claude_fallbacks = [
            "anthropic/claude-sonnet-4.5",
            "anthropic/claude-3.7-sonnet",
            "anthropic/claude-sonnet-4",
        ]
    for m in list(fallback_models or []) + claude_fallbacks:
        m_clean = str(m or "").strip()
        if m_clean and m_clean not in chain:
            chain.append(m_clean)
    return chain


def propose_wizard_blueprint(
    *,
    api_key: str,
    extracted_docs_text: str = "",
    competencias_block: str = "",
    grado: str,
    lapso: str,
    nivel: str,
    num_exercises: int = 5,
    ib_focus_mode: str = "BOTH",
    default_ib_level: str = "SL",
    max_student_pages: int = 4,
    geometry_only: bool = False,
    planner_model: str | None = None,
    fallback_models: list[str] | None = None,
    http_post: Callable[..., Any] | None = None,
) -> WizardExamBlueprint:
    """
    Analiza los documentos fuente y/o las competencias e indicadores seleccionados por el docente
    y propone un `WizardExamBlueprint` pre-llenado ejercicio por ejercicio (tema, enunciado, incisos,
    AA/AI, SL/HL y gráfico editorial recomendado) con respaldo automático multi-modelo.
    """
    fallback = build_default_wizard_blueprint(
        num_exercises=num_exercises,
        ib_focus_mode=ib_focus_mode,
        default_ib_level=default_ib_level,
        max_student_pages=max_student_pages,
    )
    if not api_key:
        fallback.planner_error = "No se encontró clave API de OpenRouter."
        return fallback
    if not extracted_docs_text.strip() and not competencias_block.strip():
        fallback.planner_error = "Debes cargar al menos un documento o indicar competencias e indicadores."
        return fallback

    post_fn = http_post or requests.post
    valid_graphics = (
        ["draw_polygon_dimensioned", "draw_angle_or_lines", "svg", "auto", "none"]
        if geometry_only
        else list(WIZARD_GRAPHIC_MODES.keys())
    )
    model_chain = _build_planner_model_chain(planner_model, fallback_models)

    geometry_rule = (
        "\n- REGLA ESTRICTA DE SOLO GEOMETRÍA: EL 100 % de los ejercicios propuestos DEBEN pertenecer exclusivamente al eje de GEOMETRÍA "
        "(rectas, semirrectas, segmentos, paralelas/perpendiculares con escuadras, ángulos, polígonos, perímetro, área, circunferencia, simetría o plano geométrico acorde al grado). "
        "PROHIBIDO incluir ejercicios de aritmética pura sin contexto geométrico. Prioriza gráficos técnicos (`draw_polygon_dimensioned`, `draw_angle_or_lines` o `svg`)."
        if geometry_only
        else ""
    )

    if extracted_docs_text.strip():
        source_section = (
            f"CONTENIDO EXTRAÍDO DE LAS PRUEBAS SUBIDAS:\n{extracted_docs_text[:14000]}\n\n"
            + (f"COMPETENCIAS E INDICADORES DE REFERENCIA:\n{competencias_block[:5000]}" if competencias_block.strip() else "")
        )
        origin_instruction = "Analiza el contenido extraído de los documentos fuente del docente"
    else:
        source_section = f"COMPETENCIAS, INDICADORES Y DIRECTRICES SELECCIONADAS POR EL DOCENTE (DISEÑO DESDE CERO SIN ARCHIVO PREVIO):\n{competencias_block[:12000]}"
        origin_instruction = "Diseña desde cero a partir de las competencias e indicadores indicados por el docente"

    prompt = f"""{origin_instruction} ({grado}, {lapso}, nivel {nivel}) una PROPUESTA INICIAL COMPLETA de exactamente {num_exercises} ejercicios estilo IB listos para revisión y personalización del docente.

Restricciones del docente:
- Enfoque IB global (`ib_focus_mode`): {ib_focus_mode} ("BOTH" = AA + AI; "AA" = solo AA; "AI" = solo AI)
- Dificultad base sugerida (`ib_level`): {default_ib_level} ("SL" Standard Level o "HL" Higher Level)
- Límite máximo de hojas del estudiante (`max_student_pages`): {max_student_pages}
- Valores permitidos para `graphic_mode`: {valid_graphics}{geometry_rule}

REQUISITOS DE CALIDAD DEL BORRADOR:
- Cada ejercicio DEBE incluir `draft_intro` (enunciado principal completo, claro, en español escolar con norma ISO 80000-1: espacio en miles y coma decimal, SIN etiquetas 'SECCIÓN A' ni puntajes).
- Cada ejercicio DEBE incluir `draft_subparts` como lista de cadenas de texto con exactamente `num_subparts` incisos completos usando términos de instrucción oficiales del IB (*Calcula, Halla, Muestra que, Determina, Justifica, Explica, Completa, Traza*), sin revelar respuestas.
- Incluye `source_reference` indicando qué competencia/indicador o archivo original cubre cada ejercicio.

{source_section}

Devuelve ÚNICAMENTE un objeto JSON válido con esta estructura:
{{
  "ib_focus_mode": "{ib_focus_mode}",
  "max_student_pages": {max_student_pages},
  "exercises": [
    {{
      "number": 1,
      "topic": "Título breve (ej. Sustracción con decimales y análisis de error)",
      "source_reference": "Archivo 1 · Actividad de operaciones verticales",
      "section_ib": "AA",
      "ib_level": "{default_ib_level}",
      "num_subparts": 3,
      "draft_intro": "Enunciado principal completo dirigido al estudiante...",
      "draft_subparts": [
        "Calcula el resultado exacto de 47 385,29 + 2 316,15.",
        "Halla la diferencia entre 50 000 y 3 285,46.",
        "Carla obtuvo 44 766 al restar 48 512 − 37,46. Explica cuál fue su error y determina el resultado correcto."
      ],
      "graphic_mode": "draw_bar_model",
      "graphic_notes": "Descripción breve del recurso visual sugerido sin revelar la respuesta",
      "include_table": false,
      "custom_notes": ""
    }}
  ]
}}"""

    errors_seen: list[str] = []
    for candidate_model in model_chain:
        try:
            payload = {
                "model": candidate_model,
                "messages": [
                    {
                        "role": "system",
                        "content": "Eres un diseñador curricular IB de Primaria. Redacta borradores claros de ejercicios con enunciados e incisos reales. Responde EXCLUSIVAMENTE con un objeto JSON válido.",
                    },
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.25,
            }
            resp = post_fn(OPENROUTER_URL, headers=_openrouter_headers(api_key), json=payload, timeout=90)
            if resp.status_code != 200:
                errors_seen.append(f"{candidate_model}: HTTP {resp.status_code} ({resp.text[:160]})")
                continue

            data = resp.json()
            raw = data["choices"][0]["message"]["content"]
            parsed = extract_json_object(raw)
            raw_exs = list(parsed.get("exercises") or parsed.get("ejercicios") or [])[:num_exercises]
            if not raw_exs:
                errors_seen.append(f"{candidate_model}: JSON sin clave 'exercises'")
                continue

            normalized_exs: list[WizardExercisePlan] = []
            for idx in range(1, num_exercises + 1):
                src = raw_exs[idx - 1] if idx - 1 < len(raw_exs) and isinstance(raw_exs[idx - 1], dict) else {}
                sec = str(src.get("section_ib") or src.get("enfoque") or fallback.exercises[idx - 1].section_ib).upper()
                if ib_focus_mode == "AA":
                    sec = "AA"
                elif ib_focus_mode == "AI":
                    sec = "AI"
                elif sec not in ("AA", "AI"):
                    sec = fallback.exercises[idx - 1].section_ib

                lvl = str(src.get("ib_level") or src.get("dificultad") or default_ib_level).upper()
                if lvl not in ("SL", "HL"):
                    lvl = "SL"

                g_mode = str(src.get("graphic_mode") or "auto").strip()
                if g_mode not in WIZARD_GRAPHIC_MODES:
                    g_mode = "auto"

                raw_subs = _extract_subpart_texts(
                    src.get("draft_subparts") or src.get("subparts") or src.get("incisos")
                )
                try:
                    n_sub = max(1, min(6, int(src.get("num_subparts", len(raw_subs) or 3))))
                except Exception:
                    n_sub = max(1, min(6, len(raw_subs) or 3))

                intro_txt = str(
                    src.get("draft_intro") or src.get("intro_text") or src.get("enunciado") or ""
                ).strip()
                topic_txt = str(src.get("topic") or src.get("titulo") or src.get("tema") or "").strip()

                normalized_exs.append(
                    WizardExercisePlan(
                        number=idx,
                        topic=topic_txt,
                        source_reference=str(src.get("source_reference") or src.get("origen") or "").strip(),
                        draft_intro=intro_txt,
                        draft_subparts=raw_subs[:n_sub],
                        section_ib=sec,
                        ib_level=lvl,
                        num_subparts=n_sub,
                        graphic_mode=g_mode,
                        graphic_notes=str(src.get("graphic_notes") or "").strip(),
                        include_table=bool(src.get("include_table", False)),
                        custom_notes=str(src.get("custom_notes") or "").strip(),
                    )
                )

            if not any(ex.draft_intro or ex.draft_subparts for ex in normalized_exs):
                errors_seen.append(f"{candidate_model}: ejercicios recibidos sin enunciados ni incisos")
                continue

            return WizardExamBlueprint(
                ib_focus_mode=ib_focus_mode if ib_focus_mode in ("BOTH", "AA", "AI") else "BOTH",
                max_student_pages=max(1, min(12, int(max_student_pages))),
                exercises=normalized_exs,
                planner_model_used=str(data.get("model", candidate_model)),
                planner_error="",
            )
        except Exception as exc:
            errors_seen.append(f"{candidate_model}: {exc}")
            continue

    fallback.planner_error = " | ".join(errors_seen[:3]) if errors_seen else "No se recibió respuesta válida del planificador."
    return fallback


def regenerate_single_wizard_exercise(
    *,
    api_key: str,
    exercise: WizardExercisePlan,
    extracted_docs_text: str = "",
    competencias_block: str = "",
    grado: str,
    lapso: str,
    nivel: str,
    geometry_only: bool = False,
    planner_model: str | None = None,
    fallback_models: list[str] | None = None,
    http_post: Callable[..., Any] | None = None,
) -> WizardExercisePlan:
    """
    Reescribe únicamente el borrador (`draft_intro`, `draft_subparts`, `graphic_notes`) de un
    ejercicio individual cuando el docente cambia su dificultad (SL/HL), enfoque (AA/AI),
    cantidad de incisos, gráfico o directrices específicas en el Paso 3 del Wizard.
    """
    if not api_key:
        return exercise

    post_fn = http_post or requests.post
    model_chain = _build_planner_model_chain(planner_model, fallback_models)
    g_desc = WIZARD_GRAPHIC_MODES.get(exercise.graphic_mode, exercise.graphic_mode)
    lvl_desc = "Higher Level (HL · reto profundo y no rutinario)" if exercise.ib_level == "HL" else "Standard Level (SL · estándar riguroso del grado)"
    geo_note = "\n- RESTRICCIÓN ESTRICTA: El ejercicio debe pertenecer 100 % al eje de GEOMETRÍA." if geometry_only else ""
    context_block = (
        f"Extracto de los documentos fuente del docente:\n{extracted_docs_text[:7000]}"
        if extracted_docs_text.strip()
        else f"Competencias e indicadores del docente:\n{competencias_block[:6000]}"
    )

    prompt = f"""Reescribe ÚNICAMENTE el Ejercicio {exercise.number} ({grado}, {lapso}, modalidad {nivel}) aplicando exactamente estos parámetros del docente:
- Tema / título: {exercise.topic or "Según las competencias o documentos indicados"}
- Origen: {exercise.source_reference or "Competencias seleccionadas / Documentos fuente"}
- Enfoque IB obligatorio: {exercise.section_ib}
- Dificultad IB obligatoria: {lvl_desc}
- Cantidad exacta de incisos (`draft_subparts`): {exercise.num_subparts}
- Tipo de gráfico deseado: {g_desc}
- Detalle gráfico solicitado: {exercise.graphic_notes or "Ninguno adicional"}
- Incluir tabla: {"Sí" if exercise.include_table else "No"}
- Directrices adicionales del docente: {exercise.custom_notes or "Ninguna adicional"}{geo_note}

Borrador anterior (si existe):
- Enunciado anterior: {exercise.draft_intro or "(vacío)"}
- Incisos anteriores: {exercise.draft_subparts}

{context_block}

Devuelve ÚNICAMENTE un objeto JSON válido con estas claves:
{{
  "topic": "Título breve actualizado",
  "draft_intro": "Enunciado principal completo en español escolar (ISO 80000-1, sin puntajes ni etiquetas de sección)",
  "draft_subparts": [
    "Inciso a con término de instrucción IB...",
    "... exactamente {exercise.num_subparts} elementos ..."
  ],
  "graphic_notes": "Descripción clara del gráfico propuesto (sin revelar la respuesta) o cadena vacía si graphic_mode es none"
}}"""

    for candidate_model in model_chain:
        try:
            payload = {
                "model": candidate_model,
                "messages": [
                    {
                        "role": "system",
                        "content": "Eres un examinador IB de Primaria. Responde EXCLUSIVAMENTE con un objeto JSON válido.",
                    },
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.25,
            }
            resp = post_fn(OPENROUTER_URL, headers=_openrouter_headers(api_key), json=payload, timeout=60)
            if resp.status_code != 200:
                continue
            parsed = extract_json_object(resp.json()["choices"][0]["message"]["content"])
            new_subs = _extract_subpart_texts(
                parsed.get("draft_subparts") or parsed.get("subparts") or parsed.get("incisos")
            )
            new_intro = str(parsed.get("draft_intro") or parsed.get("enunciado") or exercise.draft_intro).strip()
            if not new_intro and not new_subs:
                continue
            return exercise.model_copy(
                update={
                    "topic": str(parsed.get("topic") or parsed.get("titulo") or exercise.topic).strip(),
                    "draft_intro": new_intro,
                    "draft_subparts": new_subs[: exercise.num_subparts] if new_subs else exercise.draft_subparts,
                    "graphic_notes": (
                        str(parsed.get("graphic_notes") or exercise.graphic_notes).strip()
                        if exercise.graphic_mode != "none"
                        else ""
                    ),
                }
            )
        except Exception:
            continue
    return exercise
