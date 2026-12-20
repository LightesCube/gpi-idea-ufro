"""Convierte la planilla «Seguimiento - Avances Proyectos» del instituto al formato de carga de GPI.

Uso:  python3 herramientas/convertir_seguimiento.py planilla.xlsx datos/seguimiento_idea.csv [--hoy AAAA-MM-DD]

Lee las hojas por año (2024, 2025, 2026, …), une los proyectos que aparecen en más de un año (mismo código o
mismo nombre corto), y genera una fila por hito con las columnas de datos/plantilla.csv. Los hitos salen de las
fechas de la planilla (cierre de postulación, notificación, inicio y término) y, en las hojas que los tienen, de
las columnas «Hito 1», «Hito 2» y «Hito 3». Junto al CSV deja un informe de las decisiones tomadas y de los datos
que conviene revisar con la coordinación. Requiere openpyxl.

La planilla y el CSV contienen datos reales del instituto: no se versionan (ver .gitignore).
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path

COLUMNAS = ["codigo_proyecto", "nombre_proyecto", "fuente", "responsable", "ejecutor", "fecha_inicio", "fecha_termino",
            "tipo_hito", "fecha_hito", "responsable_hito", "estado", "fecha_cumplimiento", "estado_proyecto",
            "presupuesto_adjudicado", "saldo_disponible", "anio", "descripcion_proyecto", "descripcion_hito", "orden_hito"]
MESES = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8, "sep": 9, "set": 9,
         "oct": 10, "nov": 11, "dic": 12}
ESTADOS = {"en ejecucion": "En proceso", "terminado": "Terminado", "en preparacion": "En preparación",
           "en diseno": "En preparación", "no adjudicado": "No adjudicado", "no postulado": "No postulado",
           "no ejecutado": "No ejecutado", "postulado": "Postulado", "adjudicado": "Adjudicado"}
ADJUDICADOS = {"En proceso", "Terminado", "Adjudicado", "Cierre"}
POSTULADOS = ADJUDICADOS | {"No adjudicado", "Postulado", "No ejecutado"}
# Proyectos que aparecen con distinto nombre corto en hojas de años distintos
ALIAS = {"viraliza eventos digevo 2025": "viraliza eventos digevo 25", "curso gestion intangibles": "curso gestion de intangibles"}
USD = 1000      # la planilla indica «considera $1000/USD»


def norm(t) -> str:
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", t)).strip()


def texto(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def fecha(v, anio_hoja: int, notas: list[str], campo: str) -> date | None:
    """Fecha de una celda. Las aproximadas («jul-24», «sep 2025», «13 al 16/01/2025», «nov») se anotan."""
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    t = texto(v)
    if not t:
        return None
    n = norm(t)
    if re.fullmatch(r"\d{4}(\.0)?", t.strip()):                     # solo el año
        notas.append(f"{campo}: «{t}» se tomó como 31-12-{t[:4]}")
        return date(int(t[:4]), 12, 31)
    m = re.search(r"(\d{1,2})\s*(?:al|a|-|y)\s*\d{1,2}\s*/\s*(\d{1,2})\s*/\s*(\d{2,4})", t)   # «13 al 16/01/2025»
    if m:
        a = int(m.group(3)); a += 2000 if a < 100 else 0
        notas.append(f"{campo}: «{t}» se tomó como el primer día del rango")
        return date(a, int(m.group(2)), int(m.group(1)))
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", t)
    if m:
        a = int(m.group(3)); a += 2000 if a < 100 else 0
        return date(a, int(m.group(2)), int(m.group(1)))
    for palabra in re.findall(r"[a-z]+", n):
        if palabra[:3] in MESES:
            mes = MESES[palabra[:3]]
            anio = re.search(r"\b(\d{4}|\d{2})\b", n)
            a = int(anio.group(1)) if anio else anio_hoja
            a += 2000 if a < 100 else 0
            dia = re.match(r"(\d{1,2})\s*-?\s*[a-z]", n)
            notas.append(f"{campo}: «{t}» se tomó como {(int(dia.group(1)) if dia else 1):02d}-{mes:02d}-{a}")
            return date(a, mes, int(dia.group(1)) if dia else 1)
    notas.append(f"{campo}: «{t}» no es una fecha reconocible; se omitió")
    return None


def monto(v, notas: list[str]) -> int | None:
    if isinstance(v, (int, float)):
        return int(v)
    t = texto(v)
    if not t:
        return None
    m = re.fullmatch(r"\s*USD\$?\s*([\d.]+)\s*", t, re.I)
    if m:
        valor = int(m.group(1).replace(".", "")) * USD
        notas.append(f"monto «{t}» convertido a $ {valor:,.0f} (USD 1 = $ {USD})".replace(",", "."))
        return valor
    limpio = re.sub(r"[\s$.]", "", t)
    if limpio.isdigit():
        return int(limpio)
    notas.append(f"monto «{t}» no es un valor único; se dejó solo en la descripción")
    return None


def fuente(*textos: str) -> str:
    t = norm(" ".join(textos))
    if re.search(r"\b(bid|oei|aecid|cna)\b", t):
        return "Otra"
    if re.search(r"\b(anid|fondecyt|fovi|plu|fondef|explora|conicyt)\b", t):
        return "ANID"
    if re.search(r"\b(corfo|viraliza|ptec|bienes publicos|startuplabs)\b", t):
        return "CORFO"
    if re.search(r"\b(ufro|diufro|ciica|vincula|iniciativas estudiantiles|asociativa|id td|vrip|investigacion areas)\b", t):
        return "Interno"
    return "Otra"


def persona(t: str) -> str:
    t = re.sub(r"^(relator(a)?(es)?|alumnas? [a-z]+)\s*:\s*", "", texto(t), flags=re.I)
    return re.split(r"\n", t)[0].strip(" ,")


def slug(t: str) -> str:
    return re.sub(r"-+", "-", norm(t).replace(" ", "-")).strip("-")[:28].strip("-").upper()


def leer(ruta: Path) -> tuple[dict[str, dict], list[str]]:
    import openpyxl
    libro = openpyxl.load_workbook(ruta, data_only=True)
    proyectos: dict[str, dict] = {}
    omitidas: list[str] = []
    hojas = sorted((h for h in libro.worksheets if re.fullmatch(r"\d{4}", h.title.strip()) and h.sheet_state == "visible"),
                   key=lambda h: int(h.title))
    for hoja in hojas:
        anio = int(hoja.title)
        enc = [norm(c.value) for c in hoja[1]]
        vistos: dict[str, int] = {}
        for i, fila in enumerate(hoja.iter_rows(min_row=2, values_only=True), start=2):
            f = {enc[k]: fila[k] for k in range(min(len(enc), len(fila))) if enc[k]}
            if not any(texto(v) for v in f.values()):
                continue
            corto = texto(f.get("nombre corto"))
            if not corto:
                omitidas.append(f"Hoja {anio}, fila {i}: sin nombre corto; no es un proyecto "
                                f"({' · '.join(texto(v)[:40] for v in fila if texto(v))[:120]})")
                continue
            codigo = texto(f.get("codigo proyecto"))
            clave_nombre = ALIAS.get(norm(corto), norm(corto))
            vistos[clave_nombre] = vistos.get(clave_nombre, 0) + 1
            if vistos[clave_nombre] > 1:                     # mismo nombre corto dos veces en la hoja: son distintos
                clave_nombre += f" {norm(f.get('nombre completo proyecto'))[:30]}"
            existente = next((k for k, p in proyectos.items()
                              if (codigo and codigo in p["codigos"]) or k == clave_nombre), None)
            p = proyectos.setdefault(existente or clave_nombre, {"codigos": set(), "filas": []})
            if codigo:
                p["codigos"].add(codigo)
            p["filas"].append((anio, i, f))
    return proyectos, omitidas


def convertir(proyectos: dict[str, dict], hoy: date) -> tuple[list[dict], list[str]]:
    salida: list[dict] = []
    informe: list[str] = []
    usados: set[str] = set()
    for clave, p in proyectos.items():
        filas = p["filas"]
        anios = sorted({a for a, _, _ in filas})
        ult = filas[-1][2]                                   # la hoja más reciente manda; las anteriores completan
        notas: list[str] = []

        def dato(*campos):
            for _, _, f in reversed(filas):
                for c in campos:
                    if texto(f.get(c)):
                        return f.get(c)
            return None

        corto = texto(dato("nombre corto"))
        completo = texto(dato("nombre completo proyecto"))
        nombre = f"{corto}: {completo}" if completo and norm(completo) != norm(corto) else corto
        codigo = sorted(p["codigos"], key=len)[0] if p["codigos"] else f"IDEA-{anios[0]}-{slug(corto)}"
        codigo = re.sub(r"^Folio\s*(N°\s*)?", "", codigo).strip()
        while codigo in usados:
            codigo += "-B"
        usados.add(codigo)
        estado_txt = norm(dato("estado", "avance"))
        estado = ESTADOS.get(estado_txt)
        if not estado:
            estado = "En preparación"
            notas.append(f"estado «{texto(dato('estado', 'avance')) or 'vacío'}» no reconocido; se dejó «En preparación»")
        instrumento = texto(dato("instrumento institucion", "instrumento"))
        tipo = texto(dato("tipo de proyecto"))
        fte = fuente(instrumento, tipo, codigo, corto)
        responsable = persona(dato("director proyecto"))
        ejecutor = persona(dato("coordinador ideaufro"))
        a0 = anios[-1]
        cierre = fecha(dato("cierre postulacion"), a0, notas, "cierre de postulación")
        notif = fecha(dato("notificacion"), a0, notas, "notificación")
        duracion = texto(dato("duracion meses", "duracion"))
        m = re.match(r"(\d+)", duracion)
        # Inicio y término se toman juntos de una misma hoja: la más reciente cuyo período calza con la duración.
        periodos = []
        for a_h, _, f in reversed(filas):
            if texto(f.get("mes inicio")) or texto(f.get("mes fin")) or texto(f.get("mes termino")):
                n_h: list[str] = []
                periodos.append((fecha(f.get("mes inicio"), a_h, n_h, "inicio"),
                                 fecha(f.get("mes fin") or f.get("mes termino"), a_h, n_h, "término"), n_h, a_h))
        inicio = termino = None
        if periodos:
            elegido = periodos[0]
            if m and len(periodos) > 1:
                meses = int(m.group(1))
                for per in periodos:
                    if per[0] and per[1] and abs((per[1] - per[0]).days / 30.44 - meses) <= 2:
                        elegido = per
                        break
            if elegido is not periodos[0]:
                notas.append(f"las fechas de la hoja {periodos[0][3]} no calzan con la duración ({duracion} meses); "
                             f"se usaron las de la hoja {elegido[3]}")
            inicio, termino, n_h, _ = elegido
            notas.extend(n_h)
        if inicio and termino and termino < inicio:
            notas.append(f"el término ({termino:%d-%m-%Y}) es anterior al inicio ({inicio:%d-%m-%Y}); se omitió el término")
            termino = None
        if inicio and not termino and m and estado in ADJUDICADOS:
            termino = inicio + timedelta(days=round(int(m.group(1)) * 30.44))
            notas.append(f"término estimado con la duración ({duracion} meses): {termino:%d-%m-%Y}")
        valor = monto(dato("monto clp aprox"), notas)
        presupuesto = valor if estado in ADJUDICADOS else None
        if presupuesto and presupuesto >= 1_000_000_000:
            notas.append(f"presupuesto adjudicado de $ {presupuesto:,.0f}: revisar si el monto es correcto".replace(",", "."))

        desc = []
        for _, _, f in filas:
            d = texto(f.get("descripcion comentarios"))
            if d and d not in desc:
                desc.append(d)
        extra = [("Tipo de proyecto", tipo), ("Instrumento", instrumento),
                 ("Colaboradores o socios", texto(dato("colaboradores socios")).replace("\n", ", ")),
                 ("Centro de costos", texto(dato("cc centro de costos", "centro de costos"))),
                 ("Objetivo SEPLADI", texto(dato("sepladi", "sepladi n objetivo"))),
                 ("Beneficiarios", texto(dato("beneficiarios"))), ("Documento de adjudicación", texto(dato("doc adjudicacion"))),
                 ("Enlace", texto(dato("link"))),
                 ("Duración", f"{duracion} meses" if re.fullmatch(r"\d+", duracion) else duracion)]
        if valor is not None and presupuesto is None:
            extra.append(("Monto postulado", f"$ {valor:,.0f}".replace(",", ".")))
        elif valor is None and texto(dato("monto clp aprox")):
            extra.append(("Monto informado", texto(dato("monto clp aprox"))))
        if len(anios) > 1:
            extra.append(("Seguimiento por año", "; ".join(f"{a}: {texto(f.get('estado') or f.get('avance')) or 'sin estado'}"
                                                           for a, _, f in filas)))
        cuerpo = "\n".join(desc)
        detalle = "\n".join(f"{k}: {v}" for k, v in extra if v)
        descripcion = "\n\n".join(x for x in (cuerpo, detalle) if x)

        base = {"codigo_proyecto": codigo, "nombre_proyecto": nombre[:250], "fuente": fte, "responsable": responsable,
                "ejecutor": ejecutor, "fecha_inicio": inicio.isoformat() if inicio else "",
                "fecha_termino": termino.isoformat() if termino else "", "estado_proyecto": estado,
                "presupuesto_adjudicado": presupuesto if presupuesto is not None else "", "saldo_disponible": "",
                "anio": ", ".join(str(a) for a in anios), "descripcion_proyecto": descripcion}
        hitos: list[dict] = []
        quien = ejecutor or responsable

        def hito(tipo_h, f_h, desc_h, cumplido, orden=""):
            if not f_h or any(h["tipo_hito"] == tipo_h and h["fecha_hito"] == f_h.isoformat() and h["orden_hito"] == orden
                              for h in hitos):
                return
            hitos.append({**base, "tipo_hito": tipo_h, "fecha_hito": f_h.isoformat(), "responsable_hito": quien,
                          "estado": "Cumplido" if cumplido else "Pendiente",
                          "fecha_cumplimiento": f_h.isoformat() if cumplido else "", "descripcion_hito": desc_h,
                          "orden_hito": orden})

        if estado != "No postulado":
            hito("Postulación", cierre, f"Cierre de la postulación{' a ' + instrumento if instrumento else ''}",
                 estado in POSTULADOS and cierre and cierre <= hoy)
        resultado = {"No adjudicado": "no adjudicado", "No ejecutado": "no ejecutado"}.get(estado, "adjudicado")
        if estado in POSTULADOS:
            hito("Notificación de resultados", notif, f"Notificación del resultado de la postulación ({resultado})",
                 bool(notif and notif <= hoy))
        if estado in ADJUDICADOS:
            hito("Inicio de ejecución", inicio, "Inicio de la ejecución del proyecto", bool(inicio and inicio <= hoy))
            hito("Término de ejecución", termino, "Término de la ejecución del proyecto", estado == "Terminado")
        actividades = [texto(dato(f"hito {k}")) for k in (1, 2, 3)]
        if any(actividades):
            # Las actividades no traen fecha: se usa una de referencia y, si no hay, el fin del año de la hoja que las trae.
            anio_act = max((a_h for a_h, _, f in filas if any(texto(f.get(f"hito {k}")) for k in (1, 2, 3))), default=anios[-1])
            f_act = termino or inicio or notif or date(anio_act, 12, 31)
            origen = ("término del proyecto" if termino else "inicio del proyecto" if inicio else
                      "notificación" if notif else f"fin de {anio_act}")
            for k, a in enumerate(actividades, start=1):
                if a:
                    hito("Actividad del proyecto", f_act, f"{a} (fecha de referencia: {origen})", estado == "Terminado", str(k))
        salida.extend(hitos or [{**base, "tipo_hito": "", "fecha_hito": "", "responsable_hito": "", "estado": "",
                                 "fecha_cumplimiento": "", "descripcion_hito": "", "orden_hito": ""}])
        resumen = f"{codigo} · {nombre[:70]} · {fte} · {estado} · años {base['anio']} · {len(hitos)} hito(s)"
        informe.append(resumen + "".join(f"\n    - {n}" for n in notas))
    return salida, informe


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("xlsx", type=Path)
    ap.add_argument("csv", type=Path)
    ap.add_argument("--hoy", type=date.fromisoformat, default=date.today())
    a = ap.parse_args(argv)
    proyectos, omitidas = leer(a.xlsx)
    filas, informe = convertir(proyectos, a.hoy)
    a.csv.parent.mkdir(parents=True, exist_ok=True)
    with a.csv.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNAS)
        w.writeheader()
        w.writerows(filas)
    nota = a.csv.with_suffix(".informe.txt")
    nota.write_text("Proyectos convertidos (código · nombre · fuente · estado · años · hitos) y datos a revisar\n\n"
                    + "\n".join(informe) + "\n\nFilas omitidas\n" + "\n".join(f"  - {x}" for x in omitidas) + "\n",
                    encoding="utf-8")
    print(f"{len(proyectos)} proyectos, {sum(1 for f in filas if f['tipo_hito'])} hitos → {a.csv}\nInforme: {nota}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
