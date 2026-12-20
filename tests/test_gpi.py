"""Pruebas automáticas de los componentes propios (RNF-06). Ejecutar: ./gpi pruebas  (o pytest -q)

Cada prueba indica el caso del plan de pruebas del SRS (Apéndice A) que respalda.
"""
from __future__ import annotations

import csv
from datetime import date, timedelta
from pathlib import Path

import pytest

from gpi import avisos, indicadores, planilla
from gpi.carga import Cargador
from gpi.cliente import OpenProject
from gpi.config import Config
from gpi.seguimiento import hitos, proyectos_gpi
from tests import simulador_openproject as sim

HOY = date(2026, 11, 16)
ENC = ["codigo_proyecto", "nombre_proyecto", "fuente", "responsable", "ejecutor", "fecha_inicio", "fecha_termino",
       "tipo_hito", "fecha_hito", "responsable_hito", "estado", "fecha_cumplimiento",
       "estado_proyecto", "presupuesto_adjudicado", "saldo_disponible", "anio", "descripcion_proyecto", "descripcion_hito"]


def fila(**cambios):
    base = dict(zip(ENC, ["FONDEF-0001", "Proyecto de prueba", "ANID", "INV-07", "EJE-02", "2026-03-01", "2028-02-29",
                          "Informe final", "2026-12-15", "EJE-02", "Pendiente", "", "En proceso", "120000000", "45000000"]))
    base.update(cambios)
    return base


def escribir(tmp_path: Path, filas: list[dict], nombre="p.csv") -> Path:
    ruta = tmp_path / nombre
    with ruta.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=ENC)
        w.writeheader()
        w.writerows(filas)
    return ruta


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    # la lista de correos adicionales se aísla en cada prueba
    monkeypatch.setattr(Config, "ruta_destinatarios", property(lambda self: tmp_path / "destinatarios.json"))
    c = Config()
    # las pruebas usan responsables anonimizados con cuenta creada por GPI (Mailpit recibe cualquier dirección)
    c.usuarios = {**c.usuarios, "crear_si_no_existen": True}
    # las pruebas no dependen del .env del equipo donde corren (en el servidor, la coordinación es un correo real)
    c.coordinacion, c.destino_avisos = ["coordinacion@gpi.local"], []
    return c


@pytest.fixture
def entorno(cfg):
    srv, st, url = sim.iniciar()
    yield OpenProject(url, sim.API_KEY), st
    srv.shutdown()


class Buzon:
    def __init__(self):
        self.mensajes = []

    def __call__(self, asunto, para, cuerpo, html=None):
        self.mensajes.append((asunto, para, cuerpo, html))
        return "enviado"


# ------------------------------------------------------------------ P-02 (RF-01)
def test_planilla_valida(tmp_path, cfg):
    res = planilla.validar(escribir(tmp_path, [fila(), fila(tipo_hito="informe", fecha_hito="2026-09-01",
                                                            estado="Cumplido", fecha_cumplimiento="2026-08-30")]), cfg)
    assert res.valida and len(res.proyectos) == 1 and len(res.proyectos[0].hitos) == 2
    assert {h.tipo for h in res.proyectos[0].hitos} == {"Informe final", "Informe de avance"}


@pytest.mark.parametrize("cambio,campo", [
    ({"fecha_hito": "2026-13-45"}, "fecha_hito"),
    ({"tipo_hito": "Asamblea"}, "tipo_hito"),
    ({"fuente": "Banco"}, "fuente"),
    ({"tipo_hito": ""}, "tipo_hito"),
    ({"fecha_termino": "2025-01-01"}, "fecha_termino"),
    ({"estado": "Quizás"}, "estado"),
    ({"fecha_cumplimiento": "2026-12-01"}, "fecha_cumplimiento"),
    ({"presupuesto_adjudicado": "mucho"}, "presupuesto_adjudicado"),
    ({"saldo_disponible": "130000000"}, "saldo_disponible"),
    ({"presupuesto_adjudicado": ""}, "presupuesto_adjudicado"),
    ({"estado_proyecto": "Congelado"}, "estado_proyecto"),
])
def test_planilla_informa_fila_campo_y_motivo(tmp_path, cfg, cambio, campo):
    res = planilla.validar(escribir(tmp_path, [fila(), fila(**{"fecha_hito": "2027-01-15", **cambio})]), cfg)
    assert not res.valida
    assert any(p.fila == 3 and p.campo == campo and p.motivo for p in res.errores)


def test_planilla_detecta_duplicados_e_inconsistencias(tmp_path, cfg):
    res = planilla.validar(escribir(tmp_path, [fila(), fila(), fila(fecha_hito="2027-03-01", ejecutor="EJE-09")]), cfg)
    motivos = " ".join(p.motivo for p in res.errores)
    assert "duplicado" in motivos and "no coincide" in motivos


def test_columna_faltante(tmp_path, cfg):
    ruta = tmp_path / "x.csv"
    ruta.write_text("codigo_proyecto,nombre_proyecto\nA,B\n", encoding="utf-8")
    res = planilla.validar(ruta, cfg)
    assert not res.valida and any(p.campo == "fuente" for p in res.errores)


def test_planilla_con_errores_no_escribe_nada(tmp_path, cfg, entorno):
    op, st = entorno
    res = planilla.validar(escribir(tmp_path, [fila(), fila(fecha_hito="mala")]), cfg)
    with pytest.raises(ValueError):
        Cargador(op, cfg).cargar(res, progreso=lambda *_: None)
    assert st.proyectos == [] and st.paquetes == []


# ------------------------------------------------------------------ P-01 (RF-01)
def muestra(tmp_path):
    return escribir(tmp_path, [
        fila(tipo_hito="Informe de avance", fecha_hito="2026-09-01", responsable_hito="INV-07", estado="Cumplido", fecha_cumplimiento="2026-08-28"),
        fila(),                                                                    # Informe final 15-12 (29 días)
        fila(tipo_hito="Boleta de garantía", fecha_hito="2026-12-10"),            # 24 días → dentro de 30
        fila(tipo_hito="Informe de avance", fecha_hito="2026-11-25", responsable_hito="INV-07"),  # 9 días → dentro de 15
        fila(tipo_hito="Informe final", fecha_hito="2026-11-10"),                     # vencido hace 6 días
        fila(codigo_proyecto="CORFO-0002", nombre_proyecto="Otro proyecto", fuente="corfo", responsable="INV-03",
             ejecutor="EJE-02", tipo_hito="Informe final", fecha_hito="2027-06-30", responsable_hito="INV-03",
             estado_proyecto="Adjudicado", presupuesto_adjudicado="$ 80.000.000", saldo_disponible="80.000.000"),
    ])


def cargar(tmp_path, cfg, op):
    c = Cargador(op, cfg)
    return c, c.cargar(planilla.validar(muestra(tmp_path), cfg), progreso=lambda *_: None)


def test_carga_crea_proyectos_hitos_usuarios_y_miembros(tmp_path, cfg, entorno):
    op, st = entorno
    _, cuenta = cargar(tmp_path, cfg, op)
    assert cuenta["proyectos_creados"] == 2 and cuenta["hitos_creados"] == 6 and cuenta["errores"] == 0
    assert {p["identifier"] for p in st.proyectos} == {"fuente-anid", "fuente-corfo", "fondef-0001", "corfo-0002"}
    assert {u["login"] for u in st.usuarios} >= {"inv-07", "eje-02", "inv-03"}
    tipos = {w["subject"]: w["_links"]["type"]["title"] for w in st.paquetes}
    assert tipos["Informe final · FONDEF-0001 · 2026-12-15"] == "Informe final"
    cumplido = next(w for w in st.paquetes if w["subject"].startswith("Informe de avance · FONDEF-0001 · 2026-09-01"))
    assert cumplido["_links"]["status"]["href"] == "/api/v3/statuses/12"
    assert all(w["_links"]["assignee"]["href"] for w in st.paquetes)
    assert len(proyectos_gpi(op)) == 2


def test_segunda_carga_no_duplica(tmp_path, cfg, entorno):
    op, st = entorno
    cargar(tmp_path, cfg, op)
    antes = (len(st.proyectos), len(st.paquetes), len(st.usuarios), len(st.miembros))
    _, cuenta = cargar(tmp_path, cfg, op)
    assert (len(st.proyectos), len(st.paquetes), len(st.usuarios), len(st.miembros)) == antes
    assert cuenta["hitos_creados"] == 0 and cuenta["hitos_sin_cambios"] == 6 and cuenta["proyectos_actualizados"] == 2


def test_recarga_actualiza_estado(tmp_path, cfg, entorno):
    op, st = entorno
    cargar(tmp_path, cfg, op)
    ruta = escribir(tmp_path, [fila(estado="Cumplido", fecha_cumplimiento="2026-12-14")], "q.csv")
    cuenta = Cargador(op, cfg).cargar(planilla.validar(ruta, cfg), progreso=lambda *_: None)
    assert cuenta["hitos_actualizados"] == 1
    w = next(w for w in st.paquetes if w["subject"] == "Informe final · FONDEF-0001 · 2026-12-15")
    assert w["_links"]["status"]["href"] == "/api/v3/statuses/12"


def test_sin_tipos_configurados_usa_hito_generico(tmp_path, cfg):
    srv, st, url = sim.iniciar(con_tipos=False)
    try:
        op = OpenProject(url, sim.API_KEY)
        _, cuenta = cargar(tmp_path, cfg, op)
        assert cuenta["hitos_creados"] == 6
        assert {w["_links"]["type"]["title"] for w in st.paquetes} == {"Milestone"}
        assert {h.tipo for h in hitos(op, cfg)} >= {"Informe final", "Boleta de garantía", "Informe de avance"}
        assert cuenta["hitos_con_tipo_generico"] == 6
        # al configurar los tipos, una nueva carga pasa cada hito a su tipo propio sin duplicarlo
        for i, n in enumerate(cfg.tipos_hito, start=3):
            st.tipos.append(st._tipo(i, n, True))
        _, cuenta = cargar(tmp_path, cfg, OpenProject(url, sim.API_KEY))
        assert cuenta["hitos_creados"] == 0 and cuenta["hitos_con_tipo_generico"] == 0 and len(st.paquetes) == 6
        assert "Milestone" not in {w["_links"]["type"]["title"] for w in st.paquetes}
    finally:
        srv.shutdown()


# ------------------------------------------------------------- avisos escalonados y de vencidos
def test_escalon_vigente(cfg):
    assert cfg.escalones == [1, 3, 5, 10, 15]
    esperado = {16: None, 15: 15, 12: 15, 10: 10, 9: 10, 5: 5, 4: 5, 3: 3, 2: 3, 1: 1, 0: 1, -1: None}
    assert {d: cfg.escalon(d) for d in esperado} == esperado


def test_avisos_solo_dentro_de_los_escalones(tmp_path, cfg, entorno):
    op, _ = entorno
    cargar(tmp_path, cfg, op)
    buzon, reg = Buzon(), avisos.Registro(tmp_path / "reg.csv")
    hechos = avisos.avisar(op, cfg, hoy=HOY, enviar=buzon, registro=reg)
    por_clase = {(f["clase"], f["escalon"], f["fecha_hito"]) for f in hechos}
    assert por_clase == {("previo", 10, "2026-11-25"), ("vencido", "", "2026-11-10")}   # Informe a 9 días; informe final vencido
    assert not any(f["fecha_hito"] in ("2026-12-10", "2026-12-15") for f in hechos)     # a 24 y 29 días: aún no
    previo = next(m for m in buzon.mensajes if "VENCIDO" not in m[0])
    vencido = next(m for m in buzon.mensajes if "VENCIDO" in m[0])
    assert previo[1] == ["inv-07@gpi.local"]
    assert vencido[1] == ["eje-02@gpi.local", "coordinacion@gpi.local"]                   # escalamiento a la coordinación
    assert all("<html" in m[3] and "Abrir el hito" in m[3] for m in buzon.mensajes)      # correo con versión HTML


def test_un_aviso_por_escalon_15_10_5_3_1(tmp_path, cfg, entorno):
    """El hito del 15-12 recibe exactamente cinco avisos previos, uno por escalón, y ninguno repetido."""
    op, _ = entorno
    cargar(tmp_path, cfg, op)
    buzon, ruta = Buzon(), tmp_path / "reg.csv"
    vistos = []
    for delta in range(0, 30):                      # del 16-11 al 15-12, una ejecución diaria
        dia = HOY + timedelta(days=delta)
        for f in avisos.avisar(op, cfg, hoy=dia, enviar=buzon, registro=avisos.Registro(ruta)):
            if f["fecha_hito"] == "2026-12-15" and f["clase"] == "previo":
                vistos.append((f["escalon"], f["dias"]))
        assert avisos.avisar(op, cfg, hoy=dia, enviar=buzon, registro=avisos.Registro(ruta)) == []   # mismo día: nada
    assert vistos == [(15, 15), (10, 10), (5, 5), (3, 3), (1, 1)]


def test_si_el_servicio_estuvo_detenido_envia_solo_el_escalon_vigente(tmp_path, cfg, entorno):
    op, _ = entorno
    cargar(tmp_path, cfg, op)
    hechos = avisos.avisar(op, cfg, hoy=date(2026, 12, 11), enviar=Buzon(), registro=avisos.Registro(tmp_path / "r.csv"))
    assert [(f["escalon"], f["dias"]) for f in hechos if f["fecha_hito"] == "2026-12-15"] == [(5, 4)]


def test_vencidos_se_repiten_cada_semana(tmp_path, cfg, entorno):
    op, _ = entorno
    cargar(tmp_path, cfg, op)
    buzon, ruta = Buzon(), tmp_path / "reg.csv"
    avisos.avisar(op, cfg, hoy=HOY, enviar=buzon, registro=avisos.Registro(ruta))
    manana = avisos.avisar(op, cfg, hoy=HOY + timedelta(days=1), enviar=buzon, registro=avisos.Registro(ruta))
    assert not any(f["clase"] == "vencido" for f in manana)
    semana = avisos.avisar(op, cfg, hoy=HOY + timedelta(days=7), enviar=buzon, registro=avisos.Registro(ruta))
    assert ("vencido", "2026-11-10") in [(f["clase"], f["fecha_hito"]) for f in semana]


def test_hito_cumplido_o_proyecto_cerrado_no_recibe_avisos(tmp_path, cfg, entorno):
    op, st = entorno
    cargar(tmp_path, cfg, op)
    # se cumple el informe del 25-11 y el proyecto CORFO pasa a Cierre
    ruta = escribir(tmp_path, [
        fila(tipo_hito="Informe de avance", fecha_hito="2026-11-25", responsable_hito="INV-07", estado="Cumplido", fecha_cumplimiento="2026-11-20"),
        fila(codigo_proyecto="CORFO-0002", nombre_proyecto="Otro proyecto", fuente="corfo", responsable="INV-03", ejecutor="EJE-02",
             tipo_hito="Informe final", fecha_hito="2027-06-30", responsable_hito="INV-03", estado_proyecto="Cierre",
             presupuesto_adjudicado="80000000", saldo_disponible="0")], "r.csv")
    Cargador(op, cfg).cargar(planilla.validar(ruta, cfg), progreso=lambda *_: None)
    hechos = avisos.avisar(op, cfg, hoy=HOY, enviar=Buzon(), registro=avisos.Registro(tmp_path / "reg.csv"))
    assert not any(f["fecha_hito"] == "2026-11-25" for f in hechos)
    cierre = avisos.avisar(op, cfg, hoy=date(2027, 6, 20), enviar=Buzon(), registro=avisos.Registro(tmp_path / "reg2.csv"))
    assert not any(f["proyecto"] == "Otro proyecto" for f in cierre)


def test_destino_unico_de_avisos(tmp_path, cfg, entorno, monkeypatch):
    op, _ = entorno
    cargar(tmp_path, cfg, op)
    monkeypatch.setattr(cfg, "destino_avisos", ["coordinacion@instituto.example"])
    buzon = Buzon()
    avisos.avisar(op, cfg, hoy=HOY, enviar=buzon, registro=avisos.Registro(tmp_path / "reg.csv"))
    assert buzon.mensajes and all(m[1] == ["coordinacion@instituto.example"] for m in buzon.mensajes)


# ------------------------------------------------------------- presupuesto adjudicado y saldo disponible
def test_presupuesto_y_saldo_llegan_a_openproject_y_a_los_indicadores(tmp_path, cfg, entorno):
    op, st = entorno
    cargar(tmp_path, cfg, op)
    p = next(p for p in st.proyectos if p["identifier"] == "fondef-0001")
    assert p["customField7"] == 120000000 and p["customField8"] == 45000000
    assert p["_links"]["customField2"]["title"] == "En proceso"
    d = indicadores.calcular(op, cfg, HOY)
    t = d["totales"]
    assert (t["presupuesto_adjudicado"], t["saldo_disponible"], t["proyectos_con_presupuesto"]) == (200000000, 125000000, 2)
    assert t["porcentaje_saldo"] == 62.5
    fondef = next(x for x in d["proyectos"] if x["identificador"] == "fondef-0001")
    assert fondef["porcentaje_saldo"] == 37.5 and fondef["pendientes"] == 4 and fondef["vencidos"] == 1
    assert fondef["proximo"] == {"fecha": "2026-11-25", "dias": 9, "tipo": "Informe de avance"}
    assert indicadores.pesos(125000000) == "$ 125.000.000"


def test_sin_campos_personalizados_los_montos_se_leen_de_la_descripcion(tmp_path, cfg):
    srv, st, url = sim.iniciar(con_campos=False)
    try:
        op = OpenProject(url, sim.API_KEY)
        cargar(tmp_path, cfg, op)
        t = indicadores.calcular(op, cfg, HOY)["totales"]
        assert (t["presupuesto_adjudicado"], t["saldo_disponible"]) == (200000000, 125000000)
    finally:
        srv.shutdown()


def test_planilla_sin_columnas_de_monto_sigue_siendo_valida(tmp_path, cfg, entorno):
    op, _ = entorno
    ruta = tmp_path / "antigua.csv"
    with ruta.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=ENC[:12], extrasaction="ignore")
        w.writeheader()
        w.writerow(fila())
    res = planilla.validar(ruta, cfg)
    assert res.valida and res.proyectos[0].presupuesto is None and res.proyectos[0].estado == "En proceso"
    Cargador(op, cfg).cargar(res, progreso=lambda *_: None)
    assert indicadores.calcular(op, cfg, HOY)["totales"]["proyectos_con_presupuesto"] == 0


# ------------------------------------------------------------- panel web
def test_resumen_semanal(tmp_path, cfg, entorno):
    op, _ = entorno
    cargar(tmp_path, cfg, op)
    buzon, ruta = Buzon(), tmp_path / "reg.csv"
    r = avisos.resumen(op, cfg, hoy=HOY, enviar=buzon, registro=avisos.Registro(ruta))
    assert "Hitos vencidos sin cumplir: 1" in r["cuerpo"] and "próximos 30 días: 3" in r["cuerpo"]
    assert buzon.mensajes[0][1] == cfg.coordinacion
    assert avisos.resumen(op, cfg, hoy=HOY + timedelta(days=2), enviar=buzon, registro=avisos.Registro(ruta)) is None
    assert avisos.resumen(op, cfg, hoy=HOY + timedelta(days=7), enviar=buzon, registro=avisos.Registro(ruta)) is not None


# ------------------------------------------------------------- P-08 (RF-10, RF-11)
def test_consulta_de_vencimientos_y_carga(tmp_path, cfg, entorno):
    op, _ = entorno
    cargar(tmp_path, cfg, op)
    abiertos = hitos(op, cfg)
    assert len(abiertos) == 5 and abiertos == sorted(abiertos, key=lambda h: h.fecha)
    en_30 = [h for h in abiertos if h.dias(HOY) <= 30]
    assert len(en_30) == 4
    carga = {}
    for h in abiertos:
        carga[h.responsable] = carga.get(h.responsable, 0) + 1
    assert carga["EJE-02 (GPI)"] == 3


def test_muestra_sintetica_es_valida(cfg):
    ruta = Path(__file__).resolve().parents[1] / "datos" / "muestra_sintetica.csv"
    res = planilla.validar(ruta, cfg)
    assert res.valida and len(res.proyectos) == 20


# ------------------------------------------------------------- escalamiento, correos adicionales, informe de cierre y calendario
def test_escalamiento_a_coordinacion_y_correos_adicionales(tmp_path, cfg, entorno):
    op, _ = entorno
    cargar(tmp_path, cfg, op)
    assert cfg.agregar_destinatario("Direccion@Instituto.example") and not cfg.agregar_destinatario("no-es-correo")
    assert cfg.destinatarios() == ["direccion@instituto.example"]
    buzon = Buzon()
    avisos.avisar(op, cfg, hoy=date(2026, 12, 12), enviar=buzon, registro=avisos.Registro(tmp_path / "r.csv"))   # informe final a 3 días
    urgente = next(m for m in buzon.mensajes if "URGENTE" in m[0])
    assert urgente[1] == ["eje-02@gpi.local", "coordinacion@gpi.local", "direccion@instituto.example"]
    cfg.quitar_destinatario("direccion@instituto.example")
    assert cfg.destinatarios() == []


def test_informe_de_cierre(tmp_path, cfg, entorno):
    from gpi import informe
    op, _ = entorno
    cargar(tmp_path, cfg, op)
    d = informe.datos_informe(op, cfg, "FONDEF-0001", HOY)
    assert d["resumen"] == {"total": 5, "cumplidos": 1, "pendientes": 4, "a_tiempo": 1, "con_fecha": 1}
    assert d["proyecto"]["ejecutado"] == 75000000
    pagina = informe.html_informe(cfg, d)
    assert "Informe de cierre del proyecto" in pagina and "$ 75.000.000" in pagina and "Cumplido a tiempo" in pagina
    assert "quedan 4 hito(s) sin cumplir" in pagina
    assert informe.datos_informe(op, cfg, "NO-EXISTE", HOY) is None


# ------------------------------------------------------------- panel web
def _servidor(cfg, op, monkeypatch, clave=""):
    import threading
    from http.server import ThreadingHTTPServer
    from gpi import panel
    monkeypatch.setattr(cfg, "op_url", op.url)
    monkeypatch.setattr(cfg, "op_api_key", sim.API_KEY)
    monkeypatch.setattr(cfg, "panel_clave", clave)
    # aísla las pruebas de los usuarios reales del equipo (datos/usuarios.json)
    import os
    monkeypatch.setenv("GPI_USUARIOS", os.environ.get("GPI_USUARIOS") or os.path.join(os.path.dirname(__file__), "_sin_usuarios.json"))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), panel.crear_manejador(cfg, panel.Datos(cfg)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


class _SinRedireccion(__import__("urllib.request").request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def test_panel_paginas_y_contenido_escapado(tmp_path, cfg, entorno):
    from gpi import panel
    op, st = entorno
    cargar(tmp_path, cfg, op)
    st.proyectos[-1]["name"] = "Otro <script>alert(1)</script>"
    d = indicadores.calcular(op, cfg, HOY)
    v = panel.Vista(cfg)
    inicio, proyectos = v.inicio(d), v.proyectos(d)
    assert "Requiere atención" in inicio and "Marcar cumplido" in inicio and "Lunes 16 de noviembre de 2026" in inicio
    assert "$ 125.000.000" in inicio and "Saldo disponible" in proyectos
    assert "<script>alert(1)</script>" not in proyectos and "&lt;script&gt;" in proyectos
    assert "No se pudo leer la cartera" in v.error("sin conexión")
    assert "15 días" in v.correos(d) and "Cómo usar el gestor" in v.ayuda()
    d2 = indicadores.calcular(op, cfg, date(2028, 2, 10))           # el proyecto FONDEF termina el 29-02-2028
    assert d2["totales"]["proyectos_por_rendir"] >= 1 and "Informe de cierre" in v.inicio(d2)
    ics = panel.calendario(d)
    assert ics.startswith("BEGIN:VCALENDAR") and "DTSTART;VALUE=DATE:20261215" in ics


def test_panel_por_http_ficha_e_informe(tmp_path, cfg, entorno, monkeypatch):
    import json
    import urllib.parse
    import urllib.request
    op, _ = entorno
    cargar(tmp_path, cfg, op)
    srv, base = _servidor(cfg, op, monkeypatch)
    try:
        for ruta, texto in (("/", "Requiere atención"), ("/proyectos", "Ver ficha"), ("/equipo", "Carga por responsable"),
                            ("/correos", "Cuándo se avisa"), ("/ayuda", "Preguntas frecuentes"),
                            ("/proyecto/fondef-0001", "Actualizar estado y saldo"), ("/informe/fondef-0001", "Informe de cierre del proyecto")):
            assert texto in urllib.request.urlopen(base + ruta).read().decode(), ruta
        assert json.load(urllib.request.urlopen(base + "/datos.json"))["totales"]["proyectos"] == 2
        r = urllib.request.urlopen(base + "/proyectos?anio=2026")          # ningún proyecto de la muestra es de 2026
        assert "gpi_anio=2026" in r.headers.get("Set-Cookie", "") and "proyectos del año 2026" in r.read().decode()
        r = urllib.request.urlopen(base + "/proyectos?anio=")               # «Todos los años» borra el filtro
        assert "Ver ficha" in r.read().decode()
        assert urllib.request.urlopen(base + "/salud").read() == b"ok"
        urllib.request.urlopen(base + "/destinatarios", data=urllib.parse.urlencode({"correo": "ana@instituto.example"}).encode())
        assert cfg.destinatarios() == ["ana@instituto.example"]
        ajeno = urllib.request.Request(base + "/destinatarios", data=b"correo=x@y.cl", headers={"Origin": "http://otro.example"})
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(ajeno)
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(base + "/proyecto/no-existe")
    finally:
        srv.shutdown()


def test_panel_marca_cumplido_reabre_y_actualiza_saldo(tmp_path, cfg, entorno, monkeypatch):
    import urllib.parse
    import urllib.request
    op, st = entorno
    cargar(tmp_path, cfg, op)
    srv, base = _servidor(cfg, op, monkeypatch)
    try:
        h = next(x for x in hitos(op, cfg) if x.fecha == date(2026, 11, 25))
        urllib.request.urlopen(base + f"/hito/{h.id}/cumplido", data=b"volver=/")
        cumplido = next(x for x in hitos(op, cfg, solo_abiertos=False) if x.id == h.id)
        assert cumplido.cerrado and cumplido.cumplido_el == date.today()
        assert all(x.id != h.id for x in hitos(op, cfg))                       # ya no genera avisos
        urllib.request.urlopen(base + f"/hito/{h.id}/reabrir", data=b"volver=/")
        assert any(x.id == h.id for x in hitos(op, cfg))
        datos = urllib.parse.urlencode({"estado": "Cierre", "saldo": "$ 10.000.000", "presupuesto": "120000000"}).encode()
        pagina = urllib.request.urlopen(base + "/proyecto/fondef-0001/actualizar", data=datos).read().decode()
        assert "Cambios guardados" in pagina
        p = proyectos_gpi(op, cfg)[next(href for href, x in proyectos_gpi(op, cfg).items() if x["identificador"] == "fondef-0001")]
        assert p["saldo"] == 10000000 and p["estado"] == "Cierre" and p["cerrado"]
        malo = urllib.parse.urlencode({"saldo": "999999999999", "presupuesto": "120000000"}).encode()
        assert "no puede ser mayor" in urllib.request.urlopen(base + "/proyecto/fondef-0001/actualizar", data=malo).read().decode()
    finally:
        srv.shutdown()


def test_panel_con_clave(tmp_path, cfg, entorno, monkeypatch):
    import urllib.request
    op, _ = entorno
    cargar(tmp_path, cfg, op)
    srv, base = _servidor(cfg, op, monkeypatch, clave="clave-de-prueba")
    try:
        sin = urllib.request.build_opener(_SinRedireccion)
        with pytest.raises(urllib.error.HTTPError) as ex:
            sin.open(base + "/proyectos")
        assert ex.value.code == 303 and ex.value.headers["Location"].endswith("/login")
        assert "Ingresa la clave" in urllib.request.urlopen(base + "/login").read().decode()
        with pytest.raises(urllib.error.HTTPError) as ex:
            sin.open(base + "/login", data=b"clave=otra")
        assert "clave_mal" in ex.value.headers["Location"]
        with pytest.raises(urllib.error.HTTPError) as ex:
            sin.open(base + "/login", data=b"clave=clave-de-prueba")
        cookie = ex.value.headers["Set-Cookie"].split(";")[0]
        assert "HttpOnly" in ex.value.headers["Set-Cookie"]
        pagina = urllib.request.urlopen(urllib.request.Request(base + "/proyectos", headers={"Cookie": cookie})).read().decode()
        assert "Ver ficha" in pagina and "Salir" in pagina
        falsa = urllib.request.Request(base + "/proyectos", headers={"Cookie": "gpi_sesion=9999999999.falsa"})
        with pytest.raises(urllib.error.HTTPError):
            sin.open(falsa)
    finally:
        srv.shutdown()



# ------------------------------------------------------------- RF-12, RNF-02: usuarios del panel
def test_usuarios_clave_derivada_y_verificacion(tmp_path):
    from gpi.usuarios import Usuarios
    u = Usuarios(tmp_path / "usuarios.json")
    u.fijar("Fabiola", "ClaveDePrueba1", "Fabiola Prueba")
    texto = (tmp_path / "usuarios.json").read_text(encoding="utf-8")
    assert "ClaveDePrueba1" not in texto  # la clave nunca se guarda en claro
    assert u.verificar("fabiola", "ClaveDePrueba1") == "Fabiola Prueba"
    assert u.verificar("FABIOLA", "ClaveDePrueba1") == "Fabiola Prueba"
    assert u.verificar("fabiola", "otra-clave-x") is None
    assert u.verificar("nadie", "ClaveDePrueba1") is None
    with pytest.raises(ValueError):
        u.fijar("corta", "123")
    assert u.quitar("fabiola") and not u.hay()


def test_panel_con_usuarios(tmp_path, cfg, entorno, monkeypatch):
    import urllib.request
    from gpi.usuarios import Usuarios
    op, _ = entorno
    cargar(tmp_path, cfg, op)
    monkeypatch.setenv("GPI_USUARIOS", str(tmp_path / "usuarios.json"))
    Usuarios(tmp_path / "usuarios.json").fijar("fabiola", "ClaveDePrueba1", "Fabiola Prueba")
    srv, base = _servidor(cfg, op, monkeypatch, clave="secreto-de-firma")
    try:
        sin = urllib.request.build_opener(_SinRedireccion)
        assert 'name="usuario"' in urllib.request.urlopen(base + "/login").read().decode()
        with pytest.raises(urllib.error.HTTPError) as ex:  # la clave única ya no sirve
            sin.open(base + "/login", data=b"clave=secreto-de-firma")
        assert "clave_mal" in ex.value.headers["Location"]
        with pytest.raises(urllib.error.HTTPError) as ex:
            sin.open(base + "/login", data=b"usuario=Fabiola&clave=mala-clave-x")
        assert "clave_mal" in ex.value.headers["Location"]
        with pytest.raises(urllib.error.HTTPError) as ex:
            sin.open(base + "/login", data=b"usuario=Fabiola&clave=ClaveDePrueba1")
        cookie = ex.value.headers["Set-Cookie"].split(";")[0]
        pagina = urllib.request.urlopen(urllib.request.Request(base + "/", headers={"Cookie": cookie})).read().decode()
        assert "Fabiola Prueba" in pagina and "Salir" in pagina
        # una cookie emitida para otro usuario o alterada no sirve
        falsa = cookie.replace("fabiola", "admin")
        with pytest.raises(urllib.error.HTTPError):
            sin.open(urllib.request.Request(base + "/", headers={"Cookie": falsa}))
    finally:
        srv.shutdown()


def test_colecciones_sin_proyectos_no_fallan(monkeypatch):
    from gpi.cliente import OpenProject, ErrorOpenProject
    op = OpenProject("http://x", "k")
    def get(ruta, **params):
        if ruta.startswith("/api/v3/projects"):
            return {"total": 0, "_embedded": {"elements": []}}
        raise ErrorOpenProject(f"GET {ruta} → HTTP 403", 403)
    monkeypatch.setattr(op, "get", get)
    assert op.estados() == [] and op.hrefs_cerrados() == set()
    assert list(op.paginar("/api/v3/work_packages")) == []


def test_403_con_proyectos_se_informa(monkeypatch):
    import pytest
    from gpi.cliente import OpenProject, ErrorOpenProject
    op = OpenProject("http://x", "k")
    def get(ruta, **params):
        if ruta.startswith("/api/v3/projects"):
            return {"total": 3, "_embedded": {"elements": []}}
        raise ErrorOpenProject(f"GET {ruta} → HTTP 403", 403)
    monkeypatch.setattr(op, "get", get)
    with pytest.raises(ErrorOpenProject):
        list(op.paginar("/api/v3/work_packages"))


def test_cartera_incluye_proyectos_creados_en_openproject():
    from gpi.seguimiento import proyectos_gpi
    from gpi.cliente import OpenProject

    class Op:
        href = staticmethod(OpenProject.href)
        def proyectos(self):
            return [
                {"id": 1, "identifier": "fuente-anid", "name": "Fuente ANID", "_links": {"self": {"href": "/p/1"}}},
                {"id": 2, "identifier": "fondef-1", "name": "Fondef", "_links": {"self": {"href": "/p/2"}, "parent": {"href": "/p/1"}}},
                {"id": 3, "identifier": "onu-mujeres", "name": "Onu Mujeres", "_links": {"self": {"href": "/p/3"}}},
                {"id": 4, "identifier": "demo-project", "name": "Demo", "active": False, "_links": {"self": {"href": "/p/4"}}},
            ]
    cartera = proyectos_gpi(Op())
    assert {v["nombre"]: v["fuente"] for v in cartera.values()} == {"Fondef": "ANID", "Onu Mujeres": "Otra"}


def test_planilla_proyecto_sin_hitos_y_con_descripciones(tmp_path, cfg):
    filas = [fila(tipo_hito="", fecha_hito="", responsable_hito="", responsable="", ejecutor="", fecha_inicio="",
                  fecha_termino="", estado="", estado_proyecto="No adjudicado", anio="2025", presupuesto_adjudicado="",
                  saldo_disponible="", descripcion_proyecto="Postulación a FOVI 2025.")]
    res = planilla.validar(escribir(tmp_path, filas), cfg)
    assert res.valida, res.errores
    p = res.proyectos[0]
    assert p.hitos == [] and p.anio == "2025" and p.fecha_inicio is None and p.descripcion.startswith("Postulación")
    assert cfg.proyecto_cerrado(p.estado)
    con = planilla.validar(escribir(tmp_path, [fila(responsable_hito="", descripcion_hito="Entregar el informe técnico")]), cfg)
    assert con.valida and con.proyectos[0].hitos[0].descripcion == "Entregar el informe técnico"
    mal = planilla.validar(escribir(tmp_path, [fila(anio="dos mil")]), cfg)
    assert any(x.campo == "anio" for x in mal.errores)


def test_filtro_por_anio_descripciones_e_informe(tmp_path, cfg, entorno):
    from gpi import informe
    from gpi.indicadores import calcular
    op, _ = entorno
    filas = [
        fila(codigo_proyecto="FOVI-2025", nombre_proyecto="Vinculación internacional", anio="2024, 2025",
             descripcion_proyecto="Seminario internacional con universidades socias.", tipo_hito="Informe final",
             fecha_hito="2026-11-25", responsable_hito="", descripcion_hito="Informe técnico final ante ANID"),
        fila(codigo_proyecto="FOVI-2025", nombre_proyecto="Vinculación internacional", anio="2024, 2025",
             descripcion_proyecto="Seminario internacional con universidades socias.", tipo_hito="Postulación",
             fecha_hito="2024-06-06", responsable_hito="", estado="Cumplido", fecha_cumplimiento="2024-06-06",
             descripcion_hito="Postulación enviada"),
        fila(codigo_proyecto="CURSO-2026", nombre_proyecto="Curso de intangibles", anio="2026", tipo_hito="", fecha_hito="",
             responsable_hito="", fecha_inicio="", fecha_termino="", estado_proyecto="En preparación",
             presupuesto_adjudicado="", saldo_disponible=""),
    ]
    res = planilla.validar(escribir(tmp_path, filas), cfg)
    assert res.valida, res.errores
    Cargador(op, cfg).cargar(res, progreso=lambda *_: None)
    todos = calcular(op, cfg, HOY)
    assert todos["anios"] == [2026, 2025, 2024] and todos["totales"]["proyectos"] == 2
    solo = calcular(op, cfg, HOY, anio=2026)
    assert [p["nombre"] for p in solo["proyectos"]] == ["Curso de intangibles"] and solo["anio"] == 2026
    assert [p["nombre"] for p in calcular(op, cfg, HOY, anio=2024)["proyectos"]] == ["Vinculación internacional"]
    d = informe.datos_informe(op, cfg, "FOVI-2025", HOY)
    assert d["proyecto"]["descripcion"].startswith("Seminario internacional")
    assert {h["descripcion"] for h in d["hitos"]} == {"Informe técnico final ante ANID", "Postulación enviada"}
    pagina = informe.html_informe(cfg, d)
    assert "Resumen del proyecto" in pagina and "Lo realizado" in pagina and "Postulación enviada" in pagina
    assert "Informe técnico final ante ANID" in pagina and "Lo pendiente" in pagina


def test_vencidos_antiguos_no_generan_correo(tmp_path, cfg, entorno):
    op, _ = entorno
    filas = [fila(tipo_hito="Informe de avance", fecha_hito="2026-06-01"),        # vencido hace más de 30 días
             fila(tipo_hito="Informe final", fecha_hito="2026-11-10")]            # vencido hace 6 días
    Cargador(op, cfg).cargar(planilla.validar(escribir(tmp_path, filas), cfg), progreso=lambda *_: None)
    hechos = avisos.avisar(op, cfg, hoy=HOY, enviar=Buzon(), registro=avisos.Registro(tmp_path / "r.csv"))
    assert [f["fecha_hito"] for f in hechos] == ["2026-11-10"]
