"""Panel web de GPI con la identidad del instituto (http://localhost:8090).

Es la cara del sistema para la coordinación: muestra qué requiere atención hoy, la ficha de cada
proyecto con su saldo y sus hitos, la carga por responsable y los correos que reciben los avisos.
Permite tres cambios sencillos sin entrar a OpenProject (marcar un hito cumplido, reabrirlo y
actualizar el estado y el saldo de un proyecto); todo se escribe en OpenProject mediante su API.
Lo único que guarda por su cuenta es la lista de correos adicionales (datos/destinatarios.json).
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import threading
import time
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

from . import acciones
from .cliente import ErrorOpenProject, OpenProject
from .config import RAIZ, Config
from .indicadores import avisos_recientes, calcular, pesos

TIPOS_LOGO = {".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
e = html.escape

MENSAJES = {
    "cumplido": "Listo: el hito quedó como cumplido y ya no generará avisos.",
    "reabierto": "El hito volvió a quedar pendiente.",
    "guardado": "Cambios guardados en el proyecto.",
    "correo_ok": "Correo agregado: recibirá los próximos avisos.",
    "correo_quitado": "Correo quitado de la lista.",
    "correo_mal": "!Ese correo no parece válido. Revísalo e inténtalo de nuevo.",
    "prueba_ok": "Correo de prueba enviado. Revisa la bandeja de entrada (y la carpeta de spam).",
    "prueba_mal": "!No se pudo enviar el correo de prueba. Revisa la configuración SMTP del archivo .env.",
    "clave_mal": "!El usuario o la clave no son correctos.",
}


def ruta_logo():
    for ext in TIPOS_LOGO:
        r = RAIZ / "config" / f"logo{ext}"
        if r.exists():
            return r
    return None


def _fecha(iso) -> str:
    try:
        return date.fromisoformat(str(iso)[:10]).strftime("%d-%m-%Y")
    except (TypeError, ValueError):
        return "—"


def fecha_larga(d: date) -> str:
    return f"{DIAS[d.weekday()].capitalize()} {d.day} de {MESES[d.month - 1]} de {d.year}"


def _chip(dias: int) -> str:
    if dias < 0:
        return f'<span class="chip rojo">Vencido hace {-dias} d</span>'
    clase = "rojo" if dias <= 3 else "ambar" if dias <= 10 else "azul" if dias <= 15 else "gris"
    return f'<span class="chip {clase}">{"Vence hoy" if dias == 0 else f"En {dias} d"}</span>'


def semaforo(p: dict, ventana: int) -> tuple[str, str]:
    """(etiqueta, clase) del estado de seguimiento de un proyecto."""
    if p["cerrado"]:
        return "Cerrado", "gris"
    if p["vencidos"]:
        return "Con hitos vencidos", "rojo"
    if p.get("por_rendir") or (p["proximo"] and p["proximo"]["dias"] <= ventana):
        return "Requiere atención", "ambar"
    return "Al día", "verde"


CSS = """
:root{--p:#1f2933;--a:#e6007e;--bg:#f4f6f9;--card:#fff;--tx:#1f2933;--mut:#5f6b7a;--bd:#e2e7ee;--rojo:#d92d20;--ok:#067647}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--tx);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif}
a{color:inherit}a:hover{color:var(--a)}
header{background:#fff;border-bottom:1px solid var(--bd);position:sticky;top:0;z-index:5}
.barra{max-width:1200px;margin:0 auto;padding:10px 24px;display:flex;align-items:center;gap:22px;flex-wrap:wrap}
.logo{height:52px;width:auto;display:block}
.marca{font-weight:700;font-size:17px;line-height:1.2}.marca small{display:block;font-weight:400;font-size:12.5px;color:var(--mut)}
nav{display:flex;gap:4px;flex-wrap:wrap;flex:1}
nav a{white-space:nowrap;text-decoration:none;color:var(--mut);padding:8px 12px;border-radius:8px;font-size:14.5px;font-weight:500}
nav a:hover{background:var(--bg);color:var(--tx)}nav a.activo{background:var(--p);color:#fff}
.franja{height:4px;background:linear-gradient(90deg,#e6007e,#f39200,#ffd500,#3aaa35,#009fe3,#662483)}
main{max-width:1200px;margin:0 auto;padding:24px}
h1{font-size:24px;margin:0 0 2px}h2{font-size:17px;margin:0 0 4px}.sub{color:var(--mut);margin:0 0 18px}
.btn{display:inline-flex;align-items:center;gap:6px;background:var(--p);color:#fff;text-decoration:none;font:600 14px/1 inherit;
 padding:10px 16px;border-radius:9px;border:1px solid var(--p);cursor:pointer;white-space:nowrap}
.btn:hover{color:#fff;opacity:.9}.btn.sec{background:#fff;color:var(--tx);border-color:var(--bd)}.btn.sec:hover{color:var(--a);border-color:var(--a)}
.btn.ok{background:var(--ok);border-color:var(--ok)}.btn.peq{padding:6px 11px;font-size:13px;font-weight:500}
.btn.link{background:none;border:0;color:var(--mut);padding:4px 6px;font-weight:400;text-decoration:underline}
.porque{background:var(--card);border:1px solid var(--bd);border-left:5px solid var(--a);border-radius:12px;padding:14px 18px;margin-bottom:20px;color:#3e4c59}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:14px;margin-bottom:22px}
.kpi{display:block;text-decoration:none;background:var(--card);border:1px solid var(--bd);border-radius:14px;padding:15px 17px;position:relative;overflow:hidden;transition:transform .1s,box-shadow .1s}
.kpi:hover{transform:translateY(-2px);box-shadow:0 6px 16px rgba(16,24,40,.08);color:inherit}
.kpi:before{content:"";position:absolute;left:0;top:0;bottom:0;width:5px;background:var(--c,#1f2933)}
.kpi span{font-size:11.5px;color:var(--mut);text-transform:uppercase;letter-spacing:.5px}
.kpi b{display:block;font-size:26px;line-height:1.2;margin:4px 0 2px;font-variant-numeric:tabular-nums;white-space:nowrap}.kpi b.dinero{font-size:21px;padding-top:4px}.kpi small{color:var(--mut);font-size:12.5px}
.rej{display:grid;grid-template-columns:repeat(12,1fr);gap:18px}
section{background:var(--card);border:1px solid var(--bd);border-radius:14px;padding:18px 20px;grid-column:span 12;min-width:0}
section.m{grid-column:span 6}@media(max-width:900px){section.m{grid-column:span 12}}
section>p{margin:0 0 12px;color:var(--mut);font-size:13.5px}
.tabla{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:14px}
th{text-align:left;font-size:11.5px;text-transform:uppercase;letter-spacing:.4px;color:var(--mut);font-weight:600;padding:8px 10px;border-bottom:1px solid var(--bd);white-space:nowrap}
td{padding:10px;border-bottom:1px solid var(--bd);vertical-align:middle}tr:last-child td{border-bottom:0}tbody tr:hover{background:#f9fafb}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}td.acc{text-align:right;white-space:nowrap}
.chip{display:inline-block;border-radius:999px;padding:2px 10px;font-size:12.5px;font-weight:600;white-space:nowrap}
.chip.rojo{background:#fee4e2;color:#b42318}.chip.ambar{background:#fef0c7;color:#93370d}.chip.azul{background:#d1e9ff;color:#175cd3}
.chip.gris{background:#eaecf0;color:#344054}.chip.verde{background:#d1fadf;color:#067647}
.bar{height:8px;border-radius:999px;background:var(--bd);overflow:hidden;min-width:90px}.bar i{display:block;height:100%;background:#009fe3;border-radius:999px}
.bar.bajo i{background:var(--rojo)}.bar.medio i{background:#f39200}.bar.gr{height:12px}
.mut{color:var(--mut);font-size:13px}
input,select{padding:9px 12px;border:1px solid var(--bd);border-radius:9px;background:#fff;color:var(--tx);font:inherit;min-width:0}
input:focus,select:focus{outline:2px solid #009fe3;outline-offset:0;border-color:#009fe3}
.cab-pag{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;flex-wrap:wrap}.cab-pag h1{margin-bottom:2px}
.anio{margin:0 0 14px}.anio label{font-size:13px;color:var(--mut,#52606d)}.anio select{margin-left:6px}
.desc-p{white-space:pre-line}.dh{font-size:12px;color:#52606d;display:block;margin-top:2px}
.filtros{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:12px}.filtros input[type=search]{flex:1;min-width:220px}
form.en{display:inline}
.aviso{padding:11px 16px;border-radius:10px;margin-bottom:18px;font-size:14.5px}.aviso.ok{background:#d1fadf;color:#05603a}.aviso.mal{background:#fee4e2;color:#b42318}
.vacio{padding:26px;text-align:center;color:var(--mut)}.vacio b{display:block;color:var(--tx);font-size:16px;margin-bottom:2px}
.cab-ficha{display:flex;gap:16px;align-items:flex-start;justify-content:space-between;flex-wrap:wrap;margin-bottom:18px}
.migas{font-size:13.5px;color:var(--mut);margin-bottom:6px}.migas a{color:var(--mut)}
.montos{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin-bottom:14px}@media(max-width:700px){.montos{grid-template-columns:1fr}}
.monto{border:1px solid var(--bd);border-radius:12px;padding:14px 16px}.monto span{font-size:12px;color:var(--mut);text-transform:uppercase;letter-spacing:.4px}
.monto b{display:block;font-size:19px;font-variant-numeric:tabular-nums;margin-top:2px;white-space:nowrap}
dl{display:grid;grid-template-columns:auto 1fr;gap:8px 18px;margin:0;font-size:14.5px}dt{color:var(--mut)}dd{margin:0}
.linea{list-style:none;margin:0;padding:0}
.linea li{display:grid;grid-template-columns:18px 1fr auto;gap:12px;padding:12px 0;border-bottom:1px solid var(--bd);align-items:center}.linea li:last-child{border-bottom:0}
.punto{width:14px;height:14px;border-radius:50%;background:#d0d5dd;box-shadow:0 0 0 4px #f2f4f7}
.punto.ok{background:#3aaa35;box-shadow:0 0 0 4px #d1fadf}.punto.rojo{background:var(--rojo);box-shadow:0 0 0 4px #fee4e2}.punto.ambar{background:#f39200;box-shadow:0 0 0 4px #fef0c7}
.linea b{font-weight:600}.linea .mut{display:block}
.pasos{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:14px;counter-reset:p}
.paso{border:1px solid var(--bd);border-radius:12px;padding:16px;counter-increment:p}
.paso:before{content:counter(p);display:inline-grid;place-items:center;width:28px;height:28px;border-radius:50%;background:var(--a);color:#fff;font-weight:700;margin-bottom:8px}
.paso h3{margin:0 0 4px;font-size:15.5px}.paso p{margin:0;color:var(--mut);font-size:14px}
code{background:#f2f4f7;border-radius:6px;padding:1px 6px;font-size:13px}
.escalera{display:flex;gap:8px;flex-wrap:wrap;margin:6px 0 2px}.escalera div{flex:1;min-width:110px;border:1px solid var(--bd);border-radius:10px;padding:10px 12px;text-align:center}
.escalera b{display:block;font-size:20px}.escalera small{color:var(--mut)}.escalera .esc{border-color:#f5b7d3;background:#fdf2f8}
.login{max-width:380px;margin:9vh auto;background:#fff;border:1px solid var(--bd);border-radius:16px;padding:30px;text-align:center}
.login img{height:80px;margin-bottom:10px}.login input{width:100%;margin:14px 0}.login .btn{width:100%;justify-content:center}
footer{max-width:1200px;margin:0 auto;padding:4px 24px 30px;color:var(--mut);font-size:12.5px}
.err{background:#fee4e2;color:#b42318;padding:14px 18px;border-radius:10px;margin-bottom:18px}
@media(max-width:760px){main{padding:16px}.barra{gap:10px;padding:10px 16px}.logo{height:42px}nav{order:3;flex:0 0 100%;flex-wrap:nowrap;overflow-x:auto}
 .barra>.btn.sec{display:none}.kpis{grid-template-columns:1fr 1fr;gap:10px}.kpi{padding:12px 13px}.kpi b{font-size:21px}.kpi b.dinero{font-size:16px}
 .porque{font-size:14px}td.acc .btn{padding:6px 9px}h1{font-size:21px}}
td.nw{white-space:nowrap}
@media print{header,nav,.btn,form,footer{display:none!important}body{background:#fff}}
"""

JS = """
document.querySelectorAll('form[data-confirma]').forEach(f=>f.addEventListener('submit',ev=>{if(!confirm(f.dataset.confirma))ev.preventDefault()}));
const filtrar=()=>{const q=(document.getElementById('q')||{}).value||'';const fu=(document.getElementById('ffuente')||{}).value||'';
 const es=(document.getElementById('festado')||{}).value||'';const v=q.toLowerCase();
 document.querySelectorAll('[data-filtrable] tbody tr').forEach(r=>{const ok=r.textContent.toLowerCase().includes(v)&&(!fu||r.dataset.fuente===fu)&&(!es||r.dataset.estado===es);r.style.display=ok?'':'none'})};
['q','ffuente','festado'].forEach(i=>{const el=document.getElementById(i);el&&el.addEventListener('input',filtrar)});
setTimeout(()=>{if(!document.querySelector('input:focus,select:focus'))location.reload()},600000);
"""


class Vista:
    """Construye las páginas del panel. B es el prefijo de ruta cuando el panel está detrás del proxy."""

    def __init__(self, cfg: Config, sesion=None):
        self.cfg = cfg
        self.sesion = sesion
        self._hilo = threading.local()
        self.B = cfg.panel_base
        pn = cfg.panel
        self.titulo = pn.get("titulo", "Gestor de Proyectos")
        self.inst = pn.get("institucion", "iDEA UFRO")
        self.mon = pn.get("moneda", "$")
        self.css = CSS.replace("--p:#1f2933", f"--p:{pn.get('color_principal', '#1f2933')}").replace("--a:#e6007e", f"--a:{pn.get('color_acento', '#e6007e')}")

    @property
    def usuario_actual(self) -> str:
        return getattr(self._hilo, "login", "")

    @usuario_actual.setter
    def usuario_actual(self, login: str) -> None:
        self._hilo.login = login

    def url(self, ruta: str) -> str:
        return self.B + ruta

    # ------------------------------------------------------------ estructura común
    def pagina(self, titulo: str, activo: str, cuerpo: str, mensaje: str = "", con_menu: bool = True) -> str:
        logo = f'<img class="logo" src="{self.url("/logo")}" alt="{e(self.inst)}">' if ruta_logo() else f"<b>{e(self.inst)}</b>"
        menu = ""
        if con_menu:
            enlaces = [("inicio", "/", "Inicio"), ("proyectos", "/proyectos", "Proyectos"), ("equipo", "/equipo", "Responsables"),
                       ("correos", "/correos", "Correos y avisos"), ("ayuda", "/ayuda", "Ayuda")]
            nav = "".join(f'<a href="{self.url(r)}" class="{"activo" if k == activo else ""}">{t}</a>' for k, r, t in enlaces)
            protegido = self.sesion.protegido if self.sesion is not None else bool(self.cfg.panel_clave)
            quien = ""
            if self.usuario_actual:
                quien = f'<span class="mut" title="Sesión iniciada">{e(self.cfg.cuentas_panel.nombre(self.usuario_actual))}</span>'
            salir = (f'{quien}<form class="en" method="post" action="{self.url("/salir")}"><button class="btn link" type="submit">Salir</button></form>'
                     if protegido else "")
            menu = (f'<nav>{nav}</nav><a class="btn sec peq" href="{e(self.cfg.op_url_publica)}/projects" target="_blank" rel="noopener">'
                    f'Abrir OpenProject</a>{salir}')
        cab = (f'<header><div class="barra"><a href="{self.url("/")}" style="text-decoration:none">{logo}</a>'
               f'<div class="marca">{e(self.titulo)}<small>Alertas tempranas · {e(self.inst)}</small></div>{menu}</div>'
               '<div class="franja"></div></header>')
        aviso = ""
        if mensaje:
            aviso = f'<div class="aviso {"mal" if mensaje.startswith("!") else "ok"}" role="status">{e(mensaje.lstrip("!"))}</div>'
        return (f'<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                f'<title>{e(titulo)} · {e(self.titulo)} {e(self.inst)}</title><link rel="icon" href="{self.url("/logo")}">'
                f'<style>{self.css}</style></head><body>{cab}<main>{aviso}{cuerpo}</main>'
                f'<footer>{e(self.titulo)} {e(self.inst)} · los datos se leen y se guardan en OpenProject.</footer>'
                f'<script>{JS}</script></body></html>')

    def error(self, detalle: str) -> str:
        return self.pagina("Sin conexión", "", f'<div class="err"><b>No se pudo leer la cartera.</b> {e(detalle)}</div>'
                           '<p class="mut">Verifica que OpenProject esté encendido con <code>./gpi estado</code>. La página se reintenta sola.</p>'
                           '<script>setTimeout(()=>location.reload(),30000)</script>')

    def login(self, mensaje: str = "") -> str:
        logo = f'<img src="{self.url("/logo")}" alt="{e(self.inst)}">' if ruta_logo() else f"<h2>{e(self.inst)}</h2>"
        aviso = f'<div class="aviso mal">{e(mensaje.lstrip("!"))}</div>' if mensaje else ""
        con_usuarios = self.sesion is not None and self.sesion.con_usuarios
        if con_usuarios:
            indicacion = "Entra con tu usuario y clave (los mismos de OpenProject)."
            campos = ('<input type="text" name="usuario" required autofocus autocomplete="username" aria-label="Usuario" placeholder="Usuario" style="margin-bottom:0">'
                      '<input type="password" name="clave" required autocomplete="current-password" aria-label="Clave" placeholder="Clave">')
        else:
            indicacion = "Ingresa la clave del panel."
            campos = '<input type="password" name="clave" required autofocus aria-label="Clave" placeholder="Clave">'
        cuerpo = (f'<div class="login">{logo}<h1 style="font-size:20px">{e(self.titulo)}</h1><p class="mut">{indicacion}</p>{aviso}'
                  f'<form method="post" action="{self.url("/login")}">{campos}'
                  '<button class="btn" type="submit">Entrar</button></form></div>')
        return (f'<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                f'<title>Entrar · {e(self.titulo)}</title><style>{self.css}</style></head><body><div class="franja"></div>{cuerpo}</body></html>')

    # ------------------------------------------------------------ piezas
    def _anios(self, d: dict, ruta: str) -> str:
        """Selector de año: filtra la cartera por los años de seguimiento de cada proyecto."""
        if not d.get("anios"):
            return ""
        ops = "".join(f'<option value="{a}" {"selected" if a == d.get("anio") else ""}>{a}</option>' for a in d["anios"])
        return (f'<form class="anio" method="get" action="{self.url(ruta)}"><label>Año '
                f'<select name="anio" onchange="this.form.submit()" aria-label="Filtrar por año">'
                f'<option value="">Todos los años</option>{ops}</select></label>'
                f'<noscript><button class="btn sec peq" type="submit">Ver</button></noscript></form>')

    def _barra(self, v, grande=False) -> str:
        if v is None:
            return '<span class="mut">—</span>'
        clase = "bajo" if v < 15 else "medio" if v < 40 else ""
        return f'<div class="bar {clase} {"gr" if grande else ""}" title="{v} %"><i style="width:{max(0, min(100, v))}%"></i></div>'

    def _ficha(self, p: dict) -> str:
        return self.url(f"/proyecto/{quote(p['identificador'])}")

    def _boton_cumplido(self, id_hito, volver: str) -> str:
        return (f'<form class="en" method="post" action="{self.url(f"/hito/{id_hito}/cumplido")}" '
                'data-confirma="¿Marcar este hito como cumplido hoy? Dejará de generar avisos.">'
                f'<input type="hidden" name="volver" value="{e(volver)}"><button class="btn ok peq" type="submit">Marcar cumplido</button></form>')

    def _filas_hitos(self, lista: list[dict], por_nombre: dict, volver: str) -> str:
        filas = []
        for h in lista:
            p = por_nombre.get(h["proyecto"])
            proyecto = f'<a href="{self._ficha(p)}">{e(h["proyecto"])}</a>' if p else e(h["proyecto"])
            filas.append(f'<tr><td>{_chip(h["dias"])}</td><td class="n">{_fecha(h["fecha"])}</td><td><b>{e(h["tipo"])}</b></td>'
                         f'<td>{proyecto}<div class="mut">{e(h["fuente"])}</div></td><td>{e(h["responsable"])}</td>'
                         f'<td class="acc">{self._boton_cumplido(h["id"], volver)}</td></tr>')
        return "".join(filas)

    # ------------------------------------------------------------ páginas
    def inicio(self, d: dict, mensaje: str = "") -> str:
        t, cfg, mon = d["totales"], self.cfg, self.mon
        hoy = date.fromisoformat(d["hoy"])
        ventana = t["ventana_dias"]
        hay_montos = t["proyectos_con_presupuesto"] > 0
        pct = t["porcentaje_saldo"]
        kpis = [("Proyectos vigentes", t["proyectos_vigentes"], f'de {t["proyectos"]} en la cartera', "/proyectos", "#1f2933"),
                ("Hitos vencidos", t["hitos_vencidos"], "requieren acción", "#atencion", "#d92d20"),
                (f"Vencen en {ventana} días", t["hitos_proximos"], "ya tienen aviso por correo", "#atencion", "#f39200"),
                ("Hitos pendientes", t["hitos_pendientes"], "en toda la cartera", "/proyectos", "#009fe3"),
                ("Por rendir o cerrar", t["proyectos_por_rendir"], f"terminan en {cfg.dias_por_rendir} días o ya terminaron", "#rendir", "#662483"),
                ("Saldo disponible", pesos(t["saldo_disponible"], mon) if hay_montos else "—",
                 (f"{pct:.1f} % del adjudicado".replace(".", ",") if pct is not None else "sin montos informados"), "/proyectos", "#3aaa35")]
        kp = "".join(f'<a class="kpi" style="--c:{c}" href="{self.url(r) if r.startswith("/") else r}"><span>{e(n)}</span>'
                     f'<b class="{"dinero" if str(v).startswith(mon) else ""}">{v}</b><small>{e(s)}</small></a>'
                     for n, v, s, r, c in kpis)
        por_nombre = {p["nombre"]: p for p in d["proyectos"]}
        atencion = [h for h in d["hitos"] if h["dias"] <= ventana]
        luego = [h for h in d["hitos"] if ventana < h["dias"] <= 30]
        if atencion:
            bloque = (f'<div class="tabla"><table><thead><tr><th>Plazo</th><th class="n">Fecha</th><th>Hito</th><th>Proyecto</th>'
                      f'<th>Responsable</th><th></th></tr></thead><tbody>{self._filas_hitos(atencion, por_nombre, "/")}</tbody></table></div>')
        else:
            bloque = f'<div class="vacio"><b>Todo al día</b>No hay hitos vencidos ni que venzan en los próximos {ventana} días.</div>'
        siguientes = ""
        if luego:
            siguientes = (f'<section><h2>Más adelante: próximos 30 días</h2><p>Todavía sin aviso; el primero sale a {max(cfg.escalones)} días del vencimiento.</p>'
                          f'<div class="tabla"><table><tbody>{self._filas_hitos(luego, por_nombre, "/")}</tbody></table></div></section>')
        rendir = [p for p in d["proyectos"] if p["por_rendir"]]
        filas_r = []
        for p in rendir:
            dt = p["dias_al_termino"]
            cuando = f'<span class="chip rojo">Terminó hace {-dt} d</span>' if dt < 0 else f'<span class="chip ambar">Termina en {dt} d</span>'
            hitos = f'<span class="chip rojo">{p["pendientes"]} hito(s) sin cumplir</span>' if p["pendientes"] else '<span class="chip verde">Hitos al día</span>'
            filas_r.append(f'<tr><td><a href="{self._ficha(p)}"><b>{e(p["nombre"])}</b></a><div class="mut">{e(p["identificador"].upper())} · {e(p["fuente"])}</div></td>'
                           f'<td>{cuando}</td><td class="n">{pesos(p["saldo"], mon)}</td><td>{hitos}</td>'
                           f'<td class="acc"><a class="btn sec peq" href="{self.url("/informe/" + quote(p["identificador"]))}">Informe de cierre</a></td></tr>')
        bloque_r = ("".join(filas_r) and f'<div class="tabla"><table><thead><tr><th>Proyecto</th><th>Término</th><th class="n">Saldo</th><th>Hitos</th><th></th></tr></thead>'
                    f'<tbody>{"".join(filas_r)}</tbody></table></div>') or '<div class="vacio"><b>Nada por rendir</b>Ningún proyecto termina en los próximos días.</div>'
        anio = f' · año {d["anio"]}' if d.get("anio") else ""
        cuerpo = f"""<div class="cab-pag"><div><h1>Resumen de la cartera</h1><p class="sub">{fecha_larga(hoy)}{anio}</p></div>{self._anios(d, "/")}</div>
<div class="porque"><b>¿Para qué sirve?</b> Reúne los proyectos adjudicados del instituto y avisa por correo, con anticipación, cada informe
y cada boleta de garantía que está por vencer, para que ningún plazo dependa de la memoria de una persona ni de una planilla.</div>
<div class="kpis">{kp}</div>
<div class="rej">
<section id="atencion"><h2>Requiere atención</h2><p>Hitos vencidos y los que vencen en los próximos {ventana} días. Cuando un hito se entrega, márcalo como cumplido y los avisos se detienen.</p>{bloque}</section>
{siguientes}
<section id="rendir"><h2>Por rendir o cerrar</h2><p>Proyectos que terminan en los próximos {cfg.dias_por_rendir} días o que ya terminaron y siguen abiertos. El informe de cierre reúne sus datos, el saldo y el cumplimiento de hitos como respaldo para la rendición.</p>{bloque_r}</section>
</div>"""
        return self.pagina("Inicio", "inicio", cuerpo, mensaje)

    def proyectos(self, d: dict, mensaje: str = "") -> str:
        mon, ventana, t = self.mon, d["totales"]["ventana_dias"], d["totales"]
        filas = []
        for p in d["proyectos"]:
            sem, cl = semaforo(p, ventana)
            porc = "—" if p["porcentaje_saldo"] is None else str(p["porcentaje_saldo"]).replace(".", ",") + " %"
            prox = (_chip(p["proximo"]["dias"]) + f' <span class="mut" style="display:inline">{e(p["proximo"]["tipo"])}</span>') if p["proximo"] else '<span class="mut">—</span>'
            filas.append(
                f'<tr data-fuente="{e(p["fuente"])}" data-estado="{e(p["estado"] or "")}"><td><a href="{self._ficha(p)}"><b>{e(p["nombre"])}</b></a>'
                f'<div class="mut">{e(p["identificador"].upper())} · {e(p["fuente"])} · {e(p["estado"] or "—")}'
                f'{" · " + ", ".join(str(a) for a in p.get("anios", [])) if p.get("anios") else ""}</div></td>'
                f'<td><span class="chip {cl}">{sem}</span></td><td class="n">{pesos(p["presupuesto"], mon)}</td>'
                f'<td class="n"><b>{pesos(p["saldo"], mon)}</b></td><td>{self._barra(p["porcentaje_saldo"])}</td><td class="n">{porc}</td>'
                f'<td>{prox}</td><td class="acc"><a class="btn sec peq" href="{self._ficha(p)}">Ver ficha</a></td></tr>')
        tabla = ("".join(filas) and f'<div class="tabla"><table data-filtrable><thead><tr><th>Proyecto</th><th>Seguimiento</th><th class="n">Adjudicado</th>'
                 f'<th class="n">Saldo disponible</th><th>Disponible</th><th class="n">%</th><th>Próximo hito</th><th></th></tr></thead><tbody>{"".join(filas)}</tbody></table></div>') \
            or '<div class="vacio"><b>Aún no hay proyectos</b>Carga la planilla del instituto con <code>./gpi cargar datos/planilla.csv</code>.</div>'
        fuentes = "".join(f'<option>{e(f["fuente"])}</option>' for f in d["por_fuente"])
        estados = "".join(f'<option>{e(x["estado"])}</option>' for x in d["por_estado"])
        resumen = " · ".join(f'{e(x["estado"])}: <b>{x["proyectos"]}</b>' for x in d["por_estado"])
        total = pesos(t["presupuesto_adjudicado"], mon) if t["proyectos_con_presupuesto"] else "—"
        anio = f' del año {d["anio"]}' if d.get("anio") else ""
        cuerpo = f"""<div class="cab-pag"><div><h1>Proyectos</h1><p class="sub">{t["proyectos"]} proyectos{anio} · {resumen} · {total} adjudicados</p></div>{self._anios(d, "/proyectos")}</div>
<section><div class="filtros"><input type="search" id="q" placeholder="Buscar por nombre, código o responsable" aria-label="Buscar proyecto">
<select id="ffuente" aria-label="Fuente"><option value="">Todas las fuentes</option>{fuentes}</select>
<select id="festado" aria-label="Estado"><option value="">Todos los estados</option>{estados}</select></div>{tabla}</section>"""
        return self.pagina("Proyectos", "proyectos", cuerpo, mensaje)

    def ficha(self, d: dict, inf: dict, mensaje: str = "") -> str:
        p, r, mon, cfg = inf["proyecto"], inf["resumen"], self.mon, self.cfg
        hoy = date.fromisoformat(inf["hoy"])
        sem, cl = semaforo(p, d["totales"]["ventana_dias"])
        volver = f"/proyecto/{p['identificador']}"
        dt = p["dias_al_termino"]
        termino = _fecha(p["termino"]) + ("" if dt is None else f' <span class="mut" style="display:inline">({"terminó hace " + str(-dt) + " días" if dt < 0 else "faltan " + str(dt) + " días"})</span>')
        items = []
        for h in inf["hitos"]:
            fecha = date.fromisoformat(h["fecha"])
            dias = (fecha - hoy).days
            if h["cerrado"]:
                punto, accion = "ok", (f'<form class="en" method="post" action="{self.url(f"/hito/{h["id"]}/reabrir")}" data-confirma="¿Volver a dejar este hito como pendiente?">'
                                       f'<input type="hidden" name="volver" value="{e(volver)}"><button class="btn link" type="submit">Reabrir</button></form>')
            else:
                punto = "rojo" if dias < 0 else "ambar" if dias <= d["totales"]["ventana_dias"] else ""
                accion = self._boton_cumplido(h["id"], volver)
            items.append(f'<li><span class="punto {punto}"></span><div><b>{e(h["tipo"])}</b> · {_fecha(h["fecha"])}'
                         + (f'<span class="dh">{e(h["descripcion"])}</span>' if h.get("descripcion") else "") +
                         f'<span class="mut">{e(h["estado"])} · {e(h["responsable"])}</span></div>'
                         f'<div>{accion} <a class="btn link" href="{e(h["url"])}" target="_blank" rel="noopener">Documentos</a></div></li>')
        linea = f'<ul class="linea">{"".join(items)}</ul>' if items else '<div class="vacio">El proyecto no tiene hitos registrados.</div>'
        opciones = "".join(f'<option {"selected" if x == p["estado"] else ""}>{e(x)}</option>' for x in cfg.estados_proyecto)
        saldo_val = "" if p["saldo"] is None else f'{p["saldo"]:,}'.replace(",", ".")
        porc = "" if p["porcentaje_saldo"] is None else f'{p["porcentaje_saldo"]} % del adjudicado'.replace(".", ",")
        cuerpo = f"""<div class="migas"><a href="{self.url('/proyectos')}">Proyectos</a> › {e(p["identificador"].upper())}</div>
<div class="cab-ficha"><div><h1>{e(p["nombre"])}</h1><p class="sub" style="margin:4px 0 0">{e(p["identificador"].upper())} · {e(p["fuente"])} ·
<span class="chip azul">{e(p["estado"] or "—")}</span> <span class="chip {cl}">{sem}</span></p></div>
<div style="display:flex;gap:8px;flex-wrap:wrap"><a class="btn" href="{self.url('/informe/' + quote(p['identificador']))}">Informe de cierre</a>
<a class="btn sec" href="{e(p["url"])}" target="_blank" rel="noopener">Abrir en OpenProject</a></div></div>
<div class="rej">
<section class="m"><h2>Presupuesto</h2><p>Montos que informa el ejecutor. GPI no registra gastos.</p>
<div class="montos"><div class="monto"><span>Adjudicado</span><b>{pesos(p["presupuesto"], mon)}</b></div>
<div class="monto"><span>Ejecutado</span><b>{pesos(p["ejecutado"], mon)}</b></div>
<div class="monto"><span>Saldo disponible</span><b>{pesos(p["saldo"], mon)}</b></div></div>
{self._barra(p["porcentaje_saldo"], True)}<p class="mut" style="margin:6px 0 0">{porc}</p></section>
<section class="m"><h2>Datos del proyecto</h2><p>Registrados desde la planilla del instituto.</p><dl><dt>Investigador responsable</dt><dd>{e(p["responsable"] or "—")}</dd>
<dt>Ejecutor</dt><dd>{e(p["ejecutor"] or "—")}</dd><dt>Inicio</dt><dd>{_fecha(p.get("inicio"))}</dd><dt>Término</dt><dd>{termino}</dd>
<dt>Año</dt><dd>{", ".join(str(a) for a in p.get("anios", [])) or "—"}</dd>
<dt>Hitos</dt><dd>{r["cumplidos"]} cumplidos de {r["total"]} · {r["pendientes"]} pendientes</dd></dl></section>
{f'<section class="m"><h2>Descripción</h2><p class="desc-p">{e(p["descripcion"])}</p></section>' if p.get("descripcion") else ""}
<section class="m"><h2>Hitos</h2><p>Ordenados por fecha. Los documentos de respaldo se adjuntan en OpenProject.</p>{linea}</section>
<section class="m"><h2>Actualizar estado y saldo</h2><p>Cuando el ejecutor informe un nuevo saldo, o el proyecto cambie de etapa, regístralo aquí.
Al pasar a Cierre, el proyecto deja de generar avisos.</p>
<form method="post" action="{self.url('/proyecto/' + quote(p['identificador']) + '/actualizar')}" style="display:grid;gap:12px;max-width:380px">
<label>Estado del proyecto<br><select name="estado" style="width:100%">{opciones}</select></label>
<label>Saldo disponible (pesos)<br><input name="saldo" inputmode="numeric" value="{saldo_val}" placeholder="Ej.: 12.500.000" style="width:100%"></label>
<input type="hidden" name="presupuesto" value="{p['presupuesto'] if p['presupuesto'] is not None else ''}">
<div><button class="btn" type="submit">Guardar cambios</button></div></form></section>
</div>"""
        return self.pagina(p["nombre"], "proyectos", cuerpo, mensaje)

    def equipo(self, d: dict, mensaje: str = "") -> str:
        tope = max((c["pendientes"] for c in d["carga"]), default=1) or 1
        filas = "".join(
            f'<tr><td><b>{e(c["responsable"])}</b></td><td class="n">{c["proyectos"]}</td><td class="n">{c["pendientes"]}</td>'
            f'<td style="width:28%"><div class="bar"><i style="width:{round(100 * c["pendientes"] / tope)}%"></i></div></td>'
            f'<td class="n">{c["proximos"]}</td><td class="n">{f"""<span class="chip rojo">{c["vencidos"]}</span>""" if c["vencidos"] else "0"}</td></tr>'
            for c in d["carga"]) or '<tr><td colspan="6" class="vacio">Sin hitos pendientes.</td></tr>'
        mon = self.mon
        fuentes = "".join(
            f'<tr><td><b>{e(f["fuente"])}</b></td><td class="n">{f["proyectos"]}</td><td class="n">{pesos(f["presupuesto"], mon) if f["presupuesto"] else "—"}</td>'
            f'<td class="n">{pesos(f["saldo"], mon) if f["presupuesto"] else "—"}</td></tr>' for f in d["por_fuente"])
        anio = f' Año {d["anio"]}.' if d.get("anio") else ""
        cuerpo = f"""<div class="cab-pag"><div><h1>Responsables y fuentes</h1><p class="sub">Cómo se reparte el trabajo pendiente y el presupuesto de la cartera.{anio}</p></div>{self._anios(d, "/equipo")}</div>
<div class="rej"><section><h2>Carga por responsable</h2><p>Hitos sin cumplir de cada persona; «por vencer» son los de los próximos {d["totales"]["ventana_dias"]} días.</p>
<div class="tabla"><table><thead><tr><th>Responsable</th><th class="n">Proyectos</th><th class="n">Pendientes</th><th></th><th class="n">Por vencer</th><th class="n">Vencidos</th></tr></thead><tbody>{filas}</tbody></table></div></section>
<section><h2>Por fuente de financiamiento</h2><p>Proyectos, presupuesto adjudicado y saldo disponible de cada fuente.</p>
<div class="tabla"><table><thead><tr><th>Fuente</th><th class="n">Proyectos</th><th class="n">Adjudicado</th><th class="n">Saldo disponible</th></tr></thead><tbody>{fuentes}</tbody></table></div></section></div>"""
        return self.pagina("Responsables", "equipo", cuerpo, mensaje)

    def correos(self, d: dict | None, mensaje: str = "") -> str:
        cfg = self.cfg
        lista = "".join(
            f'<tr><td>{e(c)}</td><td class="acc"><form class="en" method="post" action="{self.url("/destinatarios/quitar")}" data-confirma="¿Quitar {e(c)} de la lista?">'
            f'<input type="hidden" name="correo" value="{e(c)}"><button class="btn sec peq" type="submit">Quitar</button></form></td></tr>'
            for c in cfg.destinatarios()) or '<tr><td colspan="2" class="vacio">Sin correos adicionales: cada aviso llega al responsable del hito y, si es urgente, a la coordinación.</td></tr>'
        pasos = sorted(cfg.escalones, reverse=True)
        escalera = "".join(
            f'<div class="{"esc" if x <= cfg.escalar_desde else ""}"><b>{x} {"día" if x == 1 else "días"}</b><small>{"responsable + coordinación" if x <= cfg.escalar_desde else "responsable"}</small></div>'
            for x in pasos) + f'<div class="esc"><b>Vencido</b><small>cada {cfg.repetir_vencidos} días, con copia a coordinación</small></div>'
        def clase(x):
            c = x.get("clase", "")
            if c == "previo" and x.get("escalon"):
                return f'<span class="chip {"rojo" if int(x["escalon"]) <= cfg.escalar_desde else "azul"}">{e(str(x["escalon"]))} días antes</span>'
            return {"vencido": '<span class="chip rojo">Vencido</span>', "resumen": '<span class="chip gris">Resumen semanal</span>'}.get(c, e(c))
        filas_a = "".join(
            f'<tr><td class="n">{_fecha(x.get("enviado_en", ""))} {e(x.get("enviado_en", "")[11:16])}</td><td class="nw">{clase(x)}</td><td class="nw">{e(x.get("tipo", ""))}</td>'
            f'<td>{e(x.get("proyecto", "")) or "<span class=mut>cartera completa</span>"}</td><td>{e(x.get("destinatario", ""))}</td>'
            f'<td>{e(x.get("resultado", ""))}</td></tr>' for x in avisos_recientes(25)) or '<tr><td colspan="6" class="vacio">Todavía no se envían avisos.</td></tr>'
        cuerpo = f"""<h1>Correos y avisos</h1><p class="sub">Quién recibe los avisos y cuándo.</p>
<div class="rej"><section><h2>Cuándo se avisa</h2><p>Cada hito sin cumplir genera un correo en cada uno de estos momentos. Los avisos se detienen al marcarlo como cumplido o al cerrar el proyecto.</p>
<div class="escalera">{escalera}</div></section>
<section class="m"><h2>Correos adicionales</h2><p>Estas direcciones reciben todos los avisos, además del responsable de cada hito.</p>
<form class="filtros" method="post" action="{self.url('/destinatarios')}"><input type="email" name="correo" required maxlength="120" placeholder="nombre@ufrontera.cl" aria-label="Correo electrónico" style="flex:1">
<button class="btn" type="submit">Agregar</button></form><div class="tabla"><table><tbody>{lista}</tbody></table></div></section>
<section class="m"><h2>Probar el correo</h2><p>Envía un mensaje de prueba a la coordinación y a los correos adicionales para confirmar que los avisos salen del servidor.</p>
<form method="post" action="{self.url('/correo-prueba')}"><button class="btn sec" type="submit">Enviar correo de prueba</button></form>
<p class="mut" style="margin-top:12px">Coordinación: {e(", ".join(cfg.coordinacion))}</p></section>
<section><h2>Últimos avisos enviados</h2><p>Registro de los correos emitidos por el gestor.</p>
<div class="tabla"><table><thead><tr><th class="n">Enviado</th><th>Aviso</th><th>Hito</th><th>Proyecto</th><th>Destinatario</th><th>Resultado</th></tr></thead><tbody>{filas_a}</tbody></table></div></section></div>"""
        return self.pagina("Correos y avisos", "correos", cuerpo, mensaje)

    def ayuda(self) -> str:
        pasos = [
            ("Revisa el inicio", "La sección «Requiere atención» muestra los hitos vencidos y los que vencen pronto. Es lo primero que conviene mirar cada día."),
            ("Marca lo que se entregó", "Cuando llega un informe o se renueva una boleta, pulsa «Marcar cumplido». El hito queda registrado con la fecha de hoy y deja de enviar avisos."),
            ("Adjunta el respaldo", "Con «Documentos» se abre el hito en OpenProject, donde se adjunta el informe o la boleta para que quede todo en un solo lugar."),
            ("Actualiza el saldo", "En la ficha del proyecto se registra el saldo que informa el ejecutor y la etapa del proyecto. Al pasar a Cierre, el proyecto deja de generar avisos."),
            ("Prepara la rendición", "Para los proyectos que terminan, el «Informe de cierre» reúne datos, saldo y cumplimiento de hitos en una hoja que se imprime o se guarda como PDF."),
            ("Define quién recibe avisos", "En «Correos y avisos» se agregan las direcciones que deben recibir todos los avisos, además del responsable de cada hito."),
        ]
        bloques = "".join(f'<div class="paso"><h3>{e(t)}</h3><p>{e(x)}</p></div>' for t, x in pasos)
        preguntas = [
            ("No me llegó un aviso", "Revisa la carpeta de spam y que el responsable del hito tenga un correo registrado. En «Correos y avisos» puedes enviar un correo de prueba."),
            ("¿Cómo se cargan proyectos nuevos?", "Se agregan a la planilla del instituto y se ejecuta ./gpi cargar con ella. La carga no duplica lo que ya existe."),
            ("¿Qué pasa si vuelvo a cargar la planilla?", "La planilla se toma como fuente: si trae un saldo o un estado distinto al registrado en el panel, se usa el de la planilla."),
            ("¿El gestor lleva la contabilidad del proyecto?", "No. Solo muestra el presupuesto adjudicado y el saldo que informa el ejecutor. La rendición de gastos se hace ante la entidad financiadora."),
        ]
        faq = "".join(f'<details style="border-bottom:1px solid var(--bd);padding:10px 0"><summary style="cursor:pointer;font-weight:600">{e(q)}</summary>'
                      f'<p class="mut" style="margin:8px 0 0;font-size:14px">{e(a)}</p></details>' for q, a in preguntas)
        cuerpo = f"""<h1>Cómo usar el gestor</h1><p class="sub">Seis pasos cubren el trabajo del día a día.</p>
<section style="margin-bottom:18px"><div class="pasos">{bloques}</div></section><section><h2>Preguntas frecuentes</h2>{faq}</section>"""
        return self.pagina("Ayuda", "ayuda", cuerpo)


def calendario(d: dict) -> str:
    """Hitos pendientes en formato iCalendar, para importarlos en el calendario del correo."""
    def txt(s):
        return str(s).replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;").replace("\n", " ")
    lineas = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//GPI//iDEA UFRO//ES", "CALSCALE:GREGORIAN", "X-WR-CALNAME:Hitos de la cartera"]
    sello = datetime.now().strftime("%Y%m%dT%H%M%S")
    for h in d["hitos"]:
        dia = h["fecha"].replace("-", "")
        lineas += ["BEGIN:VEVENT", f"UID:gpi-hito-{h['id']}@gpi", f"DTSTAMP:{sello}", f"DTSTART;VALUE=DATE:{dia}",
                   f"SUMMARY:{txt(h['tipo'] + ' · ' + h['proyecto'])}", f"DESCRIPTION:{txt('Responsable: ' + h['responsable'] + ' · ' + h['url'])}",
                   "BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:Hito por vencer", "TRIGGER:-P3D", "END:VALARM", "END:VEVENT"]
    return "\r\n".join(lineas + ["END:VCALENDAR", ""])


class Datos:
    """Caché de 60 s: el panel no consulta OpenProject en cada visita. Se invalida tras cada cambio."""

    def __init__(self, cfg: Config, vigencia: int = 60):
        self.cfg, self.vigencia, self._t, self._d, self._lock = cfg, vigencia, 0.0, None, threading.Lock()

    def op(self) -> OpenProject:
        return OpenProject(self.cfg.op_url, self.cfg.op_api_key)

    def leer(self, anio: int | None = None) -> dict:
        with self._lock:
            if not isinstance(self._d, dict) or "_por_anio" not in self._d or time.time() - self._t > self.vigencia:
                self._d = {"_por_anio": {}}
                self._t = time.time()
            cache = self._d["_por_anio"]
            if anio not in cache:
                cache[anio] = calcular(self.op(), self.cfg, anio=anio)
            return cache[anio]

    def invalidar(self) -> None:
        with self._lock:
            self._d = None


class Sesion:
    """Sesión firmada (HMAC) que guarda el usuario. Con usuarios definidos se entra con usuario y clave;
    sin usuarios, con la clave única GPI_PANEL_CLAVE; sin nada, el panel no pide acceso (solo uso local)."""

    DURACION = 12 * 3600

    def __init__(self, clave: str, usuarios=None):
        self.clave = clave.encode()
        self.usuarios = usuarios
        self.secreto = self.clave or os.urandom(32)

    @property
    def con_usuarios(self) -> bool:
        return bool(self.usuarios is not None and self.usuarios.hay())

    @property
    def protegido(self) -> bool:
        return self.con_usuarios or bool(self.clave)

    def _firma(self, vence: str, login: str) -> str:
        return hmac.new(self.secreto, f"gpi-panel|{vence}|{login}".encode(), hashlib.sha256).hexdigest()

    def emitir(self, login: str = "") -> str:
        vence = str(int(time.time()) + self.DURACION)
        return f"{vence}.{login}.{self._firma(vence, login)}"

    def usuario(self, valor: str) -> str | None:
        """Login de la sesión válida ('' si se entró con la clave única); None si no es válida."""
        if not self.protegido:
            return ""
        partes = (valor or "").split(".")
        if len(partes) != 3:
            return None
        vence, login, firma = partes
        if not (vence.isdigit() and int(vence) > time.time() and hmac.compare_digest(firma, self._firma(vence, login))):
            return None
        if self.con_usuarios and not login:
            return None
        return login

    def valida(self, valor: str) -> bool:
        return self.usuario(valor) is not None

    def entrar(self, login: str, clave: str) -> str | None:
        """Devuelve el login aceptado ('' con clave única) o None."""
        if self.con_usuarios:
            return self.usuarios.normalizar(login) if self.usuarios.verificar(login, clave) else None
        if self.clave and hmac.compare_digest(hashlib.sha256(clave.encode()).digest(), hashlib.sha256(self.clave).digest()):
            return ""
        return None


def crear_manejador(cfg: Config, datos: Datos):
    sesion = Sesion(cfg.panel_clave, cfg.cuentas_panel)
    vista = Vista(cfg, sesion)
    B = cfg.panel_base

    class M(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _enviar(self, codigo: int, tipo: str, cuerpo: bytes, extra: dict | None = None):
            self.send_response(codigo)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "same-origin")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(cuerpo)

        def _html(self, texto: str, codigo: int = 200):
            self._enviar(codigo, "text/html; charset=utf-8", texto.encode())

        def _ir(self, ruta: str, m: str = "", extra: dict | None = None):
            destino = B + (ruta if ruta.startswith("/") else "/")
            if m:
                destino += ("&" if "?" in destino else "?") + f"m={m}"
            self._enviar(303, "text/plain; charset=utf-8", b"", {"Location": destino, **(extra or {})})

        def _ruta(self) -> tuple[str, dict]:
            u = urlparse(self.path)
            ruta = u.path
            if B and ruta.startswith(B):
                ruta = ruta[len(B):] or "/"
            return ruta, parse_qs(u.query)

        def _cookie(self) -> str:
            for trozo in (self.headers.get("Cookie") or "").split(";"):
                k, _, v = trozo.strip().partition("=")
                if k == "gpi_sesion":
                    return v
            return ""

        def _anio(self, q: dict) -> tuple[int | None, dict]:
            """Año elegido en el selector (?anio=); se recuerda en una cookie para las demás páginas."""
            if "anio" in q:
                v = q["anio"][0].strip()
                anio = int(v) if v.isdigit() and len(v) == 4 else None
                cookie = f"gpi_anio={anio or ''}; Path={B or '/'}; SameSite=Lax; Max-Age={60 * 60 * 24 * 180}"
                return anio, {"Set-Cookie": cookie}
            for trozo in (self.headers.get("Cookie") or "").split(";"):
                k, _, v = trozo.strip().partition("=")
                if k == "gpi_anio" and v.isdigit() and len(v) == 4:
                    return int(v), {}
            return None, {}

        def _autorizado(self) -> bool:
            login = sesion.usuario(self._cookie())
            vista.usuario_actual = login or ""
            return login is not None

        def do_GET(self):
            ruta, q = self._ruta()
            mensaje = MENSAJES.get(q.get("m", [""])[0], "")
            if ruta == "/salud":
                return self._enviar(200, "text/plain; charset=utf-8", b"ok")
            if ruta == "/logo":
                r = ruta_logo()
                if not r:
                    return self._enviar(404, "text/plain; charset=utf-8", b"sin logo")
                return self._enviar(200, TIPOS_LOGO[r.suffix.lower()], r.read_bytes(), {"Cache-Control": "max-age=86400"})
            if ruta == "/login":
                return self._html(vista.login(mensaje))
            if not self._autorizado():
                return self._ir("/login")
            if ruta == "/ayuda":
                return self._html(vista.ayuda())
            anio, galleta = self._anio(q)
            try:
                d, error = datos.leer(anio), None
            except (ErrorOpenProject, OSError) as ex:
                d, error = None, str(ex)
            if ruta == "/datos.json":
                return self._enviar(200 if d else 503, "application/json; charset=utf-8",
                                    json.dumps(d or {"error": error}, ensure_ascii=False, indent=1).encode())
            if d is None:
                return self._html(vista.error(error or ""), 503)
            if ruta == "/":
                return self._enviar(200, "text/html; charset=utf-8", vista.inicio(d, mensaje).encode(), galleta)
            if ruta == "/proyectos":
                return self._enviar(200, "text/html; charset=utf-8", vista.proyectos(d, mensaje).encode(), galleta)
            if ruta == "/equipo":
                return self._enviar(200, "text/html; charset=utf-8", vista.equipo(d, mensaje).encode(), galleta)
            if ruta == "/correos":
                return self._html(vista.correos(d, mensaje))
            if ruta == "/calendario.ics":
                return self._enviar(200, "text/calendar; charset=utf-8", calendario(d).encode(),
                                    {"Content-Disposition": 'attachment; filename="hitos_gpi.ics"'})
            if ruta.startswith("/proyecto/") or ruta.startswith("/informe/"):
                from .informe import datos_informe, html_informe
                ident = unquote(ruta.split("/", 2)[2])
                try:
                    inf = datos_informe(datos.op(), cfg, ident)
                except (ErrorOpenProject, OSError) as ex:
                    return self._html(vista.error(str(ex)), 503)
                if inf is None:
                    return self._html(vista.pagina("No encontrado", "proyectos", '<div class="vacio"><b>Proyecto no encontrado</b>'
                                                   f'<a href="{B}/proyectos">Volver a la lista de proyectos</a></div>'), 404)
                if ruta.startswith("/informe/"):
                    return self._html(html_informe(cfg, inf, con_logo=bool(ruta_logo()), logo_src=B + "/logo",
                                                   volver=f"{B}/proyecto/{quote(inf['proyecto']['identificador'])}"))
                return self._html(vista.ficha(d, inf, mensaje))
            self._enviar(404, "text/plain; charset=utf-8", "no encontrado".encode())

        def do_POST(self):
            # Solo se aceptan formularios enviados desde el propio panel.
            origen = self.headers.get("Origin") or self.headers.get("Referer") or ""
            if origen and urlparse(origen).netloc != self.headers.get("X-Forwarded-Host", self.headers.get("Host", "")):
                return self._enviar(403, "text/plain; charset=utf-8", b"origen no permitido")
            largo = min(int(self.headers.get("Content-Length") or 0), 4000)
            f = {k: v[0] for k, v in parse_qs(self.rfile.read(largo).decode("utf-8", "replace")).items()}
            ruta, _ = self._ruta()
            segura = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
            if ruta == "/login":
                login = sesion.entrar(f.get("usuario", ""), f.get("clave", ""))
                if login is not None:
                    return self._ir("/", extra={"Set-Cookie": f"gpi_sesion={sesion.emitir(login)}; Path={B or '/'}; HttpOnly; SameSite=Lax{segura}"})
                time.sleep(1)
                return self._ir("/login", "clave_mal")
            if ruta == "/salir":
                return self._ir("/login", extra={"Set-Cookie": f"gpi_sesion=; Path={B or '/'}; Max-Age=0; HttpOnly; SameSite=Lax{segura}"})
            if not self._autorizado():
                return self._ir("/login")
            volver = f.get("volver", "/")
            volver = volver if volver.startswith("/") and not volver.startswith("//") else "/"
            try:
                if ruta == "/destinatarios":
                    return self._ir("/correos", "correo_ok" if cfg.agregar_destinatario(f.get("correo", "")) else "correo_mal")
                if ruta == "/destinatarios/quitar":
                    cfg.quitar_destinatario(f.get("correo", ""))
                    return self._ir("/correos", "correo_quitado")
                if ruta == "/correo-prueba":
                    from .avisos import enviar_smtp
                    para = list(cfg.destino_avisos) or list(cfg.coordinacion)
                    para += [c for c in cfg.destinatarios() if c not in para]
                    try:
                        enviar_smtp(cfg)("[GPI] Correo de prueba", para,
                                         "Si lees este mensaje, el gestor de proyectos puede enviar avisos desde el servidor.")
                        return self._ir("/correos", "prueba_ok")
                    except Exception:  # noqa: BLE001 - el detalle queda en los registros del servidor
                        return self._ir("/correos", "prueba_mal")
                partes = ruta.strip("/").split("/")
                if len(partes) == 3 and partes[0] == "hito" and partes[1].isdigit() and partes[2] in ("cumplido", "reabrir"):
                    if partes[2] == "cumplido":
                        acciones.marcar_cumplido(datos.op(), cfg, int(partes[1]))
                    else:
                        acciones.reabrir(datos.op(), int(partes[1]))
                    datos.invalidar()
                    return self._ir(volver, "cumplido" if partes[2] == "cumplido" else "reabierto")
                if len(partes) == 3 and partes[0] == "proyecto" and partes[2] == "actualizar":
                    ident = unquote(partes[1])
                    presupuesto = int(f["presupuesto"]) if f.get("presupuesto", "").isdigit() else None
                    saldo = acciones.monto(f["saldo"]) if f.get("saldo", "").strip() else None
                    acciones.actualizar_proyecto(datos.op(), cfg, ident, estado=f.get("estado") or None, saldo=saldo, presupuesto=presupuesto)
                    datos.invalidar()
                    return self._ir(f"/proyecto/{quote(ident)}", "guardado")
            except acciones.AccionInvalida as ex:
                MENSAJES["error_accion"] = "!" + str(ex).capitalize() + "."
                return self._ir(volver if ruta.startswith("/hito") else f"/proyecto/{quote(ruta.split('/')[2])}" if ruta.startswith("/proyecto/") else "/", "error_accion")
            except (ErrorOpenProject, OSError) as ex:
                return self._html(vista.error(f"OpenProject no aceptó el cambio: {ex}"), 502)
            self._enviar(404, "text/plain; charset=utf-8", "no encontrado".encode())
    return M


def servir(cfg: Config, puerto: int = 8090, anfitrion: str = "0.0.0.0") -> None:
    srv = ThreadingHTTPServer((anfitrion, puerto), crear_manejador(cfg, Datos(cfg)))
    n = len(cfg.cuentas_panel.listar())
    acceso = (f"con usuario y clave ({n} usuario(s))" if n else "con clave única" if cfg.panel_clave
              else "SIN CLAVE (crea un usuario con ./gpi usuario antes de publicarlo)")
    print(f"{datetime.now():%Y-%m-%d %H:%M} Panel GPI en el puerto {puerto}{cfg.panel_base or ''} · acceso {acceso} · "
          f"logo: {ruta_logo() or 'no hay (deja config/logo.png)'}", flush=True)
    srv.serve_forever()
