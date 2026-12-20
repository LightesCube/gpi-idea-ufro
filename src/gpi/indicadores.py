"""Indicadores de la cartera (RF-09, RF-10): vencimientos, carga por responsable y saldo disponible.

Los indicadores financieros se limitan, por acuerdo con la comisión, al presupuesto adjudicado
y al saldo disponible que informa el ejecutor: GPI los muestra, no los calcula ni los controla.
"""
from __future__ import annotations

import csv
from collections import defaultdict
from datetime import date, datetime

from .cliente import OpenProject
from .config import RESULTADOS, Config
from .seguimiento import hitos, proyectos_gpi


def pesos(valor: int | None, simbolo: str = "$") -> str:
    return "—" if valor is None else f"{simbolo} {valor:,.0f}".replace(",", ".")


def _dias(iso, hoy: date) -> int | None:
    try:
        return (date.fromisoformat(str(iso)[:10]) - hoy).days
    except (TypeError, ValueError):
        return None


def calcular(op: OpenProject, cfg: Config, hoy: date | None = None, anio: int | None = None) -> dict:
    """Indicadores de la cartera. Con anio, solo los proyectos cuyo seguimiento incluye ese año."""
    hoy = hoy or date.today()
    cartera = proyectos_gpi(op, cfg)
    anios = sorted({a for p in cartera.values() for a in p.get("anios", [])}, reverse=True)
    if anio:
        cartera = {h: p for h, p in cartera.items() if anio in p.get("anios", [])}
    abiertos = hitos(op, cfg, cartera=cartera)
    tope = max(cfg.escalones) if cfg.escalones else 15

    por_proyecto: dict[str, dict] = {}
    for href, p in cartera.items():
        saldo, presupuesto = p["saldo"], p["presupuesto"]
        por_proyecto[href] = {
            "id": p["id"], "nombre": p["nombre"], "identificador": p["identificador"], "fuente": p["fuente"],
            "estado": p["estado"], "cerrado": p["cerrado"], "responsable": p["responsable"], "ejecutor": p["ejecutor"],
            "termino": p["termino"], "inicio": p.get("inicio"), "anios": p.get("anios", []),
            "descripcion": p.get("descripcion", ""), "presupuesto": presupuesto, "saldo": saldo,
            "porcentaje_saldo": round(100 * saldo / presupuesto, 1) if saldo is not None and presupuesto else None,
            "ejecutado": presupuesto - saldo if saldo is not None and presupuesto is not None else None,
            "dias_al_termino": _dias(p["termino"], hoy),
            "por_rendir": (not p["cerrado"]) and _dias(p["termino"], hoy) is not None and _dias(p["termino"], hoy) <= cfg.dias_por_rendir,
            "pendientes": 0, "vencidos": 0, "proximo": None,
            "url": f"{cfg.op_url_publica}/projects/{p['identificador']}"}

    lista_hitos = []
    carga: dict[str, dict] = defaultdict(lambda: {"pendientes": 0, "vencidos": 0, "proximos": 0, "proyectos": set()})
    for h in abiertos:
        d = h.dias(hoy)
        pp = por_proyecto[h.proyecto_href]
        pp["pendientes"] += 1
        pp["vencidos"] += d < 0
        if d >= 0 and pp["proximo"] is None:
            pp["proximo"] = {"fecha": h.fecha.isoformat(), "dias": d, "tipo": h.tipo}
        c = carga[h.responsable]
        c["pendientes"] += 1
        c["vencidos"] += d < 0
        c["proximos"] += 0 <= d <= tope
        c["proyectos"].add(h.proyecto)
        lista_hitos.append({"id": h.id, "tipo": h.tipo, "fecha": h.fecha.isoformat(), "dias": d, "proyecto": h.proyecto,
                            "fuente": h.fuente, "responsable": h.responsable, "url": h.url, "escalon": cfg.escalon(d)})

    con_monto = [p for p in por_proyecto.values() if p["presupuesto"] is not None]
    presupuesto_total = sum(p["presupuesto"] for p in con_monto)
    saldo_total = sum(p["saldo"] or 0 for p in con_monto if p["saldo"] is not None)
    por_fuente: dict[str, dict] = defaultdict(lambda: {"proyectos": 0, "presupuesto": 0, "saldo": 0})
    por_estado: dict[str, int] = defaultdict(int)
    for p in por_proyecto.values():
        f = por_fuente[p["fuente"]]
        f["proyectos"] += 1
        f["presupuesto"] += p["presupuesto"] or 0
        f["saldo"] += p["saldo"] or 0
        por_estado[p["estado"] or "Sin estado"] += 1

    return {
        "generado": datetime.now().isoformat(timespec="seconds"), "hoy": hoy.isoformat(), "escalones": cfg.escalones,
        "anio": anio, "anios": anios,
        "totales": {
            "proyectos": len(por_proyecto), "proyectos_vigentes": sum(not p["cerrado"] for p in por_proyecto.values()),
            "hitos_pendientes": len(lista_hitos), "hitos_vencidos": sum(h["dias"] < 0 for h in lista_hitos),
            "hitos_proximos": sum(0 <= h["dias"] <= tope for h in lista_hitos), "ventana_dias": tope,
            "proyectos_con_presupuesto": len(con_monto), "presupuesto_adjudicado": presupuesto_total,
            "saldo_disponible": saldo_total, "proyectos_por_rendir": sum(p["por_rendir"] for p in por_proyecto.values()),
            "porcentaje_saldo": round(100 * saldo_total / presupuesto_total, 1) if presupuesto_total else None},
        "proyectos": sorted(por_proyecto.values(), key=lambda p: (p["cerrado"], p["nombre"])),
        "hitos": lista_hitos,
        "carga": sorted(({"responsable": r, **{k: v for k, v in c.items() if k != "proyectos"}, "proyectos": len(c["proyectos"])}
                         for r, c in carga.items()), key=lambda x: -x["pendientes"]),
        "por_fuente": [{"fuente": f, **v} for f, v in sorted(por_fuente.items())],
        "por_estado": [{"estado": e, "proyectos": por_estado[e]} for e in [*cfg.estados_proyecto, "Sin estado"] if e in por_estado],
    }


def avisos_recientes(n: int = 12) -> list[dict]:
    ruta = RESULTADOS / "registro_avisos.csv"
    if not ruta.exists():
        return []
    with ruta.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))[-n:][::-1]
