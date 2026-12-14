"""Suite de verificación integral de la FASE 2:
- `ManglarVisualKit` (8 métodos a 300 DPI, tramas B&N, escala física 1:1 y compilador `render_svg`)
- `ManglarExamBuilder.add_figure` (`width_cm=11.5`, `max_height_cm`, `not_to_scale`, `caption`, `exact_scale`)
- `ManglarExamBuilder.add_figures_row` (2 y 3 figuras lado a lado en tabla OpenXML sin bordes de 10200 dxa)
- Copia e importación de `manglar_visual_kit.py` en el subproceso aislado de `app.py`.

Ejecutar:  python tests/test_visual_kit.py
"""

import os
import re
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from manglar_visual_kit import ManglarVisualKit  # noqa: E402
from manglar_docx_helper import ManglarExamBuilder  # noqa: E402
import test_fase1  # noqa: E402


SAMPLE_BALANCE_SVG = """
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 420 210">
  <!-- Base y soporte central de una balanza escolar en blanco y negro -->
  <polygon points="180,190 240,190 210,105" fill="#EFEFEF" stroke="#000000" stroke-width="2.2"/>
  <line x1="85" y1="105" x2="335" y2="105" stroke="#000000" stroke-width="2.6"/>
  <circle cx="210" cy="105" r="5" fill="#000000"/>
  <!-- Platillo izquierdo -->
  <line x1="105" y1="105" x2="85" y2="148" stroke="#444444" stroke-width="1.2" stroke-dasharray="4,3"/>
  <line x1="105" y1="105" x2="125" y2="148" stroke="#444444" stroke-width="1.2" stroke-dasharray="4,3"/>
  <path d="M 70 148 L 140 148 L 132 158 L 78 158 Z" fill="#FFFFFF" stroke="#000000" stroke-width="2"/>
  <rect x="86" y="122" width="38" height="26" rx="3" fill="#FFFFFF" stroke="#000000" stroke-width="1.8"/>
  <text x="105" y="140" font-size="13" font-weight="bold" text-anchor="middle">1 250 g</text>
  <!-- Platillo derecho -->
  <g transform="translate(210, 0)">
    <line x1="105" y1="105" x2="85" y2="148" stroke="#444444" stroke-width="1.2" stroke-dasharray="4,3"/>
    <line x1="105" y1="105" x2="125" y2="148" stroke="#444444" stroke-width="1.2" stroke-dasharray="4,3"/>
    <path d="M 70 148 L 140 148 L 132 158 L 78 158 Z" fill="#FFFFFF" stroke="#000000" stroke-width="2"/>
    <rect x="78" y="124" width="24" height="24" fill="#FFFFFF" stroke="#000000" stroke-width="1.8"/>
    <text x="90" y="141" font-size="12" font-weight="bold" text-anchor="middle">500 g</text>
    <rect x="106" y="124" width="24" height="24" fill="#FFFFFF" stroke="#000000" stroke-width="1.8"/>
    <text x="118" y="141" font-size="13" font-weight="bold" text-anchor="middle">?</text>
  </g>
</svg>
"""


class TestManglarVisualKitFase2(unittest.TestCase):
    def _assert_editorial_png(self, png_path: str, expected_px_width: int = None, tol_px: int = 2):
        p = Path(png_path)
        self.assertTrue(p.exists(), f"No existe el PNG: {png_path}")
        self.assertGreater(p.stat().st_size, 800, f"Archivo PNG sospechosamente pequeño: {png_path}")

        with Image.open(p) as im:
            self.assertEqual(im.mode, "RGB", f"El PNG debe tener fondo blanco RGB sin alfa: {png_path}")
            dpi_x, dpi_y = im.info.get("dpi", (0, 0))
            self.assertGreaterEqual(round(dpi_x), 300, f"DPI X < 300 en {png_path}: {dpi_x}")
            self.assertGreaterEqual(round(dpi_y), 300, f"DPI Y < 300 en {png_path}: {dpi_y}")

            w_px, h_px = im.size
            self.assertGreaterEqual(w_px, 120)
            self.assertGreaterEqual(h_px, 60)
            if expected_px_width is not None:
                self.assertLessEqual(
                    abs(w_px - expected_px_width),
                    tol_px,
                    f"Ancho en píxeles a escala 1:1 incorrecto en {png_path}: {w_px} vs {expected_px_width}",
                )

            arr = np.asarray(im.convert("L"), dtype=np.uint8)
            self.assertLess(int(arr.min()), 60, f"Faltan trazos negros nítidos en {png_path}")
            self.assertGreater(int(arr.max()), 245, f"Falta fondo blanco limpio en {png_path}")
            dark_count = int((arr < 200).sum())
            self.assertGreater(dark_count, 100, f"Imagen casi vacía en {png_path}")

    def test_todos_los_metodos_y_docx_integrado(self):
        kit = ManglarVisualKit()
        with tempfile.TemporaryDirectory(prefix="test_vkit_") as tmp:
            tdir = Path(tmp)
            generated = {}

            # 1. render_svg
            generated["svg"] = kit.render_svg(
                SAMPLE_BALANCE_SVG,
                str(tdir / "01_balanza_svg.png"),
                width_cm=12.0,
                dpi=300,
                extra_unused=True,
            )
            self._assert_editorial_png(generated["svg"], expected_px_width=round(12.0 / 2.54 * 300))

            # 2. draw_bar_model (Método Singapur)
            generated["bar_model"] = kit.draw_bar_model(
                segments=[
                    {"value": 245, "label": "245", "name": "Cuentos"},
                    {"value": 130, "label": "130", "name": "Ciencia"},
                    {"value": 125, "label": "?", "name": "Historia", "unknown": True},
                ],
                total_label="Total: 500 libros",
                out_path=str(tdir / "02_barras_singapur.png"),
                width_cm=14.0,
                extra_kw="ok",
            )
            self._assert_editorial_png(generated["bar_model"])

            # 3. draw_number_line
            generated["number_line"] = kit.draw_number_line(
                start=0,
                end=50,
                step=10,
                marks=[(15, "A"), (30, "B"), (22, "?")],
                jumps=[(15, 30, "+15"), (30, 22, "−8")],
                out_path=str(tdir / "03_recta_numerica.png"),
                width_cm=15.0,
                extra_kw="ok",
            )
            self._assert_editorial_png(generated["number_line"])

            # 4. draw_fraction_model (bar, circle, grid)
            generated["frac_bar"] = kit.draw_fraction_model(
                3, 5, mode="bar", label="Fracción A", out_path=str(tdir / "04a_frac_bar.png"), width_cm=8.0
            )
            generated["frac_circle"] = kit.draw_fraction_model(
                5, 8, mode="circle", label="Fracción B", out_path=str(tdir / "04b_frac_circle.png"), width_cm=7.0
            )
            generated["frac_grid"] = kit.draw_fraction_model(
                7, 12, mode="grid", label="Fracción C", out_path=str(tdir / "04c_frac_grid.png"), width_cm=8.0
            )
            for k in ("frac_bar", "frac_circle", "frac_grid"):
                self._assert_editorial_png(generated[k])

            # 5. draw_polygon_dimensioned (conceptual + escala real 1:1)
            generated["poly_concept"] = kit.draw_polygon_dimensioned(
                vertices=[(0, 0, "A"), (6, 0, "B"), (6, 2.5, "C"), (2.5, 2.5, "D"), (2.5, 4.5, "E"), (0, 4.5, "F")],
                side_labels={0: "6 cm", 1: "2,5 cm", 3: "?", 5: "4,5 cm"},
                right_angles=[0, 1, 5],
                equal_ticks=[(1, 1), (2, 2), (3, 1)],
                exact_scale_cm=False,
                width_cm=11.0,
                out_path=str(tdir / "05a_poligono_L.png"),
            )
            self._assert_editorial_png(generated["poly_concept"])

            generated["poly_1to1"] = kit.draw_polygon_dimensioned(
                vertices=[(0, 0, "P"), (5.0, 0, "Q"), (0, 3.0, "R")],
                side_labels={0: "5 cm", 2: "3 cm"},
                right_angles=[0],
                exact_scale_cm=True,
                width_cm=9.5,
                out_path=str(tdir / "05b_triangulo_1a1.png"),
            )
            self._assert_editorial_png(generated["poly_1to1"], expected_px_width=round(9.5 / 2.54 * 300))

            # 6. draw_angle_or_lines (angle, parallel_task, set_squares)
            generated["geom_angle"] = kit.draw_angle_or_lines(
                mode="angle",
                params={"angle_deg": 65, "vertex_label": "O", "ray1_label": "M", "ray2_label": "N", "show_arc": True},
                exact_scale_cm=True,
                width_cm=11.0,
                height_cm=5.5,
                out_path=str(tdir / "06a_angulo.png"),
            )
            self._assert_editorial_png(generated["geom_angle"], expected_px_width=round(11.0 / 2.54 * 300))

            generated["geom_parallel"] = kit.draw_angle_or_lines(
                mode="parallel_task",
                params={"line_label": "r", "point_label": "P", "distance_cm": 2.5},
                exact_scale_cm=True,
                width_cm=14.0,
                height_cm=6.5,
                out_path=str(tdir / "06b_paralela_1a1.png"),
            )
            self._assert_editorial_png(generated["geom_parallel"], expected_px_width=round(14.0 / 2.54 * 300))

            generated["geom_squares"] = kit.draw_angle_or_lines(
                mode="set_squares",
                params={"show_angles": False, "labels": ("Instrumento A", "Instrumento B")},
                exact_scale_cm=False,
                width_cm=12.5,
                height_cm=5.8,
                out_path=str(tdir / "06c_escuadras.png"),
            )
            self._assert_editorial_png(generated["geom_squares"])

            # 7. draw_digit_cards
            generated["cards"] = kit.draw_digit_cards(
                digits=[7, 4, 8, 0, 3, 1],
                out_path=str(tdir / "07_fichas.png"),
                width_cm=12.0,
            )
            self._assert_editorial_png(generated["cards"])

            # 8. draw_frequency_chart
            generated["chart"] = kit.draw_frequency_chart(
                categories=["Fútbol", "Natación", "Ajedrez", "Atletismo"],
                values=[18, 12, 9, 15],
                title="Talleres deportivos de 4.° Grado",
                ylabel="N.° de estudiantes",
                out_path=str(tdir / "08_frecuencia.png"),
                width_cm=13.0,
            )
            self._assert_editorial_png(generated["chart"])

            # Validación de rechazo ante SVG mal formado
            with self.assertRaises(ValueError):
                kit.render_svg("<svg><rect width='10'></svg>", str(tdir / "bad.png"))

            # Construcción de documento Word (.docx) integrando todas las figuras
            builder = ManglarExamBuilder(
                grado="Cuarto Grado",
                lapso="II Lapso",
                nivel="R",
                titulo="PRUEBA INTEGRAL FASE 2",
            )
            builder.add_exercise_intro(1, "Equilibrio en la balanza del laboratorio.")
            builder.add_figure(generated["svg"], not_to_scale=True, caption="Figura 1: Balanza en equilibrio")
            builder.add_subpart("a", "Determina la masa desconocida.", grid_rows=4)

            builder.add_exercise_intro(2, "Comparación de representaciones fraccionarias.")
            builder.add_figures_row(
                [
                    (generated["frac_bar"], "Modelo A"),
                    (generated["frac_circle"], "Modelo B"),
                    (generated["frac_grid"], "Modelo C"),
                ],
                max_height_cm=6.5,
                not_to_scale=True,
            )
            builder.add_subpart("a", "Ordena las tres fracciones de menor a mayor.", grid_rows=4)

            builder.add_exercise_intro(3, "Construcción con escuadras a escala real 1:1.")
            builder.add_figure(generated["geom_parallel"], exact_scale=True)
            builder.add_subpart("a", "Traza por P una recta paralela a la recta r.", grid_rows=0)

            # Probar escalado proporcional cuando max_height_cm limita una figura alta
            tall_img = tdir / "tall_test.png"
            img_tall = Image.new("RGB", (600, 1200), (255, 255, 255))
            for y in range(100, 1100, 10):
                for x in range(100, 500):
                    img_tall.putpixel((x, y), (0, 0, 0))
            img_tall.save(tall_img, dpi=(300, 300))
            builder.add_figure(str(tall_img), width_cm=12.0, max_height_cm=6.0)

            out_docx = tdir / "examen_fase2.docx"
            builder.save(str(out_docx), asset_dir=str(ROOT / "extracted_assets"))

            self.assertTrue(out_docx.exists())
            with zipfile.ZipFile(out_docx) as zf:
                self.assertIsNone(zf.testzip())
                for member in zf.namelist():
                    if member.endswith((".xml", ".rels")):
                        ET.fromstring(zf.read(member))
                doc_xml = zf.read("word/document.xml").decode("utf-8")
                media_entries = [m for m in zf.namelist() if m.startswith("word/media/fig_")]
                self.assertGreaterEqual(len(media_entries), 6)

            self.assertIn("Diagrama no dibujado a escala.", doc_xml)
            self.assertIn("Figura 1: Balanza en equilibrio", doc_xml)
            self.assertIn("Modelo A", doc_xml)
            self.assertIn("Modelo B", doc_xml)
            self.assertIn("Modelo C", doc_xml)

            # Verificar escala física exacta 1:1 en EMUs para 14,0 cm x 6,5 cm (1 cm = 360000 EMUs)
            expected_cx = round(14.0 * 360000)
            expected_cy = round(6.5 * 360000)
            extents = [(int(a), int(b)) for a, b in re.findall(r'<wp:extent cx="(\d+)" cy="(\d+)"/>', doc_xml)]
            self.assertTrue(
                any(abs(cx - expected_cx) <= 4000 and abs(cy - expected_cy) <= 4000 for cx, cy in extents),
                f"No se encontró extent 1:1 esperado ({expected_cx}, {expected_cy}) en {extents}",
            )
            # Verificar que tall_test.png (12x24 cm) se redujo proporcionalmente a 3,0 x 6,0 cm (1080000 x 2160000 EMUs)
            self.assertIn((1080000, 2160000), extents)

    def test_subproceso_aislado_dispone_de_manglar_visual_kit(self):
        ns = test_fase1.load_app_symbols()
        code = (
            "from manglar_visual_kit import ManglarVisualKit\n"
            "from manglar_docx_helper import ManglarExamBuilder\n"
            "kit = ManglarVisualKit()\n"
            "kit.draw_digit_cards([5, 0, 9, 2], out_path='figura_1.png')\n"
            "b = ManglarExamBuilder()\n"
            "b.add_exercise_intro(1, 'Fichas en subproceso aislado')\n"
            "b.add_figure('figura_1.png', not_to_scale=True)\n"
            "b.save('output.docx')\n"
        )
        res = ns["execute_generated_script_in_tempdir"](code)
        self.assertTrue(res["success"], msg=res["stderr"] or res["stdout"])
        self.assertEqual(len(res["figures"]), 1)
        self.assertEqual(res["figures"][0][0], "figura_1.png")
        self.assertTrue(res["docx_bytes"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
