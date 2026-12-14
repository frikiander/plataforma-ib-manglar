"""
Almacén persistente de historial de exámenes IB (`history_store.py`).

Soporta:
1. Persistencia remota en Supabase (`public.exam_history` vía PostgREST) cuando
   `SUPABASE_URL` y `SUPABASE_KEY` están configuradas.
2. Respaldo local automático en SQLite (`.local_data/exam_history.sqlite3`) cuando no hay
   credenciales de Supabase o ante caídas temporales de red.
3. Compatibilidad retroactiva total con registros antiguos de fases previas que solo
   almacenaban `script_python` (sin `exam_spec_json`).
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests


DEFAULT_LOCAL_DB = Path(__file__).resolve().parent / ".local_data" / "exam_history.sqlite3"


class ExamHistoryStore:
    """Repositorio retrocompatible de exámenes generados (`script_python` + `exam_spec_json`)."""

    def __init__(
        self,
        supabase_url: str | None = None,
        supabase_key: str | None = None,
        sqlite_path: Path | str | None = None,
    ):
        self.supabase_url = (
            supabase_url
            if supabase_url is not None
            else os.getenv("SUPABASE_URL", "")
        ).strip().rstrip("/")
        self.supabase_key = (
            supabase_key
            if supabase_key is not None
            else (
                os.getenv("SUPABASE_KEY")
                or os.getenv("SUPABASE_SERVICE_ROLE_KEY")
                or os.getenv("SUPABASE_ANON_KEY")
                or ""
            )
        ).strip()
        self.sqlite_path = Path(sqlite_path) if sqlite_path is not None else DEFAULT_LOCAL_DB
        self._init_sqlite()

    @property
    def uses_supabase(self) -> bool:
        return bool(self.supabase_url and self.supabase_key)

    def _init_sqlite(self) -> None:
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.closing(sqlite3.connect(self.sqlite_path)) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS exam_history (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    grado TEXT NOT NULL,
                    lapso TEXT NOT NULL,
                    nivel TEXT NOT NULL,
                    titulo TEXT NOT NULL,
                    source_filename TEXT DEFAULT '',
                    model_used TEXT DEFAULT '',
                    auditoria_md TEXT DEFAULT '',
                    script_python TEXT DEFAULT '',
                    exam_spec_json TEXT NULL,
                    qa_report_json TEXT NULL
                )
                """
            )
            # Migración automática si la tabla local provenía de una versión anterior sin exam_spec_json
            cols = {row[1] for row in conn.execute("PRAGMA table_info(exam_history)").fetchall()}
            if "exam_spec_json" not in cols:
                conn.execute("ALTER TABLE exam_history ADD COLUMN exam_spec_json TEXT NULL")
            if "qa_report_json" not in cols:
                conn.execute("ALTER TABLE exam_history ADD COLUMN qa_report_json TEXT NULL")
            conn.commit()

    def _supabase_headers(self) -> dict[str, str]:
        return {
            "apikey": self.supabase_key,
            "Authorization": f"Bearer {self.supabase_key}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }

    @staticmethod
    def _serialize_json_field(value: Any) -> tuple[dict[str, Any] | None, str | None]:
        """Devuelve `(dict_obj, json_str)` aceptando modelos Pydantic, dicts o cadenas JSON."""
        if value is None or value == "":
            return None, None
        if hasattr(value, "model_dump"):
            d = value.model_dump(mode="json")
            return d, json.dumps(d, ensure_ascii=False)
        if isinstance(value, dict):
            return value, json.dumps(value, ensure_ascii=False)
        if isinstance(value, str):
            s = value.strip()
            if not s:
                return None, None
            try:
                parsed = json.loads(s)
                if isinstance(parsed, dict):
                    return parsed, json.dumps(parsed, ensure_ascii=False)
            except Exception:
                return None, None
        return None, None

    @staticmethod
    def _parse_json_maybe(raw: Any) -> dict[str, Any] | None:
        if raw is None or raw == "":
            return None
        if isinstance(raw, dict):
            return raw
        if isinstance(raw, str):
            try:
                parsed = json.loads(raw)
                return parsed if isinstance(parsed, dict) else None
            except Exception:
                return None
        return None

    @classmethod
    def _normalize_record(cls, row: dict[str, Any]) -> dict[str, Any]:
        spec_dict = cls._parse_json_maybe(row.get("exam_spec_json"))
        qa_dict = cls._parse_json_maybe(row.get("qa_report_json"))
        script_py = str(row.get("script_python") or "")
        return {
            "id": str(row.get("id") or ""),
            "created_at": str(row.get("created_at") or ""),
            "grado": str(row.get("grado") or ""),
            "lapso": str(row.get("lapso") or ""),
            "nivel": str(row.get("nivel") or ""),
            "titulo": str(row.get("titulo") or ""),
            "source_filename": str(row.get("source_filename") or ""),
            "model_used": str(row.get("model_used") or ""),
            "auditoria_md": str(row.get("auditoria_md") or ""),
            "script_python": script_py,
            "exam_spec_json": spec_dict,
            "exam_spec": spec_dict,
            "has_exam_spec": spec_dict is not None,
            "is_legacy_script": (spec_dict is None and bool(script_py.strip())),
            "qa_report": qa_dict,
        }

    def save_exam(
        self,
        *,
        grado: str,
        lapso: str,
        nivel: str,
        titulo: str,
        auditoria_md: str = "",
        script_python: str = "",
        exam_spec: Any = None,
        qa_report: dict[str, Any] | None = None,
        source_filename: str = "",
        model_used: str = "",
        record_id: str | None = None,
    ) -> dict[str, Any]:
        rec_id = record_id or str(uuid.uuid4())
        now_iso = datetime.now(timezone.utc).isoformat()
        spec_dict, spec_str = self._serialize_json_field(exam_spec)
        qa_dict, qa_str = self._serialize_json_field(qa_report)

        if not script_python and spec_dict:
            script_python = str(spec_dict.get("verification_python_code") or "")

        # 1. Guardar siempre en respaldo local SQLite
        with contextlib.closing(sqlite3.connect(self.sqlite_path)) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO exam_history (
                    id, created_at, grado, lapso, nivel, titulo,
                    source_filename, model_used, auditoria_md,
                    script_python, exam_spec_json, qa_report_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec_id,
                    now_iso,
                    grado,
                    lapso,
                    nivel,
                    titulo,
                    source_filename,
                    model_used,
                    auditoria_md,
                    script_python,
                    spec_str,
                    qa_str,
                ),
            )
            conn.commit()

        # 2. Sincronizar con Supabase si está configurado (sin bloquear en caso de fallo de red)
        if self.uses_supabase:
            url = f"{self.supabase_url}/rest/v1/exam_history"
            payload: dict[str, Any] = {
                "id": rec_id,
                "created_at": now_iso,
                "grado": grado,
                "lapso": lapso,
                "nivel": nivel,
                "titulo": titulo,
                "source_filename": source_filename,
                "model_used": model_used,
                "auditoria_md": auditoria_md,
                "script_python": script_python,
                "exam_spec_json": spec_dict,
                "qa_report_json": qa_dict,
            }
            try:
                resp = requests.post(url, headers=self._supabase_headers(), json=payload, timeout=15)
                if resp.status_code >= 400 and "exam_spec_json" in resp.text:
                    # Fallback retrocompatible si la columna aún no fue migrada en Supabase remoto
                    legacy_payload = {
                        k: v for k, v in payload.items() if k not in ("exam_spec_json", "qa_report_json")
                    }
                    requests.post(url, headers=self._supabase_headers(), json=legacy_payload, timeout=15)
            except Exception:
                pass

        return self._normalize_record(
            {
                "id": rec_id,
                "created_at": now_iso,
                "grado": grado,
                "lapso": lapso,
                "nivel": nivel,
                "titulo": titulo,
                "source_filename": source_filename,
                "model_used": model_used,
                "auditoria_md": auditoria_md,
                "script_python": script_python,
                "exam_spec_json": spec_dict,
                "qa_report_json": qa_dict,
            }
        )

    def list_exams(self, limit: int = 25, grado: str | None = None) -> list[dict[str, Any]]:
        if self.uses_supabase:
            try:
                params: dict[str, Any] = {
                    "select": "id,created_at,grado,lapso,nivel,titulo,source_filename,model_used,exam_spec_json,script_python",
                    "order": "created_at.desc",
                    "limit": int(limit),
                }
                if grado:
                    params["grado"] = f"eq.{grado}"
                resp = requests.get(
                    f"{self.supabase_url}/rest/v1/exam_history",
                    headers=self._supabase_headers(),
                    params=params,
                    timeout=12,
                )
                if resp.status_code == 200:
                    return [self._normalize_record(r) for r in resp.json()]
            except Exception:
                pass

        query = "SELECT * FROM exam_history"
        args: list[Any] = []
        if grado:
            query += " WHERE grado = ?"
            args.append(grado)
        query += " ORDER BY created_at DESC LIMIT ?"
        args.append(int(limit))

        with contextlib.closing(sqlite3.connect(self.sqlite_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(query, args).fetchall()
        return [self._normalize_record(dict(r)) for r in rows]

    def get_exam(self, exam_id: str) -> dict[str, Any] | None:
        if not exam_id:
            return None

        if self.uses_supabase:
            try:
                resp = requests.get(
                    f"{self.supabase_url}/rest/v1/exam_history",
                    headers=self._supabase_headers(),
                    params={"id": f"eq.{exam_id}", "select": "*", "limit": 1},
                    timeout=12,
                )
                if resp.status_code == 200:
                    items = resp.json()
                    if items:
                        return self._normalize_record(items[0])
            except Exception:
                pass

        with contextlib.closing(sqlite3.connect(self.sqlite_path)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM exam_history WHERE id = ?", (exam_id,)).fetchone()
        return self._normalize_record(dict(row)) if row else None

    def delete_exam(self, exam_id: str) -> bool:
        if not exam_id:
            return False
        if self.uses_supabase:
            try:
                requests.delete(
                    f"{self.supabase_url}/rest/v1/exam_history",
                    headers=self._supabase_headers(),
                    params={"id": f"eq.{exam_id}"},
                    timeout=12,
                )
            except Exception:
                pass
        with contextlib.closing(sqlite3.connect(self.sqlite_path)) as conn:
            cur = conn.execute("DELETE FROM exam_history WHERE id = ?", (exam_id,))
            conn.commit()
            return cur.rowcount > 0
