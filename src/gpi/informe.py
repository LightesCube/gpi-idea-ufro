"""Informe de cierre de un proyecto, como respaldo para su rendición (RF-10).

Reúne en una página imprimible lo que GPI sabe del proyecto: sus datos, el presupuesto adjudicado,
el saldo disponible y el cumplimiento de cada hito. No registra gastos ni reemplaza la rendición
financiera que exige la entidad financiadora: entrega el respaldo de seguimiento que la acompaña.
"""
from __future__ import annotations

import html
import re
from datetime import date

from .cliente import OpenProject
from .config import Config
from .indicadores import calcular, pesos
from .seguimiento import hitos, proyectos_gpi

e = html.escape


def datos_informe(op: OpenProject, cfg: Config, identificador: str, hoy: date | None = None) -> dict | None:
    hoy = hoy or date.today()
    cartera = proyectos_gpi(op, cfg)
    href = next((h for h, p in cartera.items() if p["identificador"].lower() == identificador.lower()), None)
    if href is None:
        return None
    proyecto = next(p for p in calcular(op, cfg, hoy)["proyectos"] if p["identificador"] == cartera[href]["identificador"])
    filas = []
    for h in hitos(op, cfg, solo_abiertos=False, cartera=cartera):
        if h.proyecto_href != href:
            continue
        if h.cerrado:
            desfase = (h.cumplido_el - h.fecha).days if h.cumplido_el else None
            estado = "Cumplido" if desfase is None else ("Cumplido a tiempo" if desfase <= 0 else f"Cumplido con {desfase} día(s) de atraso")
        else:
            desfase = None
            estado = f"Vencido hace {-h.dias(hoy)} día(s)" if h.dias(hoy) < 0 else f"Pendiente (faltan {h.dias(hoy)} día(s))"
        filas.append({"id": h.id, "tipo": h.tipo, "fecha": h.fecha.isoformat(), "responsable": h.responsable, "cerrado": h.cerrado,
                      "cumplido_el": h.cumplido_el.isoformat() if h.cumplido_el else None, "desfase": desfase,
                      "estado": estado, "url": h.url, "descripcion": h.descripcion})
    cumplidos = [f for f in filas if f["cerrado"]]
    con_fecha = [f for f in cumplidos if f["desfase"] is not None]
    return {"hoy": hoy.isoformat(), "proyecto": proyecto, "hitos": filas,
            "resumen": {"total": len(filas), "cumplidos": len(cumplidos), "pendientes": len(filas) - len(cumplidos),
                        "a_tiempo": sum(f["desfase"] <= 0 for f in con_fecha), "con_fecha": len(con_fecha)}}


def _resumen(p: dict, d: dict, mon: str) -> str:
    """Resumen de lo realizado: la descripción del proyecto, un párrafo con sus cifras y la lista de hitos
    cumplidos y pendientes con su descripción."""
    r = d["resumen"]
    periodo = ""
    if p.get("inicio") and p.get("termino"):
        periodo = f", con ejecución entre el {_f(p['inicio'])} y el {_f(p['termino'])}"
    elif p.get("termino"):
        periodo = f", con término el {_f(p['termino'])}"
    frase = (f"El proyecto, financiado por {e(p['fuente'])}{periodo}, se encuentra en estado «{e(p['estado'] or 'sin estado')}» "
             f"y registra {r['total']} hito(s): {r['cumplidos']} cumplido(s) y {r['pendientes']} pendiente(s).")
    if p.get("presupuesto") is not None:
        frase += f" Su presupuesto adjudicado es de {pesos(p['presupuesto'], mon)}"
        frase += (f" y el saldo disponible informado es de {pesos(p['saldo'], mon)}." if p.get("saldo") is not None else ".")
    partes = []
    if p.get("descripcion"):
        def linea(x: str) -> str:
            m = re.match(r"^([A-ZÁÉÍÓÚÑ][^:]{2,40}):\s+(.+)$", x)       # «Instrumento: …» → clave en negrita
            return f"<p><b>{e(m.group(1))}:</b> {e(m.group(2))}</p>" if m else f"<p>{e(x)}</p>"
        texto = "".join(linea(x.strip()) for x in p["descripcion"].split("\n") if x.strip())
        partes.append(f'<div class="desc">{texto}</div>')
    partes.append(f"<p>{frase}</p>")

    def item(h, fecha):
        detalle = f' — {e(h["descripcion"])}' if h.get("descripcion") else ""
        return f'<li><b>{e(h["tipo"])}</b> ({fecha}){detalle}</li>'
    hechos = [item(h, _f(h["cumplido_el"] or h["fecha"])) for h in d["hitos"] if h["cerrado"]]
    faltan = [item(h, _f(h["fecha"])) for h in d["hitos"] if not h["cerrado"]]
    if hechos:
        partes.append(f'<h3>Lo realizado</h3><ul>{"".join(hechos)}</ul>')
    if faltan:
        partes.append(f'<h3>Lo pendiente</h3><ul>{"".join(faltan)}</ul>')
    return "".join(partes)


def _f(iso) -> str:
    try:
        return date.fromisoformat(str(iso)[:10]).strftime("%d-%m-%Y")
    except (TypeError, ValueError):
        return "—"


def html_informe(cfg: Config, d: dict, con_logo: bool = True, logo_src: str = "/logo", volver: str = "/") -> str:
    p, r, mon = d["proyecto"], d["resumen"], cfg.panel.get("moneda", "$")
    inst = cfg.panel.get("institucion", "iDEA UFRO")
    logo = f'<img src="{e(logo_src)}" alt="{e(inst)}" style="height:70px">' if con_logo else f"<b>{e(inst)}</b>"
    filas = "".join(
        f'<tr><td><b>{e(h["tipo"])}</b>' + (f'<div class="dh">{e(h["descripcion"])}</div>' if h.get("descripcion") else "") +
        f'</td><td>{_f(h["fecha"])}</td><td>{_f(h["cumplido_el"])}</td><td>{e(h["responsable"])}</td><td>{e(h["estado"])}</td></tr>'
        for h in d["hitos"]) or '<tr><td colspan="5">El proyecto no tiene hitos registrados.</td></tr>'
    pendientes = [h for h in d["hitos"] if not h["cerrado"]]
    aviso = (f'<p class="alerta"><b>Atención:</b> quedan {len(pendientes)} hito(s) sin cumplir. Conviene cerrarlos antes de presentar la rendición.</p>'
             if pendientes else '<p class="ok">Todos los hitos del proyecto están cumplidos.</p>')
    puntual = f'{r["a_tiempo"]} de {r["con_fecha"]}' if r["con_fecha"] else "—"
    porc = "—" if p["porcentaje_saldo"] is None else f'{p["porcentaje_saldo"]} %'.replace(".", ",")
    return f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Informe de cierre · {e(p["nombre"])}</title><style>
body{{font:14px/1.5 system-ui,-apple-system,"Segoe UI",Arial,sans-serif;color:#1f2933;margin:0;background:#eef1f5}}
.hoja{{max-width:820px;margin:24px auto;background:#fff;padding:40px 48px;border-radius:10px;box-shadow:0 1px 4px rgba(0,0,0,.08)}}
.cab{{display:flex;align-items:center;justify-content:space-between;border-bottom:3px solid #1f2933;padding-bottom:14px}}
h1{{font-size:21px;margin:22px 0 2px}}h2{{font-size:15px;margin:26px 0 8px;text-transform:uppercase;letter-spacing:.5px;color:#52606d}}
.sub{{color:#52606d;margin:0}}table{{width:100%;border-collapse:collapse}}th,td{{text-align:left;padding:7px 8px;border-bottom:1px solid #d9e2ec;vertical-align:top}}
th{{font-size:12px;text-transform:uppercase;color:#52606d}}.kv td:first-child{{width:36%;color:#52606d}}
.caja{{display:flex;gap:12px}}.caja div{{flex:1;border:1px solid #d9e2ec;border-radius:8px;padding:12px 14px}}.caja b{{display:block;font-size:19px}}
.caja span{{font-size:12px;color:#52606d;text-transform:uppercase}}.alerta{{background:#fff4e5;border-left:4px solid #f08c00;padding:10px 14px}}
.ok{{background:#e6f6ec;border-left:4px solid #2f9e44;padding:10px 14px}}.firmas{{display:flex;gap:28px;margin-top:64px}}
.firmas div{{flex:1;border-top:1px solid #1f2933;padding-top:6px;text-align:center;font-size:13px}}.nota{{font-size:12px;color:#52606d;margin-top:28px}}
.dh{{font-size:12px;color:#52606d;margin-top:2px}}.desc p{{margin:0 0 6px}}h3{{font-size:13px;margin:14px 0 4px}}ul{{margin:0;padding-left:20px}}li{{margin:2px 0}}
.btn{{background:#1f2933;color:#fff;border:0;border-radius:8px;padding:10px 18px;font:inherit;cursor:pointer}}.barra{{max-width:820px;margin:18px auto 0;display:flex;gap:10px;justify-content:flex-end}}
.barra a{{align-self:center;color:#1f2933}}@media print{{body{{background:#fff}}.hoja{{box-shadow:none;margin:0;padding:0;max-width:none}}.barra{{display:none}}}}
</style></head><body>
<div class="barra"><a href="{e(volver)}">Volver a la ficha del proyecto</a><button class="btn" onclick="window.print()">Imprimir o guardar como PDF</button></div>
<div class="hoja">
<div class="cab">{logo}<div style="text-align:right"><b>Informe de cierre del proyecto</b><br><span class="sub">Respaldo de seguimiento para la rendición · {_f(d["hoy"])}</span></div></div>
<h1>{e(p["nombre"])}</h1><p class="sub">Código {e(p["identificador"].upper())} · Fuente de financiamiento: {e(p["fuente"])}</p>
<h2>Datos del proyecto</h2>
<table class="kv"><tr><td>Estado</td><td>{e(p["estado"] or "—")}</td></tr><tr><td>Investigador responsable</td><td>{e(p["responsable"] or "—")}</td></tr>
<tr><td>Ejecutor</td><td>{e(p["ejecutor"] or "—")}</td></tr><tr><td>Fecha de inicio</td><td>{_f(p.get("inicio"))}</td></tr>
<tr><td>Fecha de término</td><td>{_f(p["termino"])}</td></tr><tr><td>Año</td><td>{", ".join(str(a) for a in p.get("anios", [])) or "—"}</td></tr></table>
<h2>Resumen del proyecto</h2>{_resumen(p, d, mon)}
<h2>Presupuesto</h2>
<div class="caja"><div><span>Presupuesto adjudicado</span><b>{pesos(p["presupuesto"], mon)}</b></div>
<div><span>Ejecutado (adjudicado menos saldo)</span><b>{pesos(p["ejecutado"], mon)}</b></div>
<div><span>Saldo disponible</span><b>{pesos(p["saldo"], mon)}</b>{porc} del adjudicado</div></div>
<p class="nota" style="margin-top:8px">Montos informados por el ejecutor. El detalle de gastos por ítem corresponde a la rendición ante la entidad financiadora.</p>
<h2>Cumplimiento de hitos</h2>
<div class="caja"><div><span>Hitos</span><b>{r["total"]}</b></div><div><span>Cumplidos</span><b>{r["cumplidos"]}</b></div>
<div><span>Pendientes</span><b>{r["pendientes"]}</b></div><div><span>Cumplidos a tiempo</span><b>{puntual}</b></div></div>
{aviso}
<table><thead><tr><th>Hito</th><th>Fecha comprometida</th><th>Fecha de cumplimiento</th><th>Responsable</th><th>Estado</th></tr></thead><tbody>{filas}</tbody></table>
<div class="firmas"><div>Investigador responsable</div><div>Ejecutor</div><div>Coordinación {e(inst)}</div></div>
<p class="nota">Generado por el Gestor de Proyectos {e(inst)} (GPI) a partir de los datos registrados en la plataforma. Los documentos de respaldo de cada hito están adjuntos en su ficha.</p>
</div></body></html>"""
