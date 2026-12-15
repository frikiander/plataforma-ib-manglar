"""Suite de verificación formal de la FASE 4:
1. Validación estricta de `SubpartSpec` (`MULTIPLES_SOLUCIONES` exige >= 2 ejemplos válidos y aviso explícito en `text`).
2. `compile_exam_from_spec`: fallo limpio en `stage="math_assert"` ante `assert` falso (sin exponer claves API) y compilación determinista de `.docx` válido cuando los `assert` pasan.
3. `run_adversarial_math_audit`, `run_visual_qa` y `generate_verified_exam_pipeline`: aislamiento ciego sin solucionario, disparo automático del ciclo de corrección dirigida ante errores matemáticos o fallos visuales, y resiliencia ante fallos de red.
4. `ExamHistoryStore` (compatibilidad retroactiva con registros `script_python` sin `exam_spec_json`) y adaptación 1-clic de niveles diferenciados (`generate_differentiated_exam_pipeline`).

Ejecutar:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from exam_compiler import compile_exam_from_spec  # noqa: E402
from exam_schema import (  # noqa: E402
    ExamDocumentSpec,
    ExerciseSpec,
    FigureSpec,
    SubpartSpec,
    TableSpec,
    WizardExamBlueprint,
    WizardExercisePlan,
)
from history_store import ExamHistoryStore  # noqa: E402
from qa_agents import (  # noqa: E402
    build_default_wizard_blueprint,
    extract_json_object,
    generate_differentiated_exam_pipeline,
    generate_verified_exam_pipeline,
    propose_wizard_blueprint,
    run_adversarial_math_audit,
    run_visual_qa,
)


def _sample_valid_spec_dict(
    *,
    nivel: str = "R",
    verify_code: str | None = None,
    bar_unknown_label: str = "?",
) -> dict[str, Any]:
    default_verify = (
        "from fractions import Fraction\n"
        "from decimal import Decimal\n"
        "import sympy as sp\n\n"
        "total = 500\n"
        "cuentos, ciencia = 245, 130\n"
        "historia = total - (cuentos + ciencia)\n"
        "assert historia == 125, f'1a esperado 125, obtenido {historia}'\n"
        "assert Fraction(125, 500) == Fraction(1, 4), '1b fracción incorrecta'\n"
        "assert 2 * (5 + 3) == 16 and 2 * (6 + 2) == 16, '2a perímetros múltiples'\n"
    )
    return {
        "grado": "4to Grado",
        "lapso": "II Lapso",
        "nivel": nivel,
        "titulo": "II MENSUAL DE MATEMÁTICAS",
        "nota_instruccion": "Los miles se separan con un espacio (12 456) y los decimales con una coma (185,50). Necesitas lápiz y regla.",
        "auditoria_md": (
            "# Auditoría Curricular IB\n\n"
            "## 1. Validación Curricular\nCruza competencias oficiales de 4to Grado.\n\n"
            "## 2. Pilar 1\nRigor adecuado.\n\n"
            "## 3. Pilar 2 — Control de Unicidad y Soluciones Múltiples\n"
            "El inciso 2a admite múltiples rectángulos de perímetro 16 cm y lo advierte explícitamente.\n\n"
            "## 4. Pilar 3 — Brecha IB\nIntegra AA y AI."
        ),
        "verification_python_code": verify_code if verify_code is not None else default_verify,
        "exercises": [
            {
                "number": 1,
                "section_ib": "AA",
                "intro_text": "La biblioteca escolar registró 500 libros repartidos en tres secciones.",
                "bullets": ["Observa el modelo de barras antes de calcular."],
                "figures_layout": "single",
                "figures": [
                    {
                        "figure_id": "fig_1",
                        "filename": "figura_1.png",
                        "generator_type": "visual_kit",
                        "kit_method": "draw_bar_model",
                        "kit_kwargs": {
                            "segments": [
                                {"value": 245, "label": "245", "name": "Cuentos"},
                                {"value": 130, "label": "130", "name": "Ciencia"},
                                {"value": 125, "label": bar_unknown_label, "name": "Historia", "unknown": True},
                            ],
                            "total_label": "Total: 500 libros",
                        },
                        "width_cm": 13.0,
                        "max_height_cm": 7.0,
                        "exact_scale": False,
                        "not_to_scale": True,
                        "caption": "Figura 1: Distribución de libros",
                        "exercise_context": "Modelo Singapur donde Historia es la incógnita.",
                    }
                ],
                "tables": [
                    {
                        "headers": ["Sección", "Cantidad de libros"],
                        "rows": [["**Cuentos**", "245"], ["**Ciencia**", "130"], ["**Historia**", ""]],
                        "col_widths": [5100, 5100],
                        "font_sz": 18,
                        "alignments": ["left", "center"],
                    }
                ],
                "subparts": [
                    {
                        "letter": "a",
                        "ib_command_term": "Calcula",
                        "text": "Calcula cuántos libros corresponden a la sección de Historia.",
                        "solution_uniqueness": "SOLUCION_UNICA",
                        "grid_rows": 5,
                        "markscheme_answer": "245 + 130 = 375; 500 − 375 = **125 libros**.",
                        "markscheme_criteria": "**3 pts** (1,5 pts suma parcial; 1,5 pts resta final)",
                        "valid_examples": [],
                    },
                    {
                        "letter": "b",
                        "ib_command_term": "Muestra que",
                        "text": "Muestra que los libros de Historia representan exactamente 1/4 del total.",
                        "solution_uniqueness": "SOLUCION_UNICA",
                        "grid_rows": 4,
                        "markscheme_answer": "125 / 500 = 25 / 100 = **1/4**.",
                        "markscheme_criteria": "**2 pts** (simplificación explícita hasta 1/4)",
                        "valid_examples": [],
                    },
                ],
            },
            {
                "number": 2,
                "section_ib": "AI",
                "intro_text": "El comité ecológico diseñará un cantero rectangular de 16 cm de perímetro en su maqueta.",
                "bullets": [],
                "figures_layout": "single",
                "figures": [],
                "tables": [],
                "subparts": [
                    {
                        "letter": "a",
                        "ib_command_term": "Determina",
                        "text": (
                            "Determina el largo y el ancho en centímetros enteros de un rectángulo cuyo perímetro sea 16 cm "
                            "(sin ser cuadrado). Existen varias respuestas posibles; propón una que cumpla todas las condiciones "
                            "y justifica tu elección."
                        ),
                        "solution_uniqueness": "MULTIPLES_SOLUCIONES",
                        "grid_rows": 5,
                        "markscheme_answer": "Condición general: largo + ancho = 8 cm con largo ≠ ancho (números enteros positivos).",
                        "markscheme_criteria": "**3 pts** (2 pts dimensiones que sumen 8 cm; 1 pt verificación del perímetro 16 cm)",
                        "valid_examples": [
                            "Largo = 5 cm y ancho = 3 cm (P = 2 × 5 + 2 × 3 = 16 cm)",
                            "Largo = 6 cm y ancho = 2 cm (P = 2 × 6 + 2 × 2 = 16 cm)",
                        ],
                    }
                ],
            },
        ],
        "estructura_rows": [
            ["**Sección A**", "Analysis and Approaches (AA)", "Ejercicio 1", "1a, 1b", "5 pts"],
            ["**Sección B**", "Applications and Interpretation (AI)", "Ejercicio 2", "2a", "3 pts"],
        ],
        "matriz_rows": [
            ["Adquisición", "Resuelve problemas aditivos y fraccionarios", "Modelización con barras", "1a, 1b", "**2 veces**"],
            ["Geometría", "Calcula perímetros de polígonos", "Relación lados-perímetro", "2a", "**1 vez**"],
        ],
    }


class _DummyHTTPResponse:
    def __init__(self, status_code: int, payload: dict[str, Any]):
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload, ensure_ascii=False)

    def json(self) -> dict[str, Any]:
        return self._payload


class TestFase4SchemaUniqueness(unittest.TestCase):
    def test_rechaza_multiples_soluciones_sin_dos_ejemplos(self):
        with self.assertRaises(ValidationError) as ctx:
            SubpartSpec(
                letter="c",
                ib_command_term="Determina",
                text="Determina dos medidas posibles. Existen varias respuestas posibles; elige una y justifica.",
                solution_uniqueness="MULTIPLES_SOLUCIONES",
                grid_rows=4,
                markscheme_answer="Cualquier par que sume 10.",
                markscheme_criteria="2 pts",
                valid_examples=["Solo un ejemplo: 7 y 3"],
            )
        self.assertIn("valid_examples", str(ctx.exception))

    def test_rechaza_multiples_soluciones_sin_aviso_en_enunciado(self):
        with self.assertRaises(ValidationError) as ctx:
            SubpartSpec(
                letter="c",
                ib_command_term="Determina",
                text="Determina las dimensiones de un rectángulo de perímetro 16 cm.",
                solution_uniqueness="MULTIPLES_SOLUCIONES",
                grid_rows=4,
                markscheme_answer="Condición: largo + ancho = 8 cm.",
                markscheme_criteria="2 pts",
                valid_examples=["6 cm y 2 cm", "5 cm y 3 cm"],
            )
        self.assertIn("varias respuestas", str(ctx.exception))

    def test_acepta_multiples_soluciones_completo_y_vista_ciega_sin_fugas(self):
        spec = ExamDocumentSpec.model_validate(_sample_valid_spec_dict())
        blind = spec.to_student_only_view()
        blind_str = json.dumps(blind, ensure_ascii=False)
        self.assertNotIn("markscheme_answer", blind_str)
        self.assertNotIn("markscheme_criteria", blind_str)
        self.assertNotIn("valid_examples", blind_str)
        self.assertNotIn("auditoria_md", blind_str)
        self.assertNotIn("125 libros", blind_str)


class TestFase4DeterministicCompiler(unittest.TestCase):
    def test_falla_limpiamente_en_math_assert_falso_y_no_expone_secretos(self):
        bad_code = (
            "import os\n"
            "assert 'OPENROUTER_API_KEY' not in os.environ, 'Fuga de clave API'\n"
            "assert 245 + 130 == 400, 'Error aritmético intencional: 245 + 130 es 375'\n"
        )
        spec = ExamDocumentSpec.model_validate(_sample_valid_spec_dict(verify_code=bad_code))
        os.environ["OPENROUTER_API_KEY"] = "sk-or-v1-CLAVE-SECRETA-TEST"
        try:
            res = compile_exam_from_spec(spec, base_dir=ROOT)
        finally:
            os.environ.pop("OPENROUTER_API_KEY", None)

        self.assertFalse(res["success"])
        self.assertEqual(res["stage"], "math_assert")
        self.assertIn("Error aritmético intencional", res["error"])
        self.assertIsNone(res["docx_bytes"])

    def test_compila_docx_valido_cuando_asserts_pasan(self):
        spec = ExamDocumentSpec.model_validate(_sample_valid_spec_dict())
        res = compile_exam_from_spec(spec, base_dir=ROOT)

        self.assertTrue(res["success"], msg=res.get("error"))
        self.assertEqual(res["stage"], "completed")
        self.assertTrue(res["docx_bytes"])
        self.assertEqual(len(res["figures"]), 1)
        self.assertEqual(res["figures"][0][0], "figura_1.png")
        self.assertGreaterEqual(res["compile_report"]["assert_count"], 3)

        with tempfile.TemporaryDirectory() as tmp:
            docx_p = Path(tmp) / "compiled.docx"
            docx_p.write_bytes(res["docx_bytes"])
            with zipfile.ZipFile(docx_p) as zf:
                self.assertIsNone(zf.testzip())
                for name in zf.namelist():
                    if name.endswith((".xml", ".rels")):
                        ET.fromstring(zf.read(name))
                doc_xml = zf.read("word/document.xml").decode("utf-8")

        self.assertIn("Diagrama no dibujado a escala.", doc_xml)
        self.assertIn("MULTIPLES_SOLUCIONES", doc_xml)
        self.assertIn("125 libros", doc_xml)


class TestFase4QAAgentsAndPipeline(unittest.TestCase):
    def test_extract_json_ignora_bloques_think(self):
        raw = "<think>Calculando {a: 1, b: 2} paso a paso...</think>\n```json\n{\"passed\": true, \"items\": [1, 2]}\n```"
        parsed = extract_json_object(raw)
        self.assertTrue(parsed["passed"])

    def test_auditor_ciego_detecta_discrepancia_sin_recibir_solucionario(self):
        spec = ExamDocumentSpec.model_validate(_sample_valid_spec_dict())
        captured_prompts: list[str] = []

        def fake_post(url, headers=None, json=None, timeout=None):
            captured_prompts.append(str(json["messages"]))
            # Simula que el auditor independiente obtuvo 140 en 1a mientras el solucionario dice 125
            auditor_reply = {
                "independent_solutions": [
                    {"item_id": "1a", "auditor_answer": "140 libros", "is_well_posed": True, "admits_multiple_solutions": False},
                    {"item_id": "1b", "auditor_answer": "1/4", "is_well_posed": True, "admits_multiple_solutions": False},
                ],
                "critical_errors": [],
                "ambiguity_and_uniqueness_alerts": [],
                "iso_and_grade_alerts": [],
            }
            return _DummyHTTPResponse(
                200,
                {"model": "google/gemini-2.5-flash", "choices": [{"message": {"content": sys_json(auditor_reply)}}]},
            )

        sys_json = json.dumps
        audit_res = run_adversarial_math_audit("fake-key", spec, http_post=fake_post)
        self.assertEqual(len(captured_prompts), 1)
        self.assertNotIn("markscheme_answer", captured_prompts[0])
        self.assertNotIn("125 libros", captured_prompts[0])
        self.assertFalse(audit_res["passed"])
        self.assertTrue(any("1a" in e for e in audit_res["critical_errors"]))

    def test_visual_qa_fuerza_fallo_si_detecta_spoiler(self):
        spec = ExamDocumentSpec.model_validate(_sample_valid_spec_dict())

        def fake_post(url, headers=None, **req_kwargs):
            reply = {
                "passed": True,  # Incluso si el modelo puso true por error, contains_spoiler=True debe forzar passed=False
                "overlapping_labels": False,
                "data_mismatch": False,
                "contains_spoiler": True,
                "bw_print_safe": True,
                "fix_instruction": "Cambiar etiqueta '125' por '?' en el segmento de Historia.",
            }
            return _DummyHTTPResponse(
                200,
                {"choices": [{"message": {"content": json.dumps(reply)}}]},
            )

        vqa_res = run_visual_qa("fake-key", [("figura_1.png", b"\x89PNG\r\n\x1a\nfake")], spec, http_post=fake_post)
        self.assertFalse(vqa_res["passed"])
        self.assertEqual(len(vqa_res["failed_figures"]), 1)
        self.assertTrue(vqa_res["failed_figures"][0]["contains_spoiler"])

    def test_pipeline_dispara_correccion_dirigida_por_auditor_y_visual_qa(self):
        # 1. Caso A: Visual QA detecta spoiler ("125" visible en barra) y dispara corrección dirigida a "?"
        spec_with_spoiler = _sample_valid_spec_dict(bar_unknown_label="125")
        spec_fixed = _sample_valid_spec_dict(bar_unknown_label="?")
        designer_calls: list[list[dict[str, str]]] = []

        def mock_designer(api_key: str, messages: list[dict[str, str]], model_name: str = ""):
            designer_calls.append(list(messages))
            payload_spec = spec_with_spoiler if len(designer_calls) == 1 else spec_fixed
            return {
                "content": json.dumps(payload_spec, ensure_ascii=False),
                "model_used": "anthropic/claude-sonnet-5.5",
                "usage": {"prompt_tokens": 1200, "completion_tokens": 900},
            }

        math_calls = 0

        def mock_math_audit(api_key: str, spec: ExamDocumentSpec, auditor_model: str | None = None):
            nonlocal math_calls
            math_calls += 1
            if math_calls == 1:
                return {
                    "passed": False,
                    "model_used": "google/gemini-2.5-flash",
                    "critical_errors": ["1a: revisar coherencia con etiqueta del diagrama"],
                    "ambiguity_and_uniqueness_alerts": [],
                    "iso_and_grade_alerts": [],
                    "comparisons": [],
                }
            return {
                "passed": True,
                "model_used": "google/gemini-2.5-flash",
                "critical_errors": [],
                "ambiguity_and_uniqueness_alerts": [],
                "iso_and_grade_alerts": [],
                "comparisons": [],
            }

        vis_calls = 0

        def mock_visual_qa(api_key: str, figures: list, spec: ExamDocumentSpec, qa_model: str | None = None):
            nonlocal vis_calls
            vis_calls += 1
            if vis_calls == 1:
                return {
                    "passed": False,
                    "model_used": "google/gemini-2.5-flash",
                    "figures_reviews": [
                        {
                            "figure_id": "fig_1",
                            "filename": "figura_1.png",
                            "passed": False,
                            "overlapping_labels": False,
                            "data_mismatch": False,
                            "contains_spoiler": True,
                            "bw_print_safe": True,
                            "fix_instruction": "Ocultar el valor 125 reemplazándolo por '?' en Historia.",
                        }
                    ],
                    "failed_figures": [
                        {
                            "figure_id": "fig_1",
                            "filename": "figura_1.png",
                            "passed": False,
                            "overlapping_labels": False,
                            "data_mismatch": False,
                            "contains_spoiler": True,
                            "bw_print_safe": True,
                            "fix_instruction": "Ocultar el valor 125 reemplazándolo por '?' en Historia.",
                        }
                    ],
                }
            return {
                "passed": True,
                "model_used": "google/gemini-2.5-flash",
                "figures_reviews": [
                    {
                        "figure_id": "fig_1",
                        "filename": "figura_1.png",
                        "passed": True,
                        "overlapping_labels": False,
                        "data_mismatch": False,
                        "contains_spoiler": False,
                        "bw_print_safe": True,
                        "fix_instruction": "",
                    }
                ],
                "failed_figures": [],
            }

        with tempfile.TemporaryDirectory() as tmp:
            store = ExamHistoryStore(supabase_url="", supabase_key="", sqlite_path=Path(tmp) / "hist.sqlite3")
            status_logs: list[str] = []

            res = generate_verified_exam_pipeline(
                api_key="fake-key",
                user_prompt="Generar examen mensual de 4to grado",
                base_dir=ROOT,
                history_store=store,
                source_filename="guia_4to.pdf",
                status_container=status_logs.append,
                designer_fn=mock_designer,
                math_audit_fn=mock_math_audit,
                visual_qa_fn=mock_visual_qa,
            )

            self.assertTrue(res["success"], msg=res.get("error"))
            self.assertEqual(len(designer_calls), 2, "Debió ejecutarse exactamente 1 ciclo de corrección dirigida")
            correction_msg = designer_calls[1][-1]["content"]
            self.assertIn("1a: revisar coherencia", correction_msg)
            self.assertIn("Ocultar el valor 125", correction_msg)
            self.assertTrue(res["qa_report"]["targeted_correction_triggered"])
            self.assertTrue(res["qa_report"]["math_audit"]["passed"])
            self.assertTrue(res["qa_report"]["visual_qa"]["passed"])
            # Confirmar que la versión final compilada tiene '?' y quedó guardada en ExamHistoryStore
            final_seg_lbl = res["spec"].exercises[0].figures[0].kit_kwargs["segments"][2]["label"]
            self.assertEqual(final_seg_lbl, "?")

            saved_items = store.list_exams()
            self.assertEqual(len(saved_items), 1)
            loaded = store.get_exam(saved_items[0]["id"])
            self.assertTrue(loaded["has_exam_spec"])
            self.assertFalse(loaded["is_legacy_script"])

    def test_historial_retrocompatible_y_adaptacion_1_clic(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ExamHistoryStore(supabase_url="", supabase_key="", sqlite_path=Path(tmp) / "legacy.sqlite3")
            # 1. Registro heredado (solo script_python, sin exam_spec_json)
            legacy_saved = store.save_exam(
                grado="5to Grado",
                lapso="I Lapso",
                nivel="R",
                titulo="Prueba Heredada Fase 2",
                script_python="from manglar_docx_helper import ManglarExamBuilder\nManglarExamBuilder().save('output.docx')\n",
                exam_spec=None,
            )
            fetched_legacy = store.get_exam(legacy_saved["id"])
            self.assertIsNotNone(fetched_legacy)
            self.assertTrue(fetched_legacy["is_legacy_script"])
            self.assertFalse(fetched_legacy["has_exam_spec"])
            self.assertIsNone(fetched_legacy["exam_spec"])

            # 2. Adaptación 1-clic a AC- reutilizando ExamDocumentSpec sin subir PDF
            base_spec = ExamDocumentSpec.model_validate(_sample_valid_spec_dict(nivel="R"))

            def mock_diff_designer(api_key: str, messages: list[dict[str, str]], model_name: str = ""):
                self.assertIn("AC-", messages[-1]["content"])
                return {
                    "content": json.dumps(_sample_valid_spec_dict(nivel="AC-"), ensure_ascii=False),
                    "model_used": "anthropic/claude-sonnet-5.5",
                    "usage": {},
                }

            diff_res = generate_differentiated_exam_pipeline(
                api_key="fake-key",
                base_spec=base_spec,
                target_nivel="AC-",
                enable_external_qa=False,
                base_dir=ROOT,
                history_store=store,
                designer_fn=mock_diff_designer,
            )
            self.assertTrue(diff_res["success"])
            self.assertEqual(diff_res["spec"].nivel, "AC-")
            self.assertEqual(len(store.list_exams()), 2)

    def test_wizard_blueprint_presupuesto_hojas_y_sugeridor(self):
        bp = WizardExamBlueprint(
            ib_focus_mode="BOTH",
            max_student_pages=3,
            exercises=[
                WizardExercisePlan(
                    number=1,
                    topic="Decimales del Archivo 1",
                    section_ib="AA",
                    ib_level="HL",
                    num_subparts=4,
                    graphic_mode="draw_number_line",
                    graphic_notes="Saltos +15 y -8",
                ),
                WizardExercisePlan(
                    number=2,
                    topic="Geometría del Archivo 2",
                    section_ib="AI",
                    ib_level="SL",
                    num_subparts=3,
                    graphic_mode="draw_angle_or_lines",
                    include_table=True,
                ),
            ],
        )
        self.assertGreaterEqual(bp.estimate_student_pages(), 1.0)
        prompt_txt = bp.to_prompt_instructions()
        self.assertIn("Higher Level (HL", prompt_txt)
        self.assertIn("Standard Level (SL", prompt_txt)
        self.assertIn("3 hoja(s)", prompt_txt)

        # Probar sugeridor IA con mock HTTP forzando enfoque exclusivo AA
        def fake_planner_post(url, headers=None, **req_kwargs):
            reply = {
                "ib_focus_mode": "AA",
                "max_student_pages": 2,
                "exercises": [
                    {
                        "number": 1,
                        "topic": "Patrones",
                        "section_ib": "AI",
                        "ib_level": "HL",
                        "num_subparts": 3,
                        "draft_intro": "Observa el patrón numérico construido con bloques.",
                        "draft_subparts": ["Halla el cuarto término.", "Calcula la suma.", "Justifica la regla."],
                        "graphic_mode": "draw_bar_model",
                    },
                    {
                        "number": 2,
                        "topic": "Fracciones",
                        "section_ib": "AA",
                        "ib_level": "SL",
                        "num_subparts": 2,
                        "draft_intro": "Una receta usa fracciones de taza de harina.",
                        "draft_subparts": ["Calcula el total.", "Muestra que es menor que 2."],
                        "graphic_mode": "draw_fraction_model",
                    },
                ],
            }
            return _DummyHTTPResponse(200, {"choices": [{"message": {"content": json.dumps(reply)}}]})

        suggested = propose_wizard_blueprint(
            api_key="fake-key",
            extracted_docs_text="=== DOC 1 ===\nEjercicios de fracciones y patrones",
            grado="4to Grado",
            lapso="II Lapso",
            nivel="R",
            num_exercises=2,
            ib_focus_mode="AA",
            default_ib_level="SL",
            max_student_pages=2,
            http_post=fake_planner_post,
        )
        self.assertEqual(len(suggested.exercises), 2)
        self.assertTrue(all(ex.section_ib == "AA" for ex in suggested.exercises))
        self.assertEqual(suggested.exercises[0].ib_level, "HL")

        # Verificar compactación automática de presupuesto de hojas en compile_exam_from_spec
        spec_dict = _sample_valid_spec_dict()
        spec_dict["max_student_pages"] = 1
        spec_dict["exercises"][0]["subparts"][0]["grid_rows"] = 7
        spec_dict["exercises"][0]["figures"][0]["max_height_cm"] = 9.0
        comp = compile_exam_from_spec(spec_dict, base_dir=ROOT)
        self.assertTrue(comp["success"], msg=comp.get("error"))
        self.assertTrue(comp["compile_report"]["page_compaction_applied"])
        self.assertEqual(comp["compile_report"]["max_student_pages"], 1)

    def test_modo_desde_competencias_sin_archivo_y_solo_geometria(self):
        # 1. Filtrado estricto de competencias Solo Geometría en app.py
        import test_fase1

        ns = test_fase1.load_app_symbols()
        banco = json.loads((ROOT / "banco_competencias_matematicas.json").read_text(encoding="utf-8"))
        for grado in ("1er Grado", "4to Grado", "5to Grado", "6to Grado"):
            geo_sel = ns["select_competencias_for_prompt"](banco[grado], "I Lapso", geometry_only=True)
            self.assertGreater(len(geo_sel), 0, f"{grado} debe tener competencias de Geometría")
            self.assertTrue(
                all(ns["_norm_text"](c.get("categoria", "")).startswith("geometria") for c in geo_sel),
                f"{grado} devolvió categorías no geométricas con geometry_only=True",
            )

        # 2. propose_wizard_blueprint funciona SIN archivo (extracted_docs_text="") usando solo competencias + Solo Geometría
        captured_user_prompts: list[str] = []

        def fake_geo_post(url, headers=None, **req_kwargs):
            captured_user_prompts.append(str(req_kwargs["json"]["messages"][-1]["content"]))
            reply = {
                "ib_focus_mode": "BOTH",
                "max_student_pages": 3,
                "exercises": [
                    {
                        "number": 1,
                        "topic": "Ángulos y escuadras",
                        "source_reference": "Competencia Geometría · Trazado con escuadras",
                        "section_ib": "AA",
                        "ib_level": "SL",
                        "num_subparts": 2,
                        "draft_intro": "Observa la recta r y el punto P en el plano.",
                        "draft_subparts": [
                            "Traza una recta paralela a r que pase por P.",
                            "Justifica por qué los ángulos correspondientes son iguales.",
                        ],
                        "graphic_mode": "draw_angle_or_lines",
                    }
                ],
            }
            return _DummyHTTPResponse(200, {"model": "anthropic/claude-sonnet-5.5", "choices": [{"message": {"content": json.dumps(reply)}}]})

        bp_geo = propose_wizard_blueprint(
            api_key="fake-key",
            extracted_docs_text="",
            competencias_block="- [Geometría] Traza rectas paralelas y perpendiculares usando escuadras.",
            grado="4to Grado",
            lapso="II Lapso",
            nivel="R",
            num_exercises=1,
            ib_focus_mode="BOTH",
            default_ib_level="SL",
            max_student_pages=3,
            geometry_only=True,
            planner_model="anthropic/claude-sonnet-5.5",
            http_post=fake_geo_post,
        )
        self.assertEqual(bp_geo.planner_error, "")
        self.assertEqual(len(bp_geo.exercises), 1)
        self.assertEqual(bp_geo.exercises[0].graphic_mode, "draw_angle_or_lines")
        self.assertIn("SOLO GEOMETRÍA", captured_user_prompts[0])
        self.assertIn("DISEÑO DESDE CERO SIN ARCHIVO PREVIO", captured_user_prompts[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
