"""Pruebas rápidas de la FASE 1 (seguridad del subproceso, banco curricular y tipografía DOCX).

Ejecutar:  python -m unittest tests.test_fase1 -v     (o)     python tests/test_fase1.py
"""
import ast
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from manglar_docx_helper import ManglarExamBuilder  # noqa: E402

APP_PY = ROOT / "app.py"
WANTED_FUNCS = {
    "execute_generated_script_in_tempdir",
    "select_competencias_for_prompt",
    "format_competencias_compact",
    "_norm_text",
    "_extra_pythonpath",
}
WANTED_ASSIGNS = {"NIVEL_ETIQUETAS", "LAPSOS_VALIDOS"}


def load_app_symbols() -> dict:
    """Extrae por AST las funciones puras de app.py (sin ejecutar la interfaz de Streamlit)."""
    tree = ast.parse(APP_PY.read_text(encoding="utf-8"))
    body = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in WANTED_FUNCS:
            body.append(node)
        elif isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id in WANTED_ASSIGNS for t in node.targets
        ):
            body.append(node)
    module = ast.Module(body=body, type_ignores=[])
    ns = {
        "os": os, "sys": sys, "shutil": shutil, "tempfile": tempfile, "subprocess": subprocess,
        "Path": Path, "BASE_DIR": ROOT, "ASSETS_DIR": ROOT / "extracted_assets",
    }
    exec(compile(module, str(APP_PY), "exec"), ns)
    return ns


def docx_document_xml(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        for name in z.namelist():
            if name.endswith(".xml") or name.endswith(".rels"):
                ET.fromstring(z.read(name))  # XML bien formado
        return z.read("word/document.xml").decode("utf-8")


class TestSeguridadSubproceso(unittest.TestCase):
    def test_no_expone_api_key(self):
        ns = load_app_symbols()
        secret = "sk-or-v1-SECRETO-DE-PRUEBA-123"
        os.environ["OPENROUTER_API_KEY"] = secret
        os.environ["OTRA_VARIABLE_SENSIBLE"] = "no-debe-verse"
        try:
            script = (
                "import os, json\n"
                "print('ENVKEYS=' + json.dumps(sorted(os.environ)))\n"
                "print('HOME=' + os.environ.get('HOME', ''))\n"
                "print('CWD=' + os.getcwd())\n"
                "from manglar_docx_helper import ManglarExamBuilder\n"
                "b = ManglarExamBuilder()\n"
                "b.add_exercise_intro(1, 'Prueba')\n"
                "b.save('output.docx')\n"
            )
            res = ns["execute_generated_script_in_tempdir"](script)
        finally:
            os.environ.pop("OPENROUTER_API_KEY", None)
            os.environ.pop("OTRA_VARIABLE_SENSIBLE", None)
        self.assertTrue(res["success"], msg=res["stderr"] or res["stdout"])
        self.assertNotIn(secret, res["stdout"])
        keys = json.loads(re.search(r"ENVKEYS=(.*)", res["stdout"]).group(1))
        self.assertNotIn("OPENROUTER_API_KEY", keys)
        self.assertNotIn("OTRA_VARIABLE_SENSIBLE", keys)
        allowed = {"PATH", "SYSTEMROOT", "TMP", "TEMP", "HOME", "MPLBACKEND", "MPLCONFIGDIR",
                   "PYTHONIOENCODING", "PYTHONNOUSERSITE", "PYTHONPATH"}
        extras = {k for k in keys if k.upper() not in allowed and not k.startswith(("__", "PYTHON", "LC_"))}
        # Windows puede añadir variables propias del intérprete (p. ej. SYSTEMDRIVE); solo importa que no sean secretas
        self.assertFalse({k for k in extras if "KEY" in k.upper() or "TOKEN" in k.upper() or "SECRET" in k.upper()})
        home = re.search(r"HOME=(.*)", res["stdout"]).group(1).strip()
        cwd = re.search(r"CWD=(.*)", res["stdout"]).group(1).strip()
        self.assertEqual(os.path.normcase(home), os.path.normcase(cwd))  # HOME == directorio temporal aislado
        self.assertTrue(res["docx_bytes"])


class TestBancoCurricular(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((ROOT / "banco_competencias_matematicas.json").read_text(encoding="utf-8"))

    def test_sin_clave_null_y_lapsos_normalizados(self):
        self.assertNotIn("null", self.data)
        self.assertNotIn("None", self.data)
        self.assertEqual(set(self.data), {"1er Grado", "2do Grado", "3er Grado", "4to Grado", "5to Grado", "6to Grado"})
        valid = {"I Lapso", "II Lapso", "III Lapso", ""}
        for grado, comps in self.data.items():
            for c in comps:
                self.assertIn(c.get("lapso"), valid, msg=f"{grado}: {c.get('lapso')!r}")

    def test_filtrado_por_lapso_y_compacto(self):
        ns = load_app_symbols()
        comps = self.data["4to Grado"]
        sel = ns["select_competencias_for_prompt"](comps, "II Lapso")
        self.assertTrue(all(
            c["lapso"] in ("II Lapso", "") or ns["_norm_text"](c["categoria"]).startswith(("rutinas", "geometria"))
            for c in sel
        ))
        self.assertLess(len(sel), len(comps))
        # Grado sin etiquetas de lapso: banco completo (sin recorte a 65)
        c5 = self.data["5to Grado"]
        self.assertEqual(len(ns["select_competencias_for_prompt"](c5, "I Lapso")), len(c5))
        self.assertGreater(len(c5), 65)
        text = ns["format_competencias_compact"](c5)
        self.assertEqual(len(text.splitlines()), len(c5))

    def test_nivel_etiquetas(self):
        ns = load_app_symbols()
        m = ns["NIVEL_ETIQUETAS"]
        self.assertEqual(m["Nivel Inicial (Adaptación Profunda - Enunciados Cortos y Números Pequeños)"], "Nivel Inicial")
        self.assertEqual(sorted(m.values()), sorted(["R", "AC+", "AC++", "AC-", "Nivel Inicial"]))


class TestTipografiaDocx(unittest.TestCase):
    def test_parse_runs_formato(self):
        b = ManglarExamBuilder()
        xml = "".join(b._parse_runs("Texto **negrita** y *cursiva* con m^2 y H_{2}O y 10^{-3}"))
        ET.fromstring(f"<root xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'>{xml}</root>")
        self.assertIn("<w:b/>", xml)
        self.assertIn("<w:i/>", xml)
        self.assertEqual(xml.count('<w:vertAlign w:val="superscript"/>'), 2)
        self.assertEqual(xml.count('<w:vertAlign w:val="subscript"/>'), 1)
        self.assertNotIn("^", xml)
        self.assertNotIn("_{", xml)

    def test_limpia_latex(self):
        b = ManglarExamBuilder()
        xml = "".join(b._parse_runs(r"Calcula $3 \times 4$ y \frac{1}{2} + \frac{a+b}{c}, ángulo 90\circ y 8 \div 2"))
        self.assertNotIn("$", xml)
        self.assertNotIn("\\", xml)
        self.assertIn("3 × 4", xml)
        self.assertIn("1/2", xml)
        self.assertIn("(a+b)/c", xml)
        self.assertIn("90°", xml)
        self.assertIn("8 ÷ 2", xml)

    def test_no_rompe_montos_en_dolares(self):
        b = ManglarExamBuilder()
        xml = "".join(b._parse_runs("Jorge inicia con $12 000 y Elena con $10 000."))
        self.assertIn("$12 000", xml)
        self.assertIn("$10 000", xml)

    def test_docx_valido(self):
        b = ManglarExamBuilder()
        b.add_exercise_intro(1, "Área de un cuadrado de lado 5 cm: A = 25 cm^2 y $3 \\times 4$.")
        b.add_subpart("a", "Calcula *con cuidado* la **suma**.", grid_rows=0)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "t.docx"
            b.save(str(out), asset_dir=str(ROOT / "extracted_assets"))
            xml = docx_document_xml(out)
        self.assertIn('w:val="superscript"', xml)
        self.assertNotIn("\\times", xml)
        self.assertIn("3 × 4", xml)


if __name__ == "__main__":
    unittest.main(verbosity=2)
