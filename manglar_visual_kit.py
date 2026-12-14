"""
Librería determinista de diagramas didácticos editoriales a 300 DPI (`manglar_visual_kit.py`).
Estándar visual Cambridge Primary / IB / PISA optimizado para impresión escolar y fotocopiado
en blanco y negro de máxima nitidez para el Colegio Integral El Manglar.

Características clave:
- Resolución fija de 300 DPI con metadatos físicos incrustados en PNG.
- Fondo puro `#FFFFFF`, trazos principales `#000000` (1.8 pt), trazos auxiliares `#444444`
  punteados (0.9 pt), tipografía `Liberation Sans` / `DejaVu Sans` / `Arial`.
- Sombreado mediante tramas achuradas de alto contraste (`///`, `...`, `xxx`, `\\\\\\`) en lugar
  de grises planos que se empastan al fotocopiar.
- Regla de escala física real 1:1 (`exact_scale_cm=True`): 1 unidad matemática = 1,00 cm físico
  impreso en hoja Carta (`figsize=(width_cm/2.54, height_cm/2.54)` con ejes `[0, 0, 1, 1]`
  sin `bbox_inches='tight'`).
"""

import io
import math
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import matplotlib.transforms as mtransforms
from matplotlib.path import Path as MplPath
import numpy as np
from PIL import Image


class ManglarVisualKit:
    """
    Motor determinista de ilustraciones matemáticas, geométricas y estadísticas a 300 DPI
    para instrumentos de evaluación estilo IB del Colegio Integral El Manglar.
    """

    DPI = 300
    BG_COLOR = "#FFFFFF"
    FG_COLOR = "#000000"
    AUX_COLOR = "#444444"
    PRIMARY_LW = 1.8
    AUX_LW = 0.9
    FONT_LIST = ["Liberation Sans", "DejaVu Sans", "Arial", "Helvetica", "sans-serif"]
    HATCH_CYCLE = ["///", "...", "xxx", "\\\\\\", "+++", "---"]

    def __init__(self, dpi: int = 300):
        self.dpi = int(dpi) if dpi else self.DPI

    def _rc_params(self) -> dict:
        return {
            "font.family": "sans-serif",
            "font.sans-serif": self.FONT_LIST,
            "text.color": self.FG_COLOR,
            "axes.edgecolor": self.FG_COLOR,
            "axes.labelcolor": self.FG_COLOR,
            "xtick.color": self.FG_COLOR,
            "ytick.color": self.FG_COLOR,
            "figure.facecolor": self.BG_COLOR,
            "axes.facecolor": self.BG_COLOR,
            "savefig.facecolor": self.BG_COLOR,
            "hatch.color": self.FG_COLOR,
            "hatch.linewidth": 0.9,
        }

    # ------------------------------------------------------------------
    # Utilidades de formato ISO 80000-1 y validación de imagen de salida
    # ------------------------------------------------------------------
    @staticmethod
    def _fmt_iso(val) -> str:
        """Formatea números según ISO 80000-1 (espacio en miles, coma decimal, signo −)."""
        if val is None:
            return ""
        if isinstance(val, str):
            s = val.strip()
            if re.match(r"^-\d", s):
                s = "−" + s[1:]
            return s
        if isinstance(val, (int, np.integer)):
            n = int(val)
            sign = "−" if n < 0 else ""
            digits = f"{abs(n):,}".replace(",", " ")
            return f"{sign}{digits}"
        if isinstance(val, (float, np.floating)):
            f = float(val)
            if math.isfinite(f) and abs(f - round(f)) < 1e-9:
                return ManglarVisualKit._fmt_iso(int(round(f)))
            sign = "−" if f < 0 else ""
            af = abs(f)
            raw = f"{af:.4f}".rstrip("0").rstrip(".")
            int_part, _, dec_part = raw.partition(".")
            int_fmt = f"{int(int_part):,}".replace(",", " ")
            return f"{sign}{int_fmt},{dec_part}" if dec_part else f"{sign}{int_fmt}"
        return str(val)

    def _normalize_and_validate_png(
        self,
        out_path: str,
        dpi: int = None,
        min_width_px: int = 80,
        min_height_px: int = 40,
    ) -> str:
        """
        Fuerza fondo blanco RGB `#FFFFFF` (eliminando cualquier canal alfa transparente),
        incrusta metadatos físicos de resolución (`dpi x dpi`) y verifica dimensiones
        mínimas y contraste efectivo B&N (que no sea una imagen vacía).
        """
        target_dpi = int(dpi or self.dpi)
        p = Path(out_path)
        if not p.exists() or p.stat().st_size == 0:
            raise RuntimeError(f"No se generó el archivo gráfico esperado: {out_path}")

        with Image.open(p) as im:
            w_px, h_px = im.size
            if w_px < min_width_px or h_px < min_height_px:
                raise ValueError(
                    f"Imagen '{out_path}' demasiado pequeña ({w_px}x{h_px} px; "
                    f"mínimo requerido {min_width_px}x{min_height_px} px)."
                )
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                rgba = im.convert("RGBA")
                white_bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                rgb = Image.alpha_composite(white_bg, rgba).convert("RGB")
            else:
                rgb = im.convert("RGB")

            gray = np.asarray(rgb.convert("L"), dtype=np.uint8)
            contrast_span = int(gray.max()) - int(gray.min())
            dark_pixels = int((gray < 225).sum())
            if contrast_span < 50 or dark_pixels < 20:
                raise ValueError(
                    f"Imagen '{out_path}' sin contraste suficiente o en blanco "
                    f"(rango={contrast_span}, píxeles oscuros={dark_pixels})."
                )

            rgb.save(p, format="PNG", dpi=(target_dpi, target_dpi))

        return str(p)

    def _save_and_close(
        self,
        fig,
        out_path: str,
        exact_scale_cm: bool = False,
        dpi: int = None,
        pad_inches: float = 0.08,
    ) -> str:
        target_dpi = int(dpi or self.dpi)
        try:
            if exact_scale_cm:
                fig.savefig(
                    out_path,
                    dpi=target_dpi,
                    facecolor=self.BG_COLOR,
                    edgecolor="none",
                    pad_inches=0,
                )
            else:
                fig.savefig(
                    out_path,
                    dpi=target_dpi,
                    facecolor=self.BG_COLOR,
                    edgecolor="none",
                    bbox_inches="tight",
                    pad_inches=pad_inches,
                )
        finally:
            plt.close(fig)
        return self._normalize_and_validate_png(out_path, dpi=target_dpi)

    # ------------------------------------------------------------------
    # 1. Compilador SVG editorial a PNG 300 DPI (CairoSVG + fallback vectorial seguro)
    # ------------------------------------------------------------------
    def render_svg(
        self,
        svg_code: str,
        out_path: str = "fig_svg.png",
        width_cm: float = 12.0,
        dpi: int = 300,
        **kwargs,
    ) -> str:
        """
        Valida y compila código SVG editorial limpio a PNG de 300 DPI forzando fondo blanco `#FFFFFF`.
        Usa `cairosvg.svg2png` como motor primario; si la librería nativa de Cairo no está instalada
        en el entorno local (p. ej. Windows sin GTK/Cairo), utiliza un motor vectorial puro de respaldo.
        """
        if not svg_code or not isinstance(svg_code, str):
            raise ValueError("`svg_code` debe ser una cadena XML/SVG no vacía.")

        cleaned = svg_code.strip()
        fence_match = re.search(r"```(?:svg|xml)?\s*(.*?)```", cleaned, re.DOTALL | re.IGNORECASE)
        if fence_match:
            cleaned = fence_match.group(1).strip()

        start_idx = cleaned.find("<svg")
        if start_idx > 0 and not cleaned.startswith("<?xml"):
            cleaned = cleaned[start_idx:]

        try:
            root = ET.fromstring(cleaned.encode("utf-8"))
        except ET.ParseError as exc:
            raise ValueError(f"Código SVG inválido (XML mal formado): {exc}") from exc

        local_root = root.tag.split("}")[-1].lower()
        if local_root != "svg":
            raise ValueError(f"El nodo raíz debe ser <svg>, se recibió <{local_root}>.")

        for elem in root.iter():
            tag_name = elem.tag.split("}")[-1].lower()
            if tag_name == "script":
                raise ValueError("Por seguridad editorial no se permiten etiquetas <script> en SVG.")
            for attr_k, attr_v in elem.attrib.items():
                if attr_k.split("}")[-1].lower() in ("href", "xlink:href"):
                    v_low = str(attr_v).strip().lower()
                    if v_low.startswith(("http://", "https://", "file://")):
                        raise ValueError("No se permiten recursos externos remotos en SVG.")

        target_dpi = max(300, int(dpi or self.dpi))
        width_cm = max(2.0, float(width_cm))
        output_width_px = max(120, int(round((width_cm / 2.54) * target_dpi)))

        cairo_error = None
        try:
            import cairosvg  # type: ignore

            png_bytes = cairosvg.svg2png(
                bytestring=cleaned.encode("utf-8"),
                output_width=output_width_px,
                dpi=target_dpi,
                background_color="#FFFFFF",
            )
            Path(out_path).write_bytes(png_bytes)
            return self._normalize_and_validate_png(out_path, dpi=target_dpi)
        except (ImportError, OSError) as exc:
            cairo_error = exc

        # Fallback vectorial seguro (Python puro sobre Matplotlib Agg a 300 DPI)
        try:
            return self._render_svg_vector_fallback(
                root,
                out_path=out_path,
                width_cm=width_cm,
                dpi=target_dpi,
                height_cm=kwargs.get("height_cm"),
            )
        except Exception as fallback_exc:
            raise RuntimeError(
                f"CairoSVG no está disponible localmente ({cairo_error}) y el motor SVG de respaldo "
                f"encontró un error: {fallback_exc}"
            ) from fallback_exc

    # ---- Motor vectorial puro de respaldo para SVG (cuando falta libcairo-2.dll en Windows) ----
    @staticmethod
    def _parse_svg_num(val, default: float = 0.0) -> float:
        if val is None:
            return default
        s = str(val).strip()
        if not s:
            return default
        m = re.match(r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)", s)
        return float(m.group(1)) if m else default

    @staticmethod
    def _parse_svg_color(val, default="#000000"):
        if val is None:
            return default
        s = str(val).strip()
        if not s:
            return default
        low = s.lower()
        if low in ("none", "transparent"):
            return "none"
        if low.startswith("url("):
            return "#E5E5E5"
        m_rgb = re.match(r"rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", low)
        if m_rgb:
            r, g, b = (min(255, max(0, int(x))) for x in m_rgb.groups())
            return f"#{r:02X}{g:02X}{b:02X}"
        return s

    @classmethod
    def _parse_svg_transform(cls, transform_str: str) -> np.ndarray:
        mat = np.eye(3, dtype=float)
        if not transform_str:
            return mat
        for fn, args_str in re.findall(r"([A-Za-z]+)\s*\(([^)]*)\)", transform_str):
            nums = [float(x) for x in re.findall(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", args_str)]
            fn_low = fn.lower()
            sub = np.eye(3, dtype=float)
            if fn_low == "translate" and len(nums) >= 1:
                tx = nums[0]
                ty = nums[1] if len(nums) >= 2 else 0.0
                sub = np.array([[1.0, 0.0, tx], [0.0, 1.0, ty], [0.0, 0.0, 1.0]])
            elif fn_low == "scale" and len(nums) >= 1:
                sx = nums[0]
                sy = nums[1] if len(nums) >= 2 else sx
                sub = np.array([[sx, 0.0, 0.0], [0.0, sy, 0.0], [0.0, 0.0, 1.0]])
            elif fn_low == "rotate" and len(nums) >= 1:
                rad = math.radians(nums[0])
                c, s = math.cos(rad), math.sin(rad)
                rot = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])
                if len(nums) >= 3:
                    cx, cy = nums[1], nums[2]
                    t1 = np.array([[1.0, 0.0, cx], [0.0, 1.0, cy], [0.0, 0.0, 1.0]])
                    t2 = np.array([[1.0, 0.0, -cx], [0.0, 1.0, -cy], [0.0, 0.0, 1.0]])
                    sub = t1 @ rot @ t2
                else:
                    sub = rot
            elif fn_low == "matrix" and len(nums) >= 6:
                a, b, c, d, e, f = nums[:6]
                sub = np.array([[a, c, e], [b, d, f], [0.0, 0.0, 1.0]])
            mat = mat @ sub
        return mat

    @staticmethod
    def _svg_arc_to_points(x1, y1, rx, ry, phi_deg, large_arc, sweep, x2, y2, n_seg: int = 24) -> list:
        if (abs(x1 - x2) < 1e-9 and abs(y1 - y2) < 1e-9) or rx == 0 or ry == 0:
            return [(x2, y2)]
        rx, ry = abs(rx), abs(ry)
        phi = math.radians(phi_deg % 360.0)
        cos_p, sin_p = math.cos(phi), math.sin(phi)
        dx2, dy2 = (x1 - x2) / 2.0, (y1 - y2) / 2.0
        x1p = cos_p * dx2 + sin_p * dy2
        y1p = -sin_p * dx2 + cos_p * dy2

        lam = (x1p ** 2) / (rx ** 2) + (y1p ** 2) / (ry ** 2)
        if lam > 1.0:
            s_lam = math.sqrt(lam)
            rx *= s_lam
            ry *= s_lam

        num = max(0.0, (rx * ry) ** 2 - (rx * y1p) ** 2 - (ry * x1p) ** 2)
        den = (rx * y1p) ** 2 + (ry * x1p) ** 2
        coef = math.sqrt(num / den) if den > 1e-12 else 0.0
        if bool(large_arc) == bool(sweep):
            coef = -coef
        cxp = coef * (rx * y1p / ry)
        cyp = -coef * (ry * x1p / rx)

        cx = cos_p * cxp - sin_p * cyp + (x1 + x2) / 2.0
        cy = sin_p * cxp + cos_p * cyp + (y1 + y2) / 2.0

        def _vec_angle(ux, uy, vx, vy):
            dot = ux * vx + uy * vy
            nrm = math.hypot(ux, uy) * math.hypot(vx, vy)
            ang = math.acos(max(-1.0, min(1.0, dot / max(nrm, 1e-12))))
            return -ang if (ux * vy - uy * vx) < 0 else ang

        ux, uy = (x1p - cxp) / rx, (y1p - cyp) / ry
        vx, vy = (-x1p - cxp) / rx, (-y1p - cyp) / ry
        theta1 = _vec_angle(1.0, 0.0, ux, uy)
        dtheta = _vec_angle(ux, uy, vx, vy)
        if not sweep and dtheta > 0:
            dtheta -= 2.0 * math.pi
        elif sweep and dtheta < 0:
            dtheta += 2.0 * math.pi

        pts = []
        steps = max(6, int(n_seg * abs(dtheta) / (math.pi / 2.0 + 1e-6)))
        for k in range(1, steps + 1):
            t = theta1 + dtheta * (k / float(steps))
            ct, st = math.cos(t), math.sin(t)
            px = cos_p * (rx * ct) - sin_p * (ry * st) + cx
            py = sin_p * (rx * ct) + cos_p * (ry * st) + cy
            pts.append((px, py))
        return pts

    @classmethod
    def _svg_path_to_mpl(cls, d_str: str):
        tokens = re.findall(
            r"[MmLlHhVvCcSsQqTtAaZz]|[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?",
            d_str or "",
        )
        verts, codes = [], []
        idx = 0
        cx, cy = 0.0, 0.0
        sx, sy = 0.0, 0.0
        prev_ctrl = None
        prev_cmd = ""
        cmd = ""

        def _has_num():
            return idx < len(tokens) and not re.match(r"^[A-Za-z]$", tokens[idx])

        def _next_num():
            nonlocal idx
            val = float(tokens[idx])
            idx += 1
            return val

        while idx < len(tokens):
            if re.match(r"^[A-Za-z]$", tokens[idx]):
                cmd = tokens[idx]
                idx += 1
            elif not cmd:
                break

            if cmd in ("M", "m"):
                first = True
                while _has_num():
                    x, y = _next_num(), _next_num()
                    if cmd == "m":
                        x += cx
                        y += cy
                    cx, cy = x, y
                    if first:
                        sx, sy = cx, cy
                        verts.append((cx, cy))
                        codes.append(MplPath.MOVETO)
                        first = False
                    else:
                        verts.append((cx, cy))
                        codes.append(MplPath.LINETO)
                prev_ctrl = None
                prev_cmd = cmd
            elif cmd in ("L", "l"):
                while _has_num():
                    x, y = _next_num(), _next_num()
                    if cmd == "l":
                        x += cx
                        y += cy
                    cx, cy = x, y
                    verts.append((cx, cy))
                    codes.append(MplPath.LINETO)
                prev_ctrl = None
                prev_cmd = cmd
            elif cmd in ("H", "h"):
                while _has_num():
                    x = _next_num()
                    cx = (cx + x) if cmd == "h" else x
                    verts.append((cx, cy))
                    codes.append(MplPath.LINETO)
                prev_ctrl = None
                prev_cmd = cmd
            elif cmd in ("V", "v"):
                while _has_num():
                    y = _next_num()
                    cy = (cy + y) if cmd == "v" else y
                    verts.append((cx, cy))
                    codes.append(MplPath.LINETO)
                prev_ctrl = None
                prev_cmd = cmd
            elif cmd in ("C", "c"):
                while _has_num():
                    x1, y1, x2, y2, x, y = (_next_num() for _ in range(6))
                    if cmd == "c":
                        x1, y1 = x1 + cx, y1 + cy
                        x2, y2 = x2 + cx, y2 + cy
                        x, y = x + cx, y + cy
                    verts.extend([(x1, y1), (x2, y2), (x, y)])
                    codes.extend([MplPath.CURVE4, MplPath.CURVE4, MplPath.CURVE4])
                    prev_ctrl = (x2, y2)
                    cx, cy = x, y
                prev_cmd = cmd
            elif cmd in ("S", "s"):
                while _has_num():
                    x2, y2, x, y = (_next_num() for _ in range(4))
                    if cmd == "s":
                        x2, y2 = x2 + cx, y2 + cy
                        x, y = x + cx, y + cy
                    if prev_cmd in ("C", "c", "S", "s") and prev_ctrl is not None:
                        x1, y1 = 2 * cx - prev_ctrl[0], 2 * cy - prev_ctrl[1]
                    else:
                        x1, y1 = cx, cy
                    verts.extend([(x1, y1), (x2, y2), (x, y)])
                    codes.extend([MplPath.CURVE4, MplPath.CURVE4, MplPath.CURVE4])
                    prev_ctrl = (x2, y2)
                    cx, cy = x, y
                prev_cmd = cmd
            elif cmd in ("Q", "q"):
                while _has_num():
                    x1, y1, x, y = (_next_num() for _ in range(4))
                    if cmd == "q":
                        x1, y1 = x1 + cx, y1 + cy
                        x, y = x + cx, y + cy
                    verts.extend([(x1, y1), (x, y)])
                    codes.extend([MplPath.CURVE3, MplPath.CURVE3])
                    prev_ctrl = (x1, y1)
                    cx, cy = x, y
                prev_cmd = cmd
            elif cmd in ("T", "t"):
                while _has_num():
                    x, y = _next_num(), _next_num()
                    if cmd == "t":
                        x, y = x + cx, y + cy
                    if prev_cmd in ("Q", "q", "T", "t") and prev_ctrl is not None:
                        x1, y1 = 2 * cx - prev_ctrl[0], 2 * cy - prev_ctrl[1]
                    else:
                        x1, y1 = cx, cy
                    verts.extend([(x1, y1), (x, y)])
                    codes.extend([MplPath.CURVE3, MplPath.CURVE3])
                    prev_ctrl = (x1, y1)
                    cx, cy = x, y
                prev_cmd = cmd
            elif cmd in ("A", "a"):
                while _has_num():
                    rx, ry, rot, laf, sf, x, y = (_next_num() for _ in range(7))
                    if cmd == "a":
                        x, y = x + cx, y + cy
                    arc_pts = cls._svg_arc_to_points(
                        cx, cy, rx, ry, rot, int(round(laf)) != 0, int(round(sf)) != 0, x, y
                    )
                    for px, py in arc_pts:
                        verts.append((px, py))
                        codes.append(MplPath.LINETO)
                    cx, cy = x, y
                prev_ctrl = None
                prev_cmd = cmd
            elif cmd in ("Z", "z"):
                verts.append((sx, sy))
                codes.append(MplPath.CLOSEPOLY)
                cx, cy = sx, sy
                prev_ctrl = None
                prev_cmd = cmd
                cmd = ""
            else:
                break

        if not verts:
            return None
        return MplPath(verts, codes)

    def _render_svg_vector_fallback(
        self,
        root: ET.Element,
        out_path: str,
        width_cm: float = 12.0,
        dpi: int = 300,
        height_cm: float = None,
    ) -> str:
        vb_attr = root.attrib.get("viewBox") or root.attrib.get("viewbox")
        if vb_attr:
            nums = [float(x) for x in re.findall(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", vb_attr)]
            if len(nums) == 4:
                minx, miny, vw, vh = nums
            else:
                minx, miny, vw, vh = 0.0, 0.0, 400.0, 220.0
        else:
            minx, miny = 0.0, 0.0
            vw = self._parse_svg_num(root.attrib.get("width"), 400.0)
            vh = self._parse_svg_num(root.attrib.get("height"), 220.0)

        vw = max(1.0, float(vw))
        vh = max(1.0, float(vh))
        if not height_cm:
            height_cm = max(1.8, width_cm * (vh / vw))
        else:
            height_cm = float(height_cm)

        # Factor de conversión: 1 unidad SVG -> puntos tipográficos de la figura
        fig_w_pt = (width_cm / 2.54) * 72.0
        u2pt = fig_w_pt / vw

        with plt.rc_context(self._rc_params()):
            fig = plt.figure(figsize=(width_cm / 2.54, height_cm / 2.54), dpi=dpi, facecolor=self.BG_COLOR)
            ax = fig.add_axes([0.0, 0.0, 1.0, 1.0])
            ax.set_facecolor(self.BG_COLOR)
            ax.set_xlim(minx, minx + vw)
            ax.set_ylim(miny + vh, miny)  # Eje Y hacia abajo como en SVG 1.1
            ax.set_aspect("equal")
            ax.axis("off")

            def _extract_style(elem: ET.Element, inherited: dict) -> dict:
                st_dict = dict(inherited)
                for k, v in elem.attrib.items():
                    kl = k.split("}")[-1]
                    if kl != "style":
                        st_dict[kl] = v
                style_raw = elem.attrib.get("style", "")
                for chunk in style_raw.split(";"):
                    if ":" in chunk:
                        sk, sv = chunk.split(":", 1)
                        st_dict[sk.strip()] = sv.strip()
                return st_dict

            def _linestyle_from(st_dict: dict):
                da = st_dict.get("stroke-dasharray", "").strip().lower()
                if not da or da == "none":
                    return "solid"
                return (0, (4, 3))

            def _walk(elem: ET.Element, parent_mat: np.ndarray, inherited_style: dict):
                tag = elem.tag.split("}")[-1].lower()
                if tag in ("defs", "metadata", "title", "desc", "style", "clippath", "mask"):
                    return

                st_cur = _extract_style(elem, inherited_style)
                local_mat = self._parse_svg_transform(elem.attrib.get("transform", ""))
                cur_mat = parent_mat @ local_mat
                scale_f = math.sqrt(abs(cur_mat[0, 0] * cur_mat[1, 1] - cur_mat[0, 1] * cur_mat[1, 0]) or 1.0)
                trans = mtransforms.Affine2D(cur_mat) + ax.transData

                if tag in ("svg", "g", "a", "symbol"):
                    for child in elem:
                        _walk(child, cur_mat, st_cur)
                    return

                raw_fill = st_cur.get("fill")
                raw_stroke = st_cur.get("stroke")
                fc = self._parse_svg_color(raw_fill, default="#000000" if tag != "line" else "none")
                ec = self._parse_svg_color(raw_stroke, default="#000000" if tag == "line" else "none")
                lw_svg = self._parse_svg_num(st_cur.get("stroke-width"), 1.0)
                lw_pt = max(0.4, lw_svg * u2pt * scale_f) if ec != "none" else 0.0
                ls = _linestyle_from(st_cur)
                alpha = self._parse_svg_num(st_cur.get("opacity"), 1.0)

                if tag == "rect":
                    x = self._parse_svg_num(elem.attrib.get("x"), 0.0)
                    y = self._parse_svg_num(elem.attrib.get("y"), 0.0)
                    w = self._parse_svg_num(elem.attrib.get("width"), 0.0)
                    h = self._parse_svg_num(elem.attrib.get("height"), 0.0)
                    rx = self._parse_svg_num(elem.attrib.get("rx"), 0.0)
                    if w > 0 and h > 0:
                        if rx > 0:
                            patch = mpatches.FancyBboxPatch(
                                (x, y),
                                w,
                                h,
                                boxstyle=f"round,pad=0,rounding_size={min(rx, w/2, h/2)}",
                                facecolor=fc,
                                edgecolor=ec,
                                linewidth=lw_pt,
                                linestyle=ls,
                                alpha=alpha,
                                transform=trans,
                            )
                        else:
                            patch = mpatches.Rectangle(
                                (x, y),
                                w,
                                h,
                                facecolor=fc,
                                edgecolor=ec,
                                linewidth=lw_pt,
                                linestyle=ls,
                                alpha=alpha,
                                transform=trans,
                            )
                        ax.add_patch(patch)

                elif tag == "circle":
                    cx = self._parse_svg_num(elem.attrib.get("cx"), 0.0)
                    cy = self._parse_svg_num(elem.attrib.get("cy"), 0.0)
                    r = self._parse_svg_num(elem.attrib.get("r"), 0.0)
                    if r > 0:
                        ax.add_patch(
                            mpatches.Circle(
                                (cx, cy),
                                r,
                                facecolor=fc,
                                edgecolor=ec,
                                linewidth=lw_pt,
                                linestyle=ls,
                                alpha=alpha,
                                transform=trans,
                            )
                        )

                elif tag == "ellipse":
                    cx = self._parse_svg_num(elem.attrib.get("cx"), 0.0)
                    cy = self._parse_svg_num(elem.attrib.get("cy"), 0.0)
                    rx = self._parse_svg_num(elem.attrib.get("rx"), 0.0)
                    ry = self._parse_svg_num(elem.attrib.get("ry"), 0.0)
                    if rx > 0 and ry > 0:
                        ax.add_patch(
                            mpatches.Ellipse(
                                (cx, cy),
                                2.0 * rx,
                                2.0 * ry,
                                facecolor=fc,
                                edgecolor=ec,
                                linewidth=lw_pt,
                                linestyle=ls,
                                alpha=alpha,
                                transform=trans,
                            )
                        )

                elif tag == "line":
                    x1 = self._parse_svg_num(elem.attrib.get("x1"), 0.0)
                    y1 = self._parse_svg_num(elem.attrib.get("y1"), 0.0)
                    x2 = self._parse_svg_num(elem.attrib.get("x2"), 0.0)
                    y2 = self._parse_svg_num(elem.attrib.get("y2"), 0.0)
                    line_color = ec if ec != "none" else "#000000"
                    line_w = lw_pt if lw_pt > 0 else max(0.8, u2pt)
                    has_end = "marker-end" in st_cur
                    has_start = "marker-start" in st_cur
                    if has_end or has_start:
                        style_arr = "<|-|>" if (has_end and has_start) else ("-|>" if has_end else "<|-")
                        ax.add_patch(
                            mpatches.FancyArrowPatch(
                                (x1, y1),
                                (x2, y2),
                                arrowstyle=style_arr,
                                mutation_scale=10,
                                color=line_color,
                                linewidth=line_w,
                                linestyle=ls,
                                transform=trans,
                            )
                        )
                    else:
                        ax.plot(
                            [x1, x2],
                            [y1, y2],
                            color=line_color,
                            linewidth=line_w,
                            linestyle=ls,
                            alpha=alpha,
                            transform=trans,
                            solid_capstyle="round",
                        )

                elif tag in ("polyline", "polygon"):
                    pts_raw = [
                        float(v)
                        for v in re.findall(
                            r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?",
                            elem.attrib.get("points", ""),
                        )
                    ]
                    pts = [(pts_raw[i], pts_raw[i + 1]) for i in range(0, len(pts_raw) - 1, 2)]
                    if len(pts) >= 2:
                        ax.add_patch(
                            mpatches.Polygon(
                                pts,
                                closed=(tag == "polygon"),
                                facecolor=fc if tag == "polygon" else "none",
                                edgecolor=ec if ec != "none" else ("#000000" if tag == "polyline" else "none"),
                                linewidth=lw_pt if lw_pt > 0 else (u2pt if tag == "polyline" else 0.0),
                                linestyle=ls,
                                alpha=alpha,
                                transform=trans,
                            )
                        )

                elif tag == "path":
                    mpl_p = self._svg_path_to_mpl(elem.attrib.get("d", ""))
                    if mpl_p is not None:
                        ax.add_patch(
                            mpatches.PathPatch(
                                mpl_p,
                                facecolor=fc,
                                edgecolor=ec,
                                linewidth=lw_pt,
                                linestyle=ls,
                                alpha=alpha,
                                transform=trans,
                                capstyle="round",
                                joinstyle="round",
                            )
                        )

                elif tag == "text":
                    x = self._parse_svg_num(elem.attrib.get("x"), 0.0)
                    y = self._parse_svg_num(elem.attrib.get("y"), 0.0)
                    txt_content = "".join(elem.itertext()).strip()
                    if txt_content:
                        fs_svg = self._parse_svg_num(st_cur.get("font-size"), 14.0)
                        fs_pt = max(6.5, min(28.0, fs_svg * u2pt * scale_f))
                        anchor = st_cur.get("text-anchor", "start").strip().lower()
                        ha = {"middle": "center", "end": "right"}.get(anchor, "left")
                        dom_base = st_cur.get("dominant-baseline", "").strip().lower()
                        va = "center" if dom_base in ("middle", "central") else "baseline"
                        fw = "bold" if "bold" in str(st_cur.get("font-weight", "")).lower() or str(st_cur.get("font-weight", "")) in ("600", "700", "800", "900") else "normal"
                        fst = "italic" if "italic" in str(st_cur.get("font-style", "")).lower() else "normal"
                        t_col = fc if fc != "none" else "#000000"
                        p_trans = cur_mat @ np.array([x, y, 1.0])
                        ax.text(
                            p_trans[0],
                            p_trans[1],
                            txt_content,
                            fontsize=fs_pt,
                            fontweight=fw,
                            fontstyle=fst,
                            color=t_col,
                            ha=ha,
                            va=va,
                        )

            _walk(root, np.eye(3, dtype=float), {})
            return self._save_and_close(fig, out_path, exact_scale_cm=True, dpi=dpi)

    # ------------------------------------------------------------------
    # 2. Modelo de Barras estilo Método Singapur (`draw_bar_model`)
    # ------------------------------------------------------------------
    @staticmethod
    def _draw_curly_brace(ax, x0: float, x1: float, y: float, height: float, direction: int = 1, lw: float = 1.35):
        """
        Dibuja una llave editorial limpia (`{` horizontal) desde `x0` hasta `x1`.
        `direction = +1` apunta hacia arriba; `direction = -1` apunta hacia abajo.
        """
        xm = 0.5 * (x0 + x1)
        span = abs(x1 - x0)
        r = min(0.18 * span, abs(height) * 0.85, 0.35)
        sgn = 1.0 if x1 >= x0 else -1.0
        h = abs(height) * (1.0 if direction >= 0 else -1.0)

        xs = np.concatenate([
            np.linspace(x0, x0 + sgn * r, 8),
            np.linspace(x0 + sgn * r, xm - sgn * r, 10),
            np.linspace(xm - sgn * r, xm, 8),
            np.linspace(xm, xm + sgn * r, 8),
            np.linspace(xm + sgn * r, x1 - sgn * r, 10),
            np.linspace(x1 - sgn * r, x1, 8),
        ])
        ys = np.concatenate([
            y + 0.5 * h * (1.0 - np.cos(np.linspace(0, math.pi / 2, 8))),
            np.full(10, y + 0.5 * h),
            y + 0.5 * h + 0.5 * h * np.sin(np.linspace(0, math.pi / 2, 8)),
            y + 0.5 * h + 0.5 * h * np.cos(np.linspace(0, math.pi / 2, 8)),
            np.full(10, y + 0.5 * h),
            y + 0.5 * h * (1.0 - np.sin(np.linspace(0, math.pi / 2, 8))),
        ])
        ax.plot(xs, ys, color="#000000", linewidth=lw, solid_capstyle="round", zorder=4)
        return xm, y + h

    def draw_bar_model(
        self,
        segments: list,
        total_label: str = None,
        out_path: str = "fig_barras.png",
        width_cm: float = 14.0,
        **kwargs,
    ) -> str:
        """
        Modelo de barras estilo Método Singapur con llaves superiores/inferiores (`bracket`),
        etiquetas centradas sin colisión y soporte para incógnitas (`?`).
        """
        if not segments:
            raise ValueError("`segments` debe contener al menos un segmento para el modelo de barras.")

        parsed = []
        known_weights = []
        for idx, seg in enumerate(segments):
            weight = None
            inside_lbl = ""
            bottom_lbl = ""
            is_unknown = False
            hatch = None

            if isinstance(seg, dict):
                raw_val = seg.get("value", seg.get("weight", seg.get("size", seg.get("width"))))
                if isinstance(raw_val, (int, float)) and raw_val > 0:
                    weight = float(raw_val)
                    known_weights.append(weight)
                elif isinstance(raw_val, str) and "?" in raw_val:
                    is_unknown = True

                raw_lbl = seg.get("label", seg.get("text", seg.get("inside")))
                raw_name = seg.get("name", seg.get("sub_label", seg.get("bracket_label", seg.get("caption", ""))))
                if raw_lbl is not None and raw_name:
                    inside_lbl = self._fmt_iso(raw_lbl)
                    bottom_lbl = str(raw_name).strip()
                elif raw_lbl is not None:
                    inside_lbl = self._fmt_iso(raw_lbl)
                elif raw_name:
                    inside_lbl = str(raw_name).strip()
                elif raw_val is not None:
                    inside_lbl = self._fmt_iso(raw_val)
                else:
                    inside_lbl = "?"

                if seg.get("unknown") or "?" in inside_lbl or "?" in bottom_lbl:
                    is_unknown = True
                if seg.get("shaded") or seg.get("hatch"):
                    hatch = seg.get("hatch") if isinstance(seg.get("hatch"), str) else "///"

            elif isinstance(seg, (list, tuple)):
                if len(seg) >= 2:
                    a, b = seg[0], seg[1]
                    if isinstance(a, (int, float)) and not isinstance(b, (int, float)):
                        weight = float(a) if a > 0 else None
                        inside_lbl = str(b)
                    elif isinstance(b, (int, float)) and not isinstance(a, (int, float)):
                        weight = float(b) if b > 0 else None
                        inside_lbl = f"{a}: {self._fmt_iso(b)}"
                    else:
                        inside_lbl = str(a)
                        bottom_lbl = str(b)
                    if weight:
                        known_weights.append(weight)
                    if len(seg) >= 3 and seg[2]:
                        bottom_lbl = str(seg[2])
                elif len(seg) == 1:
                    inside_lbl = self._fmt_iso(seg[0])
                is_unknown = "?" in inside_lbl or "?" in bottom_lbl
            else:
                if isinstance(seg, (int, float)) and seg > 0:
                    weight = float(seg)
                    known_weights.append(weight)
                inside_lbl = self._fmt_iso(seg)
                is_unknown = "?" in inside_lbl

            parsed.append({
                "weight": weight,
                "inside": inside_lbl,
                "bottom": bottom_lbl,
                "unknown": is_unknown,
                "hatch": hatch,
                "idx": idx,
            })

        default_w = (sum(known_weights) / len(known_weights)) if known_weights else 1.0
        raw_ws = [p["weight"] if (p["weight"] and p["weight"] > 0) else default_w for p in parsed]
        total_raw = sum(raw_ws) or 1.0

        # Normalizar anchos sobre una barra de longitud 10.0 garantizando ancho mínimo para evitar colisiones
        min_frac = min(0.13, 0.75 / max(1, len(parsed)))
        fracs = [max(min_frac, w / total_raw) for w in raw_ws]
        sum_fracs = sum(fracs)
        bar_len = 10.0
        widths = [bar_len * (f / sum_fracs) for f in fracs]

        has_top = bool(total_label)
        has_bottom = any(p["bottom"] for p in parsed) or any(
            len(p["inside"]) * 0.145 > w * 0.88 for p, w in zip(parsed, widths)
        )

        height_cm = float(kwargs.get("height_cm") or (3.6 + (0.95 if has_top else 0.0) + (1.05 if has_bottom else 0.0)))
        bar_y = 0.0
        bar_h = 1.15

        with plt.rc_context(self._rc_params()):
            fig, ax = plt.subplots(figsize=(width_cm / 2.54, height_cm / 2.54), dpi=self.dpi)
            x_cur = 0.0
            stagger_idx = 0

            for p, seg_w in zip(parsed, widths):
                x0, x1 = x_cur, x_cur + seg_w
                xm = 0.5 * (x0 + x1)
                x_cur = x1

                hatch_pat = p["hatch"]
                if hatch_pat is None and p["unknown"]:
                    hatch_pat = "///"

                rect = mpatches.Rectangle(
                    (x0, bar_y),
                    seg_w,
                    bar_h,
                    facecolor=self.BG_COLOR,
                    edgecolor=self.FG_COLOR,
                    linewidth=self.PRIMARY_LW,
                    hatch=hatch_pat,
                    zorder=2,
                )
                ax.add_patch(rect)

                txt_in = p["inside"]
                txt_bot = p["bottom"]
                est_txt_w = len(txt_in) * 0.145

                if est_txt_w <= seg_w * 0.88 or len(txt_in) <= 4:
                    bbox_cfg = (
                        dict(boxstyle="round,pad=0.18", facecolor="#FFFFFF", edgecolor="#000000" if p["unknown"] else "none", linewidth=0.9 if p["unknown"] else 0.0)
                        if (hatch_pat or p["unknown"])
                        else None
                    )
                    ax.text(
                        xm,
                        bar_y + 0.5 * bar_h,
                        txt_in,
                        ha="center",
                        va="center",
                        fontsize=11.5 if p["unknown"] else 10.5,
                        fontweight="bold" if (p["unknown"] or txt_in == "?") else "normal",
                        bbox=bbox_cfg,
                        zorder=5,
                    )
                else:
                    # Mover etiqueta larga hacia llave inferior sin colisión
                    txt_bot = f"{txt_in} ({txt_bot})" if txt_bot else txt_in

                if txt_bot:
                    brace_h = 0.30 + (0.28 * (stagger_idx % 2) if seg_w < 1.8 else 0.0)
                    bx, by = self._draw_curly_brace(ax, x0 + 0.04, x1 - 0.04, bar_y - 0.08, brace_h, direction=-1, lw=1.2)
                    ax.text(
                        bx,
                        by - 0.12,
                        txt_bot,
                        ha="center",
                        va="top",
                        fontsize=9.8,
                        fontweight="bold" if "?" in txt_bot else "normal",
                        zorder=5,
                    )
                    stagger_idx += 1

            if total_label:
                tx, ty = self._draw_curly_brace(ax, 0.0, bar_len, bar_y + bar_h + 0.10, 0.36, direction=1, lw=1.4)
                ax.text(
                    tx,
                    ty + 0.12,
                    self._fmt_iso(total_label),
                    ha="center",
                    va="bottom",
                    fontsize=11.0,
                    fontweight="bold",
                    zorder=5,
                )

            y_min = -1.25 if has_bottom else -0.30
            y_max = (bar_h + 1.05) if has_top else (bar_h + 0.30)
            ax.set_xlim(-0.45, bar_len + 0.45)
            ax.set_ylim(y_min, y_max)
            ax.axis("off")
            return self._save_and_close(fig, out_path, exact_scale_cm=False)

    # ------------------------------------------------------------------
    # 3. Recta Numérica Profesional (`draw_number_line`)
    # ------------------------------------------------------------------
    def draw_number_line(
        self,
        start,
        end,
        step,
        marks=None,
        jumps=None,
        out_path: str = "fig_recta.png",
        width_cm: float = 15.0,
        **kwargs,
    ) -> str:
        """
        Recta numérica con flechas en extremos, ticks mayores/menores, puntos marcados
        con etiquetas y arcos superiores opcionales para saltos (`+15`, `−8`).
        """
        s_val = float(start)
        e_val = float(end)
        if e_val <= s_val:
            raise ValueError("`end` debe ser estrictamente mayor que `start` en `draw_number_line`.")
        st_val = abs(float(step))
        if st_val <= 0:
            raise ValueError("`step` debe ser positivo.")

        span = e_val - s_val
        minor_step = kwargs.get("minor_step")
        subdivisions = int(kwargs.get("subdivisions", 2))
        if minor_step is None and subdivisions > 1:
            minor_step = st_val / float(subdivisions)
        hide_ticks = {float(x) for x in (kwargs.get("hide_ticks") or [])}

        # Normalizar marks
        norm_marks = []
        if isinstance(marks, dict):
            for k, v in marks.items():
                norm_marks.append((float(k), str(v)))
        elif isinstance(marks, (list, tuple)):
            for item in marks:
                if isinstance(item, dict):
                    pos = float(item.get("pos", item.get("x", item.get("value", s_val))))
                    lbl = str(item.get("label", item.get("text", "")))
                    if item.get("hide_tick"):
                        hide_ticks.add(pos)
                    norm_marks.append((pos, lbl))
                elif isinstance(item, (list, tuple)) and len(item) >= 2:
                    norm_marks.append((float(item[0]), str(item[1])))
                elif isinstance(item, (int, float)):
                    norm_marks.append((float(item), ""))

        # Normalizar jumps
        norm_jumps = []
        for j in (jumps or []):
            if isinstance(j, dict):
                j0 = float(j.get("from", j.get("start", s_val)))
                j1 = float(j.get("to", j.get("end", e_val)))
                jl = str(j.get("label", j.get("text", "")))
                norm_jumps.append((j0, j1, jl))
            elif isinstance(j, (list, tuple)) and len(j) >= 2:
                j0, j1 = float(j[0]), float(j[1])
                jl = str(j[2]) if len(j) >= 3 and j[2] is not None else ""
                norm_jumps.append((j0, j1, jl))

        has_jumps = len(norm_jumps) > 0
        height_cm = float(kwargs.get("height_cm") or (4.3 if has_jumps else 3.0))

        with plt.rc_context(self._rc_params()):
            fig, ax = plt.subplots(figsize=(width_cm / 2.54, height_cm / 2.54), dpi=self.dpi)

            ext = 0.055 * span
            ax.annotate(
                "",
                xy=(e_val + ext, 0.0),
                xytext=(s_val - ext, 0.0),
                arrowprops=dict(
                    arrowstyle="<|-|>,head_length=0.65,head_width=0.35",
                    color=self.FG_COLOR,
                    lw=self.PRIMARY_LW,
                    shrinkA=0,
                    shrinkB=0,
                ),
                zorder=3,
            )

            # Ticks menores
            if minor_step and minor_step > 0:
                n_minor = int(round(span / minor_step))
                if n_minor <= 200:
                    for i in range(n_minor + 1):
                        xv = s_val + i * minor_step
                        if xv <= e_val + 1e-9:
                            ax.plot([xv, xv], [-0.09, 0.09], color=self.AUX_COLOR, linewidth=self.AUX_LW, zorder=2)

            # Ticks mayores y etiquetas numéricas
            n_major = int(round(span / st_val))
            major_xs = [s_val + i * st_val for i in range(max(1, n_major) + 1) if s_val + i * st_val <= e_val + 1e-7]
            for xv in major_xs:
                ax.plot([xv, xv], [-0.18, 0.18], color=self.FG_COLOR, linewidth=1.5, zorder=3)
                is_hidden = any(abs(xv - h) < 1e-6 for h in hide_ticks)
                if not is_hidden:
                    val_clean = int(round(xv)) if abs(xv - round(xv)) < 1e-7 else round(xv, 4)
                    ax.text(
                        xv,
                        -0.28,
                        self._fmt_iso(val_clean),
                        ha="center",
                        va="top",
                        fontsize=9.8,
                        zorder=4,
                    )

            # Puntos marcados sobre la recta
            for pos, lbl in norm_marks:
                ax.scatter([pos], [0.0], s=46, color=self.FG_COLOR, zorder=6)
                if lbl:
                    y_lbl = -0.68 if has_jumps else 0.34
                    va_lbl = "top" if has_jumps else "bottom"
                    if not has_jumps:
                        ax.text(
                            pos,
                            y_lbl,
                            self._fmt_iso(lbl),
                            ha="center",
                            va=va_lbl,
                            fontsize=10.5,
                            fontweight="bold",
                            bbox=dict(boxstyle="round,pad=0.18", facecolor="#FFFFFF", edgecolor="#000000", linewidth=1.0),
                            zorder=7,
                        )
                    else:
                        ax.annotate(
                            self._fmt_iso(lbl),
                            xy=(pos, -0.06),
                            xytext=(pos, -0.72),
                            ha="center",
                            va="top",
                            fontsize=10.2,
                            fontweight="bold",
                            bbox=dict(boxstyle="round,pad=0.16", facecolor="#FFFFFF", edgecolor="#000000", linewidth=1.0),
                            arrowprops=dict(arrowstyle="->", color=self.AUX_COLOR, lw=0.9),
                            zorder=7,
                        )

            # Arcos superiores de saltos (paramétricos hacia arriba garantizados, tanto + como −)
            max_arch_y = 0.65
            for idx, (j0, j1, j_lbl) in enumerate(norm_jumps):
                xm = 0.5 * (j0 + j1)
                half = 0.5 * (j1 - j0)
                if abs(half) < 1e-9:
                    continue
                rel_span = abs(j1 - j0) / span
                arch_h = 0.52 + 0.42 * min(1.0, rel_span * 1.6) + (0.14 * (idx % 2))
                max_arch_y = max(max_arch_y, arch_h + 0.45)

                thetas = np.linspace(math.pi, 0.0, 48)
                xs_arc = j0 + (j1 - j0) * (0.5 * (1.0 - np.cos(thetas)))
                ys_arc = 0.18 + arch_h * np.sin(thetas)
                ax.plot(xs_arc[:-2], ys_arc[:-2], color=self.FG_COLOR, linewidth=1.35, linestyle="--", zorder=5)
                ax.annotate(
                    "",
                    xy=(xs_arc[-1], ys_arc[-1]),
                    xytext=(xs_arc[-4], ys_arc[-4]),
                    arrowprops=dict(arrowstyle="-|>,head_length=0.55,head_width=0.3", color=self.FG_COLOR, lw=1.35),
                    zorder=6,
                )
                if j_lbl:
                    ax.text(
                        xm,
                        0.18 + arch_h + 0.10,
                        self._fmt_iso(j_lbl),
                        ha="center",
                        va="bottom",
                        fontsize=10.2,
                        fontweight="bold",
                        bbox=dict(boxstyle="round,pad=0.14", facecolor="#FFFFFF", edgecolor="none"),
                        zorder=7,
                    )

            y_low = -1.10 if (has_jumps and any(lbl for _, lbl in norm_marks)) else -0.68
            y_high = (max_arch_y + 0.25) if has_jumps else (0.90 if norm_marks else 0.45)
            ax.set_xlim(s_val - ext * 1.35, e_val + ext * 1.35)
            ax.set_ylim(y_low, y_high)
            ax.axis("off")
            return self._save_and_close(fig, out_path, exact_scale_cm=False)

    # ------------------------------------------------------------------
    # 4. Modelos de Fracciones con Trama B&N (`draw_fraction_model`)
    # ------------------------------------------------------------------
    @staticmethod
    def _best_grid_dims(n: int) -> tuple:
        best_r, best_c = 1, n
        for r in range(1, int(math.isqrt(n)) + 1):
            if n % r == 0:
                best_r, best_c = r, n // r
        return best_r, best_c

    def draw_fraction_model(
        self,
        numerator: int,
        denominator: int,
        mode: str = "bar",
        label: str = "",
        out_path: str = "fig_fraccion.png",
        width_cm: float = 10.0,
        **kwargs,
    ) -> str:
        """
        Representación visual de fracciones (`mode="bar"`, `"circle"` o `"grid"`) usando
        trama achurada `///` de alto contraste B&N para la parte sombreada.
        Soporta fracciones propias, unitarias e impropias (`numerator > denominator`).
        """
        num = int(numerator)
        den = int(denominator)
        if den <= 0:
            raise ValueError("`denominator` debe ser un entero positivo.")
        if num < 0:
            raise ValueError("`numerator` no puede ser negativo.")

        mode_clean = str(mode or "bar").strip().lower()
        if mode_clean not in ("bar", "circle", "grid"):
            mode_clean = "bar"

        n_wholes = max(1, math.ceil(num / float(den))) if num > 0 else 1
        hatch_style = str(kwargs.get("hatch", "///"))

        with plt.rc_context(self._rc_params()):
            if mode_clean == "bar":
                h_cm = float(kwargs.get("height_cm") or (2.4 + 0.95 * (n_wholes - 1) + (0.65 if label else 0.0)))
                fig, ax = plt.subplots(figsize=(width_cm / 2.54, h_cm / 2.54), dpi=self.dpi)
                rem = num
                bar_w = 8.0
                bar_h = 1.0
                gap_y = 0.35
                for w_idx in range(n_wholes):
                    y0 = (n_wholes - 1 - w_idx) * (bar_h + gap_y)
                    shaded_here = min(den, max(0, rem))
                    rem -= shaded_here
                    cell_w = bar_w / float(den)
                    for i in range(den):
                        is_shaded = i < shaded_here
                        ax.add_patch(
                            mpatches.Rectangle(
                                (i * cell_w, y0),
                                cell_w,
                                bar_h,
                                facecolor=self.BG_COLOR,
                                edgecolor=self.FG_COLOR,
                                linewidth=1.2,
                                hatch=hatch_style if is_shaded else None,
                            )
                        )
                    ax.add_patch(
                        mpatches.Rectangle(
                            (0.0, y0),
                            bar_w,
                            bar_h,
                            facecolor="none",
                            edgecolor=self.FG_COLOR,
                            linewidth=self.PRIMARY_LW,
                        )
                    )
                total_h = n_wholes * bar_h + (n_wholes - 1) * gap_y
                if label:
                    ax.text(bar_w / 2.0, -0.35, label, ha="center", va="top", fontsize=11.0, fontweight="bold")
                ax.set_xlim(-0.25, bar_w + 0.25)
                ax.set_ylim(-0.85 if label else -0.20, total_h + 0.20)
                ax.axis("off")

            elif mode_clean == "circle":
                r = 1.35
                gap_x = 0.55
                total_w = n_wholes * (2 * r) + (n_wholes - 1) * gap_x
                h_cm = float(kwargs.get("height_cm") or max(4.2, width_cm * ((2 * r + (0.9 if label else 0.3)) / (total_w + 0.5))))
                fig, ax = plt.subplots(figsize=(width_cm / 2.54, h_cm / 2.54), dpi=self.dpi)
                ax.set_aspect("equal")
                rem = num
                for w_idx in range(n_wholes):
                    cx = r + w_idx * (2 * r + gap_x)
                    cy = 0.0
                    shaded_here = min(den, max(0, rem))
                    rem -= shaded_here
                    if den == 1:
                        ax.add_patch(
                            mpatches.Circle(
                                (cx, cy),
                                r,
                                facecolor=self.BG_COLOR,
                                edgecolor=self.FG_COLOR,
                                linewidth=self.PRIMARY_LW,
                                hatch=hatch_style if shaded_here == 1 else None,
                            )
                        )
                    else:
                        step_ang = 360.0 / float(den)
                        for i in range(den):
                            t2 = 90.0 - i * step_ang
                            t1 = 90.0 - (i + 1) * step_ang
                            ax.add_patch(
                                mpatches.Wedge(
                                    (cx, cy),
                                    r,
                                    t1,
                                    t2,
                                    facecolor=self.BG_COLOR,
                                    edgecolor=self.FG_COLOR,
                                    linewidth=1.2,
                                    hatch=hatch_style if i < shaded_here else None,
                                )
                            )
                        ax.add_patch(
                            mpatches.Circle(
                                (cx, cy),
                                r,
                                facecolor="none",
                                edgecolor=self.FG_COLOR,
                                linewidth=self.PRIMARY_LW,
                            )
                        )
                if label:
                    ax.text(total_w / 2.0, -r - 0.32, label, ha="center", va="top", fontsize=11.0, fontweight="bold")
                ax.set_xlim(-0.25, total_w + 0.25)
                ax.set_ylim((-r - 0.85) if label else (-r - 0.25), r + 0.25)
                ax.axis("off")

            else:  # mode == "grid"
                rows = int(kwargs.get("rows") or 0)
                cols = int(kwargs.get("cols") or 0)
                if rows * cols != den:
                    rows, cols = self._best_grid_dims(den)
                cell = 0.85
                grid_w = cols * cell
                grid_h = rows * cell
                gap_x = 0.55
                total_w = n_wholes * grid_w + (n_wholes - 1) * gap_x
                h_cm = float(
                    kwargs.get("height_cm")
                    or max(3.6, min(8.5, width_cm * ((grid_h + (0.85 if label else 0.35)) / max(total_w + 0.5, 2.5))))
                )
                fig, ax = plt.subplots(figsize=(width_cm / 2.54, h_cm / 2.54), dpi=self.dpi)
                ax.set_aspect("equal")
                rem = num
                for w_idx in range(n_wholes):
                    ox = w_idx * (grid_w + gap_x)
                    shaded_here = min(den, max(0, rem))
                    rem -= shaded_here
                    idx_cell = 0
                    for r_i in range(rows):
                        for c_i in range(cols):
                            y_cell = (rows - 1 - r_i) * cell
                            x_cell = ox + c_i * cell
                            ax.add_patch(
                                mpatches.Rectangle(
                                    (x_cell, y_cell),
                                    cell,
                                    cell,
                                    facecolor=self.BG_COLOR,
                                    edgecolor=self.FG_COLOR,
                                    linewidth=1.15,
                                    hatch=hatch_style if idx_cell < shaded_here else None,
                                )
                            )
                            idx_cell += 1
                    ax.add_patch(
                        mpatches.Rectangle(
                            (ox, 0.0),
                            grid_w,
                            grid_h,
                            facecolor="none",
                            edgecolor=self.FG_COLOR,
                            linewidth=self.PRIMARY_LW,
                        )
                    )
                if label:
                    ax.text(total_w / 2.0, -0.28, label, ha="center", va="top", fontsize=11.0, fontweight="bold")
                ax.set_xlim(-0.25, total_w + 0.25)
                ax.set_ylim(-0.80 if label else -0.25, grid_h + 0.25)
                ax.axis("off")

            return self._save_and_close(fig, out_path, exact_scale_cm=False)

    # ------------------------------------------------------------------
    # 5. Polígono Acotado con Normales Exteriores (`draw_polygon_dimensioned`)
    # ------------------------------------------------------------------
    def draw_polygon_dimensioned(
        self,
        vertices: list,
        side_labels: dict = None,
        right_angles: list = None,
        equal_ticks: list = None,
        exact_scale_cm: bool = False,
        width_cm: float = 11.0,
        out_path: str = "fig_poligono.png",
        **kwargs,
    ) -> str:
        """
        Dibuja polígonos con `ax.set_aspect('equal')`, cotas técnicas exteriores paralelas a
        cada lado desplazadas hacia afuera mediante la normal exterior (para que ningún texto
        pise una arista), marcas de ángulo recto (cuadradito) y marcas de congruencia (`|`, `||`).
        Cuando `exact_scale_cm=True`, 1 unidad de `vertices` mide exactamente 1,00 cm impreso.
        """
        if not vertices or len(vertices) < 3:
            raise ValueError("`vertices` debe contener al menos 3 puntos.")

        pts = []
        v_names = []
        explicit_v_labels = kwargs.get("vertex_labels")
        for idx, v in enumerate(vertices):
            pts.append((float(v[0]), float(v[1])))
            if len(v) >= 3 and v[2] is not None:
                v_names.append(str(v[2]))
            elif isinstance(explicit_v_labels, (list, tuple)) and idx < len(explicit_v_labels):
                v_names.append(str(explicit_v_labels[idx]))
            elif isinstance(explicit_v_labels, dict) and idx in explicit_v_labels:
                v_names.append(str(explicit_v_labels[idx]))
            else:
                v_names.append("")

        n = len(pts)
        # Área con signo para determinar orientación (CCW > 0, CW < 0)
        signed_area = 0.5 * sum(
            pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1]
            for i in range(n)
        )
        ccw = signed_area >= 0.0

        def _outward_normal(i_edge: int) -> tuple:
            x1, y1 = pts[i_edge]
            x2, y2 = pts[(i_edge + 1) % n]
            dx, dy = x2 - x1, y2 - y1
            length = math.hypot(dx, dy) or 1.0
            if ccw:
                return (dy / length, -dx / length)
            return (-dy / length, dx / length)

        # Normalizar diccionario de etiquetas de lados
        default_letters = [chr(ord("A") + i) for i in range(min(n, 26))]
        eff_letters = [v_names[i] if v_names[i] else default_letters[i % len(default_letters)] for i in range(n)]
        edge_label_map = {}
        if isinstance(side_labels, (list, tuple)):
            for idx, val in enumerate(side_labels):
                if idx < n and val is not None and str(val).strip() != "":
                    edge_label_map[idx] = self._fmt_iso(val)
        elif isinstance(side_labels, dict):
            for k, val in side_labels.items():
                if val is None or str(val).strip() == "":
                    continue
                txt = self._fmt_iso(val)
                if isinstance(k, int) and 0 <= k < n:
                    edge_label_map[k] = txt
                elif isinstance(k, str) and k.isdigit() and 0 <= int(k) < n:
                    edge_label_map[int(k)] = txt
                elif isinstance(k, (tuple, list)) and len(k) == 2:
                    a, b = k
                    if isinstance(a, int) and isinstance(b, int):
                        for i in range(n):
                            if (i == a and (i + 1) % n == b) or (i == b and (i + 1) % n == a):
                                edge_label_map[i] = txt
                elif isinstance(k, str):
                    k_clean = k.strip()
                    for i in range(n):
                        pair1 = eff_letters[i] + eff_letters[(i + 1) % n]
                        pair2 = eff_letters[(i + 1) % n] + eff_letters[i]
                        if k_clean in (pair1, pair2):
                            edge_label_map[i] = txt

        # Normalizar marcas de congruencia (`equal_ticks`)
        ticks_map = {}
        if isinstance(equal_ticks, dict):
            for k, cnt in equal_ticks.items():
                if isinstance(k, int) and 0 <= k < n:
                    ticks_map[k] = max(1, min(4, int(cnt)))
        elif isinstance(equal_ticks, (list, tuple)):
            for idx_item, item in enumerate(equal_ticks):
                if isinstance(item, int) and 0 <= item < n:
                    ticks_map[item] = 1
                elif isinstance(item, (list, tuple)):
                    if len(item) == 2 and isinstance(item[0], int) and isinstance(item[1], int) and not kwargs.get("tick_groups"):
                        # Si todos los elementos son pares (edge_idx, tick_count) donde tick_count <= 3
                        if all(isinstance(x, (list, tuple)) and len(x) == 2 and x[1] in (1, 2, 3) for x in equal_ticks) and len({x[0] for x in equal_ticks}) == len(equal_ticks):
                            if 0 <= item[0] < n:
                                ticks_map[item[0]] = int(item[1])
                        else:
                            for e_idx in item:
                                if isinstance(e_idx, int) and 0 <= e_idx < n:
                                    ticks_map[e_idx] = idx_item + 1
                    else:
                        for e_idx in item:
                            if isinstance(e_idx, int) and 0 <= e_idx < n:
                                ticks_map[e_idx] = idx_item + 1

        # Normalizar ángulos rectos
        ra_indices = set()
        for ra in (right_angles or []):
            if isinstance(ra, int) and 0 <= ra < n:
                ra_indices.add(ra)
            elif isinstance(ra, str):
                for i, nm in enumerate(eff_letters):
                    if nm == ra.strip():
                        ra_indices.add(i)

        xs_all = [p[0] for p in pts]
        ys_all = [p[1] for p in pts]
        xmin, xmax = min(xs_all), max(xs_all)
        ymin, ymax = min(ys_all), max(ys_all)
        poly_w = max(xmax - xmin, 1e-3)
        poly_h = max(ymax - ymin, 1e-3)
        span = max(poly_w, poly_h)

        if exact_scale_cm:
            dim_off = 0.55
            txt_off = 0.42
            sq_sz = 0.30
            tick_half = 0.16
            margin = 1.45 if (edge_label_map or any(v_names)) else 0.65
            canvas_w_cm = max(float(width_cm), poly_w + 2.0 * margin)
            canvas_h_cm = max(float(kwargs.get("height_cm") or 0.0), poly_h + 2.0 * margin, 3.0)
        else:
            dim_off = 0.12 * span
            txt_off = 0.095 * span
            sq_sz = 0.07 * span
            tick_half = 0.038 * span
            margin = (0.30 if (edge_label_map or any(v_names)) else 0.14) * span
            canvas_w_cm = float(width_cm)
            aspect = (poly_h + 2.0 * margin) / max(poly_w + 2.0 * margin, 1e-3)
            canvas_h_cm = float(kwargs.get("height_cm") or max(3.6, min(11.0, canvas_w_cm * aspect)))

        with plt.rc_context(self._rc_params()):
            if exact_scale_cm:
                fig = plt.figure(figsize=(canvas_w_cm / 2.54, canvas_h_cm / 2.54), dpi=self.dpi, facecolor=self.BG_COLOR)
                ax = fig.add_axes([0.0, 0.0, 1.0, 1.0])
            else:
                fig, ax = plt.subplots(figsize=(canvas_w_cm / 2.54, canvas_h_cm / 2.54), dpi=self.dpi)

            ax.set_aspect("equal")
            fill_hatch = kwargs.get("hatch")
            poly_patch = mpatches.Polygon(
                pts,
                closed=True,
                facecolor=self.BG_COLOR,
                edgecolor=self.FG_COLOR,
                linewidth=self.PRIMARY_LW,
                hatch=fill_hatch,
                joinstyle="miter",
                zorder=3,
            )
            ax.add_patch(poly_patch)

            # Marcas de ángulo recto (cuadradito interior)
            poly_mpl = MplPath(pts + [pts[0]])
            for vi in ra_indices:
                vx, vy = pts[vi]
                px, py = pts[(vi - 1) % n]
                nx_p, ny_p = pts[(vi + 1) % n]
                u1x, u1y = px - vx, py - vy
                u2x, u2y = nx_p - vx, ny_p - vy
                l1 = math.hypot(u1x, u1y) or 1.0
                l2 = math.hypot(u2x, u2y) or 1.0
                s_loc = min(sq_sz, 0.28 * l1, 0.28 * l2)
                u1x, u1y = u1x / l1, u1y / l1
                u2x, u2y = u2x / l2, u2y / l2
                test_pt = (vx + 0.5 * s_loc * (u1x + u2x), vy + 0.5 * s_loc * (u1y + u2y))
                if not poly_mpl.contains_point(test_pt):
                    u1x, u1y = -u1x, -u1y
                    u2x, u2y = -u2x, -u2y
                sq_pts = [
                    (vx + s_loc * u1x, vy + s_loc * u1y),
                    (vx + s_loc * (u1x + u2x), vy + s_loc * (u1y + u2y)),
                    (vx + s_loc * u2x, vy + s_loc * u2y),
                ]
                ax.plot(
                    [p[0] for p in sq_pts],
                    [p[1] for p in sq_pts],
                    color=self.FG_COLOR,
                    linewidth=1.1,
                    zorder=4,
                )

            # Marcas de lados congruentes (`|`, `||`, `|||`)
            for ei, count in ticks_map.items():
                x1, y1 = pts[ei]
                x2, y2 = pts[(ei + 1) % n]
                dx, dy = x2 - x1, y2 - y1
                el = math.hypot(dx, dy) or 1.0
                tx, ty = dx / el, dy / el
                nx_o, ny_o = _outward_normal(ei)
                mx, my = 0.5 * (x1 + x2), 0.5 * (y1 + y2)
                spacing = min(tick_half * 0.85, el * 0.08)
                for k in range(count):
                    shift = (k - 0.5 * (count - 1)) * spacing
                    cx_t = mx + shift * tx
                    cy_t = my + shift * ty
                    ax.plot(
                        [cx_t - tick_half * nx_o, cx_t + tick_half * nx_o],
                        [cy_t - tick_half * ny_o, cy_t + tick_half * ny_o],
                        color=self.FG_COLOR,
                        linewidth=1.35,
                        zorder=5,
                    )

            # Cotas técnicas exteriores paralelas a cada lado
            for ei, lbl_txt in edge_label_map.items():
                x1, y1 = pts[ei]
                x2, y2 = pts[(ei + 1) % n]
                nx_o, ny_o = _outward_normal(ei)

                # Líneas auxiliares de cota punteadas
                for px_e, py_e in ((x1, y1), (x2, y2)):
                    ax.plot(
                        [px_e + 0.14 * dim_off * nx_o, px_e + 1.18 * dim_off * nx_o],
                        [py_e + 0.14 * dim_off * ny_o, py_e + 1.18 * dim_off * ny_o],
                        color=self.AUX_COLOR,
                        linewidth=self.AUX_LW,
                        linestyle="--",
                        zorder=2,
                    )

                qx1, qy1 = x1 + dim_off * nx_o, y1 + dim_off * ny_o
                qx2, qy2 = x2 + dim_off * nx_o, y2 + dim_off * ny_o
                ax.annotate(
                    "",
                    xy=(qx2, qy2),
                    xytext=(qx1, qy1),
                    arrowprops=dict(
                        arrowstyle="<->,head_length=0.45,head_width=0.25",
                        color=self.FG_COLOR,
                        lw=1.05,
                        shrinkA=0,
                        shrinkB=0,
                    ),
                    zorder=4,
                )

                tx_m = 0.5 * (qx1 + qx2) + txt_off * nx_o
                ty_m = 0.5 * (qy1 + qy2) + txt_off * ny_o
                ax.text(
                    tx_m,
                    ty_m,
                    lbl_txt,
                    ha="center",
                    va="center",
                    fontsize=10.0,
                    fontweight="bold",
                    bbox=dict(boxstyle="round,pad=0.12", facecolor="#FFFFFF", edgecolor="none"),
                    zorder=6,
                )

            # Etiquetas opcionales de vértices hacia afuera
            for vi, v_lbl in enumerate(v_names):
                if not v_lbl:
                    continue
                n_prev = _outward_normal((vi - 1) % n)
                n_curr = _outward_normal(vi)
                bx_n = n_prev[0] + n_curr[0]
                by_n = n_prev[1] + n_curr[1]
                bl = math.hypot(bx_n, by_n) or 1.0
                bx_n, by_n = bx_n / bl, by_n / bl
                v_off = 0.55 * dim_off
                ax.text(
                    pts[vi][0] + v_off * bx_n,
                    pts[vi][1] + v_off * by_n,
                    v_lbl,
                    ha="center",
                    va="center",
                    fontsize=10.5,
                    fontweight="bold",
                    zorder=6,
                )

            cx_mid = 0.5 * (xmin + xmax)
            cy_mid = 0.5 * (ymin + ymax)
            if exact_scale_cm:
                ax.set_xlim(cx_mid - canvas_w_cm / 2.0, cx_mid + canvas_w_cm / 2.0)
                ax.set_ylim(cy_mid - canvas_h_cm / 2.0, cy_mid + canvas_h_cm / 2.0)
            else:
                ax.set_xlim(xmin - margin * 1.15, xmax + margin * 1.15)
                ax.set_ylim(ymin - margin * 1.15, ymax + margin * 1.15)
            ax.axis("off")
            return self._save_and_close(fig, out_path, exact_scale_cm=exact_scale_cm)

    # ------------------------------------------------------------------
    # 6. Ángulos, Tareas con Escuadras a Escala 1:1 y Juego de Escuadras (`draw_angle_or_lines`)
    # ------------------------------------------------------------------
    def draw_angle_or_lines(
        self,
        mode: str,
        params: dict = None,
        exact_scale_cm: bool = True,
        width_cm: float = 14.0,
        height_cm: float = 6.5,
        out_path: str = "fig_geometria.png",
        **kwargs,
    ) -> str:
        """
        Construcciones geométricas técnicas:
        - `mode="angle"`: rayos con vértice etiquetado y arco opcional (sin revelar la medida salvo que se indique `arc_label`).
        - `mode="parallel_task"`: recta de referencia `r` y punto `P` a escala física real 1:1 listos para trazar con escuadras.
        - `mode="set_squares"`: ilustración técnica de la escuadra (45°–45°–90°) y el cartabón (30°–60°–90°).
        """
        cfg = dict(params or {})
        cfg.update(kwargs)
        mode_clean = str(mode or "angle").strip().lower()
        w_cm = max(4.0, float(width_cm))
        h_cm = max(3.0, float(height_cm))

        with plt.rc_context(self._rc_params()):
            if exact_scale_cm:
                fig = plt.figure(figsize=(w_cm / 2.54, h_cm / 2.54), dpi=self.dpi, facecolor=self.BG_COLOR)
                ax = fig.add_axes([0.0, 0.0, 1.0, 1.0])
            else:
                fig, ax = plt.subplots(figsize=(w_cm / 2.54, h_cm / 2.54), dpi=self.dpi)

            ax.set_xlim(0.0, w_cm)
            ax.set_ylim(0.0, h_cm)
            ax.set_aspect("equal")
            ax.axis("off")

            if mode_clean == "angle":
                angle_deg = float(cfg.get("angle_deg", cfg.get("deg", cfg.get("angle", 55.0))))
                base_deg = float(cfg.get("base_deg", cfg.get("rotation", 0.0)))
                ray_len = float(cfg.get("ray_len_cm", min(w_cm * 0.44, h_cm * 0.74, 5.2)))
                v_lbl = str(cfg.get("vertex_label", "O"))
                r1_lbl = str(cfg.get("ray1_label", "A"))
                r2_lbl = str(cfg.get("ray2_label", "B"))
                show_arc = bool(cfg.get("show_arc", True))
                # Anti-spoiler: nunca mostrar los grados automáticamente a menos que se pase arc_label explícito
                arc_label = cfg.get("arc_label")

                t1 = math.radians(base_deg)
                t2 = math.radians(base_deg + angle_deg)
                # Posicionar el vértice de modo que ambos rayos quepan holgadamente en el lienzo
                xs_rel = [0.0, ray_len * math.cos(t1), ray_len * math.cos(t2)]
                ys_rel = [0.0, ray_len * math.sin(t1), ray_len * math.sin(t2)]
                ox = 0.5 * w_cm - 0.5 * (min(xs_rel) + max(xs_rel))
                oy = 0.5 * h_cm - 0.5 * (min(ys_rel) + max(ys_rel))

                p1 = (ox + ray_len * math.cos(t1), oy + ray_len * math.sin(t1))
                p2 = (ox + ray_len * math.cos(t2), oy + ray_len * math.sin(t2))

                for pt_end in (p1, p2):
                    ax.annotate(
                        "",
                        xy=pt_end,
                        xytext=(ox, oy),
                        arrowprops=dict(
                            arrowstyle="-|>,head_length=0.6,head_width=0.32",
                            color=self.FG_COLOR,
                            lw=self.PRIMARY_LW,
                            shrinkA=0,
                            shrinkB=0,
                        ),
                        zorder=4,
                    )

                ax.scatter([ox], [oy], s=36, color=self.FG_COLOR, zorder=5)

                if show_arc:
                    if abs(angle_deg - 90.0) < 1e-6 and cfg.get("right_angle_box", False):
                        s_box = min(0.45, ray_len * 0.16)
                        u1 = (math.cos(t1), math.sin(t1))
                        u2 = (math.cos(t2), math.sin(t2))
                        sq = [
                            (ox + s_box * u1[0], oy + s_box * u1[1]),
                            (ox + s_box * (u1[0] + u2[0]), oy + s_box * (u1[1] + u2[1])),
                            (ox + s_box * u2[0], oy + s_box * u2[1]),
                        ]
                        ax.plot([p[0] for p in sq], [p[1] for p in sq], color=self.FG_COLOR, lw=1.1, zorder=3)
                    else:
                        r_arc = min(1.05, ray_len * 0.28)
                        ax.add_patch(
                            mpatches.Arc(
                                (ox, oy),
                                2 * r_arc,
                                2 * r_arc,
                                angle=0.0,
                                theta1=base_deg,
                                theta2=base_deg + angle_deg,
                                color=self.AUX_COLOR,
                                linewidth=1.15,
                                zorder=3,
                            )
                        )
                        if arc_label:
                            tm = math.radians(base_deg + 0.5 * angle_deg)
                            ax.text(
                                ox + (r_arc + 0.42) * math.cos(tm),
                                oy + (r_arc + 0.42) * math.sin(tm),
                                self._fmt_iso(arc_label),
                                ha="center",
                                va="center",
                                fontsize=10.2,
                                fontweight="bold",
                            )

                # Etiquetas de vértice y puntos sobre rayos sin pisar trazos
                bis = math.radians(base_deg + 0.5 * angle_deg + 180.0)
                if v_lbl:
                    ax.text(
                        ox + 0.42 * math.cos(bis),
                        oy + 0.42 * math.sin(bis),
                        v_lbl,
                        ha="center",
                        va="center",
                        fontsize=11.0,
                        fontweight="bold",
                    )
                if r1_lbl:
                    n1 = (math.sin(t1), -math.cos(t1))
                    q1 = (ox + 0.82 * ray_len * math.cos(t1), oy + 0.82 * ray_len * math.sin(t1))
                    ax.scatter([q1[0]], [q1[1]], s=22, color=self.FG_COLOR, zorder=5)
                    ax.text(q1[0] + 0.38 * n1[0], q1[1] + 0.38 * n1[1], r1_lbl, ha="center", va="center", fontsize=10.5, fontweight="bold")
                if r2_lbl:
                    n2 = (-math.sin(t2), math.cos(t2))
                    q2 = (ox + 0.82 * ray_len * math.cos(t2), oy + 0.82 * ray_len * math.sin(t2))
                    ax.scatter([q2[0]], [q2[1]], s=22, color=self.FG_COLOR, zorder=5)
                    ax.text(q2[0] + 0.38 * n2[0], q2[1] + 0.38 * n2[1], r2_lbl, ha="center", va="center", fontsize=10.5, fontweight="bold")

            elif mode_clean == "parallel_task":
                line_lbl = str(cfg.get("line_label", "r"))
                pt_lbl = str(cfg.get("point_label", "P"))
                tilt_deg = float(cfg.get("angle_deg", cfg.get("slope_deg", 0.0)))
                dist_cm = float(cfg.get("distance_cm", cfg.get("dist_cm", 2.5)))
                line_len = float(cfg.get("line_len_cm", w_cm - 2.4))

                rad = math.radians(tilt_deg)
                ux, uy = math.cos(rad), math.sin(rad)
                nx_p, ny_p = -uy, ux

                # Centrar el conjunto (recta r + punto P) verticalmente en el espacio de trazado
                cx_line = 0.5 * w_cm - 0.25 * dist_cm * nx_p
                cy_line = 0.5 * h_cm - 0.5 * dist_cm * ny_p

                a_pt = (cx_line - 0.5 * line_len * ux, cy_line - 0.5 * line_len * uy)
                b_pt = (cx_line + 0.5 * line_len * ux, cy_line + 0.5 * line_len * uy)

                ax.annotate(
                    "",
                    xy=b_pt,
                    xytext=a_pt,
                    arrowprops=dict(
                        arrowstyle="<|-|>,head_length=0.58,head_width=0.30",
                        color=self.FG_COLOR,
                        lw=self.PRIMARY_LW,
                        shrinkA=0,
                        shrinkB=0,
                    ),
                    zorder=4,
                )
                if line_lbl:
                    ax.text(
                        b_pt[0] + 0.35 * ux,
                        b_pt[1] + 0.35 * uy,
                        line_lbl,
                        ha="left",
                        va="center",
                        fontsize=11.5,
                        fontstyle="italic",
                        fontweight="bold",
                    )

                px = cx_line + float(cfg.get("point_offset_along_cm", 0.4)) * ux + dist_cm * nx_p
                py = cy_line + float(cfg.get("point_offset_along_cm", 0.4)) * uy + dist_cm * ny_p
                if pt_lbl:
                    ax.scatter([px], [py], s=34, color=self.FG_COLOR, zorder=5)
                    ax.text(
                        px + 0.28 * nx_p + 0.18 * ux,
                        py + 0.28 * ny_p + 0.18 * uy,
                        pt_lbl,
                        ha="left",
                        va="center",
                        fontsize=11.0,
                        fontweight="bold",
                    )

                for extra in (cfg.get("extra_points") or []):
                    if len(extra) >= 3:
                        ex, ey, el = float(extra[0]), float(extra[1]), str(extra[2])
                        ax.scatter([ex], [ey], s=32, color=self.FG_COLOR, zorder=5)
                        ax.text(ex + 0.22, ey + 0.22, el, fontsize=10.5, fontweight="bold")

            elif mode_clean == "set_squares":
                show_angles = bool(cfg.get("show_angles", False))
                labels = cfg.get("labels", ("Instrumento A", "Instrumento B"))

                def _draw_set_square(x0_sq: float, y0_sq: float, leg_x: float, leg_y: float, title_txt: str, acute_x: str, acute_y: str):
                    outer = [(x0_sq, y0_sq), (x0_sq + leg_x, y0_sq), (x0_sq, y0_sq + leg_y)]
                    ax.add_patch(
                        mpatches.Polygon(
                            outer,
                            closed=True,
                            facecolor=self.BG_COLOR,
                            edgecolor=self.FG_COLOR,
                            linewidth=self.PRIMARY_LW,
                            joinstyle="miter",
                            zorder=3,
                        )
                    )
                    # Hueco triangular interior proporcional (incentro/offset)
                    hyp = math.hypot(leg_x, leg_y)
                    band = min(leg_x, leg_y) * 0.22
                    ix0 = x0_sq + band
                    iy0 = y0_sq + band
                    # Recta paralela a la hipotenusa desplazada `band` hacia adentro:
                    # (x - x0)/leg_x + (y - y0)/leg_y = 1 - band * hyp / (leg_x * leg_y)
                    rhs = 1.0 - (band * (leg_x + leg_y + hyp)) / (leg_x * leg_y)
                    if rhs > 0.18:
                        in_x = x0_sq + leg_x * (rhs - band / leg_y)
                        in_y = y0_sq + leg_y * (rhs - band / leg_x)
                        if in_x > ix0 + 0.2 and in_y > iy0 + 0.2:
                            ax.add_patch(
                                mpatches.Polygon(
                                    [(ix0, iy0), (in_x, iy0), (ix0, in_y)],
                                    closed=True,
                                    facecolor=self.BG_COLOR,
                                    edgecolor=self.FG_COLOR,
                                    linewidth=1.15,
                                    zorder=4,
                                )
                            )

                    # Marcas milimetradas sobre el cateto inferior
                    n_ticks = int(leg_x * 4)
                    for ti in range(1, n_ticks):
                        tx = x0_sq + ti * 0.25
                        th = 0.20 if (ti % 4 == 0) else (0.13 if ti % 2 == 0 else 0.08)
                        if tx < x0_sq + leg_x - 0.25:
                            ax.plot([tx, tx], [y0_sq, y0_sq + th], color=self.AUX_COLOR, linewidth=0.75, zorder=4)

                    # Símbolo de ángulo recto (90°)
                    s_ra = 0.34
                    ax.plot(
                        [x0_sq + s_ra, x0_sq + s_ra, x0_sq],
                        [y0_sq, y0_sq + s_ra, y0_sq + s_ra],
                        color=self.FG_COLOR,
                        linewidth=1.05,
                        zorder=5,
                    )

                    if show_angles:
                        ax.text(x0_sq + 0.52, y0_sq + 0.45, "90°", fontsize=8.8, fontweight="bold")
                        ax.text(x0_sq + leg_x - 0.95, y0_sq + 0.28, acute_x, fontsize=8.8, fontweight="bold")
                        ax.text(x0_sq + 0.24, y0_sq + leg_y - 0.78, acute_y, fontsize=8.8, fontweight="bold")

                    if title_txt:
                        ax.text(
                            x0_sq + 0.45 * leg_x,
                            y0_sq - 0.48,
                            str(title_txt),
                            ha="center",
                            va="top",
                            fontsize=10.2,
                            fontweight="bold",
                        )

                y_base = 1.05
                max_h = h_cm - 1.55
                # Escuadra (45°-45°-90°)
                leg_iso = min(max_h * 0.88, (w_cm * 0.40))
                # Cartabón (30°-60°-90°): catetos en razón sqrt(3) : 1
                leg_cart_y = min(max_h * 0.92, leg_iso * 0.95)
                leg_cart_x = min(w_cm * 0.46, leg_cart_y * math.sqrt(3.0))
                leg_cart_y = leg_cart_x / math.sqrt(3.0)

                total_span = leg_iso + 1.4 + leg_cart_x
                x_start = max(0.6, 0.5 * (w_cm - total_span))
                lbl_a = labels[0] if (labels and len(labels) >= 1) else ""
                lbl_b = labels[1] if (labels and len(labels) >= 2) else ""

                _draw_set_square(x_start, y_base, leg_iso, leg_iso, lbl_a, "45°", "45°")
                _draw_set_square(x_start + leg_iso + 1.4, y_base, leg_cart_x, leg_cart_y, lbl_b, "30°", "60°")

            else:
                raise ValueError(f"Modo no soportado en `draw_angle_or_lines`: {mode!r}. Use 'angle', 'parallel_task' o 'set_squares'.")

            return self._save_and_close(fig, out_path, exact_scale_cm=exact_scale_cm)

    # ------------------------------------------------------------------
    # 7. Fichas Numéricas con Sombra Sutil B&N (`draw_digit_cards`)
    # ------------------------------------------------------------------
    def draw_digit_cards(
        self,
        digits: list,
        out_path: str = "fig_fichas.png",
        width_cm: float = 12.0,
        **kwargs,
    ) -> str:
        """
        Fichas numéricas limpias con sombra desplazada en B&N y tipografía grande
        para ejercicios de valor posicional, paridad y combinatoria.
        """
        if not digits:
            raise ValueError("`digits` debe contener al menos una ficha.")

        items = [self._fmt_iso(d) for d in digits]
        n = len(items)
        card_w = 1.15
        card_h = 1.38
        gap = 0.36
        total_w = n * card_w + (n - 1) * gap
        height_cm = float(kwargs.get("height_cm") or max(2.2, min(3.4, width_cm * ((card_h + 0.45) / max(total_w + 0.6, 3.5)))))
        font_sz = max(14.0, min(22.0, 23.0 - 0.85 * max(0, n - 5)))

        with plt.rc_context(self._rc_params()):
            fig, ax = plt.subplots(figsize=(width_cm / 2.54, height_cm / 2.54), dpi=self.dpi)
            ax.set_aspect("equal")

            for i, tok in enumerate(items):
                x0 = i * (card_w + gap)
                y0 = 0.0
                # Sombra sutil desplazada con trama fina B&N (fotocopiado nítido sin manchas)
                shadow = mpatches.FancyBboxPatch(
                    (x0 + 0.09, y0 - 0.09),
                    card_w,
                    card_h,
                    boxstyle="round,pad=0.02,rounding_size=0.18",
                    facecolor=self.BG_COLOR,
                    edgecolor=self.FG_COLOR,
                    linewidth=1.0,
                    hatch="///",
                    zorder=2,
                )
                ax.add_patch(shadow)

                card = mpatches.FancyBboxPatch(
                    (x0, y0),
                    card_w,
                    card_h,
                    boxstyle="round,pad=0.02,rounding_size=0.18",
                    facecolor=self.BG_COLOR,
                    edgecolor=self.FG_COLOR,
                    linewidth=self.PRIMARY_LW,
                    zorder=4,
                )
                ax.add_patch(card)

                ax.text(
                    x0 + 0.5 * card_w,
                    y0 + 0.5 * card_h,
                    tok,
                    ha="center",
                    va="center",
                    fontsize=font_sz,
                    fontweight="bold",
                    color=self.FG_COLOR,
                    zorder=5,
                )

            ax.set_xlim(-0.25, total_w + 0.32)
            ax.set_ylim(-0.28, card_h + 0.22)
            ax.axis("off")
            return self._save_and_close(fig, out_path, exact_scale_cm=False)

    # ------------------------------------------------------------------
    # 8. Gráfico de Barras Editorial B&N (`draw_frequency_chart`)
    # ------------------------------------------------------------------
    def draw_frequency_chart(
        self,
        categories: list,
        values: list,
        title: str = "",
        ylabel: str = "",
        out_path: str = "fig_grafico.png",
        width_cm: float = 13.0,
        **kwargs,
    ) -> str:
        """
        Gráfico de barras editorial en blanco y negro con tramas diferenciadas (`///`, `...`, `xxx`),
        rejilla horizontal tenue y etiquetas directas opcionales.
        """
        if not categories or not values or len(categories) != len(values):
            raise ValueError("`categories` y `values` deben ser listas no vacías de igual longitud.")

        cats = [str(c) for c in categories]
        vals = [float(v) if v is not None else 0.0 for v in values]
        height_cm = float(kwargs.get("height_cm") or 7.6)
        show_values = bool(kwargs.get("show_values", True))
        hide_value_indices = set(kwargs.get("hide_value_indices") or [])
        xlabel = str(kwargs.get("xlabel", ""))
        y_step = kwargs.get("y_step")

        with plt.rc_context(self._rc_params()):
            fig, ax = plt.subplots(figsize=(width_cm / 2.54, height_cm / 2.54), dpi=self.dpi)

            xs = np.arange(len(cats))
            bar_width = min(0.62, max(0.35, 3.2 / max(len(cats), 3)))
            max_v = max(vals) if vals else 1.0
            y_top = max_v * (1.18 if show_values else 1.10) if max_v > 0 else 10.0

            ax.yaxis.grid(True, linestyle="--", linewidth=0.75, color=self.AUX_COLOR, alpha=0.65, zorder=0)
            ax.set_axisbelow(True)

            for i, (x_pos, val) in enumerate(zip(xs, vals)):
                hatch_pat = self.HATCH_CYCLE[i % len(self.HATCH_CYCLE)]
                ax.bar(
                    x_pos,
                    val,
                    width=bar_width,
                    facecolor=self.BG_COLOR,
                    edgecolor=self.FG_COLOR,
                    linewidth=1.6,
                    hatch=hatch_pat,
                    zorder=3,
                )
                if show_values and i not in hide_value_indices:
                    ax.text(
                        x_pos,
                        val + 0.025 * y_top,
                        self._fmt_iso(val),
                        ha="center",
                        va="bottom",
                        fontsize=9.8,
                        fontweight="bold",
                        bbox=dict(boxstyle="round,pad=0.10", facecolor="#FFFFFF", edgecolor="none"),
                        zorder=5,
                    )

            ax.set_xticks(xs)
            rot = 18 if any(len(c) > 11 for c in cats) and len(cats) >= 4 else 0
            ax.set_xticklabels(cats, fontsize=9.8, rotation=rot, ha="right" if rot else "center")

            if y_step and float(y_step) > 0:
                st_y = float(y_step)
                ticks_y = np.arange(0.0, y_top + 0.5 * st_y, st_y)
                ax.set_yticks(ticks_y)
                ax.set_ylim(0.0, max(y_top, ticks_y[-1]))
            else:
                ax.set_ylim(0.0, y_top)

            ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: self._fmt_iso(v)))
            ax.tick_params(axis="y", labelsize=9.5)

            if title:
                ax.set_title(title, fontsize=11.2, fontweight="bold", pad=10)
            if ylabel:
                ax.set_ylabel(ylabel, fontsize=10.0, fontweight="bold")
            if xlabel:
                ax.set_xlabel(xlabel, fontsize=10.0, fontweight="bold")

            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            ax.spines["left"].set_linewidth(1.4)
            ax.spines["bottom"].set_linewidth(1.4)

            fig.tight_layout(pad=0.6)
            return self._save_and_close(fig, out_path, exact_scale_cm=False)
