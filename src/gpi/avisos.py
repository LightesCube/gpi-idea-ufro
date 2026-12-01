"""Avisos extendidos y resumen semanal (RF-08, RF-11; componente C-03).

OpenProject avisa por fecha como máximo una semana antes. Este servicio envía un aviso por
correo en cada escalón configurado (por defecto a 15, 10, 5, 3 y 1 días del vencimiento),
siempre que el hito no esté cumplido ni el proyecto cerrado; repite el aviso de los hitos
vencidos cada 7 días y envía a la coordinación un resumen semanal. Cada envío queda en
resultados/registro_avisos.csv, que es además el instrumento de evaluación de H1.
"""
from __future__ import annotations

import csv
import html
import smtplib
from collections import defaultdict
from datetime import date, datetime
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path
from typing import Callable

from .cliente import ErrorOpenProject, OpenProject
from .config import RESULTADOS, Config
from .seguimiento import HitoVivo, hitos

CAMPOS = ["enviado_en", "clave", "clase", "escalon", "hito_id", "tipo", "proyecto", "fecha_hito", "dias", "destinatario", "resultado"]


def enviar_smtp(cfg: Config) -> Callable[..., str]:
    def enviar(asunto: str, para: list[str], cuerpo: str, html: str | None = None) -> str:
        if not cfg.smtp_host:
            return "simulado (sin SMTP configurado)"
        msg = EmailMessage()
        nombre = f"{cfg.panel.get('titulo', 'Gestor de Proyectos')} {cfg.panel.get('institucion', 'iDEA UFRO')}"
        remitente = cfg.remitente if "<" in cfg.remitente else formataddr((nombre, cfg.remitente))
        msg["Subject"], msg["From"], msg["To"] = asunto, remitente, ", ".join(para)
        msg.set_content(cuerpo)
        if html:
            msg.add_alternative(html, subtype="html")
        with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=30) as s:
            if cfg.smtp_tls:
                s.starttls()
            if cfg.smtp_user:
                s.login(cfg.smtp_user, cfg.smtp_pass)
            s.send_message(msg)
        return "enviado"
    return enviar


class Registro:
    def __init__(self, ruta: Path | None = None):
        self.ruta = ruta or RESULTADOS / "registro_avisos.csv"
        self.claves: set[str] = set()
        if self.ruta.exists():
            with self.ruta.open(encoding="utf-8-sig", newline="") as fh:
                self.claves = {f["clave"] for f in csv.DictReader(fh) if f.get("resultado", "").startswith(("enviado", "simulado"))}

    def _migrar(self) -> None:
        """Si el registro viene de una versión anterior (sin la columna escalon), se reescribe con el formato actual."""
        with self.ruta.open(encoding="utf-8-sig", newline="") as fh:
            lector = csv.DictReader(fh)
            if lector.fieldnames == CAMPOS:
                return
            filas = list(lector)
        with self.ruta.open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=CAMPOS, extrasaction="ignore")
            w.writeheader()
            w.writerows({c: f.get(c, "") for c in CAMPOS} for f in filas)

    def anotar(self, fila: dict) -> None:
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        nuevo = not self.ruta.exists()
        if not nuevo:
            self._migrar()
        with self.ruta.open("a", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=CAMPOS)
            if nuevo:
                w.writeheader()
            w.writerow(fila)
        if fila["resultado"].startswith(("enviado", "simulado")):
            self.claves.add(fila["clave"])


def _correo(op: OpenProject, h: HitoVivo) -> str | None:
    if not h.responsable_href:
        return None
    try:
        return op.usuario(h.responsable_href).get("email")
    except ErrorOpenProject:
        return None


def _cuando(dias: int) -> str:
    if dias < 0:
        return f"venció hace {-dias} día(s)"
    return "vence hoy" if dias == 0 else f"vence en {dias} día(s)"


def _nivel(dias: int) -> tuple[str, str]:
    """(etiqueta, color) según la urgencia, para el correo y el panel."""
    if dias < 0:
        return "Vencido", "#b42318"
    if dias <= 3:
        return "Urgente", "#d92d20"
    if dias <= 10:
        return "Próximo", "#b54708"
    return "Anticipado", "#175cd3"


def html_aviso(cfg: Config, h: HitoVivo, dias: int) -> str:
    etiqueta, color = _nivel(dias)
    e = html.escape
    principal = cfg.panel.get("color_principal", "#0b4a8f")
    marca = f"{cfg.panel.get('titulo', 'Gestor de Proyectos')} {cfg.panel.get('institucion', 'iDEA UFRO')}"
    filas = "".join(f'<tr><td style="padding:6px 12px 6px 0;color:#667085">{e(k)}</td><td style="padding:6px 0"><b>{e(v)}</b></td></tr>'
                    for k, v in (("Hito", h.tipo), ("Proyecto", h.proyecto), ("Fuente", h.fuente),
                                 ("Fecha comprometida", f"{h.fecha:%d-%m-%Y}"), ("Responsable", h.responsable),
                                 *((("Descripción", h.descripcion),) if h.descripcion else ())))
    return f"""<!DOCTYPE html><html lang="es"><body style="margin:0;background:#f2f4f7;font-family:Arial,Helvetica,sans-serif;color:#101828">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:24px">
<table role="presentation" width="560" cellpadding="0" cellspacing="0" style="background:#ffffff;border-radius:10px;overflow:hidden">
<tr><td style="background:{principal};color:#ffffff;padding:16px 24px;font-size:15px"><b>{e(marca)}</b></td></tr>
<tr><td style="padding:24px">
<span style="display:inline-block;background:{color};color:#ffffff;border-radius:999px;padding:4px 12px;font-size:12px">{etiqueta}</span>
<h1 style="font-size:20px;margin:14px 0 4px">{e(h.tipo)} {e(_cuando(dias))}</h1>
<p style="margin:0 0 16px;color:#475467">{e(h.proyecto)}</p>
<table role="presentation" cellpadding="0" cellspacing="0" style="font-size:14px">{filas}</table>
<p style="margin:22px 0 0"><a href="{e(h.url)}" style="background:{principal};color:#ffffff;text-decoration:none;padding:10px 18px;border-radius:6px;font-size:14px">Abrir el hito</a>
&nbsp; <a href="{e(cfg.panel_url)}" style="color:{principal};font-size:14px">Ver el panel de la cartera</a></p>
<p style="margin:22px 0 0;font-size:12px;color:#667085">Cuando el hito esté cumplido, cambie su estado a Cerrado y adjunte el respaldo: los avisos se detienen solos.
Recibirá un aviso a {", ".join(str(x) for x in sorted(cfg.escalones, reverse=True))} día(s) del vencimiento.</p>
<p style="margin:14px 0 0;font-size:12px;color:#667085"><b>¿Por qué recibe este correo?</b> Usted figura como responsable de este hito,
o como coordinación, en el Gestor de Proyectos del Instituto iDEA de la Universidad de La Frontera. El aviso solo informa un plazo:
no necesita responderlo y nunca se le pedirán datos bancarios ni personales. Si al abrir el enlace el navegador advierte que la conexión
no es privada, es porque el sitio usa un certificado propio: elija «Mostrar detalles» o «Avanzado» y luego «Visitar el sitio».</p>
</td></tr></table></td></tr></table></body></html>"""


def avisar(op: OpenProject, cfg: Config, hoy: date | None = None, enviar=None, registro: Registro | None = None) -> list[dict]:
    """Envía los avisos que correspondan hoy. Volver a ejecutar el mismo día no repite envíos.

    Un aviso por escalón (15, 10, 5, 3 y 1 días por defecto) mientras el hito siga abierto y el
    proyecto no esté cerrado. Si el servicio estuvo detenido, al volver envía solo el escalón vigente.
    """
    hoy = hoy or date.today()
    enviar = enviar or enviar_smtp(cfg)
    registro = registro or Registro()
    hechos: list[dict] = []
    for h in hitos(op, cfg):          # solo hitos abiertos de proyectos no cerrados
        dias = h.dias(hoy)
        escalon = cfg.escalon(dias)
        if escalon is not None:
            clase, clave = "previo", f"{h.id}|previo|{h.fecha.isoformat()}|{escalon}"
            asunto = f"[GPI] {h.tipo} de «{h.proyecto}» {_cuando(dias)}"
        elif dias < 0:
            if -dias > cfg.max_dias_vencido:      # vencido hace mucho (p. ej., historia cargada desde la planilla): sin correo
                continue
            periodo = (-dias - 1) // cfg.repetir_vencidos
            clase, clave = "vencido", f"{h.id}|vencido|{h.fecha.isoformat()}|{periodo}"
            asunto = f"[GPI] VENCIDO: {h.tipo} de «{h.proyecto}» {_cuando(dias)}"
        else:
            continue
        if clave in registro.claves:
            continue
        correo = _correo(op, h)
        para = list(cfg.destino_avisos) or ([correo] if correo else list(cfg.coordinacion))
        escalado = dias < 0 or dias <= cfg.escalar_desde
        if escalado and not cfg.destino_avisos:        # escalamiento: los avisos urgentes y vencidos van también a la coordinación
            para += [c for c in cfg.coordinacion if c not in para]
        para += [c for c in cfg.destinatarios() if c not in para]      # destinatarios agregados desde el panel
        if escalado and clase == "previo":
            asunto = asunto.replace("[GPI]", "[GPI] URGENTE:")
        cuerpo = (f"Hito: {h.tipo}\nProyecto: {h.proyecto} (fuente {h.fuente})\n"
                  + (f"Descripción: {h.descripcion}\n" if h.descripcion else "") +
                  f"Fecha comprometida: {h.fecha:%d-%m-%Y} — {_cuando(dias)}\nResponsable: {h.responsable}\n\n"
                  f"Abrir el hito: {h.url}\nPanel de la cartera: {cfg.panel_url}\n\n"
                  "Cuando esté cumplido, cambie su estado a Cerrado y adjunte el respaldo.\n"
                  "¿Por qué recibe este correo? Usted figura como responsable de este hito, o como coordinación, en el\n"
                  "Gestor de Proyectos del Instituto iDEA de la Universidad de La Frontera (GPI). El aviso solo informa un plazo:\n"
                  "no necesita responderlo y nunca se le pedirán datos bancarios ni personales.")
        try:
            try:
                resultado = enviar(asunto, para, cuerpo, html_aviso(cfg, h, dias))
            except TypeError:           # función de envío que solo acepta texto
                resultado = enviar(asunto, para, cuerpo)
        except (OSError, smtplib.SMTPException) as e:
            resultado = f"error: {e}"
        fila = {"enviado_en": datetime.now().isoformat(timespec="seconds"), "clave": clave, "clase": clase,
                "escalon": escalon if escalon is not None else "",
                "hito_id": h.id, "tipo": h.tipo, "proyecto": h.proyecto, "fecha_hito": h.fecha.isoformat(),
                "dias": dias, "destinatario": ", ".join(para), "resultado": resultado}
        registro.anotar(fila)
        hechos.append(fila)
    return hechos


def texto_resumen(pendientes: list[HitoVivo], hoy: date, horizonte: int) -> str:
    vencidos = [h for h in pendientes if h.dias(hoy) < 0]
    proximos = [h for h in pendientes if 0 <= h.dias(hoy) <= horizonte]
    lineas = [f"Resumen de la cartera al {hoy:%d-%m-%Y}", "",
              f"Hitos vencidos sin cumplir: {len(vencidos)}", f"Hitos que vencen en los próximos {horizonte} días: {len(proximos)}", ""]
    for titulo, grupo in (("VENCIDOS", vencidos), (f"PRÓXIMOS {horizonte} DÍAS", proximos)):
        if not grupo:
            continue
        lineas.append(titulo)
        for h in grupo:
            lineas.append(f"  {h.fecha:%d-%m-%Y}  {h.tipo:<20} {h.proyecto}  ·  {h.responsable}  ({_cuando(h.dias(hoy))})")
        lineas.append("")
    carga: dict[str, int] = defaultdict(int)
    for h in vencidos + proximos:
        carga[h.responsable] += 1
    if carga:
        lineas.append("CARGA POR RESPONSABLE (vencidos + próximos)")
        lineas += [f"  {n:>3}  {r}" for r, n in sorted(carga.items(), key=lambda x: -x[1])]
    if not vencidos and not proximos:
        lineas.append("Sin vencimientos en el período.")
    return "\n".join(lineas)


def resumen(op: OpenProject, cfg: Config, hoy: date | None = None, enviar=None, registro: Registro | None = None,
            forzar: bool = False) -> dict | None:
    """Envía el resumen semanal a la coordinación (una vez por semana ISO, salvo forzar=True)."""
    hoy = hoy or date.today()
    enviar = enviar or enviar_smtp(cfg)
    registro = registro or Registro()
    anio, semana, _ = hoy.isocalendar()
    clave = f"resumen|{anio}-S{semana:02d}"
    if clave in registro.claves and not forzar:
        return None
    horizonte = int(cfg.resumen.get("horizonte_dias", 30))
    cuerpo = texto_resumen(hitos(op, cfg), hoy, horizonte)
    from .indicadores import calcular, pesos     # import local: indicadores no depende de avisos
    d = calcular(op, cfg, hoy)
    t = d["totales"]
    if t["proyectos_con_presupuesto"]:
        cuerpo += (f"\n\nSALDO DISPONIBLE\n  Presupuesto adjudicado: {pesos(t['presupuesto_adjudicado'])}\n"
                   f"  Saldo disponible:       {pesos(t['saldo_disponible'])} ({t['porcentaje_saldo']} %)\n")
        cuerpo += "".join(f"  {pesos(p['saldo']):>16}  de {pesos(p['presupuesto']):>16}  {p['nombre']}\n"
                          for p in d["proyectos"] if p["presupuesto"] is not None and not p["cerrado"])
    cuerpo += f"\nPanel de la cartera: {cfg.panel_url}"
    try:
        resultado = enviar(f"[GPI] Resumen semanal de vencimientos — semana {semana} de {anio}", list(cfg.coordinacion), cuerpo)
    except (OSError, smtplib.SMTPException) as e:
        resultado = f"error: {e}"
    fila = {"enviado_en": datetime.now().isoformat(timespec="seconds"), "clave": clave, "clase": "resumen", "escalon": "", "hito_id": "",
            "tipo": "", "proyecto": "", "fecha_hito": "", "dias": "", "destinatario": ", ".join(cfg.coordinacion),
            "resultado": resultado}
    registro.anotar(fila)
    return {**fila, "cuerpo": cuerpo}
