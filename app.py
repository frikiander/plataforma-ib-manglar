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

from exam_schema import (
    ExamDocumentSpec,
    WIZARD_GRAPHIC_MODES,
    WizardExamBlueprint,
    WizardExercisePlan,
)
from exam_compiler import compile_exam_from_spec
from history_store import ExamHistoryStore
from qa_agents import (
    AUDITOR_MODEL_CATALOG,
    DESIGNER_SCHEMA_SYSTEM_PROMPT,
    build_default_wizard_blueprint,
    generate_differentiated_exam_pipeline,
    generate_verified_exam_pipeline,
    propose_wizard_blueprint,
    regenerate_single_wizard_exercise,
)

# ==============================================================================
# SYSTEM PROMPT DE COMPATIBILIDAD RETROACTIVA (PARA REGISTROS HEREDADOS FASE 1-3)
# ==============================================================================
SYSTEM_PROMPT = DESIGNER_SCHEMA_SYSTEM_PROMPT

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
# ICONOS VECTORIALES SVG PROFESIONALES (LUCIDE / FEATHER — SIN EMOJIS)
# ==============================================================================
SVG_ICONS = {
    "compass": '<svg xmlns="http://www.w3.org/2000/svg" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polygon points="16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88 16.24 7.76"/></svg>',
    "upload": '<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#166534" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>',
    "layers": '<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#166534" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>',
    "file_check": '<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#166534" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14.5 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.5L14.5 2z"/><polyline points="14 2 14 8 20 8"/><path d="m9 15 2 2 4-4"/></svg>',
    "message_square": '<svg xmlns="http://www.w3.org/2000/svg" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="#166534" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>',
    "shield_check": '<svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#15803d" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/></svg>',
    "git_branch": '<svg xmlns="http://www.w3.org/2000/svg" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="#166534" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="6" y1="3" x2="6" y2="15"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M18 9a9 9 0 0 1-9 9"/></svg>',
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


def render_qa_badge(text: str, variant: str = "ok") -> str:
    palette = {
        "ok": ("#ecfdf5", "#15803d", "#bbf7d0"),
        "warn": ("#fffbeb", "#b45309", "#fde68a"),
        "err": ("#fef2f2", "#b91c1c", "#fecaca"),
        "neutral": ("#f1f5f9", "#334155", "#cbd5e1"),
    }
    bg, fg, border = palette.get(variant, palette["neutral"])
    return (
        f'<span style="display:inline-block;background:{bg};color:{fg};border:1px solid {border};'
        f'padding:0.2rem 0.6rem;border-radius:999px;font-size:0.76rem;font-weight:600;'
        f'letter-spacing:0.02em;margin-right:0.4rem;">{text}</span>'
    )


# ==============================================================================
# UTILIDADES DE BANCO DE COMPETENCIAS, EXTRACCIÓN Y SUBPROCESO AISLADO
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

    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw_bytes))
        report_lines.append(f"Total de páginas: {len(reader.pages)}")
        for idx, page in enumerate(reader.pages, start=1):
            txt = (page.extract_text() or "").strip()
            extracted_chars += len(txt)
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


def extract_multiple_files_text(uploaded_files: list) -> tuple[str, list[str]]:
    """Extrae y consolida hasta 3 documentos fuente (PDF o DOCX) con delimitadores claros."""
    files = list(uploaded_files or [])[:3]
    names = [f.name for f in files]
    if not files:
        return "", []
    if len(files) == 1:
        return extract_pdf_text_and_images_info(files[0]), names

    blocks = [f"=== CONJUNTO DE DOCUMENTOS FUENTE ({len(files)} archivos cargados para síntesis e integración IB) ==="]
    for idx, f_obj in enumerate(files, start=1):
        blocks.append(f"\n>>> DOCUMENTO FUENTE {idx} DE {len(files)}: {f_obj.name} <<<")
        blocks.append(extract_pdf_text_and_images_info(f_obj))
    return "\n".join(blocks), names


def extract_python_code(response_text: str) -> str:
    pattern = r"```(?:python|py)?\s*\n(.*?)```"
    matches = re.findall(pattern, response_text, re.DOTALL | re.IGNORECASE)
    if matches:
        return max(matches, key=len).strip()
    return response_text.strip()


NIVEL_ETIQUETAS = {
    "R (Regular - Estándar del Grado)": "R",
    "AC+ (Avanzado / Alto Rigor Cognitivo)": "AC+",
    "AC++ (Profundización Olímpica / IB)": "AC++",
    "AC- (Adaptada / Menor Dominio - Andamiaje Reforzado)": "AC-",
    "Nivel Inicial (Adaptación Profunda - Enunciados Cortos y Números Pequeños)": "Nivel Inicial",
}

LAPSOS_VALIDOS = ("I Lapso", "II Lapso", "III Lapso")


def _norm_text(value) -> str:
    import unicodedata

    return unicodedata.normalize("NFD", str(value)).encode("ascii", "ignore").decode("ascii").lower()


def select_competencias_for_prompt(comps: list, lapso_sel: str, geometry_only: bool = False) -> list:
    """
    Filtra el banco del grado por lapso cuando existen competencias etiquetadas con ese lapso,
    incluyendo siempre las transversales (lapso == "") y las categorías RUTINAS y Geometría.
    Si `geometry_only=True`, devuelve exclusivamente competencias de categoría Geometría.
    """
    if geometry_only:
        geo_comps = [c for c in comps if _norm_text(c.get("categoria", "")).startswith("geometria")]
        if any(c.get("lapso") == lapso_sel for c in geo_comps):
            return [c for c in geo_comps if c.get("lapso") in (lapso_sel, "")]
        return geo_comps

    if not any(c.get("lapso") == lapso_sel for c in comps):
        return list(comps)
    selected = []
    for c in comps:
        lap = c.get("lapso", "")
        cat = _norm_text(c.get("categoria", ""))
        if lap == lapso_sel or lap == "" or cat.startswith("rutinas") or cat.startswith("geometria"):
            selected.append(c)
    return selected


def format_competencias_compact(comps: list) -> str:
    """Una línea por competencia, sin repetir indicadores idénticos a la competencia ni duplicados."""
    short_cat = {"rutinas": "Rutinas", "adquisicion": "Adquisición", "geometria": "Geometría"}
    lines = []
    for c in comps:
        comp = " ".join(str(c.get("competencia", "")).split())
        raw_cat = c.get("categoria", "")
        cat = next((v for k, v in short_cat.items() if _norm_text(raw_cat).startswith(k)), raw_cat)
        comp_key = _norm_text(comp).strip(" .")
        seen, inds = set(), []
        for ind in c.get("indicadores", []):
            ind_s = " ".join(str(ind).split())
            key = _norm_text(ind_s).strip(" .")
            if not key or key == comp_key or key in seen:
                continue
            seen.add(key)
            inds.append(ind_s)
        tag = f" ({c['lapso']})" if c.get("lapso") else ""
        line = f"- [{cat}]{tag} {comp}"
        if inds:
            line += " | Indicadores: " + "; ".join(inds)
        lines.append(line)
    return "\n".join(lines)


def _extra_pythonpath() -> str:
    """
    Con PYTHONNOUSERSITE=1 el subproceso no ve paquetes instalados en el user-site
    (típico en desarrollo local con Windows). Solo en ese caso se expone ese directorio
    de librerías (no contiene secretos). En servidores (Railway/Streamlit Cloud) devuelve "".
    """
    try:
        import site
        import importlib.util

        user_site = site.getusersitepackages()
        if not user_site or not os.path.isdir(user_site):
            return ""
        spec = importlib.util.find_spec("matplotlib")
        if spec and spec.origin and os.path.abspath(spec.origin).startswith(os.path.abspath(user_site)):
            return user_site
    except Exception:
        pass
    return ""


def execute_generated_script_in_tempdir(python_code: str) -> dict:
    """
    Ejecutor aislado retrocompatible para recompilar registros antiguos de `ExamHistoryStore`
    que únicamente almacenaban `script_python` (fases previas a `ExamDocumentSpec`).
    """
    with tempfile.TemporaryDirectory(prefix="manglar_ib_") as tmp_dir:
        tmp_path = Path(tmp_dir)

        helper_src = BASE_DIR / "manglar_docx_helper.py"
        if helper_src.exists():
            shutil.copy2(helper_src, tmp_path / "manglar_docx_helper.py")

        visual_kit_src = BASE_DIR / "manglar_visual_kit.py"
        if visual_kit_src.exists():
            shutil.copy2(visual_kit_src, tmp_path / "manglar_visual_kit.py")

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
        extra_pp = _extra_pythonpath()
        if extra_pp:
            safe_env["PYTHONPATH"] = extra_pp
        (tmp_path / ".mplconfig").mkdir(exist_ok=True)

        proc = subprocess.run(
            [sys.executable, str(script_path)],
            cwd=str(tmp_path),
            env=safe_env,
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


def _apply_pipeline_result(pipeline_res: dict) -> None:
    st.session_state.last_result = pipeline_res
    st.session_state.current_spec = pipeline_res.get("spec")
    st.session_state.qa_report = pipeline_res.get("qa_report")
    st.session_state.messages = pipeline_res.get("messages", [])
    if pipeline_res.get("last_usage"):
        st.session_state.last_usage = pipeline_res["last_usage"]
    spec_obj = pipeline_res.get("spec")
    if spec_obj is not None:
        st.session_state.last_code = json.dumps(spec_obj.model_dump(mode="json"), ensure_ascii=False, indent=2)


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

    .diff-bar-card {
        background: #f8fafc;
        border: 1px solid #e2e8f0;
        border-radius: 10px;
        padding: 0.75rem 0.95rem 0.45rem 0.95rem;
        margin: 0.65rem 0 0.85rem 0;
    }
    .diff-bar-title {
        display: flex;
        align-items: center;
        gap: 0.45rem;
        font-size: 0.9rem;
        font-weight: 600;
        color: #0f172a;
        margin-bottom: 0.15rem;
    }
    .diff-bar-sub {
        font-size: 0.8rem;
        color: #64748b;
        margin-bottom: 0.45rem;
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
                <p>Arquitectura de verificación formal (4 etapas: Esquema Pydantic · SymPy/Assert · Auditor Adversario + Visual QA · DOCX Determinista)</p>
            </div>
        </div>
        <div class="top-banner-badge">Verificación Formal · 300 DPI</div>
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
if "last_usage" not in st.session_state:
    st.session_state.last_usage = None
if "current_spec" not in st.session_state:
    st.session_state.current_spec = None
if "qa_report" not in st.session_state:
    st.session_state.qa_report = None
if "source_filenames" not in st.session_state:
    st.session_state.source_filenames = []
if "wizard_step" not in st.session_state:
    st.session_state.wizard_step = 1
if "wizard_ex_idx" not in st.session_state:
    st.session_state.wizard_ex_idx = 0
if "wizard_blueprint" not in st.session_state:
    st.session_state.wizard_blueprint = build_default_wizard_blueprint()
if "wizard_has_proposal" not in st.session_state:
    st.session_state.wizard_has_proposal = False
if "wizard_show_result" not in st.session_state:
    st.session_state.wizard_show_result = False
if "wizard_rev" not in st.session_state:
    st.session_state.wizard_rev = 0

banco_data = load_competencias_bank()
history_store = ExamHistoryStore()

env_api_key = os.getenv("OPENROUTER_API_KEY", "")
if not env_api_key:
    try:
        env_api_key = st.secrets.get("OPENROUTER_API_KEY", "")
    except Exception:
        env_api_key = ""
default_model_slug = os.getenv("OPENROUTER_MODEL", "anthropic/claude-sonnet-5.5")
default_auditor_slug = os.getenv("OPENROUTER_AUDITOR_MODEL", "google/gemini-2.5-flash")
default_visual_qa_slug = os.getenv("OPENROUTER_VISUAL_QA_MODEL", "google/gemini-2.5-flash")

# ================= BARRA LATERAL: PARÁMETROS, HISTORIAL Y AJUSTES =================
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
        options=list(NIVEL_ETIQUETAS.keys()),
        index=0,
    )
    titulo_examen = st.text_input("Título del instrumento", value="Guía de Matemática Nro.11")

    st.divider()

    with st.expander("Historial de exámenes", expanded=False, icon=":material/history:"):
        recent_exams = history_store.list_exams(limit=20)
        if not recent_exams:
            st.caption("Aún no hay exámenes almacenados en el historial.")
        else:
            hist_options = {
                f"{r['titulo']} · {r['grado']} ({r['nivel']}) · {r['created_at'][:10]}": r["id"]
                for r in recent_exams
            }
            chosen_hist_label = st.selectbox(
                "Instrumentos guardados",
                options=list(hist_options.keys()),
                label_visibility="collapsed",
            )
            if st.button("Cargar desde historial", icon=":material/folder_open:", use_container_width=True):
                rec = history_store.get_exam(hist_options[chosen_hist_label])
                if rec is not None:
                    if rec.get("has_exam_spec") and rec.get("exam_spec"):
                        try:
                            loaded_spec = ExamDocumentSpec.model_validate(rec["exam_spec"])
                            comp_res = compile_exam_from_spec(loaded_spec, base_dir=BASE_DIR)
                            loaded_qa = rec.get("qa_report") or {
                                "compile_report": comp_res.get("compile_report", {})
                            }
                            _apply_pipeline_result(
                                {
                                    **comp_res,
                                    "spec": loaded_spec,
                                    "qa_report": loaded_qa,
                                    "messages": [],
                                }
                            )
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Error al recompilar especificación del historial: {exc}")
                    elif rec.get("is_legacy_script") and rec.get("script_python"):
                        legacy_res = execute_generated_script_in_tempdir(rec["script_python"])
                        if not legacy_res.get("auditoria_md") and rec.get("auditoria_md"):
                            legacy_res["auditoria_md"] = rec["auditoria_md"]
                        st.session_state.last_result = legacy_res
                        st.session_state.current_spec = None
                        st.session_state.qa_report = {"legacy_mode": True}
                        st.session_state.last_code = rec["script_python"]
                        st.rerun()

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
            "Modelo Diseñador IB (Etapa 1)",
            options=list(model_options.keys()),
            index=default_idx,
            help="Ejecuta el diseño curricular y esquema JSON con reasoning: {'effort': 'medium'}.",
        )
        model_slug = model_options[selected_model_label]

        enable_external_qa = st.toggle(
            "Activar Auditor Adversario y Visual QA",
            value=True,
            help="Activa la Etapa 3 (doble verificación matemática ciega e inspección visual de PNGs). Desactívalo solo si requieres modo rápido.",
        )

        auditor_labels = list(AUDITOR_MODEL_CATALOG.keys())
        auditor_slugs = list(AUDITOR_MODEL_CATALOG.values())
        auditor_default_idx = auditor_slugs.index(default_auditor_slug) if default_auditor_slug in auditor_slugs else 0
        selected_auditor_label = st.selectbox(
            "Modelo Auditor Matemático Adversario",
            options=auditor_labels,
            index=auditor_default_idx,
            disabled=not enable_external_qa,
        )
        auditor_model_slug = AUDITOR_MODEL_CATALOG[selected_auditor_label]
        if enable_external_qa and auditor_model_slug == "microsoft/phi-4-reasoning-plus":
            st.warning(
                "Uso lógico/matemático puro: Phi-4 Reasoning Plus destaca en verificación algebraica y aritmética formal, "
                "pero puede emitir trazas internas en inglés y tiene menor sensibilidad estilística en español escolar.",
                icon=":material/warning:",
            )

        visual_qa_model_slug = default_visual_qa_slug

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
        "Origen de la Evaluación",
        "Elige si deseas transformar pruebas/guías existentes (1 a 3 archivos) o diseñar la evaluación desde cero a partir de competencias e indicadores.",
    )
    source_origin = st.radio(
        "Origen de la evaluación",
        options=[
            "Desde archivo(s) PDF / Word (1 a 3)",
            "Desde Competencias e Indicadores (sin archivo)",
        ],
        horizontal=True,
        label_visibility="collapsed",
    )
    from_competencies_only = source_origin == "Desde Competencias e Indicadores (sin archivo)"

    uploaded_files = []
    if not from_competencies_only:
        uploaded_files_raw = st.file_uploader(
            "Archivos de pruebas o guías originales (máximo 3)",
            type=["pdf", "docx"],
            accept_multiple_files=True,
            label_visibility="collapsed",
        )

        uploaded_files = list(uploaded_files_raw or [])
        if len(uploaded_files) > 3:
            st.warning(
                f"Cargaste {len(uploaded_files)} archivos. El límite máximo es de 3 documentos; se procesarán únicamente los primeros 3.",
                icon=":material/warning:",
            )
            uploaded_files = uploaded_files[:3]

        if uploaded_files:
            file_sig = "|".join(f"{f.name}_{f.size}" for f in uploaded_files)
            if st.session_state.last_file_sig != file_sig:
                with st.spinner(f"Extrayendo texto y estructura de {len(uploaded_files)} documento(s)..."):
                    combined_txt, names_list = extract_multiple_files_text(uploaded_files)
                    st.session_state.extracted_pdf_text = combined_txt
                    st.session_state.source_filenames = names_list
                    st.session_state.last_file_sig = file_sig
            st.caption(
                "Documentos activos: "
                + " · ".join(f"{idx}. `{nm}`" for idx, nm in enumerate(st.session_state.source_filenames, start=1))
            )
            with st.expander("Inspeccionar texto extraído consolidado", expanded=False, icon=":material/description:"):
                st.text_area(
                    "Texto extraído",
                    value=st.session_state.extracted_pdf_text,
                    height=180,
                    label_visibility="collapsed",
                )
    else:
        st.info(
            "Modo creación desde cero activo: selecciona en el Paso 2 las competencias e indicadores oficiales "
            "(o descríbelos manualmente) para construir la evaluación IB completa sin necesidad de subir un archivo.",
            icon=":material/school:",
        )

    st.write("")
    section_heading(
        "layers",
        "2",
        f"Competencias, Enfoque Temático y Modo de Diseño ({grado_sel})",
        "Filtra por Geometría si lo deseas, selecciona competencias/indicadores y elige Generación Directa o Wizard Paso a Paso.",
    )

    geometry_only = st.toggle(
        "Prueba exclusiva de Geometría (Solo Geometría)",
        value=False,
        help="Filtra el banco oficial a la categoría Geometría y garantiza que el 100 % de los ejercicios evalúen contenidos geométricos con diagramas técnicos a 300 DPI.",
    )

    comps_grado = banco_data.get(grado_sel, [])
    comps_disponibles = (
        [c for c in comps_grado if _norm_text(c.get("categoria", "")).startswith("geometria")]
        if geometry_only
        else comps_grado
    )
    comp_options = [
        f"[{c['categoria']}] {c['competencia']} (Indicadores: {'; '.join(c['indicadores'])})"
        for c in comps_disponibles
    ]

    if geometry_only:
        st.caption(f"Filtro activo: mostrando {len(comps_disponibles)} competencia(s) oficial(es) de Geometría para {grado_sel}.")

    selected_comps = st.multiselect(
        f"Competencias e indicadores oficiales de {grado_sel}" + (" · Solo Geometría" if geometry_only else ""),
        options=comp_options,
        default=[],
        placeholder=(
            "Todas las competencias de Geometría del grado..."
            if geometry_only
            else ("Selecciona una o varias competencias e indicadores..." if from_competencies_only else "Cruce automático con todo el banco del grado...")
        ),
    )

    manual_comps = st.text_area(
        (
            "Competencias, indicadores o temas adicionales (escribe libremente o complementa la selección)"
            if from_competencies_only
            else "Directrices pedagógicas globales (opcional)"
        ),
        placeholder=(
            "Ej: Clasificación de ángulos agudos, rectos y obtusos; trazado de rectas paralelas y perpendiculares con escuadras; cálculo de perímetro de polígonos."
            if geometry_only or from_competencies_only
            else "Ej: Integrar los problemas de decimales del archivo 1 con geometría del archivo 2..."
        ),
        height=82 if from_competencies_only else 72,
    )

    design_mode = st.radio(
        "Modo de diseño de la prueba",
        options=["Generación Directa (Automática)", "Asistente Paso a Paso (Wizard a Medida)"],
        horizontal=True,
    )

    def _get_effective_competencias_block() -> str:
        if selected_comps:
            base_block = "\n".join(f"- {item}" for item in selected_comps)
        else:
            comps_filtradas = select_competencias_for_prompt(comps_grado, lapso_sel, geometry_only=geometry_only)
            base_block = format_competencias_compact(comps_filtradas)
        if manual_comps.strip():
            return f"{base_block}\n\nCOMPETENCIAS / INDICADORES / DIRECTRICES ADICIONALES DEL DOCENTE:\n{manual_comps.strip()}"
        return base_block

    has_source_docs = (
        bool(selected_comps or manual_comps.strip() or geometry_only)
        if from_competencies_only
        else bool(uploaded_files or st.session_state.extracted_pdf_text)
    )
    active_docs_text = "" if from_competencies_only else st.session_state.extracted_pdf_text

    def _build_base_user_prompt(extra_blueprint_block: str = "", max_pages_target: int | None = None) -> str:
        if selected_comps:
            competencias_block = "\n".join(f"- {item}" for item in selected_comps)
        else:
            comps_filtradas = select_competencias_for_prompt(comps_grado, lapso_sel, geometry_only=geometry_only)
            competencias_block = format_competencias_compact(comps_filtradas)

        nivel_etiqueta = NIVEL_ETIQUETAS.get(nivel_sel, "R")
        pages_line = (
            f"- Cantidad máxima de hojas para la parte del estudiante (`max_student_pages`): {max_pages_target} hoja(s) tamaño Carta (sin contar Anexo Docente).\n"
            if max_pages_target
            else ""
        )
        geo_rule_block = (
            "\nRESTRICCIÓN TEMÁTICA OBLIGATORIA — PRUEBA EXCLUSIVA DE GEOMETRÍA:\n"
            "- El 100 % de los ejercicios e incisos DEBEN evaluar exclusivamente contenidos de GEOMETRÍA acordes al grado "
            "(rectas, semirrectas, segmentos, paralelas y perpendiculares con escuadras, ángulos, polígonos, triángulos, "
            "cuadriláteros, circunferencia, perímetro, área, simetría o plano geométrico).\n"
            "- PROHIBIDO incluir ejercicios de aritmética pura sin propósito geométrico.\n"
            "- Prioriza diagramas geométricos técnicos a 300 DPI (`draw_polygon_dimensioned`, `draw_angle_or_lines` con `exact_scale=True` "
            "para trazado/medición con regla, transportador o escuadras, o ilustraciones geométricas en `svg`).\n"
            "- Incluye en `nota_instruccion` los instrumentos geométricos necesarios (lápiz, regla, escuadras y/o transportador).\n"
            if geometry_only
            else ""
        )
        blueprint_section = f"\n{extra_blueprint_block}\n" if extra_blueprint_block else ""

        if from_competencies_only:
            origin_section = (
                "ORIGEN DE LA EVALUACIÓN: DISEÑO INÉDITO DESDE COMPETENCIAS E INDICADORES (SIN ARCHIVO PREVIO).\n"
                "Crea una evaluación mensual original, coherente y progresiva estilo IB que evalúe de forma profunda "
                "y equilibrada las competencias e indicadores listados arriba."
            )
            audit_instruction = (
                "1. `auditoria_md` con el Diseño y Justificación Curricular IB (tabla de alineación con las competencias/indicadores elegidos, "
                "justificación del rigor cognitivo AA/AI, cumplimiento ISO 80000-1 y subsección de Control de Unicidad y Soluciones Múltiples)."
            )
        else:
            docs_count = max(1, len(st.session_state.source_filenames))
            multi_note = (
                f"Se cargaron {docs_count} documentos fuente ({', '.join(st.session_state.source_filenames)}). "
                "Integra y sintetiza sus contenidos en una única prueba mensual IB coherente sin redundancias.\n"
                if docs_count > 1
                else ""
            )
            origin_section = (
                f"{multi_note}CONTENIDO EXTRAÍDO DE LOS DOCUMENTOS SUBIDOS (CONVERTIR OBLIGATORIAMENTE AL FORMATO MENSUAL IB UNIFICADO):\n"
                f"{active_docs_text}"
            )
            audit_instruction = (
                "1. `auditoria_md` con la Auditoría Crítica completa (tabla de validación curricular + 3 pilares + subsección de Control de Unicidad y Soluciones Múltiples)."
            )

        return f"""CONTEXTO PEDAGÓGICO Y CURRICULAR PARA EL REDISEÑO IB:
- Institución: Colegio Integral El Manglar
- Materia: {"Geometría (Matemáticas)" if geometry_only else "Matemáticas"}
- Grado seleccionado (`grado`): "{grado_sel}"
- Lapso (`lapso`): "{lapso_sel}"
- Modalidad / Nivel (`nivel`): "{nivel_etiqueta}" (descripción: {nivel_sel})
- Título del documento (`titulo`): "{titulo_examen}"
{pages_line}{geo_rule_block}{blueprint_section}
BANCO OFICIAL DE COMPETENCIAS E INDICADORES DE {grado_sel.upper()} A EVALUAR:
{competencias_block}

INDICACIONES O COMPETENCIAS MANUALES ADICIONALES DEL DOCENTE:
{manual_comps if manual_comps.strip() else "Evaluar y cruzar de forma equilibrada las competencias oficiales indicadas para " + grado_sel + "."}

{MANGLAR_FEW_SHOT_EXAMPLES}

{origin_section}

INSTRUCCIÓN DE EJECUCIÓN FORMAL:
Devuelve ÚNICAMENTE el objeto JSON válido de `ExamDocumentSpec` que incluya:
{audit_instruction}
2. `verification_python_code` con sentencias `assert` exactas (`Fraction`, `Decimal` y/o `sympy`) que comprueben todos los resultados numéricos antes de compilar.
3. `exercises` respetando exactamente el enfoque (`"AA"` / `"AI"`), dificultad (`"SL"` / `"HL"`), cantidad de incisos, gráficos a 300 DPI sin spoilers y contrato estricto `SOLUCION_UNICA` / `MULTIPLES_SOLUCIONES`.
4. `max_student_pages`: {max_pages_target if max_pages_target else "null"}.
5. `estructura_rows` y `matriz_rows` con el conteo exacto de frecuencia de cada competencia.
"""

    def _run_generation_pipeline(prompt_text: str, label_prefix: str = ""):
        active_key = api_key_input or env_api_key
        if not active_key:
            st.error("No se encontró una clave `OPENROUTER_API_KEY`. Desbloquea los ajustes técnicos en la barra lateral para ingresarla.")
            return
        if from_competencies_only:
            src_label = f"Desde Competencias ({'Solo Geometría' if geometry_only else grado_sel})"
        else:
            src_label = " + ".join(st.session_state.source_filenames) if st.session_state.source_filenames else titulo_examen
            if geometry_only:
                src_label = f"Solo Geometría · {src_label}"
        if label_prefix:
            src_label = f"{label_prefix} · {src_label}"
        with st.status("Iniciando arquitectura de verificación formal IB (4 etapas)...", expanded=True) as status_box:
            try:
                pipeline_res = generate_verified_exam_pipeline(
                    api_key=active_key,
                    user_prompt=prompt_text,
                    designer_model=model_slug,
                    auditor_model=auditor_model_slug,
                    visual_qa_model=visual_qa_model_slug,
                    enable_external_qa=enable_external_qa,
                    base_dir=BASE_DIR,
                    history_store=history_store,
                    source_filename=src_label,
                    status_container=status_box,
                )
                _apply_pipeline_result(pipeline_res)
                st.session_state.wizard_show_result = True
            except Exception as exc:
                status_box.update(label="Error durante la ejecución del pipeline", state="error")
                st.error(f"Error al procesar la solicitud: {exc}")

    # ==========================================================================
    # MODO A: GENERACIÓN DIRECTA (AUTOMÁTICA)
    # ==========================================================================
    if design_mode == "Generación Directa (Automática)":
        direct_pages_opt = st.selectbox(
            "Límite máximo de hojas del estudiante (opcional)",
            options=["Automático (sin límite fijo)", "2 hojas", "3 hojas", "4 hojas", "5 hojas", "6 hojas"],
            index=0,
        )
        direct_max_pages = None if direct_pages_opt.startswith("Automático") else int(direct_pages_opt.split()[0])

        st.write("")
        col_btn1, col_btn2 = st.columns([2.2, 1])
        with col_btn1:
            gen_btn_label = (
                "Generar Examen de Geometría IB (.DOCX)"
                if geometry_only
                else ("Generar Examen IB desde Competencias (.DOCX)" if from_competencies_only else "Auditar y Generar Examen IB (.DOCX)")
            )
            generate_clicked = st.button(
                gen_btn_label,
                icon=":material/auto_awesome:",
                type="primary",
                use_container_width=True,
                disabled=not has_source_docs,
            )
        with col_btn2:
            if st.button("Reiniciar", icon=":material/restart_alt:", use_container_width=True):
                st.session_state.messages = []
                st.session_state.last_result = None
                st.session_state.last_code = None
                st.session_state.last_file_sig = None
                st.session_state.extracted_pdf_text = ""
                st.session_state.source_filenames = []
                st.session_state.last_usage = None
                st.session_state.current_spec = None
                st.session_state.qa_report = None
                st.session_state.wizard_step = 1
                st.session_state.wizard_ex_idx = 0
                st.session_state.wizard_has_proposal = False
                st.session_state.wizard_show_result = False
                st.session_state.wizard_blueprint = build_default_wizard_blueprint()
                st.rerun()

        if generate_clicked:
            _run_generation_pipeline(_build_base_user_prompt(max_pages_target=direct_max_pages))

    # ==========================================================================
    # MODO B (PANEL IZQUIERDO): PASO 1 DEL WIZARD — PARÁMETROS GLOBALES
    # ==========================================================================
    else:
        bp: WizardExamBlueprint = st.session_state.wizard_blueprint
        with st.container(border=True):
            st.markdown("**Paso 1 · Parámetros globales de la prueba**")
            c_w1, c_w2 = st.columns(2)
            with c_w1:
                w_num_ex = st.number_input(
                    "Cantidad de ejercicios",
                    min_value=1,
                    max_value=8,
                    value=len(bp.exercises),
                    step=1,
                )
            with c_w2:
                w_max_pages = st.number_input(
                    "Máximo de hojas (alumno)",
                    min_value=1,
                    max_value=8,
                    value=bp.max_student_pages,
                    step=1,
                    help="Límite de hojas Carta para la parte del estudiante (sin contar Anexo Docente).",
                )

            focus_map = {
                "Ambos enfoques (AA + AI)": "BOTH",
                "Solo Analysis & Approaches (AA)": "AA",
                "Solo Applications & Interpretation (AI)": "AI",
            }
            w_focus_lbl = st.selectbox(
                "Enfoque IB global",
                options=list(focus_map.keys()),
                index=list(focus_map.values()).index(bp.ib_focus_mode),
            )
            w_focus_code = focus_map[w_focus_lbl]

            w_base_lvl = st.selectbox(
                "Dificultad IB inicial (ajustable por ejercicio)",
                options=["Standard Level (SL)", "Higher Level (HL)"],
                index=0 if (bp.exercises and bp.exercises[0].ib_level == "SL") else 1,
            )
            w_base_lvl_code = "HL" if "HL" in w_base_lvl else "SL"

            propose_btn_label = (
                "Proponer ejercicios de Geometría"
                if geometry_only
                else ("Proponer ejercicios desde competencias" if from_competencies_only else "Analizar documentos y sugerir ejercicios")
            )
            if st.button(
                propose_btn_label,
                icon=":material/auto_fix_high:",
                type="primary",
                use_container_width=True,
                disabled=not has_source_docs,
            ):
                active_key = api_key_input or env_api_key
                if not active_key:
                    st.error("Configura primero la clave `OPENROUTER_API_KEY` en ajustes técnicos.")
                else:
                    with st.spinner("Redactando propuesta de ejercicios con enunciados e incisos..."):
                        suggested_bp = propose_wizard_blueprint(
                            api_key=active_key,
                            extracted_docs_text=active_docs_text,
                            competencias_block=_get_effective_competencias_block(),
                            grado=grado_sel,
                            lapso=lapso_sel,
                            nivel=NIVEL_ETIQUETAS.get(nivel_sel, "R"),
                            num_exercises=int(w_num_ex),
                            ib_focus_mode=w_focus_code,
                            default_ib_level=w_base_lvl_code,
                            max_student_pages=int(w_max_pages),
                            geometry_only=geometry_only,
                            planner_model=model_slug,
                        )
                    st.session_state.wizard_blueprint = suggested_bp
                    st.session_state.wizard_has_proposal = True
                    st.session_state.wizard_show_result = False
                    st.session_state.wizard_ex_idx = 0
                    st.session_state.wizard_step = 2
                    st.session_state.wizard_rev += 1
                    st.rerun()

            c_rst1, c_rst2 = st.columns(2)
            with c_rst1:
                if st.button("Crear borrador vacío", icon=":material/edit_note:", use_container_width=True):
                    st.session_state.wizard_blueprint = build_default_wizard_blueprint(
                        num_exercises=int(w_num_ex),
                        ib_focus_mode=w_focus_code,
                        default_ib_level=w_base_lvl_code,
                        max_student_pages=int(w_max_pages),
                    )
                    st.session_state.wizard_has_proposal = True
                    st.session_state.wizard_show_result = False
                    st.session_state.wizard_ex_idx = 0
                    st.session_state.wizard_step = 3
                    st.session_state.wizard_rev += 1
                    st.rerun()
            with c_rst2:
                if st.button("Reiniciar todo", icon=":material/restart_alt:", use_container_width=True):
                    st.session_state.messages = []
                    st.session_state.last_result = None
                    st.session_state.last_code = None
                    st.session_state.last_file_sig = None
                    st.session_state.extracted_pdf_text = ""
                    st.session_state.source_filenames = []
                    st.session_state.last_usage = None
                    st.session_state.current_spec = None
                    st.session_state.qa_report = None
                    st.session_state.wizard_step = 1
                    st.session_state.wizard_ex_idx = 0
                    st.session_state.wizard_has_proposal = False
                    st.session_state.wizard_show_result = False
                    st.session_state.wizard_blueprint = build_default_wizard_blueprint()
                    st.rerun()

with col_right:
    res = st.session_state.last_result
    active_spec: ExamDocumentSpec | None = st.session_state.get("current_spec")
    show_wizard_canvas = (
        design_mode == "Asistente Paso a Paso (Wizard a Medida)"
        and not st.session_state.wizard_show_result
    )

    if show_wizard_canvas:
        section_heading(
            "file_check",
            "3",
            "Mesa de Diseño Paso a Paso (Wizard IB a Medida)",
            "Revisa la lista de ejercicios sugeridos con sus enunciados e incisos reales, personaliza cada uno a fondo y compila tu examen verificado.",
        )

        if res is not None and res.get("success"):
            if st.button("Ver último examen compilado (.DOCX)", icon=":material/visibility:"):
                st.session_state.wizard_show_result = True
                st.rerun()

        bp: WizardExamBlueprint = st.session_state.wizard_blueprint
        w_step = int(st.session_state.wizard_step)
        w_rev = int(st.session_state.wizard_rev)

        step_labels = [
            "1. Parámetros Globales",
            "2. Lista de Ejercicios Sugeridos",
            "3. Customizar por Ejercicio",
            "4. Revisión Final y Compilación",
        ]
        pills_html = "".join(
            render_qa_badge(
                lbl,
                "ok" if (idx + 1) < w_step else ("warn" if (idx + 1) == w_step else "neutral"),
            )
            for idx, lbl in enumerate(step_labels)
        )
        st.markdown(f'<div style="margin:0.2rem 0 0.8rem 0;">{pills_html}</div>', unsafe_allow_html=True)

        if not st.session_state.wizard_has_proposal:
            st.info(
                "Configura en el panel izquierdo la **cantidad de ejercicios**, el **enfoque IB (AA / AI / Ambos)**, "
                "la **dificultad inicial (SL / HL)** y el **máximo de hojas**, y luego presiona "
                "**Analizar documentos y sugerir ejercicios**. Aquí aparecerá la lista completa de ejercicios "
                "propuestos con sus enunciados e incisos para que puedas personalizarlos antes de generar el `.docx`.",
                icon=":material/info:",
            )

        # ---------------- WIZARD PASO 2: LISTA PANORÁMICA DE EJERCICIOS SUGERIDOS ----------------
        elif w_step == 2:
            if bp.planner_error:
                st.warning(
                    f"El planificador IA reportó una incidencia y cargó una estructura base: {bp.planner_error}",
                    icon=":material/warning:",
                )
            elif bp.planner_model_used:
                st.caption(f"Propuesta generada con `{bp.planner_model_used}` a partir de tus documentos cargados.")

            top_a1, top_a2 = st.columns([1.8, 1.2])
            with top_a1:
                st.markdown(f"#### Propuesta inicial de {len(bp.exercises)} ejercicios (con enunciados e incisos)")
            with top_a2:
                if st.button(
                    "Personalizar paso a paso (Paso 3)",
                    icon=":material/tune:",
                    type="primary",
                    use_container_width=True,
                ):
                    st.session_state.wizard_ex_idx = 0
                    st.session_state.wizard_step = 3
                    st.rerun()

            for idx_ex, ex in enumerate(bp.exercises):
                with st.container(border=True):
                    g_lbl = WIZARD_GRAPHIC_MODES.get(ex.graphic_mode, ex.graphic_mode)
                    badges = "".join(
                        [
                            render_qa_badge(f"Ejercicio {ex.number}", "ok"),
                            render_qa_badge(f"Enfoque {ex.section_ib}", "neutral"),
                            render_qa_badge(f"IB {ex.ib_level}", "warn" if ex.ib_level == "HL" else "neutral"),
                            render_qa_badge(f"{ex.num_subparts} incisos", "neutral"),
                            render_qa_badge(g_lbl, "neutral"),
                        ]
                    )
                    hdr_c1, hdr_c2 = st.columns([3.2, 1.1])
                    with hdr_c1:
                        st.markdown(badges, unsafe_allow_html=True)
                        title_str = ex.topic or f"Ejercicio {ex.number}"
                        ref_str = f" · *{ex.source_reference}*" if ex.source_reference else ""
                        st.markdown(f"**{title_str}**{ref_str}")
                    with hdr_c2:
                        if st.button(
                            "Personalizar",
                            icon=":material/edit:",
                            key=f"btn_edit_ex_{idx_ex}_{w_rev}",
                            use_container_width=True,
                        ):
                            st.session_state.wizard_ex_idx = idx_ex
                            st.session_state.wizard_step = 3
                            st.rerun()

                    if ex.draft_intro:
                        st.markdown(f"> {ex.draft_intro}")
                    else:
                        st.caption("Sin enunciado borrador aún. Haz clic en Personalizar para redactarlo.")

                    if ex.draft_subparts:
                        for sp_i, sp_txt in enumerate(ex.draft_subparts[: ex.num_subparts]):
                            let = chr(ord("a") + sp_i)
                            clean_sp = re.sub(r"^[a-zA-Z][\)\.]\s*", "", sp_txt.strip())
                            st.markdown(f"&nbsp;&nbsp;&nbsp;&nbsp;**{let})** {clean_sp}")

                    if ex.graphic_notes:
                        st.caption(f"Recurso gráfico sugerido: {ex.graphic_notes}")

            bot_c1, bot_c2 = st.columns(2)
            with bot_c1:
                if st.button("Customizar ejercicio por ejercicio (Paso 3)", icon=":material/tune:", use_container_width=True):
                    st.session_state.wizard_ex_idx = 0
                    st.session_state.wizard_step = 3
                    st.rerun()
            with bot_c2:
                if st.button("Ir a Revisión Final y Hojas (Paso 4)", icon=":material/fact_check:", type="primary", use_container_width=True):
                    st.session_state.wizard_step = 4
                    st.rerun()

        # ---------------- WIZARD PASO 3: CUSTOMIZACIÓN A FONDO POR EJERCICIO ----------------
        elif w_step == 3:
            n_exs = len(bp.exercises)
            ex_idx = max(0, min(n_exs - 1, int(st.session_state.wizard_ex_idx)))
            st.session_state.wizard_ex_idx = ex_idx
            cur_ex = bp.exercises[ex_idx]

            with st.container(border=True):
                nav1, nav2, nav3 = st.columns([1.1, 2.6, 1.1])
                with nav1:
                    if st.button("Anterior", icon=":material/chevron_left:", disabled=(ex_idx == 0), use_container_width=True):
                        st.session_state.wizard_ex_idx = ex_idx - 1
                        st.rerun()
                with nav2:
                    selected_ex_num = st.selectbox(
                        "Seleccionar ejercicio",
                        options=list(range(1, n_exs + 1)),
                        index=ex_idx,
                        format_func=lambda k: f"Ejercicio {k} de {n_exs} · {bp.exercises[k - 1].section_ib} · {bp.exercises[k - 1].ib_level} · {(bp.exercises[k - 1].topic[:32] or 'Sin título')}",
                        label_visibility="collapsed",
                        key=f"wiz_jump_{ex_idx}_{w_rev}",
                    )
                    if selected_ex_num - 1 != ex_idx:
                        st.session_state.wizard_ex_idx = selected_ex_num - 1
                        st.rerun()
                with nav3:
                    if st.button("Siguiente", icon=":material/chevron_right:", disabled=(ex_idx == n_exs - 1), use_container_width=True):
                        st.session_state.wizard_ex_idx = ex_idx + 1
                        st.rerun()

                st.divider()

                top_t1, top_t2 = st.columns([2, 1.2])
                with top_t1:
                    topic_val = st.text_input(
                        "Título / tema del ejercicio",
                        value=cur_ex.topic,
                        placeholder="Ej: Operaciones con decimales y error de alineación",
                        key=f"wiz_topic_{ex_idx}_{w_rev}",
                    )
                with top_t2:
                    ref_val = st.text_input(
                        "Origen en documentos",
                        value=cur_ex.source_reference,
                        placeholder="Ej: Archivo 1 · Ej. 2",
                        key=f"wiz_ref_{ex_idx}_{w_rev}",
                    )

                p_c1, p_c2, p_c3, p_c4 = st.columns([1.2, 1.2, 1.2, 0.9])
                with p_c1:
                    if bp.ib_focus_mode in ("AA", "AI"):
                        sec_val = bp.ib_focus_mode
                        st.text_input("Enfoque IB", value=f"Solo {sec_val}", disabled=True, key=f"wiz_sec_lk_{ex_idx}_{w_rev}")
                    else:
                        sec_val = st.selectbox(
                            "Enfoque IB",
                            options=["AA", "AI"],
                            index=0 if cur_ex.section_ib == "AA" else 1,
                            format_func=lambda s: "AA (Analysis)" if s == "AA" else "AI (Applications)",
                            key=f"wiz_sec_{ex_idx}_{w_rev}",
                        )
                with p_c2:
                    lvl_val = st.selectbox(
                        "Dificultad IB",
                        options=["SL", "HL"],
                        index=0 if cur_ex.ib_level == "SL" else 1,
                        format_func=lambda l: "Standard Level (SL)" if l == "SL" else "Higher Level (HL)",
                        key=f"wiz_lvl_{ex_idx}_{w_rev}",
                    )
                with p_c3:
                    sub_val = st.number_input(
                        "N.° de incisos",
                        min_value=1,
                        max_value=6,
                        value=cur_ex.num_subparts,
                        step=1,
                        key=f"wiz_sub_{ex_idx}_{w_rev}",
                    )
                with p_c4:
                    st.write("")
                    st.write("")
                    tbl_val = st.checkbox("Con tabla", value=cur_ex.include_table, key=f"wiz_tbl_{ex_idx}_{w_rev}")

                g_c1, g_c2 = st.columns([1.3, 1.7])
                g_keys = list(WIZARD_GRAPHIC_MODES.keys())
                with g_c1:
                    g_val = st.selectbox(
                        "Gráfico / imagen (300 DPI B&N)",
                        options=g_keys,
                        index=g_keys.index(cur_ex.graphic_mode) if cur_ex.graphic_mode in g_keys else 1,
                        format_func=lambda k: WIZARD_GRAPHIC_MODES[k],
                        key=f"wiz_gmode_{ex_idx}_{w_rev}",
                    )
                with g_c2:
                    g_notes_val = st.text_input(
                        "Detalle del gráfico / imagen (opcional)",
                        value=cur_ex.graphic_notes if g_val != "none" else "",
                        disabled=(g_val == "none"),
                        placeholder="Ej: Recta de 0 a 50 con saltos +15 y −8 sin mostrar el resultado",
                        key=f"wiz_gnotes_{ex_idx}_{w_rev}",
                    )

                intro_val = st.text_area(
                    "Enunciado principal del ejercicio (editable)",
                    value=cur_ex.draft_intro,
                    height=90,
                    placeholder="Redacta o ajusta aquí el contexto y enunciado principal que verá el estudiante...",
                    key=f"wiz_intro_{ex_idx}_{w_rev}",
                )

                st.markdown("**Preguntas / incisos del ejercicio (editables)**")
                existing_subs = list(cur_ex.draft_subparts or [])
                edited_subs: list[str] = []
                for sp_i in range(int(sub_val)):
                    let = chr(ord("a") + sp_i)
                    default_sp = existing_subs[sp_i] if sp_i < len(existing_subs) else ""
                    default_sp = re.sub(r"^[a-zA-Z][\)\.]\s*", "", default_sp.strip())
                    sp_text = st.text_input(
                        f"Inciso {let})",
                        value=default_sp,
                        placeholder=f"Escribe la consigna del inciso {let}) con término IB (Calcula, Halla, Justifica...)",
                        key=f"wiz_sp_{ex_idx}_{sp_i}_{w_rev}",
                    )
                    if sp_text.strip():
                        edited_subs.append(sp_text.strip())

                custom_val = st.text_input(
                    "Directriz adicional para la IA al compilar este ejercicio (opcional)",
                    value=cur_ex.custom_notes,
                    placeholder="Ej: Asegurar que el inciso c) admita múltiples soluciones con advertencia explícita",
                    key=f"wiz_custom_{ex_idx}_{w_rev}",
                )

                updated_ex = WizardExercisePlan(
                    number=cur_ex.number,
                    topic=topic_val,
                    source_reference=ref_val,
                    draft_intro=intro_val,
                    draft_subparts=edited_subs,
                    section_ib=sec_val,
                    ib_level=lvl_val,
                    num_subparts=int(sub_val),
                    graphic_mode=g_val,
                    graphic_notes=g_notes_val if g_val != "none" else "",
                    include_table=bool(tbl_val),
                    custom_notes=custom_val,
                )
                bp.exercises[ex_idx] = updated_ex
                st.session_state.wizard_blueprint = bp

                st.write("")
                act_c1, act_c2, act_c3 = st.columns([1.4, 1.8, 1.4])
                with act_c1:
                    if st.button("Ver lista completa (Paso 2)", icon=":material/view_list:", use_container_width=True):
                        st.session_state.wizard_step = 2
                        st.rerun()
                with act_c2:
                    if st.button(
                        "Reescribir este ejercicio con IA",
                        icon=":material/autorenew:",
                        use_container_width=True,
                        help="Actualiza el enunciado y los incisos de este ejercicio según la dificultad (SL/HL), enfoque, incisos y gráfico elegidos.",
                    ):
                        active_key = api_key_input or env_api_key
                        if not active_key:
                            st.error("Configura primero la clave `OPENROUTER_API_KEY`.")
                        else:
                            with st.spinner(f"Reescribiendo borrador del Ejercicio {updated_ex.number} ({updated_ex.section_ib} · {updated_ex.ib_level})..."):
                                rewritten = regenerate_single_wizard_exercise(
                                    api_key=active_key,
                                    exercise=updated_ex,
                                    extracted_docs_text=active_docs_text,
                                    competencias_block=_get_effective_competencias_block(),
                                    grado=grado_sel,
                                    lapso=lapso_sel,
                                    nivel=NIVEL_ETIQUETAS.get(nivel_sel, "R"),
                                    geometry_only=geometry_only,
                                    planner_model=model_slug,
                                )
                            bp.exercises[ex_idx] = rewritten
                            st.session_state.wizard_blueprint = bp
                            st.session_state.wizard_rev += 1
                            st.rerun()
                with act_c3:
                    if st.button("Revisión Final (Paso 4)", icon=":material/fact_check:", type="primary", use_container_width=True):
                        st.session_state.wizard_step = 4
                        st.rerun()

        # ---------------- WIZARD PASO 4: REVISIÓN FINAL Y COMPILACIÓN ----------------
        else:
            est_pages = bp.estimate_student_pages()
            total_incisos = sum(ex.num_subparts for ex in bp.exercises)
            total_figs = sum(1 for ex in bp.exercises if ex.graphic_mode != "none")

            st.caption(
                f"Resumen final: **{len(bp.exercises)} ejercicios** · **{total_incisos} incisos** · "
                f"**{total_figs} gráfico(s) 300 DPI** · Límite configurado: **{bp.max_student_pages} hoja(s)**"
            )
            if est_pages <= float(bp.max_student_pages):
                st.success(
                    f"Presupuesto de hojas equilibrado: extensión estimada ~{est_pages} hoja(s) frente al máximo de {bp.max_student_pages} hoja(s).",
                    icon=":material/check_circle:",
                )
            else:
                st.warning(
                    f"Extensión estimada ~{est_pages} hoja(s) frente al máximo de {bp.max_student_pages} hoja(s). "
                    "Al compilar se compactarán automáticamente las cuadrículas y alturas de figuras, o puedes volver al Paso 3 para reducir incisos.",
                    icon=":material/warning:",
                )

            for ex in bp.exercises:
                with st.container(border=True):
                    g_lbl = WIZARD_GRAPHIC_MODES.get(ex.graphic_mode, ex.graphic_mode)
                    st.markdown(
                        f"**Ejercicio {ex.number} · {ex.topic or 'Sin título'}** "
                        f"(`{ex.section_ib}` · `IB {ex.ib_level}` · {ex.num_subparts} incisos · *{g_lbl}*)"
                    )
                    if ex.draft_intro:
                        st.markdown(ex.draft_intro)
                    for sp_i, sp_txt in enumerate(ex.draft_subparts[: ex.num_subparts]):
                        let = chr(ord("a") + sp_i)
                        clean_sp = re.sub(r"^[a-zA-Z][\)\.]\s*", "", sp_txt.strip())
                        st.markdown(f"- **{let})** {clean_sp}")

            fin_c1, fin_c2 = st.columns([1.1, 2.0])
            with fin_c1:
                if st.button("Volver a Customizar (Paso 3)", icon=":material/arrow_back:", use_container_width=True):
                    st.session_state.wizard_step = 3
                    st.rerun()
            with fin_c2:
                wiz_compile_clicked = st.button(
                    "Compilar y Verificar Examen IB Final (.DOCX)",
                    icon=":material/auto_awesome:",
                    type="primary",
                    use_container_width=True,
                    disabled=not has_source_docs,
                )
            if wiz_compile_clicked:
                wizard_prompt = _build_base_user_prompt(
                    extra_blueprint_block=bp.to_prompt_instructions(),
                    max_pages_target=bp.max_student_pages,
                )
                _run_generation_pipeline(wizard_prompt, label_prefix="Wizard")
                st.rerun()

    else:
        section_heading(
            "file_check",
            "3",
            "Auditoría Curricular, Verificación Formal y Entregable Editable",
            "Revisa el dictamen pedagógico IB, la doble verificación matemática/visual, descarga el Word o genera versiones diferenciadas en 1 clic.",
        )

        if design_mode == "Asistente Paso a Paso (Wizard a Medida)" and st.session_state.wizard_has_proposal:
            if st.button("Volver a la Mesa de Diseño del Wizard", icon=":material/tune:"):
                st.session_state.wizard_show_result = False
                st.rerun()

        usage_info = st.session_state.get("last_usage")
        if usage_info:
            _u = usage_info.get("usage") or {}
            _cached = (_u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
            st.caption(
                f"Modelo efectivo: {usage_info.get('model_used', 'n/d')} · "
                f"Tokens de entrada: {_u.get('prompt_tokens', 0)} · "
                f"Tokens de salida: {_u.get('completion_tokens', 0)} · "
                f"Leídos de caché: {_cached}"
            )

        if res is None:
            st.info(
                "Carga entre 1 y 3 archivos o cambia a **Desde Competencias e Indicadores (sin archivo)** en el panel izquierdo "
                "(con opción de **Solo Geometría**), o recupera un examen previo desde **Historial de exámenes** en la barra lateral.",
                icon=":material/info:",
            )
        else:
            if res["success"]:
                eff_grade = (active_spec.grado if active_spec else grado_sel).upper().replace(" ", "_")
                eff_nivel = (active_spec.nivel if active_spec else NIVEL_ETIQUETAS.get(nivel_sel, "R")).replace(" ", "_")
                area_tag = "GEOMETRIA" if geometry_only else "MATEMATICAS"
                download_filename = f"MENSUAL_{area_tag}_{eff_grade}_{eff_nivel}_IB.docx"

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
                    st.success(f"Compilado y verificado · Nivel {active_spec.nivel if active_spec else eff_nivel}", icon=":material/check_circle:")

                # ==================================================================
                # BARRA 1-CLIC DE ADAPTACIÓN DE NIVELES DIFERENCIADOS
                # ==================================================================
                if active_spec is not None:
                    st.markdown(
                        f"""
                        <div class="diff-bar-card">
                            <div class="diff-bar-title">{SVG_ICONS["git_branch"]}<span>Generar versión diferenciada desde esta prueba</span></div>
                            <div class="diff-bar-sub">Reutiliza la especificación validada conservando temática y matriz curricular, graduando rigor y andamiaje sin volver a subir el PDF.</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                    d_col1, d_col2, d_col3 = st.columns(3)
                    target_diff_level = None
                    with d_col1:
                        if st.button(
                            "Crear AC+ (Alto Rigor)",
                            icon=":material/trending_up:",
                            use_container_width=True,
                            disabled=(active_spec.nivel == "AC+"),
                        ):
                            target_diff_level = "AC+"
                    with d_col2:
                        if st.button(
                            "Crear AC- (Andamiaje)",
                            icon=":material/tune:",
                            use_container_width=True,
                            disabled=(active_spec.nivel == "AC-"),
                        ):
                            target_diff_level = "AC-"
                    with d_col3:
                        if st.button(
                            "Crear Nivel Inicial",
                            icon=":material/accessibility_new:",
                            use_container_width=True,
                            disabled=(active_spec.nivel == "Nivel Inicial"),
                        ):
                            target_diff_level = "Nivel Inicial"

                    if target_diff_level is not None:
                        active_key = api_key_input or env_api_key
                        if not active_key:
                            st.error("Configura primero la clave `OPENROUTER_API_KEY` en los ajustes técnicos.")
                        else:
                            with st.status(
                                f"Generando y verificando versión diferenciada ({target_diff_level}) en 4 etapas...",
                                expanded=True,
                            ) as diff_status:
                                try:
                                    diff_res = generate_differentiated_exam_pipeline(
                                        api_key=active_key,
                                        base_spec=active_spec,
                                        target_nivel=target_diff_level,
                                        designer_model=model_slug,
                                        auditor_model=auditor_model_slug,
                                        visual_qa_model=visual_qa_model_slug,
                                        enable_external_qa=enable_external_qa,
                                        base_dir=BASE_DIR,
                                        history_store=history_store,
                                        status_container=diff_status,
                                    )
                                    _apply_pipeline_result(diff_res)
                                    st.rerun()
                                except Exception as exc:
                                    diff_status.update(label="Error al generar adaptación diferenciada", state="error")
                                    st.error(f"No se pudo completar la adaptación a {target_diff_level}: {exc}")

                # ==================================================================
                # PESTAÑAS DE RESULTADOS Y REPORTE DE VERIFICACIÓN FORMAL
                # ==================================================================
                tab_audit, tab_verify, tab_figs, tab_code = st.tabs(
                    [
                        ":material/fact_check: Auditoría Crítica y Validación IB",
                        ":material/verified: Reporte de Verificación (Math + Visual QA)",
                        ":material/image: Figuras Generadas (300 DPI)",
                        ":material/code: Especificación JSON / Verificación",
                    ]
                )

                with tab_audit:
                    if res.get("auditoria_md"):
                        with st.container(border=True, height=540):
                            st.markdown(res["auditoria_md"])
                    else:
                        st.caption("La matriz curricular y el solucionario se encuentran integrados al final del archivo `.docx` descargable.")

                with tab_verify:
                    qa_rep = st.session_state.get("qa_report") or {}
                    if qa_rep.get("legacy_mode"):
                        st.info(
                            "Este instrumento fue cargado desde un registro heredado (`script_python` previo a la Fase 4) "
                            "y recompilado en modo de compatibilidad retroactiva.",
                            icon=":material/history:",
                        )
                    else:
                        comp_rep = qa_rep.get("compile_report") or {}
                        math_rep = qa_rep.get("math_audit") or {}
                        vis_rep = qa_rep.get("visual_qa") or {}
                        was_corrected = bool(qa_rep.get("targeted_correction_triggered"))

                        # 1. Verificación Determinista SymPy / Assert
                        with st.container(border=True):
                            assert_ok = bool(comp_rep.get("math_assert_passed", True))
                            b_assert = render_qa_badge(
                                "ASSERT PYTHON / SYMPY: APROBADO" if assert_ok else "ASSERT PYTHON: FALLIDO",
                                "ok" if assert_ok else "err",
                            )
                            u_counts = comp_rep.get("uniqueness_counts") or {}
                            b_uniq = render_qa_badge(
                                f"SOLUCION_UNICA: {u_counts.get('SOLUCION_UNICA', 0)} · MULTIPLES_SOLUCIONES: {u_counts.get('MULTIPLES_SOLUCIONES', 0)}",
                                "neutral",
                            )
                            st.markdown(f"**1. Verificación Determinista en Subproceso Aislado** &nbsp; {b_assert}{b_uniq}", unsafe_allow_html=True)
                            est_p = comp_rep.get("estimated_student_pages")
                            max_p = comp_rep.get("max_student_pages")
                            pages_note = ""
                            if est_p is not None:
                                pages_note = f" · Hojas estimadas (alumno): ~{est_p}"
                                if max_p:
                                    pages_note += f" / máx. {max_p}"
                                    if comp_rep.get("page_compaction_applied"):
                                        pages_note += " (compactación automática aplicada)"
                            st.caption(
                                f"Sentencias `assert` verificadas: {comp_rep.get('assert_count', 0)} · "
                                f"Ejercicios compilados: {comp_rep.get('exercises_count', 0)} · "
                                f"Incisos totales: {comp_rep.get('subparts_count', 0)}{pages_note}"
                            )

                        # 2. Auditor Matemático Adversario (Ciego)
                        with st.container(border=True):
                            if math_rep.get("skipped"):
                                b_aud = render_qa_badge("MODO RÁPIDO (OMITIDO)", "neutral")
                            elif math_rep.get("degraded"):
                                b_aud = render_qa_badge("DEGRADADO POR RED · VALIDADO POR ASSERT", "warn")
                            elif math_rep.get("passed", True):
                                lbl = "APROBADO TRAS CORRECCIÓN DIRIGIDA" if was_corrected else "AUDITOR CIEGO: APROBADO"
                                b_aud = render_qa_badge(lbl, "ok")
                            else:
                                b_aud = render_qa_badge("OBSERVACIONES PENDIENTES", "warn")

                            st.markdown(f"**2. Auditor Matemático Adversario (Vista Ciega sin Solucionario)** &nbsp; {b_aud}", unsafe_allow_html=True)
                            st.caption(f"Modelo auditor: `{math_rep.get('model_used', 'n/d')}`")

                            if math_rep.get("warning"):
                                st.caption(math_rep["warning"])

                            for err_item in math_rep.get("critical_errors") or []:
                                st.warning(f"Error matemático reportado: {err_item}", icon=":material/error:")
                            for amb_item in math_rep.get("ambiguity_and_uniqueness_alerts") or []:
                                st.warning(f"Alerta de unicidad: {amb_item}", icon=":material/warning:")
                            for iso_item in math_rep.get("iso_and_grade_alerts") or []:
                                st.info(f"Observación ISO 80000-1 / Grado: {iso_item}", icon=":material/info:")

                            comparisons = math_rep.get("comparisons") or []
                            if comparisons:
                                with st.expander("Ver contraste inciso por inciso (Auditor Ciego vs. Solucionario)", expanded=False):
                                    for cmp_row in comparisons:
                                        status_tag = "Coincide" if cmp_row.get("match", True) else "Revisar"
                                        st.markdown(
                                            f"- **Ítem {cmp_row['item_id']}** (`{cmp_row['declared_uniqueness']}` · *{status_tag}*): "
                                            f"Auditor obtuvo `{cmp_row['auditor_answer']}`"
                                        )

                        # 3. Inspección Multimodal Visual QA (300 DPI)
                        with st.container(border=True):
                            fig_reviews = vis_rep.get("figures_reviews") or []
                            if vis_rep.get("skipped"):
                                b_vis = render_qa_badge("MODO RÁPIDO (OMITIDO)", "neutral")
                            elif not fig_reviews:
                                b_vis = render_qa_badge("SIN FIGURAS ADICIONALES", "neutral")
                            elif vis_rep.get("passed", True):
                                b_vis = render_qa_badge(f"VISUAL QA: {len(fig_reviews)}/{len(fig_reviews)} APROBADAS", "ok")
                            else:
                                n_ok = sum(1 for r in fig_reviews if r.get("passed"))
                                b_vis = render_qa_badge(f"VISUAL QA: {n_ok}/{len(fig_reviews)} APROBADAS", "warn")

                            st.markdown(f"**3. Inspección Multimodal Visual QA (300 DPI B&N)** &nbsp; {b_vis}", unsafe_allow_html=True)
                            if fig_reviews:
                                st.caption(f"Modelo inspector multimodal: `{vis_rep.get('model_used', 'n/d')}`")
                                for rev in fig_reviews:
                                    badges_row = "".join(
                                        [
                                            render_qa_badge("APROBADA" if rev.get("passed") else "OBSERVADA", "ok" if rev.get("passed") else "warn"),
                                            render_qa_badge(
                                                "Sin solapamientos" if not rev.get("overlapping_labels") else "Solapamiento detectado",
                                                "ok" if not rev.get("overlapping_labels") else "err",
                                            ),
                                            render_qa_badge(
                                                "Datos consistentes" if not rev.get("data_mismatch") else "Discrepancia de datos",
                                                "ok" if not rev.get("data_mismatch") else "err",
                                            ),
                                            render_qa_badge(
                                                "Anti-spoiler OK" if not rev.get("contains_spoiler") else "Spoiler detectado",
                                                "ok" if not rev.get("contains_spoiler") else "err",
                                            ),
                                            render_qa_badge(
                                                "Apto B&N 300 DPI" if rev.get("bw_print_safe", True) else "Contraste B&N mejorable",
                                                "ok" if rev.get("bw_print_safe", True) else "warn",
                                            ),
                                        ]
                                    )
                                    st.markdown(f"`{rev.get('filename')}` &nbsp; {badges_row}", unsafe_allow_html=True)
                                    if rev.get("fix_instruction"):
                                        st.caption(f"Instrucción de ajuste: {rev['fix_instruction']}")

                with tab_figs:
                    if res.get("figures"):
                        for fig_name, fig_bytes in res["figures"]:
                            with st.container(border=True):
                                st.caption(f"Recurso gráfico: {fig_name} (300 DPI)")
                                st.image(fig_bytes, use_container_width=True)
                    else:
                        st.caption("Este instrumento emplea únicamente tablas estructuradas y cuadrículas milimetradas oficiales.")

                with tab_code:
                    if active_spec is not None:
                        st.markdown("##### Bloque de Verificación Matemática Determinista (`verification_python_code`)")
                        st.code(active_spec.verification_python_code, language="python")
                        st.markdown("##### Especificación Declarativa Validada (`ExamDocumentSpec`)")
                        st.code(st.session_state.last_code or "", language="json")
                    else:
                        st.code(st.session_state.last_code or "", language="python")
            else:
                st.error("Se detectó una incidencia durante la validación o compilación del instrumento.", icon=":material/error:")
                with st.expander("Detalle técnico de la verificación", expanded=True, icon=":material/terminal:"):
                    st.code(res.get("stderr") or res.get("error") or res.get("stdout") or "", language="text")

            st.write("")
            st.markdown(
                f'<div style="display:flex;align-items:center;gap:0.45rem;font-weight:600;color:#0f172a;font-size:0.95rem;margin-bottom:0.35rem;">'
                f'{SVG_ICONS["message_square"]}<span>Refinamiento y Adaptaciones Curriculares</span></div>',
                unsafe_allow_html=True,
            )
            follow_up = st.chat_input(
                "Solicita ajustes puntuales sobre este examen (ej. 'Cambia el ejercicio 4 por un problema de presupuesto escolar')..."
            )
            if follow_up:
                active_key = api_key_input or env_api_key
                if not active_key:
                    st.error("Configura primero la clave de OpenRouter en los ajustes técnicos.")
                elif active_spec is not None:
                    spec_snapshot = json.dumps(active_spec.model_dump(mode="json"), ensure_ascii=False, indent=2)
                    follow_up_prompt = (
                        f"Solicitud de modificación del docente sobre el `ExamDocumentSpec` actual:\n\"{follow_up}\"\n\n"
                        "Aplica los cambios solicitados manteniendo todas las reglas del Colegio Integral El Manglar, "
                        "actualizando `verification_python_code` (`assert`), figuras, `markscheme_answer` y `matriz_rows`.\n\n"
                        f"ESPECIFICACIÓN ACTUAL (`ExamDocumentSpec`):\n{spec_snapshot}\n\n"
                        "Devuelve EXCLUSIVAMENTE el objeto JSON completo y actualizado de `ExamDocumentSpec`."
                    )
                    with st.status("Aplicando refinamiento curricular y re-verificando en 4 etapas...", expanded=True) as ref_status:
                        try:
                            ref_res = generate_verified_exam_pipeline(
                                api_key=active_key,
                                user_prompt=follow_up_prompt,
                                designer_model=model_slug,
                                auditor_model=auditor_model_slug,
                                visual_qa_model=visual_qa_model_slug,
                                enable_external_qa=enable_external_qa,
                                base_dir=BASE_DIR,
                                history_store=history_store,
                                source_filename=f"Refinamiento · {active_spec.titulo}",
                                status_container=ref_status,
                            )
                            _apply_pipeline_result(ref_res)
                            st.rerun()
                        except Exception as exc:
                            ref_status.update(label="Error al aplicar refinamiento", state="error")
                            st.error(f"Error al actualizar el documento: {exc}")
                else:
                    st.warning("Carga un documento o genera primero un examen con especificación Fase 4 para aplicar refinamientos verificados.")
