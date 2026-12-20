"""Lectura de los hitos de la cartera GPI desde OpenProject, base de avisos y consultas."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from .cliente import OpenProject
from .config import Config, norm


@dataclass
class HitoVivo:
    id: int
    asunto: str
    tipo: str
    fecha: date
    proyecto: str
    proyecto_href: str
    fuente: str
    responsable: str
    responsable_href: str | None
    cerrado: bool
    url: str
    proyecto_cerrado: bool = False
    cumplido_el: date | None = None
    descripcion: str = ""

    def dias(self, hoy: date) -> int:
        return (self.fecha - hoy).days


_DESC = re.compile(r"\*\*(.+?):\*\*\s*([^\n*]+)")
_SIN_DATO = {"sin fecha", "sin informacion"}


def _anios(texto, inicio) -> list[int]:
    """Años de seguimiento del proyecto: los del atributo «Año» o, si no hay, el año de inicio."""
    anios = sorted({int(x) for x in re.findall(r"\b(?:19|20)\d{2}\b", str(texto or ""))})
    if not anios and inicio:
        m = re.match(r"(\d{4})-", str(inicio))
        anios = [int(m.group(1))] if m else []
    return anios


def descripcion_proyecto(p: dict) -> str:
    """Texto libre del proyecto: la sección «## Descripción» de una carga por planilla o, en un proyecto creado
    a mano en OpenProject, toda su descripción."""
    raw = ((p.get("description") or {}).get("raw") or "").strip()
    if "## Descripción" in raw:
        texto = raw.split("## Descripción", 1)[1]
        return texto.split("_Registro cargado por GPI", 1)[0].strip()
    if "_Registro cargado por GPI" in raw:
        return ""
    return raw


def _atributos(op: OpenProject, cfg: Config, p: dict) -> dict:
    """Atributos GPI de un proyecto: desde los campos personalizados y, si faltan, desde la descripción."""
    desc = {norm(k): v.strip() for k, v in _DESC.findall((p.get("description") or {}).get("raw") or "")}
    campos = op.atributos_proyecto()
    salida: dict = {}
    for campo, nombre in cfg.atributos.items():
        clave = campos.get(nombre, {}).get("clave")
        valor = None
        if clave:
            valor = p.get(clave)
            if valor is None:
                valor = (p.get("_links", {}).get(clave) or {}).get("title")
        if valor in (None, ""):
            valor = desc.get(norm(nombre)) or desc.get({"fecha_inicio": "inicio", "fecha_termino": "termino"}.get(campo, ""))
            valor = valor.strip(" ·") if isinstance(valor, str) else valor
        if isinstance(valor, str) and norm(valor) in _SIN_DATO:
            valor = None
        salida[campo] = valor
    for campo in ("presupuesto_adjudicado", "saldo_disponible"):
        try:
            salida[campo] = int(float(str(salida.get(campo)).replace(".", "").replace(",", ""))) if salida.get(campo) not in (None, "") else None
        except ValueError:
            salida[campo] = None
    return salida


def proyectos_gpi(op: OpenProject, cfg: Config | None = None) -> dict[str, dict]:
    """Proyectos de la cartera: los que cuelgan de un agrupador «fuente-…» (carga por planilla) y los proyectos
    activos de primer nivel creados directamente en OpenProject, cuya fuente sale del atributo «Fuente de financiamiento».

    {href: {nombre, identificador, fuente, activo, estado, cerrado, presupuesto, saldo, responsable, ejecutor, termino}}
    """
    todos = op.proyectos()
    padres = {op.href(p): p.get("name", "").replace("Fuente ", "", 1) for p in todos
              if p.get("identifier", "").startswith("fuente-")}
    salida: dict[str, dict] = {}
    for p in todos:
        padre = p.get("_links", {}).get("parent", {}).get("href")
        activo = p.get("active", True) is not False
        if padre in padres:
            fuente = padres[padre]
        elif not padre and activo and not p.get("identifier", "").startswith("fuente-"):
            fuente = None          # creado a mano en OpenProject; la fuente se lee de sus atributos
        else:
            continue
        info = {"id": p.get("id"), "nombre": p.get("name", ""), "identificador": p.get("identifier", ""),
                "fuente": fuente, "activo": activo,
                "estado": None, "cerrado": False, "presupuesto": None, "saldo": None,
                "responsable": None, "ejecutor": None, "termino": None, "inicio": None, "anios": [],
                "descripcion": descripcion_proyecto(p)}
        if cfg is not None:
            a = _atributos(op, cfg, p)
            info.update(estado=a.get("estado_proyecto") or cfg.estado_defecto, presupuesto=a.get("presupuesto_adjudicado"),
                        saldo=a.get("saldo_disponible"), responsable=a.get("responsable"), ejecutor=a.get("ejecutor"),
                        termino=a.get("fecha_termino"), inicio=a.get("fecha_inicio"),
                        anios=_anios(a.get("anio"), a.get("fecha_inicio")))
            info["cerrado"] = cfg.proyecto_cerrado(info["estado"])
            if info["fuente"] is None:
                info["fuente"] = cfg.fuente_canonica(a.get("fuente") or "") or "Otra"
        info["fuente"] = info["fuente"] or "Otra"
        info["cerrado"] = info["cerrado"] or not info["activo"]
        salida[op.href(p)] = info
    return salida


def hitos(op: OpenProject, cfg: Config, solo_abiertos: bool = True, cartera: dict | None = None) -> list[HitoVivo]:
    """Hitos de la cartera. Con solo_abiertos se omiten los cumplidos y los de proyectos cerrados o archivados."""
    cartera = cartera if cartera is not None else proyectos_gpi(op, cfg)
    cerrados = op.hrefs_cerrados()
    filtros = op.filtros({"status": {"operator": "o", "values": []}}) if solo_abiertos else "[]"
    salida: list[HitoVivo] = []
    for wp in op.paquetes(filtros=filtros):
        enlaces = wp.get("_links", {})
        proyecto = enlaces.get("project", {})
        if proyecto.get("href") not in cartera:
            continue
        if solo_abiertos and cartera[proyecto["href"]]["cerrado"]:
            continue
        valor = wp.get("date") or wp.get("dueDate")
        if not valor:
            continue
        asunto = wp.get("subject", "")
        tipo = (cfg.tipo_canonico(enlaces.get("type", {}).get("title", ""))
                or cfg.tipo_canonico(re.sub(r"\s+\d+$", "", asunto.split(" · ")[0])) or enlaces.get("type", {}).get("title", "Hito"))
        responsable = enlaces.get("assignee", {}) or {}
        raw = (wp.get("description") or {}).get("raw") or ""
        m = re.search(r"Cumplido el (\d{4}-\d{2}-\d{2})", raw)
        nombre = re.search(r"\*\*Responsable:\*\*\s*([^\n]+)", raw)
        texto = re.sub(r"\*\*Responsable:\*\*[^\n]*|Cumplido el \d{4}-\d{2}-\d{2} \(según planilla\)\.", "", raw).strip()
        salida.append(HitoVivo(
            id=wp["id"], asunto=asunto, tipo=tipo, fecha=date.fromisoformat(valor),
            proyecto=cartera[proyecto["href"]]["nombre"], proyecto_href=proyecto["href"],
            fuente=cartera[proyecto["href"]]["fuente"],
            responsable=responsable.get("title") or (nombre.group(1).strip() if nombre else "(sin responsable)"),
            responsable_href=responsable.get("href"), cerrado=enlaces.get("status", {}).get("href") in cerrados,
            url=f"{cfg.op_url_publica}/work_packages/{wp['id']}",
            proyecto_cerrado=cartera[proyecto["href"]]["cerrado"],
            cumplido_el=date.fromisoformat(m.group(1)) if m else None, descripcion=texto))
    return sorted(salida, key=lambda h: h.fecha)
