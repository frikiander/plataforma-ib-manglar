"""
Módulo auxiliar oficial del Colegio Integral El Manglar (`manglar_docx_helper.py`).
Se copia automáticamente al directorio temporal aislado (`tempfile`) antes de ejecutar
el código generado por Claude (`anthropic/claude-sonnet-5.5`), garantizando que todo
documento `.docx` tenga exactamente la tipografía Arial, el membrete institucional,
el logo en escala de grises, las cuadrículas milimetradas de 5 mm x 5 mm, las tablas
sombreadas (#D9D9D9), la paginación continua sin saltos en blanco y el Anexo Docente
(Solucionario IB + Matriz de Competencias e Indicadores con Frecuencia).
"""

import os
import re
import zipfile
from xml.sax.saxutils import escape

GRID_WIDTH_EMU = 6118860  # 17.0 cm exactos (34 columnas de 5 mm)
GRID_HEIGHTS_BY_ROWS = {
    4: ("grid4.png", 719455),    # 2.0 cm (4 filas)
    5: ("grid5.png", 899160),    # 2.5 cm (5 filas)
    6: ("grid6.png", 1078865),   # 3.0 cm (6 filas)
    7: ("grid7.png", 1259840),   # 3.5 cm (7 filas)
}


class ManglarExamBuilder:
    """
    Constructor declarativo de alta precisión para pruebas mensuales formato IB
    del Colegio Integral El Manglar. Genera un archivo `.docx` 100 % compatible
    con Microsoft Word y WPS Writer sin depender de configuraciones externas.
    """

    def __init__(
        self,
        grado: str = "Quinto Grado",
        lapso: str = "I Lapso",
        nivel: str = "AC+",
        titulo: str = "II MENSUAL",
        nota_instruccion: str = "Los miles se separan con un espacio (12 456) y los decimales con una coma (193,93). Necesitas lápiz y regla.",
    ):
        self.grado = grado
        self.lapso = lapso
        self.nivel = nivel
        self.titulo = titulo
        self.nota_instruccion = nota_instruccion
        self.body_parts = []
        self.custom_media = {}  # rId -> (target_in_word, local_path)
        self._next_rid = 20
        self._doc_pr_id = 1
        self._header_added = False

    def _register_media(self, image_path: str) -> str:
        abs_path = os.path.abspath(image_path)
        for rid, (_, existing_path) in self.custom_media.items():
            if existing_path == abs_path:
                return rid
        rid = f"rId{self._next_rid}"
        self._next_rid += 1
        ext = os.path.splitext(abs_path)[1].lower() or ".png"
        self.custom_media[rid] = (f"media/fig_{rid}{ext}", abs_path)
        return rid

    def _inline_drawing(self, r_id: str, cx: int, cy: int, name: str = "Picture") -> str:
        uid = self._doc_pr_id
        self._doc_pr_id += 1
        return f"""<w:r>
      <w:rPr><w:noProof/></w:rPr>
      <w:drawing>
        <wp:inline distT="0" distB="0" distL="0" distR="0">
          <wp:extent cx="{cx}" cy="{cy}"/>
          <wp:effectExtent l="0" t="0" r="0" b="0"/>
          <wp:docPr id="{uid}" name="{name}_{uid}"/>
          <wp:cNvGraphicFramePr>
            <a:graphicFrameLocks xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" noChangeAspect="1"/>
          </wp:cNvGraphicFramePr>
          <a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
            <a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">
              <pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">
                <pic:nvPicPr>
                  <pic:cNvPr id="{uid}" name="{name}_{uid}"/>
                  <pic:cNvPicPr/>
                </pic:nvPicPr>
                <pic:blipFill>
                  <a:blip r:embed="{r_id}"/>
                  <a:stretch><a:fillRect/></a:stretch>
                </pic:blipFill>
                <pic:spPr>
                  <a:xfrm>
                    <a:off x="0" y="0"/>
                    <a:ext cx="{cx}" cy="{cy}"/>
                  </a:xfrm>
                  <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
                </pic:spPr>
              </pic:pic>
            </a:graphicData>
          </a:graphic>
        </wp:inline>
      </w:drawing>
    </w:r>"""

    # ------------------------------------------------------------------
    # Limpieza defensiva de LaTeX: jamás debe aparecer código LaTeX crudo
    # en la hoja del alumno aunque el modelo lo cuele por error.
    # ------------------------------------------------------------------
    _LATEX_SYMBOLS = {
        "times": "×", "div": "÷", "cdot": "·", "circ": "°", "pi": "π",
        "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥", "neq": "≠", "ne": "≠",
        "approx": "≈", "pm": "±", "left": "", "right": "", "quad": " ", "qquad": "  ",
    }

    @staticmethod
    def _sanitize_latex(text) -> str:
        s = str(text)

        # 1) $...$ -> contenido (solo si parece matemática; así no se rompen montos como "$12 000 ... $10 000")
        def _unwrap(m):
            inner = m.group(1)
            return inner if re.search(r"[\\^_{}]", inner) else m.group(0)

        s = re.sub(r"\$([^$\n]{1,120})\$", _unwrap, s)
        s = re.sub(r"\\\(|\\\)|\\\[|\\\]", "", s)

        # 2) \frac{a}{b} -> a/b (iterativo para fracciones anidadas)
        def _frac(m):
            num, den = m.group(1).strip(), m.group(2).strip()
            if re.search(r"[+\-−×÷\s]", num):
                num = f"({num})"
            if re.search(r"[+\-−×÷\s]", den):
                den = f"({den})"
            return f"{num}/{den}"

        frac_re = re.compile(r"\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}")
        for _ in range(6):
            new_s = frac_re.sub(_frac, s)
            if new_s == s:
                break
            s = new_s

        # 3) \text{..} y \sqrt{..}
        s = re.sub(r"\\(?:text|mathrm|mathbf|textbf)\{([^{}]*)\}", r"\1", s)
        s = re.sub(r"\\sqrt\{([^{}]*)\}", r"√(\1)", s)

        # 4) Símbolos: \times -> ×, \div -> ÷, \circ -> °, etc.
        def _sym(m):
            return ManglarExamBuilder._LATEX_SYMBOLS.get(m.group(1), m.group(0))

        s = re.sub(r"\\([A-Za-z]+)(?![A-Za-z])", _sym, s)
        s = s.replace("\\%", "%").replace("\\,", " ").replace("\\;", " ").replace("\\!", "").replace("\\ ", " ")
        return s

    @staticmethod
    def _run(text: str, bold: bool = False, italic: bool = False, sz: int = 21, no_proof: bool = True,
             sup: bool = False, sub: bool = False) -> str:
        rpr = ['<w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:cs="Arial"/>']
        if bold:
            rpr.append("<w:b/><w:bCs/>")
        if italic:
            rpr.append("<w:i/><w:iCs/>")
        if no_proof:
            rpr.append("<w:noProof/>")
        rpr.append(f'<w:sz w:val="{sz}"/><w:szCs w:val="{sz}"/>')
        if sup:
            rpr.append('<w:vertAlign w:val="superscript"/>')
        elif sub:
            rpr.append('<w:vertAlign w:val="subscript"/>')
        clean = ManglarExamBuilder._sanitize_latex(text)
        escaped = escape(clean)
        space_attr = ' xml:space="preserve"' if (clean.startswith(" ") or clean.endswith(" ") or "  " in clean) else ""
        return f'<w:r><w:rPr>{"".join(rpr)}</w:rPr><w:t{space_attr}>{escaped}</w:t></w:r>'

    # Negrita **x**, cursiva *x*, superíndice ^2 / ^{...}, subíndice _{...}
    _TOKEN_RE = re.compile(
        r"(\*\*.+?\*\*"
        r"|\*(?![\s*])[^*\n]+?(?<!\s)\*"
        r"|\^\{[^{}]*\}"
        r"|\^[+\-−]?(?:\d+|[A-Za-z])"
        r"|_\{[^{}]*\})"
    )

    def _emit_runs(self, text: str, sz: int, bold: bool = False, italic: bool = False) -> list:
        runs = []
        for tok in self._TOKEN_RE.split(text):
            if not tok:
                continue
            if tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
                runs.extend(self._emit_runs(tok[2:-2], sz, bold=True, italic=italic))
            elif tok.startswith("*") and tok.endswith("*") and len(tok) > 2 and not tok.startswith("**"):
                runs.extend(self._emit_runs(tok[1:-1], sz, bold=bold, italic=True))
            elif tok.startswith("^"):
                inner = tok[2:-1] if tok.startswith("^{") else tok[1:]
                runs.append(self._run(inner, bold=bold, italic=italic, sz=sz, sup=True))
            elif tok.startswith("_{") and tok.endswith("}"):
                runs.append(self._run(tok[2:-1], bold=bold, italic=italic, sz=sz, sub=True))
            else:
                runs.append(self._run(tok, bold=bold, italic=italic, sz=sz))
        return runs

    def _parse_runs(self, text: str, sz: int = 21) -> list:
        clean = self._sanitize_latex(str(text))
        runs = self._emit_runs(clean, sz)
        return runs if runs else [self._run("", sz=sz)]

    @staticmethod
    def _p(
        runs_list,
        align: str = "left",
        before: int = 0,
        after: int = 50,
        line: int = 245,
        indent_left: int = 0,
        keep_next: bool = False,
        keep_lines: bool = True,
        page_break_before: bool = False,
    ) -> str:
        ppr = []
        if page_break_before:
            ppr.append("<w:pageBreakBefore/>")
        if keep_next:
            ppr.append("<w:keepNext/>")
        if keep_lines:
            ppr.append("<w:keepLines/>")
        ppr.append(f'<w:spacing w:before="{before}" w:after="{after}" w:line="{line}" w:lineRule="auto"/>')
        if indent_left:
            ppr.append(f'<w:ind w:left="{indent_left}"/>')
        if align != "left":
            ppr.append(f'<w:jc w:val="{align}"/>')
        content = "".join(runs_list) if isinstance(runs_list, list) else runs_list
        return f'<w:p><w:pPr>{"".join(ppr)}</w:pPr>{content}</w:p>'

    def _build_institutional_header(self, subtitle_text: str, main_title: str, show_student_box: bool = True) -> str:
        # Logo a color completo sin recortes (2.15 cm x 2.15 cm = 774000 x 774000 EMUs)
        logo_xml = self._inline_drawing("rId10", 774000, 774000, "LogoManglar")

        if not show_student_box:
            header_docente_tbl = f"""<w:tbl>
      <w:tblPr>
        <w:tblW w:w="10200" w:type="dxa"/>
        <w:tblBorders>
          <w:top w:val="none" w:sz="0" w:space="0" w:color="auto"/>
          <w:left w:val="none" w:sz="0" w:space="0" w:color="auto"/>
          <w:bottom w:val="none" w:sz="0" w:space="0" w:color="auto"/>
          <w:right w:val="none" w:sz="0" w:space="0" w:color="auto"/>
          <w:insideH w:val="none" w:sz="0" w:space="0" w:color="auto"/>
          <w:insideV w:val="none" w:sz="0" w:space="0" w:color="auto"/>
        </w:tblBorders>
      </w:tblPr>
      <w:tblGrid>
        <w:gridCol w:w="1450"/>
        <w:gridCol w:w="8750"/>
      </w:tblGrid>
      <w:tr>
        <w:trPr><w:cantSplit/></w:trPr>
        <w:tc>
          <w:tcPr><w:tcW w:w="1450" w:type="dxa"/><w:vAlign w:val="center"/></w:tcPr>
          {self._p([logo_xml], align="left", before=0, after=0, line=240)}
        </w:tc>
        <w:tc>
          <w:tcPr><w:tcW w:w="8750" w:type="dxa"/><w:vAlign w:val="center"/></w:tcPr>
          {self._p([self._run(main_title, bold=True, sz=24)], align="center", before=10, after=15, line=230)}
          {self._p([self._run(subtitle_text, sz=20)], align="center", before=0, after=10, line=215)}
        </w:tc>
      </w:tr>
    </w:tbl>"""
            return "\n".join([
                self._p([], before=0, after=0, line=200, page_break_before=True),
                header_docente_tbl,
                self._p([], before=0, after=40, line=100),
            ])

        # Encabezado del estudiante idéntico a la imagen oficial:
        # Izquierda: Logo completo bien ubicado | Derecha (alineado abajo): Nombre y Apellido: _______ Fecha: ____
        # Debajo centrado en negrita: Título (ej. Guía de Matemática Nro.11)
        top_row_tbl = f"""<w:tbl>
      <w:tblPr>
        <w:tblW w:w="10200" w:type="dxa"/>
        <w:tblBorders>
          <w:top w:val="none" w:sz="0" w:space="0" w:color="auto"/>
          <w:left w:val="none" w:sz="0" w:space="0" w:color="auto"/>
          <w:bottom w:val="none" w:sz="0" w:space="0" w:color="auto"/>
          <w:right w:val="none" w:sz="0" w:space="0" w:color="auto"/>
          <w:insideH w:val="none" w:sz="0" w:space="0" w:color="auto"/>
          <w:insideV w:val="none" w:sz="0" w:space="0" w:color="auto"/>
        </w:tblBorders>
        <w:tblCellMar>
          <w:top w:w="0" w:type="dxa"/><w:left w:w="0" w:type="dxa"/>
          <w:bottom w:w="0" w:type="dxa"/><w:right w:w="0" w:type="dxa"/>
        </w:tblCellMar>
      </w:tblPr>
      <w:tblGrid>
        <w:gridCol w:w="1380"/>
        <w:gridCol w:w="8820"/>
      </w:tblGrid>
      <w:tr>
        <w:trPr><w:cantSplit/></w:trPr>
        <w:tc>
          <w:tcPr><w:tcW w:w="1380" w:type="dxa"/><w:vAlign w:val="center"/></w:tcPr>
          {self._p([logo_xml], align="left", before=0, after=0, line=240)}
        </w:tc>
        <w:tc>
          <w:tcPr><w:tcW w:w="8820" w:type="dxa"/><w:vAlign w:val="bottom"/></w:tcPr>
          {self._p([
              self._run("Nombre y Apellido: _________________________________ Fecha: _________________", bold=False, sz=22)
          ], align="left", before=0, after=140, line=240)}
        </w:tc>
      </w:tr>
    </w:tbl>"""

        title_p = self._p(
            [self._run(main_title, bold=True, sz=24)],
            align="center",
            before=60,
            after=100,
            line=240,
            keep_next=True,
        )

        instr_tbl = f"""<w:tbl>
      <w:tblPr>
        <w:tblW w:w="10200" w:type="dxa"/>
        <w:jc w:val="center"/>
        <w:tblBorders>
          <w:top w:val="single" w:sz="6" w:space="0" w:color="000000"/>
          <w:left w:val="single" w:sz="6" w:space="0" w:color="000000"/>
          <w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/>
          <w:right w:val="single" w:sz="6" w:space="0" w:color="000000"/>
        </w:tblBorders>
        <w:tblCellMar>
          <w:top w:w="65" w:type="dxa"/><w:left w:w="140" w:type="dxa"/>
          <w:bottom w:w="65" w:type="dxa"/><w:right w:w="140" w:type="dxa"/>
        </w:tblCellMar>
      </w:tblPr>
      <w:tblGrid><w:gridCol w:w="10200"/></w:tblGrid>
      <w:tr>
        <w:trPr><w:cantSplit/></w:trPr>
        <w:tc>
          <w:tcPr><w:tcW w:w="10200" w:type="dxa"/></w:tcPr>
          {self._p([self._run("Instrucciones generales", bold=True, sz=19)], before=0, after=30, line=225)}
          {self._p([self._run("• Lee con atención cada enunciado antes de responder.", sz=19)], before=0, after=20, line=225, indent_left=140)}
          {self._p([self._run("• Resuelve en el espacio cuadriculado de cada ejercicio. Escribe todo tu procedimiento: también se evalúa cómo llegaste a la respuesta.", sz=19)], before=0, after=20, line=225, indent_left=140)}
          {self._p([self._run("• Cuando se te pida ", sz=19), self._run("justificar, mostrar o explicar", bold=True, sz=19), self._run(", escribe con tus palabras por qué tu respuesta es correcta.", sz=19)], before=0, after=20, line=225, indent_left=140)}
          {self._p([self._run("• " + self.nota_instruccion, sz=19)], before=0, after=0, line=225, indent_left=140)}
        </w:tc>
      </w:tr>
    </w:tbl>"""

        return "\n".join([
            top_row_tbl,
            title_p,
            instr_tbl,
            self._p([], before=0, after=50, line=80),
        ])

    def _ensure_header(self):
        if not self._header_added:
            subtitle = f"Matemáticas · {self.grado} · {self.lapso}"
            self.body_parts.append(self._build_institutional_header(subtitle, self.titulo, show_student_box=True))
            self._header_added = True

    def add_exercise_intro(self, number, text: str = "", bullets=None, **kwargs):
        self._ensure_header()
        num_str = str(number).rstrip(".)")
        self.body_parts.append(
            self._p([self._run(f"{num_str}. ", bold=True, sz=21)] + self._parse_runs(text, sz=21), before=25, after=35, keep_next=True)
        )
        if isinstance(bullets, str):
            bullets = [bullets]
        if isinstance(bullets, (list, tuple)):
            for b in bullets:
                self.body_parts.append(
                    self._p(self._parse_runs(f"• {b}", sz=20), indent_left=280, before=0, after=18, keep_next=True)
                )

    def add_write_lines(self, lines=1, label: str = ""):
        self._ensure_header()
        blank_line = "______________________________________________________________________________________"
        if isinstance(lines, int):
            count = max(1, min(10, lines))
            for i in range(count):
                prefix = f"**{label.strip()}** " if (i == 0 and label) else ""
                line_str = "______________________________________________________________________" if prefix else blank_line
                self.body_parts.append(self._p(self._parse_runs(prefix + line_str, sz=20), before=0, after=45))
        elif isinstance(lines, str):
            self.body_parts.append(self._p(self._parse_runs(lines, sz=20), before=0, after=45))
        elif isinstance(lines, (list, tuple)):
            for wl in lines:
                if isinstance(wl, int):
                    self.add_write_lines(lines=wl)
                else:
                    self.body_parts.append(self._p(self._parse_runs(str(wl), sz=20), before=0, after=45))

    def add_subpart(self, letter: str, text: str = "", grid_rows: int = 5, write_lines=None, **kwargs):
        self._ensure_header()
        clean_letter = str(letter).strip().rstrip(").") + ") "
        self.body_parts.append(
            self._p([self._run(clean_letter, bold=True, sz=21)] + self._parse_runs(text, sz=21), before=15, after=30, keep_next=True)
        )
        if "bullets" in kwargs and kwargs["bullets"]:
            b_list = [kwargs["bullets"]] if isinstance(kwargs["bullets"], str) else kwargs["bullets"]
            if isinstance(b_list, (list, tuple)):
                for b_item in b_list:
                    self.body_parts.append(
                        self._p(self._parse_runs(f"• {b_item}", sz=20), indent_left=280, before=0, after=18, keep_next=True)
                    )
        if "figure" in kwargs and kwargs["figure"]:
            self.add_figure(kwargs["figure"])
        if grid_rows and int(grid_rows) > 0:
            self.add_grid(rows=int(grid_rows))
        extra_lines = write_lines if write_lines is not None else kwargs.get("lines")
        if extra_lines:
            if extra_lines is True:
                self.add_write_lines(1)
            else:
                self.add_write_lines(extra_lines)

    def add_paragraph(self, text: str = "", bold: bool = False, align: str = "left", indent_left: int = 0, **kwargs):
        self._ensure_header()
        if bold and not text.startswith("**"):
            text = f"**{text}**"
        self.body_parts.append(self._p(self._parse_runs(text, sz=20), align=align, indent_left=indent_left, before=10, after=35))

    # Alias defensivos por si el modelo invoca nombres alternativos de métodos
    add_exercise = add_exercise_intro
    add_question = add_exercise_intro
    add_part = add_subpart
    add_item = add_subpart
    add_text = add_paragraph

    def add_grid(self, rows: int = 5):
        self._ensure_header()
        rows_clamped = max(4, min(7, int(rows)))
        rid_map = {4: "rId11", 5: "rId12", 6: "rId13", 7: "rId14"}
        r_id = rid_map[rows_clamped]
        _, cy = GRID_HEIGHTS_BY_ROWS[rows_clamped]
        self.body_parts.append(
            self._p([self._inline_drawing(r_id, GRID_WIDTH_EMU, cy, "Grid")], align="center", before=15, after=75, line=240)
        )

    def add_figure(
        self,
        image_path: str,
        width_cm: float = 11.5,
        height_cm: float = None,
        max_height_cm: float = 9.0,
        not_to_scale: bool = False,
        caption: str = None,
        exact_scale: bool = False,
        **kwargs,
    ):
        self._ensure_header()
        if not image_path:
            return
        abs_path = os.path.abspath(str(image_path))
        if not os.path.exists(abs_path):
            return

        w_px, h_px = None, None
        try:
            from PIL import Image

            with Image.open(abs_path) as im:
                w_px, h_px = im.size
        except Exception:
            w_px, h_px = None, None

        if exact_scale and w_px and h_px:
            # Escala física real 1:1 a 300 DPI (1 cm matemático = 1 cm impreso en papel Carta)
            w_cm = (float(w_px) / 300.0) * 2.54
            h_cm = (float(h_px) / 300.0) * 2.54
        else:
            w_cm = float(width_cm) if width_cm else 11.5
            if w_cm > 17.0:
                scale_w = 17.0 / w_cm
                w_cm = 17.0
                if height_cm is not None:
                    height_cm = float(height_cm) * scale_w
            if height_cm is None:
                if w_px and h_px:
                    h_cm = w_cm * (float(h_px) / float(w_px))
                else:
                    h_cm = w_cm * 0.32
            else:
                h_cm = float(height_cm)

            if max_height_cm and h_cm > float(max_height_cm):
                scale_h = float(max_height_cm) / h_cm
                w_cm *= scale_h
                h_cm = float(max_height_cm)

        r_id = self._register_media(abs_path)
        cx = int(round(w_cm * 360000))
        cy = int(round(h_cm * 360000))
        has_footer = bool(not_to_scale or caption)

        self.body_parts.append(
            self._p(
                [self._inline_drawing(r_id, cx, cy, "Figura")],
                align="center",
                before=10,
                after=10 if has_footer else 40,
                keep_next=True,
            )
        )

        if not_to_scale:
            self.body_parts.append(
                self._p(
                    [self._run("Diagrama no dibujado a escala.", italic=True, sz=17)],
                    align="center",
                    before=0,
                    after=10 if caption else 35,
                    line=210,
                    keep_next=False,
                )
            )

        if caption:
            self.body_parts.append(
                self._p(
                    self._parse_runs(str(caption), sz=18),
                    align="center",
                    before=0,
                    after=35,
                    line=220,
                    keep_next=False,
                )
            )

    add_image = add_figure

    def add_figures_row(
        self,
        images: list,
        max_height_cm: float = 6.5,
        not_to_scale: bool = False,
        **kwargs,
    ):
        """
        Inserta 2 o 3 figuras lado a lado en una tabla OpenXML sin bordes (`10200 dxa`
        repartidos equitativamente), aceptando rutas `"fig.png"` o tuplas `("fig.png", "Pie")`.
        """
        self._ensure_header()
        if not images:
            return

        valid_items = []
        for item in images:
            img_p, cap = None, None
            if isinstance(item, dict):
                img_p = item.get("path") or item.get("image")
                cap = item.get("caption")
            elif isinstance(item, (list, tuple)):
                if len(item) >= 1:
                    img_p = item[0]
                if len(item) >= 2 and item[1]:
                    cap = str(item[1])
            else:
                img_p = item

            if img_p:
                abs_p = os.path.abspath(str(img_p))
                if os.path.exists(abs_p):
                    valid_items.append((abs_p, cap))

        if not valid_items:
            return

        n = len(valid_items)
        total_dxa = 10200
        base_col = total_dxa // n
        col_widths = [base_col] * n
        col_widths[-1] = total_dxa - sum(col_widths[:-1])
        grid_cols = "".join(f'<w:gridCol w:w="{w}"/>' for w in col_widths)
        any_caption = any(cap for _, cap in valid_items)

        img_cells = []
        cap_cells = []
        for col_w, (abs_p, cap) in zip(col_widths, valid_items):
            max_cell_w_cm = max(2.0, (col_w / 600.0) - 0.5)
            w_px, h_px = None, None
            try:
                from PIL import Image

                with Image.open(abs_p) as im:
                    w_px, h_px = im.size
            except Exception:
                w_px, h_px = None, None

            if w_px and h_px:
                nat_w_cm = (float(w_px) / 300.0) * 2.54
                w_cm = min(max_cell_w_cm, max(3.0, nat_w_cm))
                h_cm = w_cm * (float(h_px) / float(w_px))
            else:
                w_cm = max_cell_w_cm
                h_cm = w_cm * 0.6

            if max_height_cm and h_cm > float(max_height_cm):
                scale_h = float(max_height_cm) / h_cm
                w_cm *= scale_h
                h_cm = float(max_height_cm)

            r_id = self._register_media(abs_p)
            cx = int(round(w_cm * 360000))
            cy = int(round(h_cm * 360000))

            img_p_xml = self._p(
                [self._inline_drawing(r_id, cx, cy, "FiguraFila")],
                align="center",
                before=6,
                after=6,
                keep_next=bool(any_caption or not_to_scale),
            )
            img_cells.append(
                f"""<w:tc>
              <w:tcPr><w:tcW w:w="{col_w}" w:type="dxa"/><w:vAlign w:val="center"/></w:tcPr>
              {img_p_xml}
            </w:tc>"""
            )

            if any_caption:
                cap_p_xml = self._p(
                    self._parse_runs(cap or "", sz=18),
                    align="center",
                    before=2,
                    after=8,
                    line=215,
                    keep_next=bool(not_to_scale),
                )
                cap_cells.append(
                    f"""<w:tc>
                  <w:tcPr><w:tcW w:w="{col_w}" w:type="dxa"/><w:vAlign w:val="top"/></w:tcPr>
                  {cap_p_xml}
                </w:tc>"""
                )

        rows_xml = [f"<w:tr><w:trPr><w:cantSplit/></w:trPr>{''.join(img_cells)}</w:tr>"]
        if any_caption:
            rows_xml.append(f"<w:tr><w:trPr><w:cantSplit/></w:trPr>{''.join(cap_cells)}</w:tr>")

        tbl_xml = f"""<w:tbl>
      <w:tblPr>
        <w:tblW w:w="{total_dxa}" w:type="dxa"/>
        <w:jc w:val="center"/>
        <w:tblBorders>
          <w:top w:val="none" w:sz="0" w:space="0" w:color="auto"/>
          <w:left w:val="none" w:sz="0" w:space="0" w:color="auto"/>
          <w:bottom w:val="none" w:sz="0" w:space="0" w:color="auto"/>
          <w:right w:val="none" w:sz="0" w:space="0" w:color="auto"/>
          <w:insideH w:val="none" w:sz="0" w:space="0" w:color="auto"/>
          <w:insideV w:val="none" w:sz="0" w:space="0" w:color="auto"/>
        </w:tblBorders>
        <w:tblCellMar>
          <w:top w:w="30" w:type="dxa"/><w:left w:w="60" w:type="dxa"/>
          <w:bottom w:w="30" w:type="dxa"/><w:right w:w="60" w:type="dxa"/>
        </w:tblCellMar>
      </w:tblPr>
      <w:tblGrid>{grid_cols}</w:tblGrid>
      {''.join(rows_xml)}
    </w:tbl>"""
        self.body_parts.append(tbl_xml)

        if not_to_scale:
            self.body_parts.append(
                self._p(
                    [self._run("Diagrama no dibujado a escala.", italic=True, sz=17)],
                    align="center",
                    before=4,
                    after=35,
                    line=210,
                    keep_next=False,
                )
            )
        else:
            self.body_parts.append(self._p([], before=0, after=30, line=80))

    def add_table(self, headers: list, rows: list, col_widths: list = None, font_sz: int = 19, alignments: list = None, keep_with_next: bool = False, **kwargs):
        self._ensure_header()
        if not headers:
            return
        headers = [str(h) for h in headers]
        n_cols = len(headers)
        if not col_widths or len(col_widths) != n_cols:
            base_w = 10200 // n_cols
            col_widths = [base_w] * n_cols
            col_widths[-1] = 10200 - sum(col_widths[:-1])
        total_w = sum(col_widths)
        grid_cols = "".join(f'<w:gridCol w:w="{w}"/>' for w in col_widths)
        hdr_cells = []
        for w, h_text in zip(col_widths, headers):
            lines = str(h_text).split("\n")
            p_xmls = [
                self._p([self._run(line, bold=True, sz=font_sz)], align="center", before=12, after=12, line=215, keep_next=True)
                for line in lines
            ]
            hdr_cells.append(f"""<w:tc>
              <w:tcPr><w:tcW w:w="{w}" w:type="dxa"/><w:shd w:val="clear" w:color="auto" w:fill="D9D9D9"/><w:vAlign w:val="center"/></w:tcPr>
              {''.join(p_xmls)}
            </w:tc>""")
        tr_list = [f"<w:tr><w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>{''.join(hdr_cells)}</w:tr>"]

        norm_rows = []
        for r in (rows or []):
            if isinstance(r, dict):
                r = list(r.values())
            elif not isinstance(r, (list, tuple)):
                r = [str(r)]
            else:
                r = list(r)
            if len(r) < n_cols:
                r = r + [""] * (n_cols - len(r))
            elif len(r) > n_cols:
                r = r[:n_cols]
            norm_rows.append(r)

        for r_idx, row in enumerate(norm_rows):
            cells = []
            is_last = r_idx == len(norm_rows) - 1
            rk = keep_with_next if is_last else False
            for idx, (w, cell_val) in enumerate(zip(col_widths, row)):
                align = alignments[idx] if alignments and idx < len(alignments) else "center"
                lines = str(cell_val).split("\n")
                p_xmls = [
                    self._p(self._parse_runs(line, sz=font_sz), align=align, before=15, after=15, line=220, keep_next=rk)
                    for line in lines
                ]
                cells.append(f"""<w:tc>
                  <w:tcPr><w:tcW w:w="{w}" w:type="dxa"/><w:vAlign w:val="center"/></w:tcPr>
                  {''.join(p_xmls)}
                </w:tc>""")
            tr_list.append(f"<w:tr><w:trPr><w:cantSplit/></w:trPr>{''.join(cells)}</w:tr>")

        tbl_xml = f"""<w:tbl>
      <w:tblPr>
        <w:tblW w:w="{total_w}" w:type="dxa"/>
        <w:jc w:val="center"/>
        <w:tblBorders>
          <w:top w:val="single" w:sz="6" w:space="0" w:color="000000"/>
          <w:left w:val="single" w:sz="6" w:space="0" w:color="000000"/>
          <w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/>
          <w:right w:val="single" w:sz="6" w:space="0" w:color="000000"/>
          <w:insideH w:val="single" w:sz="6" w:space="0" w:color="000000"/>
          <w:insideV w:val="single" w:sz="6" w:space="0" w:color="000000"/>
        </w:tblBorders>
        <w:tblCellMar>
          <w:top w:w="40" w:type="dxa"/><w:left w:w="80" w:type="dxa"/>
          <w:bottom w:w="40" w:type="dxa"/><w:right w:w="80" w:type="dxa"/>
        </w:tblCellMar>
      </w:tblPr>
      <w:tblGrid>{grid_cols}</w:tblGrid>
      {''.join(tr_list)}
    </w:tbl>"""
        self.body_parts.append(tbl_xml)
        self.body_parts.append(self._p([], before=0, after=40, line=80))

    def _section_banner(self, title_text: str, fill: str = "D9D9D9") -> str:
        return f"""<w:tbl>
      <w:tblPr>
        <w:tblW w:w="10200" w:type="dxa"/>
        <w:jc w:val="center"/>
        <w:tblBorders>
          <w:top w:val="single" w:sz="6" w:space="0" w:color="000000"/>
          <w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/>
          <w:left w:val="single" w:sz="6" w:space="0" w:color="000000"/>
          <w:right w:val="single" w:sz="6" w:space="0" w:color="000000"/>
        </w:tblBorders>
        <w:tblCellMar>
          <w:top w:w="50" w:type="dxa"/><w:left w:w="120" w:type="dxa"/>
          <w:bottom w:w="50" w:type="dxa"/><w:right w:w="120" w:type="dxa"/>
        </w:tblCellMar>
      </w:tblPr>
      <w:tblGrid><w:gridCol w:w="10200"/></w:tblGrid>
      <w:tr>
        <w:trPr><w:cantSplit/></w:trPr>
        <w:tc>
          <w:tcPr><w:tcW w:w="10200" w:type="dxa"/><w:shd w:val="clear" w:color="auto" w:fill="{fill}"/></w:tcPr>
          {self._p([self._run(title_text, bold=True, sz=19)], align="left", before=0, after=0, line=230, keep_next=True)}
        </w:tc>
      </w:tr>
    </w:tbl>"""

    def add_teacher_annex(
        self,
        estructura_rows: list,
        matriz_rows: list,
        solucionario_aa_rows: list,
        solucionario_ai_rows: list,
    ):
        subtitle = f"Matemáticas · {self.grado} · {self.lapso} · Uso Exclusivo del Docente"
        self.body_parts.append(
            self._build_institutional_header(subtitle, "SOLUCIONARIO Y MATRIZ DE EVALUACIÓN IB", show_student_box=False)
        )

        # 1. Estructura IB
        self.body_parts.append(self._section_banner("1. ESTRUCTURA DE LA PRUEBA SEGÚN ENFOQUES DEL BACHILLERATO INTERNACIONAL (IB)"))
        self.body_parts.append(self._p([], before=0, after=25, line=80))
        self.add_table(
            ["Sección IB", "Enfoque Pedagógico IB", "Ejercicios", "Incisos Evaluados", "Puntaje Sugerido"],
            estructura_rows,
            col_widths=[1800, 3200, 1800, 1700, 1700],
            font_sz=18,
            alignments=["center", "left", "center", "center", "center"],
        )

        # 2. Matriz Curricular y Frecuencia
        self.body_parts.append(self._section_banner(f"2. MATRIZ DE COMPETENCIAS E INDICADORES ({self.grado.upper()}) Y FRECUENCIA DE MEDICIÓN"))
        self.body_parts.append(self._p([], before=0, after=25, line=80))
        self.add_table(
            ["Categoría", f"Competencia Oficial ({self.grado})", "Indicadores de Logro Evaluados", "Ítems donde se mide", "Frecuencia"],
            matriz_rows,
            col_widths=[1400, 3100, 3100, 1500, 1100],
            font_sz=17,
            alignments=["center", "left", "left", "center", "center"],
        )

        # 3. Solucionario Detallado
        self.body_parts.append(self._section_banner("3. SOLUCIONARIO DETALLADO Y ESQUEMA DE CALIFICACIÓN (MARKSCHEME IB)"))
        self.body_parts.append(self._p([], before=0, after=25, line=80))

        if solucionario_aa_rows:
            self.body_parts.append(self._section_banner("SECCIÓN A · Enfoque Analysis and Approaches (AA)", fill="EFEFEF"))
            self.body_parts.append(self._p([], before=0, after=15, line=60))
            self.add_table(
                ["Ítem", "Término IB", "Respuesta Modelo y Procedimiento Esperado", "Puntaje / Criterio"],
                solucionario_aa_rows,
                col_widths=[900, 1500, 5800, 2000],
                font_sz=17,
                alignments=["center", "center", "left", "center"],
            )

        if solucionario_ai_rows:
            self.body_parts.append(self._section_banner("SECCIÓN B · Enfoque Applications and Interpretation (AI)", fill="EFEFEF"))
            self.body_parts.append(self._p([], before=0, after=15, line=60))
            self.add_table(
                ["Ítem", "Término IB", "Respuesta Modelo y Procedimiento Esperado", "Puntaje / Criterio"],
                solucionario_ai_rows,
                col_widths=[900, 1500, 5800, 2000],
                font_sz=17,
                alignments=["center", "center", "left", "center"],
            )

    def save(self, output_path: str = "output.docx", asset_dir: str = "."):
        self._ensure_header()
        sect_pr = """<w:sectPr>
      <w:headerReference w:type="default" r:id="rId4"/>
      <w:pgSz w:w="12240" w:h="15840"/>
      <w:pgMar w:top="680" w:right="1020" w:bottom="680" w:left="1020" w:header="360" w:footer="360" w:gutter="0"/>
    </w:sectPr>"""
        body_xml = "\n".join(self.body_parts + [sect_pr])

        document_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
            xmlns:o="urn:schemas-microsoft-com:office:office"
            xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
            xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"
            xmlns:v="urn:schemas-microsoft-com:vml"
            xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
            xmlns:w10="urn:schemas-microsoft-com:office:word"
            xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
            xmlns:wne="http://schemas.microsoft.com/office/word/2006/wordml">
  <w:body>
    {body_xml}
  </w:body>
</w:document>"""

        header1_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  {self._p([self._run(self.nivel, sz=20)], align="right", before=0, after=0, line=200)}
</w:hdr>"""

        styles_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:docDefaults>
    <w:rPrDefault>
      <w:rPr>
        <w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:eastAsia="Arial" w:cs="Arial"/>
        <w:sz w:val="21"/><w:szCs w:val="21"/>
        <w:lang w:val="es-VE" w:eastAsia="en-US" w:bidi="ar-SA"/>
      </w:rPr>
    </w:rPrDefault>
    <w:pPrDefault>
      <w:pPr><w:spacing w:after="50" w:line="240" w:lineRule="auto"/></w:pPr>
    </w:pPrDefault>
  </w:docDefaults>
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal">
    <w:name w:val="Normal"/><w:qFormat/>
  </w:style>
</w:styles>"""

        settings_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:zoom w:percent="100"/><w:defaultTabStop w:val="708"/>
  <w:characterSpacingControl w:val="doNotCompress"/>
  <w:compat><w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat>
</w:settings>"""

        font_table_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:fonts xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:font w:name="Arial">
    <w:panose1 w:val="020B0604020202020204"/><w:charset w:val="00"/>
    <w:family w:val="swiss"/><w:pitch w:val="variable"/>
  </w:font>
</w:fonts>"""

        core_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
                   xmlns:dc="http://purl.org/dc/elements/1.1/">
  <dc:title>{escape(self.titulo)} - {escape(self.grado)} ({escape(self.nivel)})</dc:title>
  <dc:creator>Colegio Integral El Manglar - Plataforma IB</dc:creator>
</cp:coreProperties>"""

        content_types_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Default Extension="png" ContentType="image/png"/>
  <Default Extension="jpg" ContentType="image/jpeg"/>
  <Default Extension="jpeg" ContentType="image/jpeg"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>
  <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
  <Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>
  <Override PartName="/word/fontTable.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.fontTable+xml"/>
  <Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>"""

        root_rels_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

        base_media = {
            "rId10": ("media/logo.png", os.path.join(asset_dir, "logo.png")),
            "rId11": ("media/grid4.png", os.path.join(asset_dir, "grid4.png")),
            "rId12": ("media/grid5.png", os.path.join(asset_dir, "grid5.png")),
            "rId13": ("media/grid6.png", os.path.join(asset_dir, "grid6.png")),
            "rId14": ("media/grid7.png", os.path.join(asset_dir, "grid7.png")),
        }
        all_media = {**base_media, **self.custom_media}

        media_rels = "\n".join(
            f'  <Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="{target}"/>'
            for rid, (target, _) in all_media.items()
        )

        doc_rels_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/fontTable" Target="fontTable.xml"/>
  <Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>
{media_rels}
</Relationships>"""

        with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", content_types_xml)
            z.writestr("_rels/.rels", root_rels_xml)
            z.writestr("docProps/core.xml", core_xml)
            z.writestr("word/document.xml", document_xml)
            z.writestr("word/header1.xml", header1_xml)
            z.writestr("word/styles.xml", styles_xml)
            z.writestr("word/settings.xml", settings_xml)
            z.writestr("word/fontTable.xml", font_table_xml)
            z.writestr("word/_rels/document.xml.rels", doc_rels_xml)
            for rid, (target_rel, src_path) in all_media.items():
                if os.path.exists(src_path):
                    z.write(src_path, f"word/{target_rel}")
        return output_path
