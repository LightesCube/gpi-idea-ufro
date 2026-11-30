#!/usr/bin/env python3
"""Genera datos/muestra_sintetica.csv: 20 proyectos sintéticos con el formato de la planilla de carga del SRS.

Los datos son ficticios (SD-01): sirven para probar el sistema mientras no se cuente con las
planillas reales anonimizadas. Las fechas se calculan respecto del día de generación, de modo
que siempre haya hitos cumplidos, vencidos y por vencer.

    python3 scripts/generar_muestra.py [--semilla 2026] [--hoy 2026-11-16] [--salida datos/muestra_sintetica.csv]
"""
import argparse
import csv
import random
from datetime import date, timedelta
from pathlib import Path

FUENTES = [("ANID", "FONDECYT"), ("ANID", "FONDEF"), ("CORFO", "CORFO"), ("Interno", "DIUFRO"), ("Otra", "GORE")]
TEMAS = ["Monitoreo de calidad de agua", "Trazabilidad agroalimentaria", "Sensores para invernaderos",
         "Valorización de residuos lácteos", "Modelo predictivo de demanda hídrica", "Plataforma de telemedicina rural",
         "Biofertilizante de residuos forestales", "Eficiencia energética en secado de madera",
         "Detección temprana de plagas", "Gemelo digital de riego", "Envases compostables", "Robótica para cosecha de berries",
         "Analítica de datos para turismo", "Materiales de construcción con ceniza volcánica", "Red de estaciones meteorológicas",
         "Alimentos funcionales de avellana", "Tratamiento de riles con microalgas", "Capacitación digital para pymes",
         "Catastro de humedales urbanos", "Hidrógeno verde a pequeña escala"]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--semilla", type=int, default=2026)
    ap.add_argument("--salida", default=str(Path(__file__).resolve().parents[1] / "datos" / "muestra_sintetica.csv"))
    ap.add_argument("--hoy", help="fecha de referencia AAAA-MM-DD (por defecto, hoy); fijarla permite regenerar la misma muestra")
    a = ap.parse_args()
    hoy = date.fromisoformat(a.hoy) if a.hoy else date.today()
    rnd, rnd2, filas = random.Random(a.semilla), random.Random(a.semilla + 1), []
    demo = [-12, -4, 1, 3, 5, 10, 15]
    for i, tema in enumerate(TEMAS, start=1):
        fuente, prefijo = FUENTES[i % len(FUENTES)]
        codigo = f"{prefijo}-{i:04d}"
        inicio = hoy - timedelta(days=rnd.randint(120, 700))
        termino = inicio + timedelta(days=rnd.choice([365, 540, 730]))
        responsable, ejecutor = f"INV-{rnd.randint(1, 12):02d}", f"EJE-{rnd.randint(1, 4):02d}"
        base = [codigo, f"[SINTÉTICO] {tema}", fuente, responsable, ejecutor, inicio.isoformat(), termino.isoformat()]
        hitos = []
        f = inicio + timedelta(days=180)
        while f < termino - timedelta(days=60):              # informes de avance semestrales
            hitos.append(("Informe de avance", f, responsable))
            f += timedelta(days=180)
        hitos.append(("Boleta de garantía", inicio + timedelta(days=330), ejecutor))   # vencimiento de la boleta
        if (termino - inicio).days > 400:
            hitos.append(("Boleta de garantía", inicio + timedelta(days=695), ejecutor))
        hitos.append(("Informe final", termino, responsable))
        # Hitos de demostración: garantizan que la muestra tenga siempre vencidos y un hito en cada escalón de aviso.
        if termino > hoy + timedelta(days=60) and demo:
            hitos.append(("Informe de avance", hoy + timedelta(days=demo.pop(0)), responsable))
        # Estado, presupuesto adjudicado y saldo disponible (ficticios). Usan un generador aparte para no
        # alterar los hitos de versiones anteriores de la muestra. El saldo baja con el avance del proyecto.
        avance = min(1.0, max(0.0, (hoy - inicio).days / (termino - inicio).days))
        presupuesto = rnd2.choice([45, 60, 80, 120, 150, 200, 260]) * 1_000_000
        saldo = round(presupuesto * max(0.0, 1 - avance * rnd2.uniform(0.8, 1.05)) / 100_000) * 100_000
        cerrado = hoy > termino + timedelta(days=45)        # ya se entregó el informe final
        estado = ("Cierre" if cerrado else "Adjudicado" if avance < 0.2 else
                  "Firma de convenio y resolución" if avance < 0.27 else "En proceso")
        extra = [estado, presupuesto, 0 if cerrado else saldo]
        for tipo, fecha, quien in sorted(hitos, key=lambda h: h[1]):
            atraso = (hoy - fecha).days
            # los hitos pasados están cumplidos, salvo algunos recientes que quedan vencidos a propósito
            cumplido = atraso > 20 or (atraso > 0 and rnd.random() < 0.3)
            cumplido = cumplido or (cerrado and atraso > 0)
            filas.append(base + [tipo, fecha.isoformat(), quien, "Cumplido" if cumplido else "Pendiente",
                                 (fecha - timedelta(days=rnd.randint(0, 5))).isoformat() if cumplido else ""] + extra)
    salida = Path(a.salida)
    salida.parent.mkdir(parents=True, exist_ok=True)
    with salida.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["codigo_proyecto", "nombre_proyecto", "fuente", "responsable", "ejecutor", "fecha_inicio", "fecha_termino",
                    "tipo_hito", "fecha_hito", "responsable_hito", "estado", "fecha_cumplimiento",
                    "estado_proyecto", "presupuesto_adjudicado", "saldo_disponible"])
        w.writerows(filas)
    print(f"{salida}: {len(TEMAS)} proyectos, {len(filas)} hitos")

if __name__ == "__main__":
    main()
