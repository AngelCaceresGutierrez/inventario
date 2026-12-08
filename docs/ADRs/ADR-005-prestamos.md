# ADR-005 — Préstamos como tabla propia, globales y por día de Chile

- **Estado**: Aceptada
- **Fecha de decisión**: 2026-12-08

## Contexto

En la feria se presta mercadería o dinero y hoy se anota en papel. Se necesita registrar una nota de texto libre ("Juan 5000 polera"), verla como aviso mientras esté pendiente y marcarla pagada. Los días con préstamos sin pagar deben verse en rojo en el calendario de Historial y Gráficos. El esquema vive en Neon con SQL manual (ADR-001) y las ventas guardan instantes UTC en `TIMESTAMP` sin zona.

## Decisión

- Tabla `prestamos` (`docs/SQL/2026-12-08-prestamos.sql`), modelo `Prestamo` `managed=False`.
- **Globales**: `pr_puesto` se guarda solo como dato; ningún endpoint filtra por puesto.
- **Texto libre** 1–200 caracteres tras recortar extremos; no se interpreta persona ni monto.
- **Día del préstamo** (`pr_dia`, `DATE`) = día de Chile (`America/Santiago`) del instante de registro, calculado por el servidor desde `fecha_registro` del teléfono (ISO 8601 con offset; mismo helper `_fecha_registro` que las ventas). Se persiste para filtrar e indexar por día sin convertir zonas en SQL.
- `pr_fecha_registro` y `pr_pagado_en` se guardan como instantes UTC (aware en Django → `TIMESTAMP` UTC), igual que `ven_fecha_registro`/`vl_fecha_registro`.
- **Pago idempotente**: `UPDATE ... WHERE pr_pagado_en IS NULL`; un préstamo ya pagado conserva su fecha. Ids inexistentes se ignoran; 404 solo si ninguno existe.
- Sin editar, borrar ni deshacer pago.
- Índice parcial `(pr_dia) WHERE pr_pagado_en IS NULL`: las consultas solo leen pendientes y la tabla de pagados crece sin costo para ellas.

Endpoints (`/api/`): `POST crear_prestamo/` → 201; `GET prestamos_pendientes/?desde&hasta` (inclusivo, máx. 62 días); `POST pagar_prestamos/` `{ids}` (1–50) → `{pagados, ya_pagados}`.

## Consecuencias

**Positivas**

- Consulta del calendario (≤ 62 días) en una sola query sobre un índice pequeño.
- El "día" no depende del reloj del servidor ni del cambio de horario: zoneinfo lo resuelve una vez al guardar.

**Negativas**

- `pr_dia` es un dato derivado: si cambiara la definición de "día del negocio" habría que recalcularlo.
- Sin autorización por usuario (igual que el resto de la API, ADR-003): cualquier cliente puede crear o pagar.
- Sin deshacer: un pago marcado por error requiere SQL manual.
- Por decisión del usuario (2026-12-08), `crear_prestamo` usa la misma ventana de `fecha_registro` que las ventas (desde 2020 hasta +7 días; fuera de ella se usa la hora del servidor). Un teléfono con el reloj desajustado dentro de esa ventana puede dejar `pr_dia` en un día futuro (invisible en el banner hasta ese día) o en un día pasado.
