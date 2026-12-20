"""Cambios que la coordinación puede hacer desde el panel, sin entrar a OpenProject.

Son tres, a propósito pocos: marcar un hito como cumplido, reabrirlo si se marcó por error, y
actualizar el estado y el saldo disponible de un proyecto. Todo se escribe en OpenProject mediante su
API, de modo que la plataforma sigue siendo la única fuente de datos (DA-02).
"""
from __future__ import annotations

import re
from datetime import date

from .cliente import ErrorOpenProject, OpenProject
from .config import Config, norm


class AccionInvalida(ValueError):
    pass


def marcar_cumplido(op: OpenProject, cfg: Config, id_hito: int, fecha: date | None = None) -> dict:
    fecha = fecha or date.today()
    if fecha > date.today():
        raise AccionInvalida("la fecha de cumplimiento no puede ser futura")
    cerrado = op.estado_cerrado()
    if not cerrado:
        raise AccionInvalida("OpenProject no tiene un estado cerrado configurado")
    wp = op.paquete(id_hito)
    previo = (wp.get("description") or {}).get("raw") or ""
    previo = re.sub(r"Cumplido el \d{4}-\d{2}-\d{2}[^\n]*\n*", "", previo).strip()
    texto = f"Cumplido el {fecha.isoformat()} (registrado en el panel GPI)." + (f"\n\n{previo}" if previo else "")
    return op.actualizar_paquete(wp, {"description": {"raw": texto}, "_links": {"status": {"href": op.href(cerrado)}}})


def reabrir(op: OpenProject, id_hito: int) -> dict:
    inicial = op.estado_inicial()
    if not inicial:
        raise AccionInvalida("OpenProject no tiene un estado inicial configurado")
    wp = op.paquete(id_hito)
    previo = re.sub(r"Cumplido el \d{4}-\d{2}-\d{2}[^\n]*\n*", "", (wp.get("description") or {}).get("raw") or "").strip()
    return op.actualizar_paquete(wp, {"description": {"raw": previo}, "_links": {"status": {"href": op.href(inicial)}}})


def monto(texto: str) -> int:
    limpio = re.sub(r"[\s$.]", "", texto or "").replace(",", "")
    if not limpio.isdigit():
        raise AccionInvalida("escribe el saldo en pesos, sin decimales (por ejemplo 12.500.000)")
    return int(limpio)


def actualizar_proyecto(op: OpenProject, cfg: Config, identificador: str, estado: str | None = None,
                        saldo: int | None = None, presupuesto: int | None = None) -> dict:
    p = op.proyecto(identificador)
    if not p:
        raise AccionInvalida("el proyecto no existe")
    if estado is not None and cfg.estado_canonico(estado) is None:
        raise AccionInvalida(f"estado no válido; usa {', '.join(cfg.estados_proyecto)}")
    if saldo is not None and saldo < 0:
        raise AccionInvalida("el saldo no puede ser negativo")
    if saldo is not None and presupuesto is not None and saldo > presupuesto:
        raise AccionInvalida("el saldo no puede ser mayor que el presupuesto adjudicado")
    estado = cfg.estado_canonico(estado) if estado is not None else None

    descripcion = (p.get("description") or {}).get("raw") or ""

    def poner(texto: str, etiqueta: str, valor) -> str:
        linea = f"**{etiqueta}:** {valor}"
        patron = re.compile(r"\*\*" + re.escape(etiqueta) + r":\*\*[^\n]*")
        return patron.sub(linea, texto) if patron.search(texto) else texto.rstrip() + f"\n\n{linea}\n"

    cuerpo: dict = {"_links": {}}
    atributos = op.atributos_proyecto()
    for campo, valor, etiqueta in (("estado_proyecto", estado, "Estado del proyecto"), ("saldo_disponible", saldo, "Saldo disponible")):
        if valor is None:
            continue
        descripcion = poner(descripcion, etiqueta, valor)
        info = atributos.get(cfg.atributos.get(campo, ""))
        if not info:
            continue
        if info["opciones"]:
            href = next((h for t, h in info["opciones"].items() if norm(t) == norm(str(valor))), None)
            if href:
                cuerpo["_links"][info["clave"]] = {"href": href}
        else:
            cuerpo[info["clave"]] = valor
    cuerpo["description"] = {"raw": descripcion}
    try:
        return op.actualizar_proyecto(p["id"], cuerpo)
    except ErrorOpenProject as e:
        if e.estado != 422:
            raise
        return op.actualizar_proyecto(p["id"], {"description": {"raw": descripcion}})
