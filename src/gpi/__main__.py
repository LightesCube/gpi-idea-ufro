"""Línea de comandos de GPI.  Uso: python -m gpi <orden> [opciones]

  estado                         prueba la conexión y muestra la cartera
  validar  <planilla.csv>        valida la planilla sin escribir nada (RF-01)
  cargar   <planilla.csv>        valida y carga proyectos e hitos (RF-01)
  avisos                         envía los avisos a 15, 10, 5, 3 y 1 días y los de vencidos
  resumen  [--forzar]            envía el resumen semanal a la coordinación (RF-11)
  consulta vencimientos [--dias N]   hitos que vencen en N días (RF-09)
  consulta carga                     hitos pendientes por responsable
  consulta saldo                     presupuesto adjudicado y saldo disponible por proyecto
  panel    [--puerto 8090]       sirve el panel web de la cartera
  correo-prueba                  envía un correo de prueba con la configuración SMTP actual
  correo listar|agregar|quitar [dirección]   correos adicionales que reciben los avisos
  informe  CÓDIGO                informe de cierre de un proyecto, como respaldo para su rendición
  programador                    ejecuta avisos a diario y el resumen semanal
"""
from __future__ import annotations

import argparse
import csv
import sys
import time
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

from . import avisos, indicadores, planilla
from .carga import Cargador
from .cliente import ErrorOpenProject, OpenProject
from .config import RESULTADOS, Config
from .seguimiento import hitos, proyectos_gpi


def _op(cfg: Config) -> OpenProject:
    return OpenProject(cfg.op_url, cfg.op_api_key)


def _tabla(filas: list[list], encabezado: list[str]) -> str:
    anchos = [max(len(str(x)) for x in col) for col in zip(encabezado, *filas)] if filas else [len(e) for e in encabezado]
    linea = lambda f: "  ".join(str(x).ljust(a) for x, a in zip(f, anchos))  # noqa: E731
    return "\n".join([linea(encabezado), "  ".join("-" * a for a in anchos), *(linea(f) for f in filas)])


def _csv(nombre: str, encabezado: list[str], filas: list[list]) -> Path:
    RESULTADOS.mkdir(parents=True, exist_ok=True)
    ruta = RESULTADOS / f"{nombre}_{datetime.now():%Y%m%d_%H%M%S}.csv"
    with ruta.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(encabezado)
        w.writerows(filas)
    return ruta


def cmd_estado(cfg: Config, _a) -> int:
    op = _op(cfg)
    yo = op.yo()
    print(f"Conectado a OpenProject {op.version()} en {cfg.op_url} como {yo.get('name')}")
    cartera = proyectos_gpi(op, cfg)
    abiertos = hitos(op, cfg, cartera=cartera)
    hoy = date.today()
    print(f"Proyectos GPI: {len(cartera)} · hitos pendientes: {len(abiertos)} · "
          f"vencidos: {sum(h.dias(hoy) < 0 for h in abiertos)}")
    tipos = {t.get('name') for t in op.tipos()}
    faltan = [t for t in cfg.tipos_hito if t not in tipos]
    print("Tipos de hito configurados: " + ("todos" if not faltan else f"faltan {', '.join(faltan)} (se usa el tipo Hito genérico)"))
    atributos = op.atributos_proyecto()
    faltan = [n for n in cfg.atributos.values() if n not in atributos]
    print("Atributos de proyecto: " + ("todos" if not faltan else f"faltan {', '.join(faltan)} (los datos quedan en la descripción)"))
    t = indicadores.calcular(op, cfg)["totales"]
    print(f"Presupuesto adjudicado: {indicadores.pesos(t['presupuesto_adjudicado'])} · saldo disponible: "
          f"{indicadores.pesos(t['saldo_disponible'])} ({t['proyectos_con_presupuesto']} proyecto(s) con monto)")
    print(f"Avisos por correo a {', '.join(str(x) for x in sorted(cfg.escalones, reverse=True))} día(s) del vencimiento"
          + (f" → {', '.join(cfg.destino_avisos)}" if cfg.destino_avisos else " → responsable de cada hito"))
    print(f"Correo: {'SMTP ' + cfg.smtp_host + ':' + str(cfg.smtp_port) if cfg.smtp_host else 'sin SMTP (envíos simulados)'}")
    return 0


def _validar(cfg: Config, ruta: Path) -> planilla.Resultado:
    res = planilla.validar(ruta, cfg)
    hitos_ok = sum(len(p.hitos) for p in res.proyectos)
    print(f"Planilla {ruta.name}: {res.filas} fila(s) · {len(res.proyectos)} proyecto(s) · {hitos_ok} hito(s) válidos · "
          f"{len(res.errores)} error(es) · {len(res.advertencias)} advertencia(s)")
    for p in res.problemas[:40]:
        print(f"  {'✗' if p.grave else '·'} fila {p.fila:<4} {p.campo:<20} {p.motivo}")
    if len(res.problemas) > 40:
        print(f"  … y {len(res.problemas) - 40} más")
    if res.problemas:
        print(f"Informe: {planilla.guardar_informe(res, RESULTADOS / f'validacion_{datetime.now():%Y%m%d_%H%M%S}.csv')}")
    return res


def cmd_validar(cfg: Config, a) -> int:
    res = _validar(cfg, Path(a.planilla))
    print("Resultado: " + ("VÁLIDA, se puede cargar." if res.valida else "CON ERRORES, no se cargará nada hasta corregirlos."))
    return 0 if res.valida else 1


def cmd_cargar(cfg: Config, a) -> int:
    res = _validar(cfg, Path(a.planilla))
    if not res.valida:
        print("No se cargó nada: corrija la planilla y vuelva a intentar (RF-01).")
        return 1
    c = Cargador(_op(cfg), cfg)
    print("Cargando en OpenProject…")
    cuenta = c.cargar(res)
    print(", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in cuenta.items()))
    print(f"Registro: {c.guardar_registro(RESULTADOS)}")
    if cuenta["errores"]:
        return 1
    return 3 if cuenta["hitos_con_tipo_generico"] else 0   # 3: cargado, pero falta habilitar los tipos de hito


def cmd_avisos(cfg: Config, _a) -> int:
    hechos = avisos.avisar(_op(cfg), cfg)
    for f in hechos:
        print(f"  {f['clase']:<8} {('a ' + str(f['escalon']) + ' d') if f['escalon'] != '' else '':<7} {f['fecha_hito']}  {f['tipo']:<20} {f['proyecto'][:40]:<40} → {f['destinatario']}  [{f['resultado']}]")
    print(f"{len(hechos)} aviso(s) nuevos. Registro: {RESULTADOS / 'registro_avisos.csv'}")
    return 1 if any(f["resultado"].startswith("error") for f in hechos) else 0


def cmd_resumen(cfg: Config, a) -> int:
    r = avisos.resumen(_op(cfg), cfg, forzar=a.forzar)
    if r is None:
        print("El resumen de esta semana ya fue enviado (use --forzar para reenviarlo).")
        return 0
    print(r["cuerpo"])
    print(f"\n→ {r['destinatario']}  [{r['resultado']}]")
    return 1 if r["resultado"].startswith("error") else 0


def cmd_consulta(cfg: Config, a) -> int:
    op, hoy = _op(cfg), date.today()
    abiertos = hitos(op, cfg)
    if a.cual == "vencimientos":
        sel = [h for h in abiertos if h.dias(hoy) <= a.dias]
        filas = [[h.fecha.isoformat(), h.dias(hoy), h.tipo, h.proyecto, h.fuente, h.responsable, h.url] for h in sel]
        enc = ["fecha", "dias", "tipo", "proyecto", "fuente", "responsable", "enlace"]
        print(f"Hitos pendientes que vencen en {a.dias} día(s) o ya vencieron: {len(sel)}\n")
        print(_tabla([f[:6] for f in filas], enc[:6]))
        print(f"\nCSV: {_csv('vencimientos', enc, filas)}")
    elif a.cual == "saldo":
        d = indicadores.calcular(op, cfg, hoy)
        filas = [[p["identificador"], p["nombre"], p["fuente"], p["estado"], p["presupuesto"] if p["presupuesto"] is not None else "",
                  p["saldo"] if p["saldo"] is not None else "", p["porcentaje_saldo"] if p["porcentaje_saldo"] is not None else ""]
                 for p in d["proyectos"]]
        enc = ["codigo", "proyecto", "fuente", "estado", "presupuesto_adjudicado", "saldo_disponible", "porcentaje_disponible"]
        print(_tabla([[f[0], f[1][:44], f[2], f[3], indicadores.pesos(f[4] if f[4] != "" else None),
                       indicadores.pesos(f[5] if f[5] != "" else None), f[6]] for f in filas], enc))
        t = d["totales"]
        print(f"\nTotal adjudicado: {indicadores.pesos(t['presupuesto_adjudicado'])} · saldo disponible: {indicadores.pesos(t['saldo_disponible'])}")
        print(f"CSV: {_csv('saldo_disponible', enc, filas)}")
    else:
        proyectos, pendientes, vencidos = defaultdict(set), defaultdict(int), defaultdict(int)
        for h in abiertos:
            proyectos[h.responsable].add(h.proyecto)
            pendientes[h.responsable] += 1
            vencidos[h.responsable] += h.dias(hoy) < 0
        filas = [[r, len(proyectos[r]), pendientes[r], vencidos[r]] for r in sorted(pendientes, key=lambda r: -pendientes[r])]
        enc = ["responsable", "proyectos", "hitos_pendientes", "hitos_vencidos"]
        print(_tabla(filas, enc))
        print(f"\nCSV: {_csv('carga_por_responsable', enc, filas)}")
    return 0


def cmd_informe(cfg: Config, a) -> int:
    from .informe import datos_informe, html_informe
    from .panel import ruta_logo
    d = datos_informe(OpenProject(cfg.op_url, cfg.op_api_key), cfg, a.codigo)
    if d is None:
        print(f"No hay un proyecto con el código «{a.codigo}». Revisa ./gpi consulta saldo")
        return 1
    logo = ruta_logo()
    ruta = RESULTADOS / f"informe_cierre_{d['proyecto']['identificador']}.html"
    RESULTADOS.mkdir(parents=True, exist_ok=True)
    ruta.write_text(html_informe(cfg, d, con_logo=bool(logo), logo_src=f"../config/{logo.name}" if logo else ""), encoding="utf-8")
    r = d["resumen"]
    print(f"Informe de cierre de «{d['proyecto']['nombre']}»: {r['cumplidos']} de {r['total']} hitos cumplidos → {ruta}")
    return 0


def cmd_correo(cfg: Config, a) -> int:
    if a.accion == "agregar":
        if not a.direccion or not cfg.agregar_destinatario(a.direccion):
            print("Indica un correo válido: ./gpi correo agregar nombre@dominio.cl")
            return 1
    elif a.accion == "quitar" and a.direccion:
        cfg.quitar_destinatario(a.direccion)
    lista = cfg.destinatarios()
    print("Correos adicionales que reciben los avisos:" if lista else "No hay correos adicionales: cada aviso llega al responsable del hito.")
    for c in lista:
        print(f"  {c}")
    return 0


def cmd_panel(cfg: Config, a) -> int:
    from .panel import servir
    servir(cfg, a.puerto)
    return 0


def cmd_correo_prueba(cfg: Config, _a) -> int:
    para = list(cfg.destino_avisos) or list(cfg.coordinacion)
    para += [c for c in cfg.destinatarios() if c not in para]
    try:
        r = avisos.enviar_smtp(cfg)("[GPI] Correo de prueba", para,
                                    "Si lees este mensaje, GPI puede enviar avisos con la configuración SMTP actual.")
    except Exception as e:  # noqa: BLE001
        print(f"No se pudo enviar a {', '.join(para)} por {cfg.smtp_host}:{cfg.smtp_port} → {e}")
        return 1
    print(f"Correo de prueba → {', '.join(para)} por {cfg.smtp_host or '(sin SMTP)'}:{cfg.smtp_port}  [{r}]")
    return 0


def cmd_programador(cfg: Config, _a) -> int:
    """Bucle simple: avisos todos los días a la hora configurada; resumen el día de la semana configurado."""
    print(f"Programador GPI activo: avisos diarios a las {cfg.hora_avisos}, resumen el día {cfg.resumen.get('dia_semana', 0)} (0 = lunes).", flush=True)
    ultimo: date | None = None
    while True:
        ahora = datetime.now()
        if ahora.strftime("%H:%M") >= cfg.hora_avisos and ultimo != ahora.date():
            ultimo = ahora.date()
            try:
                op = _op(cfg)
                n = len(avisos.avisar(op, cfg))
                r = avisos.resumen(op, cfg) if ahora.weekday() == int(cfg.resumen.get("dia_semana", 0)) else None
                print(f"{ahora:%Y-%m-%d %H:%M} avisos enviados: {n}; resumen: {'sí' if r else 'no'}", flush=True)
            except Exception as e:  # noqa: BLE001 — el programador no debe caerse
                print(f"{ahora:%Y-%m-%d %H:%M} error: {e}", flush=True)
        time.sleep(300)


def cmd_usuario(cfg: Config, a) -> int:
    u = cfg.cuentas_panel
    if a.accion == "listar":
        lista = u.listar()
        print("Usuarios del panel:" if lista else "No hay usuarios: el panel usa la clave única GPI_PANEL_CLAVE.")
        for x in lista:
            print(f"  {x['login']:<16} {x['nombre']}")
        return 0
    if not a.login:
        print("Indica el usuario."); return 1
    if a.accion == "quitar":
        print("Usuario quitado del panel." if u.quitar(a.login) else "Ese usuario no existe en el panel.")
        return 0
    clave = sys.stdin.readline().rstrip("\n")  # la clave llega por la entrada estándar, nunca como argumento
    try:
        u.fijar(a.login, clave, a.nombre or "")
    except ValueError as e:
        print(f"No se guardó: {e}"); return 1
    print(f"Usuario «{u.normalizar(a.login)}» listo en el panel.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="gpi", description="Gestor de Proyectos iDEA UFRO — componentes propios")
    sub = ap.add_subparsers(dest="orden", required=True)
    sub.add_parser("estado")
    for nombre in ("validar", "cargar"):
        sub.add_parser(nombre).add_argument("planilla")
    sub.add_parser("avisos")
    sub.add_parser("resumen").add_argument("--forzar", action="store_true")
    c = sub.add_parser("consulta")
    c.add_argument("cual", choices=["vencimientos", "carga", "saldo"])
    c.add_argument("--dias", type=int, default=30)
    sub.add_parser("programador")
    sub.add_parser("panel").add_argument("--puerto", type=int, default=8090)
    sub.add_parser("correo-prueba")
    sub.add_parser("informe").add_argument("codigo")
    c = sub.add_parser("correo")
    c.add_argument("accion", choices=["listar", "agregar", "quitar"])
    c.add_argument("direccion", nargs="?")
    c = sub.add_parser("usuario")
    c.add_argument("accion", choices=["fijar", "quitar", "listar"])
    c.add_argument("login", nargs="?")
    c.add_argument("--nombre", default="")
    a = ap.parse_args(argv)
    cfg = Config()
    try:
        return globals()[f"cmd_{a.orden.replace('-', '_')}"](cfg, a)
    except ErrorOpenProject as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
