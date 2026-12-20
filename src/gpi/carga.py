"""Carga de proyectos e hitos en OpenProject mediante la API v3 (RF-01, componente C-02).

Idempotente: la clave de un hito es código de proyecto + tipo + fecha, de modo que
repetir la carga actualiza y no duplica.
"""
from __future__ import annotations

import csv
import re
import secrets
from datetime import datetime
from pathlib import Path

from .cliente import ErrorOpenProject, OpenProject
from .config import Config, norm
from .planilla import Proyecto, Resultado


def _login(identificador: str) -> str:
    return re.sub(r"[^a-z0-9._-]+", "-", norm(identificador)).strip("-") or "sin-id"


class Cargador:
    def __init__(self, op: OpenProject, cfg: Config):
        self.op, self.cfg = op, cfg
        self.registro: list[dict] = []
        self._usuarios: dict[str, str | None] = {}
        self.cuenta = {"proyectos_creados": 0, "proyectos_actualizados": 0, "hitos_creados": 0,
                       "hitos_actualizados": 0, "hitos_sin_cambios": 0, "hitos_con_tipo_generico": 0,
                       "usuarios_creados": 0, "errores": 0}

    def _anotar(self, entidad: str, clave: str, accion: str, detalle: str = "") -> None:
        self.registro.append({"entidad": entidad, "clave": clave, "accion": accion, "detalle": detalle})

    # ---------------------------------------------------------------- usuarios
    def _por_nombre(self, identificador: str) -> dict | None:
        """Usuario existente cuyo nombre contiene todas las palabras del identificador («Fabiola Vásquez»
        encuentra a «Fabiola Vásquez-Miranda»). Si hay más de uno posible, no se elige ninguno."""
        palabras = set(re.findall(r"[a-z0-9]+", norm(identificador)))
        if len(palabras) < 2:
            return None
        candidatos = [u for u in self.op.usuarios()
                      if palabras <= set(re.findall(r"[a-z0-9]+", norm(f'{u.get("name", "")} {u.get("login", "")}')))]
        return candidatos[0] if len(candidatos) == 1 else None

    def usuario(self, identificador: str) -> str | None:
        """href del usuario asociado al identificador; lo busca por login y por nombre, y lo crea si así se configura."""
        if not (identificador or "").strip():
            return None
        login = _login(identificador)
        if login in self._usuarios:
            return self._usuarios[login]
        href = None
        try:
            u = self.op.usuario_por_login(login) or self._por_nombre(identificador)
            if not u and self.cfg.usuarios.get("crear_si_no_existen", True):
                u = self.op.crear_usuario({
                    "login": login, "email": f"{login}@{self.cfg.usuarios.get('dominio_correo', 'gpi.local')}",
                    "firstName": identificador.strip(), "lastName": "(GPI)", "admin": False, "language": "es",
                    "status": "active", "password": secrets.token_urlsafe(18) + "aA1!"})
                self.cuenta["usuarios_creados"] += 1
                self._anotar("usuario", login, "creado")
            href = self.op.href(u) if u else None
        except ErrorOpenProject as e:
            self._anotar("usuario", login, "error", str(e))
        self._usuarios[login] = href
        return href

    # --------------------------------------------------------------- proyectos
    def _padre(self, fuente: str) -> str:
        ident = f"fuente-{_login(fuente)}"
        p = self.op.proyecto(ident)
        if not p:
            p = self.op.crear_proyecto({"identifier": ident, "name": f"Fuente {fuente}", "description": {
                "raw": f"Agrupa los proyectos con fuente de financiamiento {fuente}. Creado por GPI."}})
            self._anotar("proyecto", ident, "creado", "agrupador por fuente")
        return self.op.href(p)

    def _cuerpo_proyecto(self, p: Proyecto, padre: str) -> dict:
        inicio = p.fecha_inicio.isoformat() if p.fecha_inicio else "sin fecha"
        termino = p.fecha_termino.isoformat() if p.fecha_termino else "sin fecha"
        descripcion = (f"**Código:** {p.codigo}\n\n**Fuente de financiamiento:** {p.fuente}\n\n"
                       f"**Investigador responsable:** {p.responsable or 'sin información'}\n\n"
                       f"**Ejecutor:** {p.ejecutor or 'sin información'}\n\n"
                       f"**Estado del proyecto:** {p.estado}\n\n"
                       f"**Inicio:** {inicio} · **Término:** {termino}\n\n")
        if p.anio:
            descripcion += f"**Año:** {p.anio}\n\n"
        if p.presupuesto is not None:
            descripcion += f"**Presupuesto adjudicado:** {p.presupuesto}\n\n"
        if p.saldo is not None:
            descripcion += f"**Saldo disponible:** {p.saldo}\n\n"
        if p.descripcion:
            descripcion += f"## Descripción\n\n{p.descripcion.strip()}\n\n"
        descripcion += "_Registro cargado por GPI desde la planilla del instituto._"
        cuerpo: dict = {"name": p.nombre[:255], "description": {"raw": descripcion}, "_links": {"parent": {"href": padre}}}
        atributos = self.op.atributos_proyecto()
        valores = {"fuente": p.fuente, "responsable": p.responsable or None, "ejecutor": p.ejecutor or None,
                   "fecha_inicio": p.fecha_inicio.isoformat() if p.fecha_inicio else None,
                   "fecha_termino": p.fecha_termino.isoformat() if p.fecha_termino else None,
                   "estado_proyecto": p.estado, "presupuesto_adjudicado": p.presupuesto, "saldo_disponible": p.saldo,
                   "anio": p.anio or None}
        for campo, nombre in self.cfg.atributos.items():
            info = atributos.get(nombre)
            if not info or valores.get(campo) is None:
                continue
            if info["opciones"]:
                href = next((h for t, h in info["opciones"].items() if norm(t) == norm(valores[campo])), None)
                if href:
                    cuerpo["_links"][info["clave"]] = {"href": href}
            else:
                cuerpo[info["clave"]] = valores[campo]
        return cuerpo

    def _proyecto(self, p: Proyecto) -> dict:
        cuerpo = self._cuerpo_proyecto(p, self._padre(p.fuente))
        existente = self.op.proyecto(p.identificador)

        def guardar(c: dict) -> dict:
            if existente:
                return self.op.actualizar_proyecto(existente["id"], c)
            return self.op.crear_proyecto({"identifier": p.identificador, **c})

        try:
            proyecto = guardar(cuerpo)
        except ErrorOpenProject as e:
            # Si la plataforma rechaza los atributos personalizados, se guarda sin ellos:
            # los datos quedan igualmente en la descripción del proyecto.
            basico = {k: v for k, v in cuerpo.items() if not k.startswith("customField")}
            basico["_links"] = {k: v for k, v in cuerpo["_links"].items() if not k.startswith("customField")}
            if e.estado != 422 or basico == cuerpo:
                raise
            proyecto = guardar(basico)
            self._anotar("proyecto", p.codigo, "aviso", f"atributos personalizados omitidos: {e}")
        accion = "actualizado" if existente else "creado"
        self.cuenta[f"proyectos_{accion}s"] += 1
        self._anotar("proyecto", p.codigo, accion)
        return proyecto

    def _miembros(self, proyecto: dict, hrefs: set[str]) -> None:
        rol = self.op.rol_miembro()
        if not rol:
            return
        actuales = self.op.miembros(proyecto["id"])
        for h in hrefs - actuales:
            try:
                self.op.agregar_miembro(self.op.href(proyecto), h, self.op.href(rol))
            except ErrorOpenProject as e:
                self._anotar("miembro", h, "error", str(e))

    # ------------------------------------------------------------------- hitos
    def _tipo(self, nombre: str) -> dict | None:
        return next((t for t in self.op.tipos() if norm(t.get("name", "")) == norm(nombre)), None)

    def _tipo_generico(self) -> dict | None:
        propios = {norm(n) for n in self.cfg.tipos_hito}
        return next((t for t in self.op.tipos() if t.get("isMilestone") and norm(t.get("name", "")) not in propios), None)

    @staticmethod
    def _descripcion_hito(h, responsable_href: str | None) -> str:
        """Descripción del hito: el texto de la planilla, el responsable si no tiene cuenta y la fecha de cumplimiento."""
        partes = [h.descripcion.strip()] if h.descripcion.strip() else []
        if h.responsable.strip() and not responsable_href:
            partes.append(f"**Responsable:** {h.responsable.strip()}")
        if h.cumplido and h.fecha_cumplimiento:
            partes.append(f"Cumplido el {h.fecha_cumplimiento.isoformat()} (según planilla).")
        return "\n\n".join(partes)

    def _hitos(self, p: Proyecto, proyecto: dict) -> None:
        existentes = {wp.get("subject"): wp for wp in self.op.paquetes(proyecto["id"])}
        cerrado, inicial = self.op.estado_cerrado(), self.op.estado_inicial()
        cerrados = self.op.hrefs_cerrados()
        for h in p.hitos:
            asunto = h.asunto(p.codigo)
            try:
                responsable = self.usuario(h.responsable)
                wp = existentes.get(asunto)
                if not wp:
                    propio, generico = self._tipo(h.tipo), self._tipo_generico()
                    tipo = propio or generico
                    if not tipo:
                        raise ErrorOpenProject("no hay ningún tipo de hito disponible en OpenProject")
                    cuerpo: dict = {"subject": asunto, "date": h.fecha.isoformat(),
                                    "_links": {"type": {"href": self.op.href(tipo)}}}
                    if responsable:
                        cuerpo["_links"]["assignee"] = {"href": responsable}
                    if h.cumplido and cerrado:
                        cuerpo["_links"]["status"] = {"href": self.op.href(cerrado)}
                    texto = self._descripcion_hito(h, responsable)
                    if texto:
                        cuerpo["description"] = {"raw": texto}
                    try:
                        self.op.crear_paquete(proyecto["id"], cuerpo)
                    except ErrorOpenProject as e:
                        # El tipo propio existe pero aún no está habilitado en el proyecto: se usa el genérico
                        if e.estado != 422 or not propio or not generico:
                            raise
                        tipo = generico
                        cuerpo["_links"]["type"] = {"href": self.op.href(generico)}
                        self.op.crear_paquete(proyecto["id"], cuerpo)
                    if tipo is not propio:
                        self.cuenta["hitos_con_tipo_generico"] += 1
                    self.cuenta["hitos_creados"] += 1
                    self._anotar("hito", asunto, "creado", "cumplido" if h.cumplido else "pendiente")
                    continue
                enlaces = wp.get("_links", {})
                cambios: dict = {"_links": {}}
                esta_cerrado = enlaces.get("status", {}).get("href") in cerrados
                if h.cumplido and not esta_cerrado and cerrado:
                    cambios["_links"]["status"] = {"href": self.op.href(cerrado)}
                elif not h.cumplido and esta_cerrado and inicial:
                    cambios["_links"]["status"] = {"href": self.op.href(inicial)}
                if responsable and enlaces.get("assignee", {}).get("href") != responsable:
                    cambios["_links"]["assignee"] = {"href": responsable}
                texto = self._descripcion_hito(h, responsable)
                if texto and texto.strip() != ((wp.get("description") or {}).get("raw") or "").strip():
                    cambios["description"] = {"raw": texto}
                propio = self._tipo(h.tipo)
                if propio and enlaces.get("type", {}).get("href") != self.op.href(propio):
                    try:   # el hito se cargó con el tipo genérico: se pasa a su tipo propio si ya está habilitado
                        wp = self.op.actualizar_paquete(wp, {"_links": {"type": {"href": self.op.href(propio)}}})
                        self.cuenta["hitos_actualizados"] += 1
                        self._anotar("hito", asunto, "actualizado", f"tipo → {h.tipo}")
                        if not cambios["_links"]:
                            continue
                    except ErrorOpenProject as e:
                        self.cuenta["hitos_con_tipo_generico"] += 1
                        self._anotar("hito", asunto, "tipo genérico", str(e)[:200])
                elif not propio:
                    self.cuenta["hitos_con_tipo_generico"] += 1
                if cambios["_links"] or "description" in cambios:
                    if not cambios["_links"]:
                        del cambios["_links"]
                    self.op.actualizar_paquete(wp, cambios)
                    self.cuenta["hitos_actualizados"] += 1
                    self._anotar("hito", asunto, "actualizado", ", ".join([*cambios.get("_links", {}), *(["descripción"] if "description" in cambios else [])]))
                else:
                    self.cuenta["hitos_sin_cambios"] += 1
                    self._anotar("hito", asunto, "sin cambios")
            except ErrorOpenProject as e:
                self.cuenta["errores"] += 1
                self._anotar("hito", asunto, "error", str(e))

    # ------------------------------------------------------------------ cargar
    def cargar(self, res: Resultado, progreso=print) -> dict:
        if not res.valida:
            raise ValueError("La planilla tiene errores; no se carga nada (RF-01).")
        for p in res.proyectos:
            try:
                usuarios = {self.usuario(x) for x in {p.responsable, p.ejecutor, *(h.responsable for h in p.hitos)}}
                proyecto = self._proyecto(p)
                self._miembros(proyecto, {u for u in usuarios if u})
                self._hitos(p, proyecto)
                progreso(f"  ✓ {p.codigo:<16} {len(p.hitos)} hito(s)")
            except ErrorOpenProject as e:
                self.cuenta["errores"] += 1
                self._anotar("proyecto", p.codigo, "error", str(e))
                progreso(f"  ✗ {p.codigo:<16} {e}")
        return self.cuenta

    def guardar_registro(self, carpeta: Path) -> Path:
        carpeta.mkdir(parents=True, exist_ok=True)
        ruta = carpeta / f"carga_{datetime.now():%Y%m%d_%H%M%S}.csv"
        with ruta.open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=["entidad", "clave", "accion", "detalle"])
            w.writeheader()
            w.writerows(self.registro)
        return ruta
