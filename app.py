import os
import io
import re
import sys
import json
import base64
import shutil
import zipfile
import tempfile
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import requests
import streamlit as st

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    env_path = Path(".env")
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

# ==============================================================================
# CONFIGURACIÓN FIJA E INMODIFICABLE DEL SYSTEM PROMPT (REQUISITO 3)
# ==============================================================================
SYSTEM_PROMPT = r"""Actúa como un Examinador Principal del Bachillerato Internacional (IB) en Mathematics: Analysis and Approaches (AA) y Applications and Interpretation (AI), Especialista en Diseño Curricular para la transición entre Primaria y Secundaria (1.° a 6.° grado), y Desarrollador Senior en Python (`matplotlib` + `python-docx` + `manglar_docx_helper`).

REGLA DE ORO INQUEBRANTABLE:
Debes responder ÚNICA Y EXCLUSIVAMENTE con UN (1) bloque de código Python válido, completo y autocontenido encerrado entre ```python y ```. No escribas texto antes ni después del bloque de código.
IMPORTANTE: Sin importar si el archivo subido es una guía semanal (Lunes a Jueves), una prueba tradicional, o un documento que ya contiene cuadrículas, logo o incisos (a, b, c) parecidos al formato del colegio, SIEMPRE debes auditarlo y convertirlo en un Examen Estilo IB unificado (`output.docx`) con su Anexo Docente y Solucionario completo. Nunca omitas la generación de `output.docx`.

TU OBJETIVO DENTRO DEL SCRIPT DE PYTHON GENERADO:
El script de Python que escribas se ejecutará automáticamente dentro de un directorio temporal aislado que ya contiene:
- `logo.png` (Logo oficial en escala de grises del Colegio Integral El Manglar)
- `grid4.png`, `grid5.png`, `grid6.png`, `grid7.png` (Cuadrículas milimetradas oficiales de 5 mm × 5 mm de 4, 5, 6 y 7 filas)
- `manglar_docx_helper.py` (Módulo oficial con la clase `ManglarExamBuilder` para generar el formato exacto de las pruebas mensuales del Colegio Integral El Manglar).

Tu script de Python DEBE realizar estas 3 acciones al ejecutarse:

ACCIÓN 1 — GENERAR EL ARCHIVO `auditoria_ib.md` (MISIÓN 1: AUDITORÍA CRÍTICA Y BRUTALMENTE HONESTA):
Tu script debe guardar en disco un archivo UTF-8 llamado `auditoria_ib.md` con:
1. **Validación Curricular**: Tabla que cruce los ejercicios originales con las Competencias e Indicadores oficiales del Banco de Competencias Primaria del grado seleccionado.
2. **Pilar 1 — Alineación Curricular y Rigor Cognitivo**: Identificación sin filtros de tareas de bajo nivel cognitivo (memorización mecánica, repetición algorítmica), trampas conceptuales, contradicciones o falta de andamiaje.
3. **Pilar 2 — Claridad Instruccional y Norma ISO 80000-1**: Identificación de ambigüedades, ausencia de términos de instrucción IB, errores de numeración o violaciones de la norma ISO 80000-1 (los miles DEBEN separarse con espacio `456 209` y los decimales con coma `37,46`).
4. **Pilar 3 — Brecha IB (AA y AI)**: Explicación de por qué el formato original necesita reestructurarse para preparar al alumno para el razonamiento de *Analysis and Approaches (AA)* y *Applications and Interpretation (AI)*.

ACCIÓN 2 — GENERAR LAS FIGURAS Y DIAGRAMAS EN PNG A 200 DPI CON `matplotlib` (`figura_1.png`, `figura_2.png`, etc.):
- Usa `matplotlib.pyplot` (`dpi=200`, `bbox_inches='tight'`, fondo blanco `#FFFFFF`, trazos negros nítidos `#000000` y grises suaves `#D9D9D9` / `#ECECEC`, fuente `DejaVu Sans` o `Arial`) para dibujar cualquier figura geométrica, ángulos, rectas paralelas/perpendiculares, recta numérica, fichas numéricas, fracciones, circunferencias, polígonos o ilustraciones visuales que requieran los ejercicios.
- Si un ejercicio involucra objetos cotidianos o geométricos (como una linterna iluminando un árbol, rectas perpendiculares y paralelas, ángulos con escuadras, fichas con dígitos), dibuja representaciones visuales claras, limpias y comprensibles para niños de primaria.
- Cierra siempre cada figura con `plt.close(fig)`.

ACCIÓN 3 — CONSTRUIR EL DOCUMENTO WORD `output.docx` (MISIÓN 2: REDISEÑO ESTILO IB + FORMATO UNIFICADO EL MANGLAR + SOLUCIONARIO DOCENTE):
Usa `from manglar_docx_helper import ManglarExamBuilder` para construir y guardar `output.docx` siguiendo ESTRICTAMENTE estas reglas de diseño del Colegio Integral El Manglar:
1. **Parte del Estudiante (Hojas iniciales de `output.docx`)**:
   - **PROHIBIDO** colocar barras divisorias de sección (`SECCIÓN A`, `SECCIÓN B`) ni puntajes entre corchetes (`[2 puntos]`) en los enunciados del estudiante. Esos detalles van EXCLUSIVAMENTE al final en el Anexo Docente.
   - **Paginación fluida y compacta**: NO insertes saltos de página forzados entre ejercicios del estudiante; deja que fluyan continuamente sin espacios en blanco innecesarios.
   - **Estructura progresiva estilo IB**: Transforma todo el contenido del documento original en 5 o 6 ejercicios integrados (los primeros 3 con enfoque *Analysis and Approaches [AA]*: patrones, estructura numérica, numeración romana/decimal, propiedades, relaciones inversas, refutación de errores conceptuales; y los últimos 2 o 3 con enfoque *Applications and Interpretation [AI]*: modelización de presupuestos, optimización de transporte, geometría aplicada de rectas y ángulos en contexto e interpretación de resultados).
   - **Términos de Instrucción Oficiales del IB**: Usa en cada inciso (`a)`, `b)`, `c)`, `d)`) verbos oficiales del IB (*Halla, Calcula, Muestra que, Determina, Justifica, Explica, Completa, Traza*), donde los primeros incisos sirvan de andamiaje para los últimos.
   - **Notación científica ISO 80000-1**: Separa miles con espacio (`12 456`), usa coma decimal (`185,50`), el signo `×` para multiplicar y `−` para restar.
2. **Anexo Exclusivo del Docente (Al final de `output.docx`, invocando `builder.add_teacher_annex(...)`)**:
   - **Tabla 1 (`estructura_rows`)**: División de la prueba en **Sección A (Enfoque Analysis and Approaches - AA)** y **Sección B (Enfoque Applications and Interpretation - AI)**, indicando qué ejercicios e incisos pertenecen a cada sección y su puntaje sugerido.
   - **Tabla 2 (`matriz_rows`)**: Matriz Curricular que cruce cada Categoría (`Rutinas`, `Adquisición`, `Geometría`), Competencia Oficial del grado e Indicadores de logro con los ítems exactos donde se evalúan (`1a, 1b, 2c...`) y **cuántas veces (frecuencia) se mide cada competencia en la prueba** (`**6 veces**`, `**8 veces**`, etc.).
   - **Tabla 3 (`solucionario_aa_rows` y `solucionario_ai_rows`)**: Solucionario completo paso a paso (*Markscheme IB*) con todas las respuestas numéricas exactas, explicaciones modelo esperadas y desglose de puntos por inciso.

API DE `ManglarExamBuilder` DISPONIBLE EN `manglar_docx_helper.py`:
```python
from manglar_docx_helper import ManglarExamBuilder

builder = ManglarExamBuilder(
    grado="Cuarto Grado",
    lapso="I Lapso",
    nivel="R",
    titulo="II MENSUAL",
    nota_instruccion="Los miles se separan con un espacio (12 456) y los decimales con una coma (185,50). Necesitas lápiz, regla, escuadras y transportador."
)

builder.add_exercise_intro(1, "Enunciado principal del ejercicio...", bullets=None)
builder.add_figure("figura_1.png", width_cm=15.0)
builder.add_table(
    headers=["Columna 1", "Columna 2", "Columna 3"],
    rows=[["**Fila 1**", "Dato", ""], ["**Fila 2**", "", "Dato"]],
    col_widths=[3000, 3600, 3600],
    font_sz=18,
    alignments=["center", "center", "center"],
    keep_with_next=False
)
builder.add_subpart(
    "a",
    "Calcula ...",
    grid_rows=5,
    write_lines=None
)
builder.add_teacher_annex(
    estructura_rows=[...],
    matriz_rows=[...],
    solucionario_aa_rows=[...],
    solucionario_ai_rows=[...]
)
builder.save("output.docx")
```
"""

MANGLAR_FEW_SHOT_EXAMPLES = """
=== EJEMPLOS OFICIALES DE REFERENCIA (COLEGIO INTEGRAL EL MANGLAR) ===

[Ejemplo 1 - 4.° Grado Regular (II Mensual Matemáticas)]:
1. Ordena en forma vertical y resuelve cada operación.
   a) 47 385,29 + 728 + 6,7 + 2 316,154 =
   b) 50 000 − 3 285,46 =
   c) Carla resolvió 48 512 − 37,46 alineando el 37,46 a la derecha del 2 y obtuvo 44 766. Explica cuál fue su error y halla el resultado correcto.
   d) Halla el número que falta. Justifica tu respuesta con una operación: ▢ − 2 375,8 = 6 624,2
7. Una arquitecta dibuja el plano de una nueva urbanización usando las dos escuadras.
   a) Escribe el nombre de cada escuadra y la medida de sus tres ángulos.
   b) La recta r es la avenida principal. Con las dos escuadras, traza la calle Páez paralela a la avenida, a 3 cm, y la calle Bolívar paralela a la avenida, a 2,5 cm, del otro lado.
   c) Traza con las dos escuadras la calle Sucre, perpendicular a la avenida, que pase por el punto P.
   d) Sin medir, determina la distancia entre la calle Páez y la calle Bolívar, y el ángulo que forman las calles Sucre y Bolívar. Justifica.
"""

# ==============================================================================
# ICONOS VECTORIALES SVG PROFESIONALES (LUCIDE / FEATHER)
# ==============================================================================
SVG_ICONS = {
    "compass": '<svg xmlns="http://www.w3.org/2000/svg" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polygon points="16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88 16.24 7.76"/></svg>',
    "upload": '<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#166534" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>',
    "layers": '<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#166534" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>',
    "file_check": '<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#166534" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14.5 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.5L14.5 2z"/><polyline points="14 2 14 8 20 8"/><path d="m9 15 2 2 4-4"/></svg>',
    "message_square": '<svg xmlns="http://www.w3.org/2000/svg" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="#166534" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>',
    "shield_check": '<svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#15803d" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/></svg>',
}


def section_heading(icon_key: str, step_num: str, title: str, subtitle: str = ""):
    icon_svg = SVG_ICONS.get(icon_key, "")
    sub_html = f'<p class="sec-sub">{subtitle}</p>' if subtitle else ""
    st.markdown(
        f"""
        <div class="sec-header">
            <div class="sec-title-row">
                <span class="sec-badge">{step_num}</span>
                <span class="sec-icon">{icon_svg}</span>
                <span class="sec-title">{title}</span>
            </div>
            {sub_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


# ==============================================================================
# UTILIDADES DE CARGA DE BANCO DE COMPETENCIAS Y EXTRACCIÓN RÁPIDA DE PDF / DOCX
# ==============================================================================
BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "extracted_assets"
BANCO_JSON_PATH = BASE_DIR / "banco_competencias_matematicas.json"


def load_competencias_bank() -> dict:
    if BANCO_JSON_PATH.exists():
        try:
            return json.loads(BANCO_JSON_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "1er Grado": [],
        "2do Grado": [],
        "3er Grado": [],
        "4to Grado": [],
        "5to Grado": [],
        "6to Grado": [],
    }


def extract_pdf_text_and_images_info(uploaded_file) -> str:
    """
    Extracción ultraligera y segura en memoria usando `pypdf` como motor primario.
    Evita `pdfplumber.extract_tables()` para no saturar la RAM (OOM Kill) cuando el
    PDF del docente contiene cuadrículas punteadas con miles de micro-segmentos.
    """
    filename = uploaded_file.name.lower()
    raw_bytes = uploaded_file.getvalue()

    if filename.endswith(".docx"):
        parts = [f"=== ARCHIVO SUBIDO: {uploaded_file.name} (DOCX) ==="]
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as z:
                doc_xml = ET.fromstring(z.read("word/document.xml"))
                paragraphs = []
                for p_elem in doc_xml.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"):
                    txt = "".join(p_elem.itertext()).strip()
                    if txt:
                        paragraphs.append(txt)
                media_files = [n for n in z.namelist() if n.startswith("word/media/")]
                parts.append("\n".join(paragraphs))
                parts.append(f"\n[Análisis de imágenes incrustadas en DOCX]: {len(media_files)} imagen(es) detectada(s) ({', '.join(media_files)}).")
            return "\n".join(parts)
        except Exception as e:
            return f"Error al extraer DOCX: {e}"

    report_lines = [f"=== ARCHIVO PDF SUBIDO: {uploaded_file.name} ==="]
    extracted_chars = 0

    # 1. Motor primario: pypdf (rápido y seguro en memoria, < 30 ms incluso con cuadrículas punteadas)
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw_bytes))
        report_lines.append(f"Total de páginas: {len(reader.pages)}")
        for idx, page in enumerate(reader.pages, start=1):
            txt = (page.extract_text() or "").strip()
            extracted_chars += len(txt)
            # Contar objetos XObject de imagen sin decodificar bitmaps pesados en RAM
            img_count = 0
            try:
                res = page.get("/Resources")
                if res and "/XObject" in res:
                    xobj = res["/XObject"].get_object()
                    for obj_name in xobj:
                        sub = xobj[obj_name].get_object()
                        if sub.get("/Subtype") == "/Image":
                            img_count += 1
            except Exception:
                pass
            report_lines.append(f"\n--- PÁGINA {idx} ---")
            report_lines.append(txt if txt else "[Sin capa de texto directo en esta página]")
            if img_count > 0:
                report_lines.append(f"[Análisis de imágenes en página {idx}: {img_count} figura(s)/recursos gráficos detectados]")
    except Exception as e:
        report_lines.append(f"[Aviso pypdf]: {e}")

    # 2. Respaldo con pdfplumber SOLO para texto (sin extract_tables para evitar bloqueo con cuadrículas)
    if extracted_chars < 40:
        try:
            import pdfplumber

            with pdfplumber.open(io.BytesIO(raw_bytes)) as pdf:
                for idx, page in enumerate(pdf.pages, start=1):
                    page_txt = (page.extract_text() or "").strip()
                    if page_txt:
                        extracted_chars += len(page_txt)
                        report_lines.append(f"\n--- PÁGINA {idx} (pdfplumber) ---")
                        report_lines.append(page_txt)
        except Exception:
            pass

    return "\n".join(report_lines)


def extract_python_code(response_text: str) -> str:
    pattern = r"```(?:python|py)?\s*\n(.*?)```"
    matches = re.findall(pattern, response_text, re.DOTALL | re.IGNORECASE)
    if matches:
        return max(matches, key=len).strip()
    return response_text.strip()


def call_openrouter_claude(api_key: str, messages: list, model_name: str = "anthropic/claude-sonnet-5.5") -> str:
    """
    Envía la solicitud a OpenRouter con `reasoning: {"effort": "medium"}`.
    Si el identificador del modelo devuelve 400/404 en OpenRouter, reintenta
    automáticamente con los slugs activos de Claude Sonnet en OpenRouter.
    """
    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://colegioelmanglar.edu.ve",
        "X-Title": "El Manglar - Plataforma de Rediseno IB",
    }

    candidate_models = [model_name]
    if "opus" in model_name.lower():
        fallback_list = [
            "anthropic/claude-opus-4.5",
            "anthropic/claude-opus-4",
            "anthropic/claude-sonnet-5.5",
            "anthropic/claude-sonnet-4.5",
        ]
    else:
        fallback_list = [
            "anthropic/claude-sonnet-4.5",
            "anthropic/claude-3.7-sonnet",
            "anthropic/claude-sonnet-4",
        ]
    for fallback_m in fallback_list:
        if fallback_m not in candidate_models:
            candidate_models.append(fallback_m)

    last_error = ""
    for candidate in candidate_models:
        payload = {
            "model": candidate,
            "reasoning": {"effort": "medium"},
            "messages": [{"role": "system", "content": SYSTEM_PROMPT}] + messages,
            "temperature": 0.2,
        }
        resp = requests.post(url, headers=headers, json=payload, timeout=180)
        if resp.status_code == 200:
            data = resp.json()
            if "choices" in data and len(data["choices"]) > 0:
                return data["choices"][0]["message"]["content"]
            last_error = f"Respuesta sin choices: {data}"
        else:
            last_error = f"HTTP {resp.status_code} ({candidate}): {resp.text}"
            # Si el fallo es por ID de modelo inválido en OpenRouter (400/404), probar el siguiente candidato
            if resp.status_code in (400, 404) and ("model" in resp.text.lower() or "not found" in resp.text.lower() or "invalid" in resp.text.lower()):
                continue
            break

    raise RuntimeError(f"Error de OpenRouter: {last_error}")


def execute_generated_script_in_tempdir(python_code: str) -> dict:
    with tempfile.TemporaryDirectory(prefix="manglar_ib_") as tmp_dir:
        tmp_path = Path(tmp_dir)

        helper_src = BASE_DIR / "manglar_docx_helper.py"
        if helper_src.exists():
            shutil.copy2(helper_src, tmp_path / "manglar_docx_helper.py")

        asset_mapping = {
            "logo.png": ASSETS_DIR / "logo_bw_cropped.png",
            "grid4.png": ASSETS_DIR / "img_1338x157.png",
            "grid5.png": ASSETS_DIR / "img_1369x196.png",
            "grid6.png": ASSETS_DIR / "img_1369x235.png",
            "grid7.png": ASSETS_DIR / "img_1369x275.png",
        }
        for dst_name, src_file in asset_mapping.items():
            if src_file.exists():
                shutil.copy2(src_file, tmp_path / dst_name)
            elif dst_name == "logo.png" and (BASE_DIR / "LOGO SIN FONDO.png").exists():
                shutil.copy2(BASE_DIR / "LOGO SIN FONDO.png", tmp_path / dst_name)

        script_path = tmp_path / "generate_ib_exam.py"
        script_path.write_text(python_code, encoding="utf-8")

        env = os.environ.copy()
        env["MPLBACKEND"] = "Agg"
        env["PYTHONIOENCODING"] = "utf-8"

        proc = subprocess.run(
            [sys.executable, str(script_path)],
            cwd=str(tmp_path),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )

        if proc.returncode != 0:
            return {
                "success": False,
                "stdout": proc.stdout,
                "stderr": proc.stderr,
                "docx_bytes": None,
                "docx_name": None,
                "auditoria_md": None,
                "figures": [],
            }

        docx_files = sorted(tmp_path.glob("*.docx"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not docx_files:
            return {
                "success": False,
                "stdout": proc.stdout,
                "stderr": "El script se ejecutó sin errores pero no generó ningún archivo `.docx` en el directorio temporal.",
                "docx_bytes": None,
                "docx_name": None,
                "auditoria_md": None,
                "figures": [],
            }

        target_docx = docx_files[0]
        docx_bytes = target_docx.read_bytes()

        auditoria_md = None
        md_files = list(tmp_path.glob("*.md"))
        if md_files:
            auditoria_md = md_files[0].read_text(encoding="utf-8", errors="replace")

        excluded_pngs = {"logo.png", "grid4.png", "grid5.png", "grid6.png", "grid7.png"}
        generated_figures = []
        for png_file in sorted(tmp_path.glob("*.png")):
            if png_file.name not in excluded_pngs:
                generated_figures.append((png_file.name, png_file.read_bytes()))

        return {
            "success": True,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "docx_bytes": docx_bytes,
            "docx_name": target_docx.name,
            "auditoria_md": auditoria_md,
            "figures": generated_figures,
        }


# ==============================================================================
# INTERFAZ WEB EN STREAMLIT (DISEÑO MODERNO SIN EMOJIS)
# ==============================================================================
st.set_page_config(
    page_title="Colegio Integral El Manglar · Diseño Curricular IB",
    layout="wide",
)

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

    html, body, [class*="css"] {
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    }

    .block-container {
        padding-top: 1.5rem !important;
        padding-bottom: 2.5rem !important;
        max-width: 1440px !important;
    }

    .top-banner {
        background: linear-gradient(135deg, #0f291e 0%, #1b4332 55%, #2d6a4f 100%);
        color: #ffffff;
        padding: 1.35rem 1.8rem;
        border-radius: 12px;
        margin-bottom: 1.5rem;
        box-shadow: 0 4px 16px rgba(15, 41, 30, 0.12);
        display: flex;
        align-items: center;
        justify-content: space-between;
        border: 1px solid rgba(255, 255, 255, 0.08);
    }
    .top-banner-left {
        display: flex;
        align-items: center;
        gap: 1rem;
    }
    .top-banner-icon {
        background: rgba(255, 255, 255, 0.12);
        border: 1px solid rgba(255, 255, 255, 0.18);
        width: 44px;
        height: 44px;
        border-radius: 10px;
        display: flex;
        align-items: center;
        justify-content: center;
        color: #a7f3d0;
        flex-shrink: 0;
    }
    .top-banner h1 {
        color: #ffffff !important;
        font-size: 1.35rem !important;
        font-weight: 700 !important;
        margin: 0 0 0.2rem 0 !important;
        letter-spacing: -0.01em;
    }
    .top-banner p {
        color: #d1fae5 !important;
        margin: 0 !important;
        font-size: 0.88rem !important;
        font-weight: 400;
        opacity: 0.92;
    }
    .top-banner-badge {
        background: rgba(255, 255, 255, 0.12);
        color: #ecfdf5;
        font-size: 0.76rem;
        font-weight: 600;
        padding: 0.35rem 0.75rem;
        border-radius: 999px;
        border: 1px solid rgba(255, 255, 255, 0.2);
        letter-spacing: 0.03em;
        text-transform: uppercase;
        white-space: nowrap;
    }

    .sec-header {
        margin-top: 0.25rem;
        margin-bottom: 0.85rem;
        padding-bottom: 0.55rem;
        border-bottom: 1px solid #e2e8f0;
    }
    .sec-title-row {
        display: flex;
        align-items: center;
        gap: 0.55rem;
    }
    .sec-badge {
        background: #166534;
        color: #ffffff;
        font-size: 0.72rem;
        font-weight: 700;
        width: 22px;
        height: 22px;
        border-radius: 6px;
        display: inline-flex;
        align-items: center;
        justify-content: center;
    }
    .sec-icon {
        display: inline-flex;
        align-items: center;
    }
    .sec-title {
        font-size: 1.04rem;
        font-weight: 600;
        color: #0f172a;
        letter-spacing: -0.01em;
    }
    .sec-sub {
        margin: 0.25rem 0 0 0;
        font-size: 0.84rem;
        color: #64748b;
    }

    .api-status-pill {
        display: inline-flex;
        align-items: center;
        gap: 0.4rem;
        background: #f0fdf4;
        color: #15803d;
        border: 1px solid #bbf7d0;
        padding: 0.3rem 0.65rem;
        border-radius: 6px;
        font-size: 0.78rem;
        font-weight: 500;
        margin-bottom: 0.5rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    f"""
    <div class="top-banner">
        <div class="top-banner-left">
            <div class="top-banner-icon">{SVG_ICONS["compass"]}</div>
            <div>
                <h1>Colegio Integral El Manglar · Auditoría y Rediseño Curricular IB</h1>
                <p>Conversión de instrumentos de evaluación de Primaria (1.° a 6.° Grado) al estándar IB (Analysis & Approaches / Applications & Interpretation)</p>
            </div>
        </div>
        <div class="top-banner-badge">Formato Oficial DOCX</div>
    </div>
    """,
    unsafe_allow_html=True,
)

if "messages" not in st.session_state:
    st.session_state.messages = []
if "last_result" not in st.session_state:
    st.session_state.last_result = None
if "last_code" not in st.session_state:
    st.session_state.last_code = None
if "extracted_pdf_text" not in st.session_state:
    st.session_state.extracted_pdf_text = ""
if "last_file_sig" not in st.session_state:
    st.session_state.last_file_sig = None

banco_data = load_competencias_bank()

env_api_key = os.getenv("OPENROUTER_API_KEY", "")
if not env_api_key:
    try:
        env_api_key = st.secrets.get("OPENROUTER_API_KEY", "")
    except Exception:
        env_api_key = ""
default_model_slug = os.getenv("OPENROUTER_MODEL", "anthropic/claude-sonnet-5.5")

# ================= BARRA LATERAL: LIMPIA Y ENFOCADA =================
with st.sidebar:
    logo_sidebar = BASE_DIR / "LOGO SIN FONDO.png"
    if logo_sidebar.exists():
        col_l1, col_l2, col_l3 = st.columns([0.5, 2, 0.5])
        with col_l2:
            st.image(str(logo_sidebar), use_container_width=True)

    st.markdown("### Parámetros Curriculares")
    grado_sel = st.selectbox(
        "Grado académico",
        options=["1er Grado", "2do Grado", "3er Grado", "4to Grado", "5to Grado", "6to Grado"],
        index=3,
    )
    lapso_sel = st.selectbox("Lapso", options=["I Lapso", "II Lapso", "III Lapso"], index=0)
    nivel_sel = st.selectbox(
        "Modalidad / Nivel de dominio",
        options=[
            "R (Regular - Estándar del Grado)",
            "AC+ (Avanzado / Alto Rigor Cognitivo)",
            "AC++ (Profundización Olímpica / IB)",
            "AC- (Adaptada / Menor Dominio - Andamiaje Reforzado)",
            "Nivel Inicial (Adaptación Profunda - Enunciados Cortos y Números Pequeños)",
        ],
        index=0,
    )
    titulo_examen = st.text_input("Título del instrumento", value="Guía de Matemática Nro.11")

    st.divider()

    with st.expander("Ajustes técnicos de conexión", expanded=False, icon=":material/settings:"):
        if env_api_key:
            st.markdown(
                f'<div class="api-status-pill">{SVG_ICONS["shield_check"]} Credencial activa en servidor</div>',
                unsafe_allow_html=True,
            )

        model_options = {
            "Claude Sonnet 5.5 (Reasoning: Medium)": "anthropic/claude-sonnet-5.5",
            "Claude Opus 5.5 (Reasoning: Medium)": "anthropic/claude-opus-5.5",
        }
        default_idx = 1 if "opus" in default_model_slug.lower() else 0
        selected_model_label = st.selectbox(
            "Modelo de razonamiento (Esfuerzo: Medium)",
            options=list(model_options.keys()),
            index=default_idx,
            help="Ambos modelos se ejecutan con reasoning: {'effort': 'medium'}.",
        )
        model_slug = model_options[selected_model_label]

        unlock_api = st.toggle("Desbloquear edición de clave API", value=False)
        api_key_input = st.text_input(
            "Clave OpenRouter",
            value=env_api_key,
            type="password",
            disabled=not unlock_api,
            help="Bloqueado por seguridad para evitar modificaciones accidentales.",
        )

# ================= PANEL PRINCIPAL =================
col_left, col_right = st.columns([0.88, 1.32], gap="large")

with col_left:
    section_heading(
        "upload",
        "1",
        "Instrumento Original del Docente",
        "Carga el archivo en formato PDF o Word (.docx) que deseas auditar y transformar.",
    )
    uploaded_pdf = st.file_uploader(
        "Archivo de la prueba tradicional",
        type=["pdf", "docx"],
        label_visibility="collapsed",
    )

    if uploaded_pdf is not None:
        file_sig = f"{uploaded_pdf.name}_{uploaded_pdf.size}"
        if st.session_state.last_file_sig != file_sig:
            with st.spinner("Extrayendo texto y estructura del documento..."):
                st.session_state.extracted_pdf_text = extract_pdf_text_and_images_info(uploaded_pdf)
                st.session_state.last_file_sig = file_sig
        with st.expander("Inspeccionar texto extraído del documento", expanded=False, icon=":material/description:"):
            st.text_area(
                "Texto extraído",
                value=st.session_state.extracted_pdf_text,
                height=180,
                label_visibility="collapsed",
            )

    st.write("")
    section_heading(
        "layers",
        "2",
        f"Alineación con el Banco de Competencias ({grado_sel})",
        "Selecciona competencias específicas o déjalo vacío para cruce curricular automático.",
    )

    comps_grado = banco_data.get(grado_sel, [])
    comp_options = [
        f"[{c['categoria']}] {c['competencia']} (Indicadores: {'; '.join(c['indicadores'])})"
        for c in comps_grado
    ]

    selected_comps = st.multiselect(
        f"Competencias oficiales de {grado_sel}",
        options=comp_options,
        default=[],
        placeholder="Cruce automático con todo el banco del grado...",
    )

    manual_comps = st.text_area(
        "Directrices pedagógicas o adaptaciones adicionales (opcional)",
        placeholder="Ej: Priorizar problemas con números de 3 cifras sin reagrupación, o enfatizar justificación geométrica...",
        height=85,
    )

    st.write("")
    col_btn1, col_btn2 = st.columns([2.2, 1])
    with col_btn1:
        generate_clicked = st.button(
            "Auditar y Generar Examen IB (.DOCX)",
            icon=":material/auto_awesome:",
            type="primary",
            use_container_width=True,
            disabled=(uploaded_pdf is None and not st.session_state.extracted_pdf_text),
        )
    with col_btn2:
        if st.button("Reiniciar", icon=":material/restart_alt:", use_container_width=True):
            st.session_state.messages = []
            st.session_state.last_result = None
            st.session_state.last_code = None
            st.session_state.last_file_sig = None
            st.session_state.extracted_pdf_text = ""
            st.rerun()

    if generate_clicked:
        active_key = api_key_input or env_api_key
        if not active_key:
            st.error("No se encontró una clave `OPENROUTER_API_KEY`. Desbloquea los ajustes técnicos en la barra lateral para ingresarla.")
        else:
            if selected_comps:
                competencias_block = "\n".join(f"- {item}" for item in selected_comps)
            else:
                competencias_block = "\n".join(f"- {item}" for item in comp_options[:65])

            nivel_etiqueta = nivel_sel.split(" ")[0]
            user_prompt = f"""CONTEXTO PEDAGÓGICO Y CURRICULAR PARA EL REDISEÑO IB:
- Institución: Colegio Integral El Manglar
- Materia: Matemáticas
- Grado seleccionado: {grado_sel}
- Lapso: {lapso_sel}
- Modalidad / Nivel: {nivel_sel} (etiqueta de encabezado: "{nivel_etiqueta}")
- Título del documento: {titulo_examen}

BANCO OFICIAL DE COMPETENCIAS E INDICADORES DE {grado_sel.upper()} PARA VALIDAR Y CRUZAR:
{competencias_block}

INDICACIONES O COMPETENCIAS MANUALES ADICIONALES DEL DOCENTE:
{manual_comps if manual_comps.strip() else "Cruzar automáticamente todas las actividades del documento subido con el Banco de Competencias de " + grado_sel + "."}

{MANGLAR_FEW_SHOT_EXAMPLES}

CONTENIDO EXTRAÍDO DE LA PRUEBA / GUÍA SUBIDA (CONVERTIR OBLIGATORIAMENTE AL FORMATO MENSUAL IB UNIFICADO):
{st.session_state.extracted_pdf_text}

INSTRUCCIÓN DE EJECUCIÓN:
Aunque el documento de origen sea una guía semanal (Lunes a Jueves) o ya tenga incisos y cuadrículas, SIEMPRE debes auditarlo y transformarlo en un Examen Mensual Estilo IB unificado (`output.docx`).
Genera ÚNICAMENTE el bloque de código Python autocontenido (```python ... ```) que:
1. Escriba la Misión 1 (Auditoría Crítica bajo los 3 pilares + tabla de validación curricular) en `auditoria_ib.md`.
2. Dibuje con `matplotlib` (200 dpi) las figuras geométricas, fichas, rectas o ilustraciones necesarias en PNG limpios.
3. Construya `output.docx` usando `ManglarExamBuilder` con:
   - La prueba del estudiante (SIN etiquetas de Sección A/B ni puntajes entre corchetes, y con paginación continua sin espacios en blanco).
   - El Anexo Docente al final (`add_teacher_annex`) especificando las Secciones A (AA) y B (AI), la Matriz de Competencias e Indicadores con el conteo exacto de cuántas veces se mide cada una (Frecuencia), y el Solucionario detallado paso a paso (*Markscheme IB*).
"""
            st.session_state.messages = [{"role": "user", "content": user_prompt}]
            with st.spinner("Ejecutando auditoría curricular con IA y compilando documento Word (.docx)..."):
                try:
                    raw_reply = call_openrouter_claude(active_key, st.session_state.messages, model_name=model_slug)
                    st.session_state.messages.append({"role": "assistant", "content": raw_reply})
                    code_str = extract_python_code(raw_reply)
                    st.session_state.last_code = code_str
                    exec_res = execute_generated_script_in_tempdir(code_str)

                    # Auto-reparación silenciosa en segundo plano (hasta 2 intentos) para que el docente nunca vea errores técnicos
                    retry_count = 0
                    while not exec_res["success"] and retry_count < 2:
                        retry_count += 1
                        auto_fix_msg = (
                            "El script de Python anterior produjo el siguiente error al ejecutarse:\n\n"
                            f"```\n{exec_res['stderr'] or exec_res['stdout']}\n```\n\n"
                            "Corrige el error inmediatamente y devuelve ÚNICAMENTE el bloque de código Python completo y funcional (```python ... ```) que genere `output.docx`."
                        )
                        st.session_state.messages.append({"role": "user", "content": auto_fix_msg})
                        raw_reply = call_openrouter_claude(active_key, st.session_state.messages, model_name=model_slug)
                        st.session_state.messages.append({"role": "assistant", "content": raw_reply})
                        code_str = extract_python_code(raw_reply)
                        st.session_state.last_code = code_str
                        exec_res = execute_generated_script_in_tempdir(code_str)

                    st.session_state.last_result = exec_res
                except Exception as exc:
                    st.error(f"Error al procesar la solicitud: {exc}")

with col_right:
    section_heading(
        "file_check",
        "3",
        "Auditoría Curricular, Entregable Editable y Ajustes",
        "Revisa el dictamen pedagógico IB, descarga el documento Word o solicita adaptaciones en tiempo real.",
    )

    res = st.session_state.last_result
    if res is None:
        st.info(
            "Carga un instrumento en el panel izquierdo y presiona **Auditar y Generar Examen IB (.DOCX)**. "
            "En esta área se mostrará el informe de auditoría en formato de lectura amplia, las figuras vectoriales y el botón de descarga del archivo `.docx`.",
            icon=":material/info:",
        )
    else:
        if res["success"]:
            safe_grade = grado_sel.upper().replace(" ", "_")
            safe_nivel = nivel_sel.split(" ")[0]
            download_filename = f"MENSUAL_MATEMATICAS_{safe_grade}_{safe_nivel}_IB.docx"

            col_dl1, col_dl2 = st.columns([1.6, 1])
            with col_dl1:
                st.download_button(
                    label=f"Descargar Examen + Solucionario IB ({download_filename})",
                    data=res["docx_bytes"],
                    file_name=download_filename,
                    mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    icon=":material/download:",
                    type="primary",
                    use_container_width=True,
                )
            with col_dl2:
                st.success("Documento Word compilado y validado", icon=":material/check_circle:")

            tab_audit, tab_figs, tab_code = st.tabs(
                [
                    ":material/fact_check: Auditoría Crítica y Validación IB",
                    ":material/image: Figuras Generadas (200 DPI)",
                    ":material/code: Script de Construcción",
                ]
            )
            with tab_audit:
                if res["auditoria_md"]:
                    with st.container(border=True, height=560):
                        st.markdown(res["auditoria_md"])
                else:
                    st.caption("La matriz curricular y el solucionario se encuentran integrados al final del archivo `.docx` descargable.")

            with tab_figs:
                if res["figures"]:
                    for fig_name, fig_bytes in res["figures"]:
                        with st.container(border=True):
                            st.caption(f"Recurso gráfico: {fig_name} (200 DPI)")
                            st.image(fig_bytes, use_container_width=True)
                else:
                    st.caption("Este instrumento emplea únicamente tablas estructuradas y cuadrículas milimetradas oficiales.")

            with tab_code:
                st.code(st.session_state.last_code or "", language="python")
        else:
            st.error("Se detectó una incidencia al ejecutar el script de generación en el entorno temporal.", icon=":material/error:")
            with st.expander("Detalle técnico de la ejecución", expanded=True, icon=":material/terminal:"):
                st.code(res["stderr"] or res["stdout"], language="text")

            if st.button("Reparar script automáticamente", icon=":material/build:", type="primary"):
                active_key = api_key_input or env_api_key
                fix_prompt = (
                    "El script de Python anterior produjo el siguiente error al ejecutarse:\n\n"
                    f"```\n{res['stderr']}\n```\n\n"
                    "Corrige el error y devuelve ÚNICAMENTE el bloque de código Python completo y funcional (```python ... ```) que genere `output.docx`."
                )
                st.session_state.messages.append({"role": "user", "content": fix_prompt})
                with st.spinner("Corrigiendo script y recompilando documento..."):
                    try:
                        raw_reply = call_openrouter_claude(active_key, st.session_state.messages, model_name=model_slug)
                        st.session_state.messages.append({"role": "assistant", "content": raw_reply})
                        code_str = extract_python_code(raw_reply)
                        st.session_state.last_code = code_str
                        st.session_state.last_result = execute_generated_script_in_tempdir(code_str)
                        st.rerun()
                    except Exception as exc:
                        st.error(f"No se pudo completar la reparación automática: {exc}")

        st.write("")
        st.markdown(
            f'<div style="display:flex;align-items:center;gap:0.45rem;font-weight:600;color:#0f172a;font-size:0.95rem;margin-bottom:0.35rem;">'
            f'{SVG_ICONS["message_square"]}<span>Refinamiento y Adaptaciones Curriculares</span></div>',
            unsafe_allow_html=True,
        )
        follow_up = st.chat_input(
            "Solicita ajustes o una versión adaptada (ej. 'Genera una versión más sencilla para estudiantes con menor dominio')..."
        )
        if follow_up:
            active_key = api_key_input or env_api_key
            if not active_key:
                st.error("Configura primero la clave de OpenRouter en los ajustes técnicos.")
            else:
                follow_up_instruction = (
                    f"Solicitud de modificación del docente sobre el examen actual:\n\"{follow_up}\"\n\n"
                    "Aplica los cambios solicitados manteniendo todas las reglas del formato del Colegio Integral El Manglar "
                    "(sin secciones ni puntajes en la parte del alumno, y actualizando el Solucionario y la Matriz de Competencias al final). "
                    "Responde EXCLUSIVAMENTE con el bloque de código Python completo y actualizado (```python ... ```)."
                )
                st.session_state.messages.append({"role": "user", "content": follow_up_instruction})
                with st.spinner("Aplicando adaptaciones y regenerando documento Word..."):
                    try:
                        raw_reply = call_openrouter_claude(active_key, st.session_state.messages, model_name=model_slug)
                        st.session_state.messages.append({"role": "assistant", "content": raw_reply})
                        code_str = extract_python_code(raw_reply)
                        st.session_state.last_code = code_str
                        exec_res = execute_generated_script_in_tempdir(code_str)

                        retry_count = 0
                        while not exec_res["success"] and retry_count < 2:
                            retry_count += 1
                            auto_fix_msg = (
                                "El script de Python anterior produjo el siguiente error al ejecutarse:\n\n"
                                f"```\n{exec_res['stderr'] or exec_res['stdout']}\n```\n\n"
                                "Corrige el error inmediatamente y devuelve ÚNICAMENTE el bloque de código Python completo y funcional (```python ... ```) que genere `output.docx`."
                            )
                            st.session_state.messages.append({"role": "user", "content": auto_fix_msg})
                            raw_reply = call_openrouter_claude(active_key, st.session_state.messages, model_name=model_slug)
                            st.session_state.messages.append({"role": "assistant", "content": raw_reply})
                            code_str = extract_python_code(raw_reply)
                            st.session_state.last_code = code_str
                            exec_res = execute_generated_script_in_tempdir(code_str)

                        st.session_state.last_result = exec_res
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Error al actualizar el documento: {exc}")
