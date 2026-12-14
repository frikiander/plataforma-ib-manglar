-- =============================================================================
-- Esquema oficial de persistencia de exámenes IB — Colegio Integral El Manglar
-- Compatible con registros heredados (solo `script_python`) y Fase 4 (`exam_spec_json`).
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS public.exam_history (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    grado TEXT NOT NULL,
    lapso TEXT NOT NULL,
    nivel TEXT NOT NULL,
    titulo TEXT NOT NULL,
    source_filename TEXT DEFAULT '',
    model_used TEXT DEFAULT '',
    auditoria_md TEXT DEFAULT '',
    script_python TEXT DEFAULT '',
    exam_spec_json JSONB NULL,
    qa_report_json JSONB NULL
);

-- Migración idempotente y retrocompatible para instalaciones previas a Fase 4
ALTER TABLE public.exam_history
    ADD COLUMN IF NOT EXISTS exam_spec_json JSONB NULL;

ALTER TABLE public.exam_history
    ADD COLUMN IF NOT EXISTS qa_report_json JSONB NULL;

CREATE INDEX IF NOT EXISTS idx_exam_history_created_at
    ON public.exam_history (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_exam_history_grado_lapso_nivel
    ON public.exam_history (grado, lapso, nivel);
