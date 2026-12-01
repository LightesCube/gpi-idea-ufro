"""Lectura y validación de la planilla de carga (RF-01). Diccionario de datos: SRS, sección 3.

Una fila por hito. Los datos del proyecto se repiten en cada fila y deben coincidir. Una fila sin
tipo_hito registra solo el proyecto (por ejemplo, una postulación que todavía no tiene hitos).
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from .config import Config, norm

COLUMNAS = ["codigo_proyecto", "nombre_proyecto", "fuente", "responsable", "ejecutor", "fecha_inicio",
            "fecha_termino", "tipo_hito", "fecha_hito", "responsable_hito", "estado", "fecha_cumplimiento"]
OBLIGATORIAS = ["codigo_proyecto", "nombre_proyecto", "fuente"]
# Columnas opcionales del proyecto: si no vienen, el proyecto se carga igual.
OPCIONALES = ["estado_proyecto", "presupuesto_adjudicado", "saldo_disponible", "anio", "descripcion_proyecto"]
DE_PROYECTO = ["nombre_proyecto", "fuente", "responsable", "ejecutor", "fecha_inicio", "fecha_termino", *OPCIONALES]


def _monto(valor: str) -> int:
    """Monto en pesos, sin decimales. Acepta «$ 12.500.000», «12500000» o «12,500,000»."""
    limpio = re.sub(r"[\s$.]|CLP|clp", "", valor).replace(",", "")
    if not limpio.isdigit():
        raise ValueError(f"monto no reconocido «{valor}» (use pesos sin decimales, p. ej. 12500000)")
    return int(limpio)


@dataclass
class Problema:
    fila: int
    campo: str
    motivo: str
    grave: bool = True  # False = advertencia (no impide la carga)


@dataclass
class Hito:
    fila: int
    tipo: str
    fecha: date
    responsable: str
    cumplido: bool
    fecha_cumplimiento: date | None
    descripcion: str = ""
    orden: str = ""             # distingue hitos del mismo tipo y fecha (p. ej., actividades 1, 2 y 3)

    def asunto(self, codigo: str) -> str:
        """Clave de idempotencia visible: tipo (y orden) + código de proyecto + fecha (RF-01)."""
        tipo = f"{self.tipo} {self.orden}" if self.orden else self.tipo
        return f"{tipo} · {codigo} · {self.fecha.isoformat()}"


@dataclass
class Proyecto:
    codigo: str
    nombre: str
    fuente: str
    responsable: str
    ejecutor: str
    fecha_inicio: date | None
    fecha_termino: date | None
    estado: str = "En proceso"
    presupuesto: int | None = None      # presupuesto adjudicado, en pesos
    saldo: int | None = None            # saldo disponible informado por el ejecutor, en pesos
    anio: str = ""                      # año o años de seguimiento, p. ej. «2024, 2025»
    descripcion: str = ""               # descripción y comentarios del proyecto
    hitos: list[Hito] = field(default_factory=list)

    @property
    def identificador(self) -> str:
        s = re.sub(r"[^a-z0-9]+", "-", norm(self.codigo)).strip("-")
        return (s if s and s[0].isalpha() else f"p-{s}")[:100]


@dataclass
class Resultado:
    proyectos: list[Proyecto]
    problemas: list[Problema]
    filas: int

    @property
    def errores(self) -> list[Problema]:
        return [p for p in self.problemas if p.grave]

    @property
    def advertencias(self) -> list[Problema]:
        return [p for p in self.problemas if not p.grave]

    @property
    def valida(self) -> bool:
        return not self.errores and self.filas > 0


def _fecha(valor: str) -> date:
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(valor.strip(), fmt).date()
        except ValueError:
            pass
    raise ValueError(f"fecha no reconocida «{valor}» (use AAAA-MM-DD)")


def leer(ruta: Path) -> tuple[list[str], list[dict[str, str]]]:
    with ruta.open(encoding="utf-8-sig", newline="") as fh:
        # El separador se deduce del encabezado: las descripciones pueden traer comas, puntos y coma y saltos de línea.
        encabezado = fh.readline()
        fh.seek(0)
        separador = max(",;\t", key=encabezado.count)
        lector = csv.DictReader(fh, delimiter=separador)
        encabezado = [norm(c).replace(" ", "_") for c in (lector.fieldnames or [])]
        filas = [{norm(k or "").replace(" ", "_"): (v or "").strip() for k, v in f.items()} for f in lector]
    return encabezado, filas


def validar(ruta: Path, cfg: Config) -> Resultado:
    problemas: list[Problema] = []
    try:
        encabezado, filas = leer(ruta)
    except (OSError, UnicodeDecodeError) as e:
        return Resultado([], [Problema(0, "archivo", f"no se pudo leer: {e}")], 0)

    faltan = [c for c in OBLIGATORIAS if c not in encabezado]
    if faltan:
        return Resultado([], [Problema(1, c, "falta la columna obligatoria") for c in faltan], len(filas))
    if not filas:
        return Resultado([], [Problema(1, "archivo", "la planilla no tiene filas de datos")], 0)

    proyectos: dict[str, Proyecto] = {}
    primera: dict[str, tuple[int, dict[str, str]]] = {}
    claves: dict[tuple, int] = {}
    for n, f in enumerate(filas, start=2):  # fila 1 = encabezado
        if not any(f.values()):
            continue
        antes = len([p for p in problemas if p.grave])
        for c in OBLIGATORIAS:
            if not f.get(c):
                problemas.append(Problema(n, c, "campo obligatorio vacío"))
        con_hito = bool(f.get("tipo_hito") or f.get("fecha_hito"))
        if con_hito:
            for c in ("tipo_hito", "fecha_hito"):
                if not f.get(c):
                    problemas.append(Problema(n, c, "campo obligatorio vacío (la fila tiene un hito)"))
        if f.get("anio") and not re.fullmatch(r"\s*\d{4}(\s*,\s*\d{4})*\s*", f["anio"]):
            problemas.append(Problema(n, "anio", f"«{f['anio']}» no es válido; use un año o varios separados por coma (2024, 2025)"))

        fuente = cfg.fuente_canonica(f.get("fuente", ""))
        if f.get("fuente") and not fuente:
            problemas.append(Problema(n, "fuente", f"«{f['fuente']}» no es válida; use {', '.join(cfg.fuentes)}"))
        tipo = cfg.tipo_canonico(f.get("tipo_hito", ""))
        if f.get("tipo_hito") and not tipo:
            problemas.append(Problema(n, "tipo_hito", f"«{f['tipo_hito']}» no es válido; use {', '.join(cfg.tipos_hito)}"))

        fechas: dict[str, date | None] = {}
        for c in ("fecha_inicio", "fecha_termino", "fecha_hito", "fecha_cumplimiento"):
            fechas[c] = None
            if f.get(c):
                try:
                    fechas[c] = _fecha(f[c])
                except ValueError as e:
                    problemas.append(Problema(n, c, str(e)))
        ini, fin, fh_, fc = (fechas[c] for c in ("fecha_inicio", "fecha_termino", "fecha_hito", "fecha_cumplimiento"))
        if ini and fin and ini > fin:
            problemas.append(Problema(n, "fecha_termino", "es anterior a fecha_inicio"))
        previos = {"Postulación", "Notificación de resultados"}      # ocurren antes del inicio de la ejecución
        if ini and fh_ and fh_ < ini and tipo not in previos:
            problemas.append(Problema(n, "fecha_hito", "es anterior al inicio del proyecto"))

        estado_proy = cfg.estado_canonico(f.get("estado_proyecto", "")) if f.get("estado_proyecto") else cfg.estado_defecto
        if not estado_proy:
            problemas.append(Problema(n, "estado_proyecto", f"«{f['estado_proyecto']}» no es válido; use {', '.join(cfg.estados_proyecto)}"))
        montos: dict[str, int | None] = {}
        for c in ("presupuesto_adjudicado", "saldo_disponible"):
            montos[c] = None
            if f.get(c):
                try:
                    montos[c] = _monto(f[c])
                except ValueError as e:
                    problemas.append(Problema(n, c, str(e)))
        presupuesto, saldo = montos["presupuesto_adjudicado"], montos["saldo_disponible"]
        if saldo is not None and presupuesto is None:
            problemas.append(Problema(n, "presupuesto_adjudicado", "hay saldo disponible pero falta el presupuesto adjudicado"))
        if saldo is not None and presupuesto is not None and saldo > presupuesto:
            problemas.append(Problema(n, "saldo_disponible", "es mayor que el presupuesto adjudicado"))

        estado = norm(f.get("estado", "")) or "pendiente"
        if estado not in ("pendiente", "cumplido"):
            problemas.append(Problema(n, "estado", f"«{f.get('estado')}» no es válido; use Pendiente o Cumplido"))
        if fc and estado != "cumplido":
            problemas.append(Problema(n, "fecha_cumplimiento", "tiene fecha pero el estado no es Cumplido"))
        if estado == "cumplido" and not fc:
            problemas.append(Problema(n, "fecha_cumplimiento", "hito cumplido sin fecha de cumplimiento", grave=False))

        codigo = f.get("codigo_proyecto", "")
        if codigo:
            if codigo in primera:
                n0, f0 = primera[codigo]
                for c in DE_PROYECTO:
                    if norm(f.get(c, "")) != norm(f0.get(c, "")):
                        problemas.append(Problema(n, c, f"no coincide con la fila {n0} del mismo proyecto"))
            else:
                primera[codigo] = (n, f)
            clave = (norm(codigo), tipo, fh_, f.get("orden_hito", ""))
            if tipo and fh_:
                if clave in claves:
                    problemas.append(Problema(n, "fecha_hito", f"hito duplicado (misma clave que la fila {claves[clave]})"))
                else:
                    claves[clave] = n

        if len([p for p in problemas if p.grave]) > antes:
            continue
        anio = ", ".join(sorted({x.strip() for x in f.get("anio", "").split(",") if x.strip()}))
        p = proyectos.setdefault(codigo, Proyecto(codigo, f["nombre_proyecto"], fuente, f.get("responsable", ""),
                                                  f.get("ejecutor", ""), ini, fin, estado_proy, presupuesto, saldo,
                                                  anio, f.get("descripcion_proyecto", "")))
        if con_hito:
            p.hitos.append(Hito(n, tipo, fh_, f.get("responsable_hito", ""), estado == "cumplido", fc,
                                f.get("descripcion_hito", ""), f.get("orden_hito", "")))

    return Resultado(list(proyectos.values()), problemas, len(filas))


def guardar_informe(res: Resultado, destino: Path) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    with destino.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["fila", "campo", "motivo", "gravedad"])
        for p in res.problemas:
            w.writerow([p.fila, p.campo, p.motivo, "error" if p.grave else "advertencia"])
    return destino
