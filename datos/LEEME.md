# datos/

- `plantilla.csv`: formato de la planilla de carga (SRS, sección 3.1.3). Una fila por hito.
- `muestra_sintetica.csv`: 20 proyectos ficticios generados con `scripts/generar_muestra.py`.
- Las planillas reales del instituto **no se versionan**: quedan solo en el servidor institucional (OR-01). La muestra
  sintética usa identificadores ficticios para las personas (INV-07, EJE-02…).

Campos: codigo_proyecto, nombre_proyecto, fuente (ANID, CORFO, Interno, Otra), responsable, ejecutor,
fecha_inicio, fecha_termino, tipo_hito (Informe de avance, Informe final, Boleta de garantía),
fecha_hito, responsable_hito, estado (Pendiente o Cumplido), fecha_cumplimiento. Fechas en AAAA-MM-DD.

Columnas opcionales del proyecto (se repiten en cada fila del mismo proyecto):

- `estado_proyecto`: Adjudicado, Firma de convenio y resolución, En proceso o Cierre. Si falta, se asume En proceso.
  Un proyecto en Cierre deja de recibir avisos.
- `presupuesto_adjudicado`: monto adjudicado en pesos, sin decimales (acepta `120000000` o `$ 120.000.000`).
- `saldo_disponible`: saldo que informa el ejecutor, en pesos. No puede superar el presupuesto adjudicado.
  Para actualizar el saldo basta corregir la planilla y volver a ejecutar `./gpi cargar`: no se duplica nada.
