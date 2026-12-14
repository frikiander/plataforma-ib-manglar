"""
Esquema formal de datos (`exam_schema.py`) basado en Pydantic v2 para la Fase 4
de la Plataforma de Auditoría y Rediseño Curricular IB — Colegio Integral El Manglar.

Desacopla por completo el diseño pedagógico/matemático de la generación de código OpenXML:
el LLM produce exclusivamente una especificación declarativa validada (`ExamDocumentSpec`),
con contrato estricto de unicidad de soluciones (`SOLUCION_UNICA` / `MULTIPLES_SOLUCIONES`)
y script de verificación determinista (`verification_python_code`).
"""

from __future__ import annotations

import os
import re
import unicodedata
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


ALLOWED_VISUAL_KIT_METHODS: frozenset[str] = frozenset(
    {
        "draw_bar_model",
        "draw_number_line",
        "draw_fraction_model",
        "draw_polygon_dimensioned",
        "draw_angle_or_lines",
        "draw_digit_cards",
        "draw_frequency_chart",
        "render_svg",
    }
)

_MULTIPLE_SOLUTIONS_NOTICE_PATTERNS = (
    r"\b(varias|multiples|distintas|diferentes|diversas)\s+(respuestas|soluciones|opciones|posibilidades|formas|maneras|combinaciones|parejas|medidas|propuestas)\b",
    r"\bmas\s+de\s+una\s+(respuesta|solucion|opcion|posibilidad|forma|manera|combinacion)\b",
    r"\b(respuestas|soluciones)\s+(posibles|validas|correctas)\b",
    r"\b(existen|hay|admite|pueden\s+existir)\s+(varias|multiples|distintas|diferentes|mas\s+de\s+una)\b",
    r"\b(propon|escribe|elige|indica|dibuja|construye)\s+una\s+(posible|opcion|alternativa|que\s+cumpla)\b",
)


def _norm_ascii(text: str) -> str:
    return (
        unicodedata.normalize("NFD", str(text or ""))
        .encode("ascii", "ignore")
        .decode("ascii")
        .lower()
    )


def has_explicit_multiple_solutions_notice(text: str) -> bool:
    """Verifica si el enunciado advierte explícitamente al estudiante que existen múltiples respuestas válidas."""
    norm = _norm_ascii(text)
    return any(re.search(pat, norm) for pat in _MULTIPLE_SOLUTIONS_NOTICE_PATTERNS)


def _coerce_str_matrix(value: Any) -> list[list[str]]:
    if not value:
        return []
    matrix: list[list[str]] = []
    for row in value:
        if isinstance(row, dict):
            matrix.append(["" if v is None else str(v) for v in row.values()])
        elif isinstance(row, (list, tuple)):
            matrix.append(["" if v is None else str(v) for v in row])
        else:
            matrix.append([str(row)])
    return matrix


class SubpartSpec(BaseModel):
    """Especificación formal de un inciso evaluado (`a)`, `b)`, `c)`, `d)`)."""

    model_config = ConfigDict(extra="ignore")

    letter: str = Field(..., min_length=1, description="Letra del inciso, ej. 'a', 'b', 'c', 'd'.")
    ib_command_term: str = Field(
        ...,
        min_length=2,
        description="Término de instrucción oficial del IB (Calcula, Halla, Muestra que, Determina, Justifica, Explica, Completa, Traza).",
    )
    text: str = Field(..., min_length=3, description="Enunciado completo dirigido al estudiante.")
    solution_uniqueness: Literal["SOLUCION_UNICA", "MULTIPLES_SOLUCIONES"] = "SOLUCION_UNICA"
    grid_rows: int = Field(default=5, ge=0, le=7, description="Filas de cuadrícula milimetrada (0 para omitir, 4..7 para cuadrícula oficial).")
    write_lines: int | list[str] | None = None
    markscheme_answer: str = Field(..., min_length=1, description="Respuesta modelo y procedimiento paso a paso para el Solucionario Docente.")
    markscheme_criteria: str = Field(..., min_length=1, description="Puntaje y desglose de criterios de calificación IB.")
    valid_examples: list[str] = Field(
        default_factory=list,
        description="Obligatorio (>= 2 ejemplos distintos) cuando solution_uniqueness == 'MULTIPLES_SOLUCIONES'.",
    )
    bullets: list[str] = Field(default_factory=list)

    @field_validator("letter", mode="before")
    @classmethod
    def _clean_letter(cls, v: Any) -> str:
        cleaned = str(v or "").strip().rstrip(").:")
        if not cleaned:
            raise ValueError("La letra del inciso (`letter`) no puede estar vacía.")
        return cleaned

    @field_validator("valid_examples", "bullets", mode="before")
    @classmethod
    def _clean_str_list(cls, v: Any) -> list[str]:
        if v is None:
            return []
        if isinstance(v, str):
            return [v.strip()] if v.strip() else []
        return [str(item).strip() for item in v if str(item).strip()]

    @field_validator("write_lines", mode="before")
    @classmethod
    def _clean_write_lines(cls, v: Any) -> int | list[str] | None:
        if v is None or v is False or v == 0 or v == "":
            return None
        if v is True:
            return 1
        if isinstance(v, int):
            return max(1, min(10, v))
        if isinstance(v, str):
            return [v]
        if isinstance(v, (list, tuple)):
            return [str(x) for x in v if str(x).strip()]
        return None

    @model_validator(mode="after")
    def _validate_uniqueness_contract(self) -> SubpartSpec:
        if self.solution_uniqueness == "MULTIPLES_SOLUCIONES":
            distinct_examples = {ex.lower() for ex in self.valid_examples if ex.strip()}
            if len(self.valid_examples) < 2 or len(distinct_examples) < 2:
                raise ValueError(
                    f"Inciso '{self.letter}': cuando solution_uniqueness == 'MULTIPLES_SOLUCIONES', "
                    "'valid_examples' debe incluir al menos 2 ejemplos distintos de respuesta válida."
                )
            if not has_explicit_multiple_solutions_notice(self.text):
                raise ValueError(
                    f"Inciso '{self.letter}': cuando solution_uniqueness == 'MULTIPLES_SOLUCIONES', "
                    "el enunciado 'text' dirigido al estudiante debe indicar explícitamente que existen "
                    "varias respuestas o soluciones posibles."
                )
        return self


class FigureSpec(BaseModel):
    """Especificación declarativa de una ilustración o diagrama editorial a 300 DPI."""

    model_config = ConfigDict(extra="ignore")

    figure_id: str = Field(..., min_length=1)
    filename: str = Field(..., min_length=3)
    generator_type: Literal["visual_kit", "svg"] = "visual_kit"
    kit_method: str | None = None
    kit_kwargs: dict[str, Any] | None = None
    svg_code: str | None = None
    width_cm: float = Field(default=11.5, gt=1.5, le=17.0)
    max_height_cm: float = Field(default=9.0, gt=1.5, le=20.0)
    exact_scale: bool = False
    not_to_scale: bool = True
    caption: str | None = None
    exercise_context: str = ""

    @field_validator("filename", mode="before")
    @classmethod
    def _sanitize_filename(cls, v: Any) -> str:
        base = os.path.basename(str(v or "figura.png").strip())
        base = re.sub(r"[^A-Za-z0-9_.\-]", "_", base)
        if not base.lower().endswith(".png"):
            base = f"{base}.png"
        return base

    @model_validator(mode="after")
    def _validate_generator_contract(self) -> FigureSpec:
        if self.generator_type == "visual_kit":
            method = (self.kit_method or "").strip()
            if method not in ALLOWED_VISUAL_KIT_METHODS:
                raise ValueError(
                    f"Figura '{self.figure_id}': kit_method={method!r} no está en la lista blanca "
                    f"permitida {sorted(ALLOWED_VISUAL_KIT_METHODS)}."
                )
            self.kit_method = method
            if method == "render_svg":
                svg = self.svg_code or (self.kit_kwargs or {}).get("svg_code")
                if not svg or "<svg" not in str(svg).lower():
                    raise ValueError(f"Figura '{self.figure_id}': 'render_svg' requiere código XML `<svg...>` válido.")
            elif self.kit_kwargs is None:
                self.kit_kwargs = {}
        elif self.generator_type == "svg":
            if not self.svg_code or "<svg" not in self.svg_code.lower():
                raise ValueError(
                    f"Figura '{self.figure_id}': generator_type='svg' requiere 'svg_code' con una etiqueta `<svg...>` válida."
                )

        if self.exact_scale:
            self.not_to_scale = False
        return self


class TableSpec(BaseModel):
    """Tabla estructurada para un ejercicio (con cabeceras sombreadas #D9D9D9)."""

    model_config = ConfigDict(extra="ignore")

    headers: list[str] = Field(..., min_length=1)
    rows: list[list[str]] = Field(default_factory=list)
    col_widths: list[int] | None = None
    font_sz: int = Field(default=18, ge=12, le=26)
    alignments: list[Literal["left", "center", "right"]] | None = None
    keep_with_next: bool = False
    after_subpart: str | None = Field(
        default=None,
        description="Si es None, la tabla aparece tras el enunciado principal; si es una letra ('a', 'b'...), aparece dentro de ese inciso.",
    )

    @field_validator("headers", mode="before")
    @classmethod
    def _coerce_headers(cls, v: Any) -> list[str]:
        if not v:
            return []
        return [str(h) for h in v]

    @field_validator("rows", mode="before")
    @classmethod
    def _coerce_rows(cls, v: Any) -> list[list[str]]:
        return _coerce_str_matrix(v)


class ExerciseSpec(BaseModel):
    """Ejercicio integrado estilo IB (Sección AA o AI, dificultad SL o HL)."""

    model_config = ConfigDict(extra="ignore")

    number: int = Field(..., ge=1)
    section_ib: Literal["AA", "AI"] = "AA"
    ib_level: Literal["SL", "HL"] = "SL"
    intro_text: str = Field(..., min_length=3)
    bullets: list[str] = Field(default_factory=list)
    figures: list[FigureSpec] = Field(default_factory=list)
    figures_layout: Literal["single", "row"] = "single"
    tables: list[TableSpec] = Field(default_factory=list)
    subparts: list[SubpartSpec] = Field(..., min_length=1)

    @field_validator("bullets", mode="before")
    @classmethod
    def _coerce_bullets(cls, v: Any) -> list[str]:
        if v is None:
            return []
        if isinstance(v, str):
            return [v.strip()] if v.strip() else []
        return [str(b).strip() for b in v if str(b).strip()]

    @field_validator("figures", "tables", mode="before")
    @classmethod
    def _none_to_empty_list(cls, v: Any) -> list[Any]:
        if v is None:
            return []
        return list(v)


class ExamDocumentSpec(BaseModel):
    """Especificación declarativa completa de un Examen IB + Auditoría + Solucionario Docente."""

    model_config = ConfigDict(extra="ignore")

    grado: str = Field(default="4to Grado", min_length=2)
    lapso: str = Field(default="I Lapso", min_length=2)
    nivel: str = Field(default="R", min_length=1)
    titulo: str = Field(default="II MENSUAL", min_length=2)
    nota_instruccion: str = Field(
        default="Los miles se separan con un espacio (12 456) y los decimales con una coma (185,50). Necesitas lápiz y regla."
    )
    max_student_pages: int | None = Field(
        default=None,
        ge=1,
        le=12,
        description="Cantidad máxima objetivo de hojas para la parte del estudiante (sin contar el Anexo Docente).",
    )
    auditoria_md: str = Field(..., min_length=20)
    verification_python_code: str = Field(
        ...,
        min_length=8,
        description="Script corto de Python con `assert` usando `sympy`, `Fraction` y/o `Decimal` que verifique todos los resultados.",
    )
    exercises: list[ExerciseSpec] = Field(..., min_length=1)
    estructura_rows: list[list[str]] = Field(default_factory=list)
    matriz_rows: list[list[str]] = Field(default_factory=list)

    @field_validator("estructura_rows", "matriz_rows", mode="before")
    @classmethod
    def _coerce_annex_matrices(cls, v: Any) -> list[list[str]]:
        return _coerce_str_matrix(v)

    def to_student_only_view(self) -> dict[str, Any]:
        """
        Construye una vista estrictamente ciega del examen para el Auditor Matemático Adversario:
        contiene ÚNICAMENTE grado, modalidad, instrucciones, tablas, descriptores de figuras y
        enunciados del estudiante (EXCLUYE `markscheme_answer`, `markscheme_criteria`,
        `valid_examples`, `auditoria_md` y `verification_python_code`).
        """
        exercises_blind = []
        for ex in self.exercises:
            figs_blind = []
            for f in ex.figures:
                fig_summary: dict[str, Any] = {
                    "figure_id": f.figure_id,
                    "filename": f.filename,
                    "generator_type": f.generator_type,
                    "caption": f.caption,
                    "exact_scale": f.exact_scale,
                    "not_to_scale": f.not_to_scale,
                    "exercise_context": f.exercise_context,
                }
                if f.generator_type == "visual_kit":
                    fig_summary["kit_method"] = f.kit_method
                    fig_summary["kit_kwargs"] = f.kit_kwargs
                else:
                    fig_summary["svg_code"] = f.svg_code
                figs_blind.append(fig_summary)

            exercises_blind.append(
                {
                    "number": ex.number,
                    "intro_text": ex.intro_text,
                    "bullets": list(ex.bullets),
                    "figures": figs_blind,
                    "tables": [
                        {
                            "headers": list(t.headers),
                            "rows": [list(r) for r in t.rows],
                            "after_subpart": t.after_subpart,
                        }
                        for t in ex.tables
                    ],
                    "subparts": [
                        {
                            "item_id": f"{ex.number}{sp.letter}",
                            "letter": sp.letter,
                            "ib_command_term": sp.ib_command_term,
                            "declared_uniqueness": sp.solution_uniqueness,
                            "text": sp.text,
                            "bullets": list(sp.bullets),
                        }
                        for sp in ex.subparts
                    ],
                }
            )

        return {
            "grado": self.grado,
            "lapso": self.lapso,
            "nivel": self.nivel,
            "titulo": self.titulo,
            "nota_instruccion": self.nota_instruccion,
            "exercises": exercises_blind,
        }

    def build_solucionario_rows(self) -> tuple[list[list[str]], list[list[str]]]:
        """Construye determinísticamente las filas del Solucionario Docente (Sección AA y Sección AI)."""
        aa_rows: list[list[str]] = []
        ai_rows: list[list[str]] = []
        for ex in self.exercises:
            target = aa_rows if ex.section_ib == "AA" else ai_rows
            for sp in ex.subparts:
                item_code = f"**{ex.number}{sp.letter}**"
                uniqueness_badge = f"**[{sp.solution_uniqueness}]**"
                ans_body = sp.markscheme_answer.strip()
                if sp.solution_uniqueness not in ans_body:
                    ans_body = f"{uniqueness_badge} {ans_body}"
                if sp.solution_uniqueness == "MULTIPLES_SOLUCIONES" and sp.valid_examples:
                    examples_joined = "; ".join(sp.valid_examples)
                    if examples_joined not in ans_body:
                        ans_body += f"\n• **Ejemplos válidos verificados:** {examples_joined}"
                target.append([item_code, sp.ib_command_term, ans_body, sp.markscheme_criteria])
        return aa_rows, ai_rows

    def get_normalized_estructura_rows(self) -> list[list[str]]:
        if self.estructura_rows:
            return [(r + [""] * 5)[:5] for r in self.estructura_rows]
        aa_exs = [ex for ex in self.exercises if ex.section_ib == "AA"]
        ai_exs = [ex for ex in self.exercises if ex.section_ib == "AI"]
        rows: list[list[str]] = []
        if aa_exs:
            nums = ", ".join(str(e.number) for e in aa_exs)
            items = ", ".join(f"{e.number}{s.letter}" for e in aa_exs for s in e.subparts)
            rows.append(["**Sección A**", "Analysis and Approaches (AA)", f"Ejercicios {nums}", items, "50 %"])
        if ai_exs:
            nums = ", ".join(str(e.number) for e in ai_exs)
            items = ", ".join(f"{e.number}{s.letter}" for e in ai_exs for s in e.subparts)
            rows.append(["**Sección B**", "Applications and Interpretation (AI)", f"Ejercicios {nums}", items, "50 %"])
        return rows

    def get_normalized_matriz_rows(self) -> list[list[str]]:
        if self.matriz_rows:
            return [(r + [""] * 5)[:5] for r in self.matriz_rows]
        all_items = ", ".join(f"{e.number}{s.letter}" for e in self.exercises for s in e.subparts)
        count = sum(len(e.subparts) for e in self.exercises)
        return [["Adquisición / Geometría", f"Competencias evaluadas ({self.grado})", "Indicadores integrados IB", all_items, f"**{count} veces**"]]


WIZARD_GRAPHIC_MODES: dict[str, str] = {
    "none": "Sin gráfico (solo texto/tabla)",
    "auto": "Automático (IA elige el mejor motor 300 DPI)",
    "draw_bar_model": "Modelo de barras (Método Singapur)",
    "draw_number_line": "Recta numérica (marcas y saltos)",
    "draw_fraction_model": "Modelo de fracciones (barra / círculo / cuadrícula)",
    "draw_polygon_dimensioned": "Polígono acotado (área / perímetro)",
    "draw_angle_or_lines": "Ángulo o rectas con escuadras (escala 1:1)",
    "draw_digit_cards": "Fichas numéricas (valor posicional)",
    "draw_frequency_chart": "Gráfico de barras / frecuencia",
    "svg": "Ilustración vectorial SVG (balanza, reloj, escena, plano)",
}


class WizardExercisePlan(BaseModel):
    """Configuración a medida de un ejercicio dentro del Asistente Paso a Paso (Wizard)."""

    model_config = ConfigDict(extra="ignore")

    number: int = Field(..., ge=1, le=12)
    topic: str = Field(default="", description="Tema o título breve basado en las pruebas cargadas.")
    source_reference: str = Field(default="", description="Referencia breve al archivo/actividad original de donde proviene.")
    draft_intro: str = Field(default="", description="Borrador completo del enunciado principal del ejercicio.")
    draft_subparts: list[str] = Field(
        default_factory=list,
        description="Lista de borradores de los incisos propuestos (a, b, c...).",
    )
    section_ib: Literal["AA", "AI"] = "AA"
    ib_level: Literal["SL", "HL"] = "SL"
    num_subparts: int = Field(default=3, ge=1, le=6)
    graphic_mode: Literal[
        "none",
        "auto",
        "draw_bar_model",
        "draw_number_line",
        "draw_fraction_model",
        "draw_polygon_dimensioned",
        "draw_angle_or_lines",
        "draw_digit_cards",
        "draw_frequency_chart",
        "svg",
    ] = "auto"
    graphic_notes: str = ""
    include_table: bool = False
    custom_notes: str = ""

    @field_validator("draft_subparts", mode="before")
    @classmethod
    def _clean_draft_subparts(cls, v: Any) -> list[str]:
        if v is None:
            return []
        if isinstance(v, str):
            return [v.strip()] if v.strip() else []
        return [str(item).strip() for item in v if str(item).strip()]


class WizardExamBlueprint(BaseModel):
    """Plano maestro diseñado paso a paso por el docente antes de invocar la generación verificada."""

    model_config = ConfigDict(extra="ignore")

    ib_focus_mode: Literal["BOTH", "AA", "AI"] = "BOTH"
    max_student_pages: int = Field(default=4, ge=1, le=12)
    exercises: list[WizardExercisePlan] = Field(..., min_length=1, max_length=10)
    planner_model_used: str = ""
    planner_error: str = ""

    def estimate_student_pages(self) -> float:
        """Estima de forma determinista cuántas hojas Carta ocupará la parte del estudiante."""
        usable_page_cm = 24.5
        total_cm = 5.6  # Membrete institucional + cuadro de instrucciones generales
        for ex in self.exercises:
            total_cm += 1.5  # Enunciado principal
            if ex.graphic_mode != "none":
                total_cm += 5.4
            if ex.include_table:
                total_cm += 3.2
            # Cada inciso: texto (~1.1 cm) + cuadrícula estándar 5 filas (~2.7 cm)
            total_cm += ex.num_subparts * 3.7
        return round(max(1.0, total_cm / usable_page_cm), 1)

    def to_prompt_instructions(self) -> str:
        """Convierte el plano maestro en instrucciones contractuales estrictas para Claude (Etapa 1)."""
        focus_label = {
            "BOTH": "Ambos enfoques IB (Analysis & Approaches [AA] y Applications & Interpretation [AI])",
            "AA": "EXCLUSIVAMENTE Analysis and Approaches (AA) en todos los ejercicios",
            "AI": "EXCLUSIVAMENTE Applications and Interpretation (AI) en todos los ejercicios",
        }[self.ib_focus_mode]

        lines = [
            "=== PLANO MAESTRO A MEDIDA DEFINIDO EN EL WIZARD POR EL DOCENTE (CUMPLIMIENTO ESTRICTO) ===",
            f"- Enfoque IB global: {focus_label}",
            f"- Cantidad exacta de ejercicios: {len(self.exercises)}",
            f"- Límite máximo de hojas para el estudiante (`max_student_pages`): {self.max_student_pages} hoja(s) tamaño Carta (SIN contar el Anexo Docente).",
            "  * Ajusta la extensión de enunciados, `grid_rows` (usa 4 filas cuando haya muchos incisos o límite ajustado de hojas) y `max_height_cm` de figuras para que la prueba del estudiante quepa cómodamente en ese máximo de hojas.",
            "- Especificación obligatoria ejercicio por ejercicio:",
        ]
        for ex in self.exercises:
            g_desc = WIZARD_GRAPHIC_MODES.get(ex.graphic_mode, ex.graphic_mode)
            lvl_desc = "Higher Level (HL · mayor profundidad y razonamiento no rutinario)" if ex.ib_level == "HL" else "Standard Level (SL · estándar riguroso del grado)"
            line = (
                f"  * Ejercicio {ex.number}: Enfoque={ex.section_ib} | Dificultad={lvl_desc} | "
                f"Cantidad exacta de incisos={ex.num_subparts} (letras a..{chr(ord('a') + ex.num_subparts - 1)}) | "
                f"Gráfico={g_desc}"
            )
            if ex.topic.strip():
                line += f" | Tema: {ex.topic.strip()}"
            if ex.source_reference.strip():
                line += f" | Origen: {ex.source_reference.strip()}"
            if ex.include_table:
                line += " | Incluir tabla estructurada"
            if ex.graphic_notes.strip():
                line += f" | Detalle gráfico: {ex.graphic_notes.strip()}"
            if ex.custom_notes.strip():
                line += f" | Directriz específica: {ex.custom_notes.strip()}"
            lines.append(line)
            if ex.draft_intro.strip():
                lines.append(f"    - Enunciado base aprobado por el docente: {ex.draft_intro.strip()}")
            if ex.draft_subparts:
                for sp_i, sp_txt in enumerate(ex.draft_subparts[: ex.num_subparts]):
                    let = chr(ord("a") + sp_i)
                    clean_sp = re.sub(r"^[a-zA-Z][\)\.]\s*", "", sp_txt.strip())
                    lines.append(f"    - Inciso {let}) aprobado: {clean_sp}")
        return "\n".join(lines)
