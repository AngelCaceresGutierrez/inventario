-- ============================================================
-- 2026-12-08 — Préstamos: notas de texto libre pendientes de pago
-- Globales (pr_puesto es solo dato). pr_dia = día de Chile del registro,
-- lo calcula el backend. Fechas TIMESTAMP sin zona en UTC, como ventas.
-- ORDEN: aplicar ANTES de desplegar el backend con el modelo Prestamo.
-- Idempotente y transaccional: se puede ejecutar más de una vez.
-- Esquema gestionado con SQL manual fuera de Django (ADR-001, ADR-005).
-- ============================================================

BEGIN;

CREATE TABLE IF NOT EXISTS prestamos (
    pr_id              SERIAL PRIMARY KEY,
    pr_texto           VARCHAR(200) NOT NULL,
    pr_dia             DATE         NOT NULL,
    pr_fecha_registro  TIMESTAMP    NOT NULL DEFAULT (now() AT TIME ZONE 'UTC'),
    pr_puesto          INTEGER      NOT NULL,
    pr_pagado_en       TIMESTAMP    NULL,
    CONSTRAINT chk_prestamos_texto_no_vacio CHECK (length(btrim(pr_texto)) > 0)
);

-- prestamos_pendientes filtra por día solo entre los no pagados: índice parcial.
CREATE INDEX IF NOT EXISTS idx_prestamos_pendientes_dia
    ON prestamos (pr_dia) WHERE pr_pagado_en IS NULL;

COMMIT;

-- ============================================================
-- ROLLBACK (manual). Antes, retirar el backend que usa la tabla:
-- borrarla elimina de forma definitiva los préstamos registrados.
-- ============================================================
-- BEGIN;
-- DROP TABLE IF EXISTS prestamos;
-- COMMIT;
