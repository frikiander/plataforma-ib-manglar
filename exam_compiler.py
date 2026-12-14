"""
Compilador determinista de exámenes estilo IB (`exam_compiler.py`) — Fase 4.

Recibe un `ExamDocumentSpec` ya validado por Pydantic v2 y ejecuta 3 pasos deterministas:
1. Verifica todos los cálculos ejecutando `spec.verification_python_code` en un subproceso
   aislado con lista blanca estricta de variables de entorno (`safe_env`, sin claves API).
2. Renderiza a 300 DPI todas las figuras declaradas usando `ManglarVisualKit` (lista blanca
   de métodos o compilación vectorial `render_svg`).
3. Ensambla `output.docx` invocando directamente `ManglarExamBuilder` desde Python puro,
   sin permitir que el LLM escriba código OpenXML ni llamadas manuales al constructor.
"""

from __future__ import annotations

import ast
import importlib.util
import os
import re
import shutil
import site
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from exam_schema import ALLOWED_VISUAL_KIT_METHODS, ExamDocumentSpec, FigureSpec
from manglar_docx_helper import ManglarExamBuilder
from manglar_visual_kit import ManglarVisualKit


GRADO_DISPLAY_MAP = {
    "1er Grado": "Primer Grado",
    "2do Grado": "Segundo Grado",
    "3er Grado": "Tercer Grado",
    "4to Grado": "Cuarto Grado",
    "5to Grado": "Quinto Grado",
    "6to Grado": "Sexto Grado",
}

FORBIDDEN_VERIFY_MODULES = frozenset(
    {
        "subprocess",
        "socket",
        "requests",
        "urllib",
        "http",
        "ftplib",
        "telnetlib",
        "webbrowser",
        "ctypes",
        "multiprocessing",
    }
)


def _extra_user_site_pythonpath() -> str:
    """
    Con PYTHONNOUSERSITE=1 el subproceso no ve paquetes instalados en el user-site de Windows.
    Expone ese directorio únicamente si `sympy` o `matplotlib` residen allí (sin secretos).
    """
    try:
        user_site = site.getusersitepackages()
        if not user_site or not os.path.isdir(user_site):
            return ""
        for pkg in ("sympy", "matplotlib"):
            spec = importlib.util.find_spec(pkg)
            if spec and spec.origin and os.path.abspath(spec.origin).startswith(os.path.abspath(user_site)):
                return user_site
    except Exception:
        pass
    return ""


def build_isolated_safe_env(tmp_path: Path) -> dict[str, str]:
    """Construye el entorno aislado sin variables sensibles (`OPENROUTER_API_KEY`, `SUPABASE_KEY`, etc.)."""
    safe_env = {
        "PATH": os.environ.get("PATH", ""),
        "TMP": str(tmp_path),
        "TEMP": str(tmp_path),
        "HOME": str(tmp_path),
        "MPLBACKEND": "Agg",
        "MPLCONFIGDIR": str(tmp_path / ".mplconfig"),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONNOUSERSITE": "1",
    }
    if os.environ.get("SYSTEMROOT"):
        safe_env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    extra_pp = _extra_user_site_pythonpath()
    if extra_pp:
        safe_env["PYTHONPATH"] = extra_pp
    (tmp_path / ".mplconfig").mkdir(parents=True, exist_ok=True)
    return safe_env


def _clean_code_fences(code: str) -> str:
    s = (code or "").strip()
    m = re.search(r"```(?:python|py)?\s*\n(.*?)```", s, re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return s


def _validate_verification_ast(code: str) -> tuple[bool, str, int]:
    """Valida sintaxis, presencia de al menos un `assert` y ausencia de módulos de red/sistema."""
    if not code.strip():
        return False, "El bloque `verification_python_code` está vacío.", 0
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return False, f"Error de sintaxis en `verification_python_code` (línea {exc.lineno}): {exc.msg}", 0

    assert_count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            assert_count += 1
        elif isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if root_mod in FORBIDDEN_VERIFY_MODULES:
                    return False, f"Módulo no permitido en verificación matemática: '{root_mod}'.", 0
        elif isinstance(node, ast.ImportFrom):
            root_mod = (node.module or "").split(".")[0]
            if root_mod in FORBIDDEN_VERIFY_MODULES:
                return False, f"Importación no permitida en verificación matemática: '{root_mod}'.", 0

    if assert_count == 0:
        return False, "`verification_python_code` debe incluir al menos una sentencia `assert`.", 0

    return True, "", assert_count


def _normalize_kit_kwargs(method_name: str, raw_kwargs: dict[str, Any] | None) -> dict[str, Any]:
    """Normaliza alias frecuentes de parámetros para evitar fallos por variaciones menores de nombres."""
    kw = dict(raw_kwargs or {})
    kw.pop("out_path", None)

    if method_name == "draw_fraction_model":
        if "numerator" not in kw and "num" in kw:
            kw["numerator"] = kw.pop("num")
        if "denominator" not in kw and "den" in kw:
            kw["denominator"] = kw.pop("den")
    elif method_name == "draw_digit_cards":
        if "digits" not in kw and "cards" in kw:
            kw["digits"] = kw.pop("cards")
    elif method_name == "draw_frequency_chart":
        if "categories" not in kw and "labels" in kw:
            kw["categories"] = kw.pop("labels")
        if "values" not in kw and "frequencies" in kw:
            kw["values"] = kw.pop("frequencies")
    elif method_name == "draw_angle_or_lines":
        if "params" not in kw:
            # Si los parámetros vinieron aplanados en kit_kwargs, agruparlos sin perder mode/width/height
            reserved = {"mode", "exact_scale_cm", "width_cm", "height_cm"}
            extra_params = {k: v for k, v in kw.items() if k not in reserved}
            kw["params"] = extra_params
    return kw


def _render_single_figure(kit: ManglarVisualKit, fig_spec: FigureSpec, out_png: Path) -> str:
    if fig_spec.generator_type == "svg" or fig_spec.kit_method == "render_svg":
        svg_src = fig_spec.svg_code or (fig_spec.kit_kwargs or {}).get("svg_code", "")
        return kit.render_svg(
            svg_code=svg_src,
            out_path=str(out_png),
            width_cm=fig_spec.width_cm,
            dpi=300,
        )

    method_name = (fig_spec.kit_method or "").strip()
    if method_name not in ALLOWED_VISUAL_KIT_METHODS:
        raise ValueError(f"Método gráfico no permitido: {method_name!r}")

    call_kwargs = _normalize_kit_kwargs(method_name, fig_spec.kit_kwargs)
    call_kwargs["out_path"] = str(out_png)
    call_kwargs.setdefault("width_cm", fig_spec.width_cm)
    if fig_spec.exact_scale and method_name in ("draw_polygon_dimensioned", "draw_angle_or_lines"):
        call_kwargs["exact_scale_cm"] = True

    fn = getattr(kit, method_name)
    return fn(**call_kwargs)


def _copy_official_docx_assets(base_dir: Path, tmp_path: Path) -> None:
    assets_dir = base_dir / "extracted_assets"
    asset_mapping = {
        "logo.png": assets_dir / "logo_bw_cropped.png",
        "grid4.png": assets_dir / "img_1338x157.png",
        "grid5.png": assets_dir / "img_1369x196.png",
        "grid6.png": assets_dir / "img_1369x235.png",
        "grid7.png": assets_dir / "img_1369x275.png",
    }
    for dst_name, src_file in asset_mapping.items():
        if src_file.exists():
            shutil.copy2(src_file, tmp_path / dst_name)
        elif dst_name == "logo.png" and (base_dir / "LOGO SIN FONDO.png").exists():
            shutil.copy2(base_dir / "LOGO SIN FONDO.png", tmp_path / dst_name)


def _estimate_student_height_cm(spec: ExamDocumentSpec) -> float:
    """Estima la altura vertical acumulada (en cm) de la parte del estudiante."""
    total_cm = 5.6  # Encabezado institucional + cuadro de instrucciones generales
    for ex in spec.exercises:
        total_cm += 1.45 + 0.55 * len(ex.bullets)
        if ex.figures:
            if ex.figures_layout == "row" and len(ex.figures) >= 2:
                total_cm += min((f.max_height_cm for f in ex.figures), default=6.5) + 0.8
            else:
                for f in ex.figures:
                    total_cm += min(f.max_height_cm, 7.2) + (0.7 if f.caption or f.not_to_scale else 0.4)
        for tbl in ex.tables:
            total_cm += 0.72 * (1 + max(1, len(tbl.rows))) + 0.4
        for sp in ex.subparts:
            total_cm += 1.15 + 0.45 * len(sp.bullets)
            if sp.grid_rows and sp.grid_rows > 0:
                eff_rows = max(4, min(7, int(sp.grid_rows)))
                total_cm += 0.5 * eff_rows + 0.45
            if sp.write_lines:
                n_lines = sp.write_lines if isinstance(sp.write_lines, int) else len(sp.write_lines)
                total_cm += 0.65 * max(1, n_lines)
    return total_cm


def _apply_page_budget_if_needed(spec: ExamDocumentSpec) -> tuple[ExamDocumentSpec, float, bool]:
    """
    Si `spec.max_student_pages` está definido y la estimación supera ese límite,
    compacta de forma determinista `grid_rows` (hasta 4 filas) y `max_height_cm`
    de figuras conceptuales (sin tocar figuras `exact_scale=True`).
    """
    usable_page_cm = 24.5
    est_pages = round(max(1.0, _estimate_student_height_cm(spec) / usable_page_cm), 2)
    if not spec.max_student_pages or est_pages <= float(spec.max_student_pages):
        return spec, est_pages, False

    working = spec.model_copy(deep=True)
    compacted = False

    # Paso 1: reducir cuadrículas de 6-7 filas a 5 filas y figuras no-1:1 a <= 6.8 cm
    for ex in working.exercises:
        for f in ex.figures:
            if not f.exact_scale and f.max_height_cm > 6.8:
                f.max_height_cm = 6.8
                compacted = True
        for sp in ex.subparts:
            if sp.grid_rows > 5:
                sp.grid_rows = 5
                compacted = True

    est_pages = round(max(1.0, _estimate_student_height_cm(working) / usable_page_cm), 2)
    if est_pages > float(working.max_student_pages):
        # Paso 2: compactación más agresiva (4 filas de cuadrícula y figuras no-1:1 a <= 5.5 cm)
        for ex in working.exercises:
            for f in ex.figures:
                if not f.exact_scale and f.max_height_cm > 5.5:
                    f.max_height_cm = 5.5
                    compacted = True
            for sp in ex.subparts:
                if sp.grid_rows > 4:
                    sp.grid_rows = 4
                    compacted = True
        est_pages = round(max(1.0, _estimate_student_height_cm(working) / usable_page_cm), 2)

    return working, est_pages, compacted


def compile_exam_from_spec(spec: ExamDocumentSpec | dict[str, Any], base_dir: Path | str | None = None) -> dict[str, Any]:
    """
    Compila determinísticamente un `ExamDocumentSpec`:
    1) Ejecuta `spec.verification_python_code` en subproceso aislado (`safe_env`).
    2) Renderiza todas las figuras a 300 DPI con `ManglarVisualKit`.
    3) Construye `output.docx` mediante `ManglarExamBuilder`.
    """
    if not isinstance(spec, ExamDocumentSpec):
        spec = ExamDocumentSpec.model_validate(spec)

    spec, estimated_student_pages, page_compaction_applied = _apply_page_budget_if_needed(spec)
    root_dir = Path(base_dir).resolve() if base_dir is not None else Path(__file__).resolve().parent

    with tempfile.TemporaryDirectory(prefix="manglar_compile_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        _copy_official_docx_assets(root_dir, tmp_path)

        # ------------------------------------------------------------------
        # ETAPA A: Verificación matemática determinista (`assert` / `sympy`)
        # ------------------------------------------------------------------
        verify_code = _clean_code_fences(spec.verification_python_code)
        ast_ok, ast_err, assert_count = _validate_verification_ast(verify_code)
        if not ast_ok:
            return {
                "success": False,
                "stage": "math_assert",
                "error": ast_err,
                "stdout": "",
                "stderr": ast_err,
                "docx_bytes": None,
                "docx_name": None,
                "auditoria_md": spec.auditoria_md,
                "figures": [],
                "compile_report": {
                    "math_assert_passed": False,
                    "assert_count": 0,
                    "figures_rendered": 0,
                },
            }

        verify_script = tmp_path / "verify_math.py"
        verify_script.write_text(verify_code, encoding="utf-8")
        safe_env = build_isolated_safe_env(tmp_path)

        try:
            proc = subprocess.run(
                [sys.executable, str(verify_script)],
                cwd=str(tmp_path),
                env=safe_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
            )
        except subprocess.TimeoutExpired:
            err_msg = "Tiempo límite excedido (60 s) al ejecutar `verification_python_code`."
            return {
                "success": False,
                "stage": "math_assert",
                "error": err_msg,
                "stdout": "",
                "stderr": err_msg,
                "docx_bytes": None,
                "docx_name": None,
                "auditoria_md": spec.auditoria_md,
                "figures": [],
                "compile_report": {
                    "math_assert_passed": False,
                    "assert_count": assert_count,
                    "figures_rendered": 0,
                },
            }

        if proc.returncode != 0:
            err_msg = (proc.stderr or proc.stdout or "Fallo en sentencia assert matemática.").strip()
            return {
                "success": False,
                "stage": "math_assert",
                "error": err_msg,
                "stdout": proc.stdout,
                "stderr": proc.stderr,
                "docx_bytes": None,
                "docx_name": None,
                "auditoria_md": spec.auditoria_md,
                "figures": [],
                "compile_report": {
                    "math_assert_passed": False,
                    "assert_count": assert_count,
                    "figures_rendered": 0,
                },
            }

        # ------------------------------------------------------------------
        # ETAPA B: Generación determinista de figuras editoriales a 300 DPI
        # ------------------------------------------------------------------
        kit = ManglarVisualKit(dpi=300)
        rendered_figures: list[tuple[str, bytes]] = []
        fig_path_by_key: dict[tuple[int, int], Path] = {}
        used_filenames: set[str] = {"logo.png", "grid4.png", "grid5.png", "grid6.png", "grid7.png"}

        for ex_idx, ex in enumerate(spec.exercises):
            for f_idx, fig_spec in enumerate(ex.figures):
                fname = fig_spec.filename
                if fname in used_filenames:
                    stem = Path(fname).stem
                    fname = f"{stem}_{ex.number}_{f_idx + 1}.png"
                used_filenames.add(fname)
                out_png = tmp_path / fname

                try:
                    _render_single_figure(kit, fig_spec, out_png)
                except Exception as exc:
                    err_msg = f"Error al generar figura '{fig_spec.figure_id}' ({fname}): {exc}"
                    return {
                        "success": False,
                        "stage": "figure_render",
                        "error": err_msg,
                        "stdout": proc.stdout,
                        "stderr": err_msg,
                        "docx_bytes": None,
                        "docx_name": None,
                        "auditoria_md": spec.auditoria_md,
                        "figures": rendered_figures,
                        "compile_report": {
                            "math_assert_passed": True,
                            "assert_count": assert_count,
                            "figures_rendered": len(rendered_figures),
                        },
                    }

                fig_path_by_key[(ex_idx, f_idx)] = out_png
                rendered_figures.append((fname, out_png.read_bytes()))

        # ------------------------------------------------------------------
        # ETAPA C: Compilación 100 % determinista de `output.docx`
        # ------------------------------------------------------------------
        try:
            grado_header = GRADO_DISPLAY_MAP.get(spec.grado.strip(), spec.grado.strip())
            builder = ManglarExamBuilder(
                grado=grado_header,
                lapso=spec.lapso,
                nivel=spec.nivel,
                titulo=spec.titulo,
                nota_instruccion=spec.nota_instruccion,
            )

            for ex_idx, ex in enumerate(spec.exercises):
                builder.add_exercise_intro(
                    ex.number,
                    ex.intro_text,
                    bullets=ex.bullets if ex.bullets else None,
                )

                # Figuras del ejercicio (individuales o en fila sin bordes)
                if ex.figures:
                    if ex.figures_layout == "row" and len(ex.figures) >= 2:
                        row_items = [
                            (str(fig_path_by_key[(ex_idx, f_idx)]), f.caption)
                            for f_idx, f in enumerate(ex.figures)
                        ]
                        row_max_h = min((f.max_height_cm for f in ex.figures), default=6.5)
                        row_nts = any((f.not_to_scale and not f.exact_scale) for f in ex.figures)
                        builder.add_figures_row(
                            row_items,
                            max_height_cm=row_max_h,
                            not_to_scale=row_nts,
                        )
                    else:
                        for f_idx, f in enumerate(ex.figures):
                            builder.add_figure(
                                str(fig_path_by_key[(ex_idx, f_idx)]),
                                width_cm=f.width_cm,
                                max_height_cm=f.max_height_cm,
                                not_to_scale=(f.not_to_scale and not f.exact_scale),
                                caption=f.caption,
                                exact_scale=f.exact_scale,
                            )

                # Tablas introductorias (anteriores a los incisos)
                intro_tables = [t for t in ex.tables if not t.after_subpart]
                for tbl in intro_tables:
                    builder.add_table(
                        headers=tbl.headers,
                        rows=tbl.rows,
                        col_widths=tbl.col_widths,
                        font_sz=tbl.font_sz,
                        alignments=tbl.alignments,
                        keep_with_next=tbl.keep_with_next,
                    )

                # Incisos del ejercicio
                for sp in ex.subparts:
                    sp_key = sp.letter.strip().rstrip(").:").lower()
                    sub_tables = [
                        t
                        for t in ex.tables
                        if t.after_subpart and t.after_subpart.strip().rstrip(").:").lower() == sp_key
                    ]
                    if sub_tables:
                        builder.add_subpart(
                            sp.letter,
                            sp.text,
                            grid_rows=0,
                            write_lines=None,
                            bullets=sp.bullets if sp.bullets else None,
                        )
                        for tbl in sub_tables:
                            builder.add_table(
                                headers=tbl.headers,
                                rows=tbl.rows,
                                col_widths=tbl.col_widths,
                                font_sz=tbl.font_sz,
                                alignments=tbl.alignments,
                                keep_with_next=tbl.keep_with_next,
                            )
                        if sp.grid_rows and sp.grid_rows > 0:
                            builder.add_grid(rows=sp.grid_rows)
                        if sp.write_lines:
                            builder.add_write_lines(sp.write_lines)
                    else:
                        builder.add_subpart(
                            sp.letter,
                            sp.text,
                            grid_rows=sp.grid_rows,
                            write_lines=sp.write_lines,
                            bullets=sp.bullets if sp.bullets else None,
                        )

            sol_aa, sol_ai = spec.build_solucionario_rows()
            builder.add_teacher_annex(
                estructura_rows=spec.get_normalized_estructura_rows(),
                matriz_rows=spec.get_normalized_matriz_rows(),
                solucionario_aa_rows=sol_aa,
                solucionario_ai_rows=sol_ai,
            )

            out_docx = tmp_path / "output.docx"
            builder.save(str(out_docx), asset_dir=str(tmp_path))
            docx_bytes = out_docx.read_bytes()
        except Exception as exc:
            err_msg = f"Error al ensamblar `output.docx` con ManglarExamBuilder: {exc}"
            return {
                "success": False,
                "stage": "docx_build",
                "error": err_msg,
                "stdout": proc.stdout,
                "stderr": err_msg,
                "docx_bytes": None,
                "docx_name": None,
                "auditoria_md": spec.auditoria_md,
                "figures": rendered_figures,
                "compile_report": {
                    "math_assert_passed": True,
                    "assert_count": assert_count,
                    "figures_rendered": len(rendered_figures),
                },
            }

        total_subparts = sum(len(e.subparts) for e in spec.exercises)
        uniqueness_counts = {
            "SOLUCION_UNICA": sum(
                1 for e in spec.exercises for s in e.subparts if s.solution_uniqueness == "SOLUCION_UNICA"
            ),
            "MULTIPLES_SOLUCIONES": sum(
                1 for e in spec.exercises for s in e.subparts if s.solution_uniqueness == "MULTIPLES_SOLUCIONES"
            ),
        }

        return {
            "success": True,
            "stage": "completed",
            "error": "",
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "docx_bytes": docx_bytes,
            "docx_name": "output.docx",
            "auditoria_md": spec.auditoria_md,
            "figures": rendered_figures,
            "compile_report": {
                "math_assert_passed": True,
                "assert_count": assert_count,
                "math_assert_stdout": proc.stdout.strip(),
                "figures_rendered": len(rendered_figures),
                "exercises_count": len(spec.exercises),
                "subparts_count": total_subparts,
                "uniqueness_counts": uniqueness_counts,
                "estimated_student_pages": estimated_student_pages,
                "max_student_pages": spec.max_student_pages,
                "page_compaction_applied": page_compaction_applied,
            },
        }
