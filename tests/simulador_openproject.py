"""Simulador mínimo de la API v3 de OpenProject para las pruebas automáticas (RNF-06).

Implementa solo los recursos que usa GPI: proyectos, tipos, estados, roles, usuarios,
membresías y paquetes de trabajo. No reemplaza las pruebas contra OpenProject real.
"""
from __future__ import annotations

import base64
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

API_KEY = "token-de-prueba"


CAMPOS = [("Fuente de financiamiento", ["ANID", "CORFO", "Interno", "Otra"]),
          ("Estado del proyecto", ["Adjudicado", "Firma de convenio y resolución", "En proceso", "Cierre"]),
          ("Investigador responsable", None), ("Ejecutor", None), ("Fecha de inicio", None), ("Fecha de término", None),
          ("Presupuesto adjudicado", None), ("Saldo disponible", None)]


def esquema_proyecto():
    esquema, n = {"_type": "Schema"}, 0
    for i, (nombre, opciones) in enumerate(CAMPOS, start=1):
        campo = {"type": "CustomOption" if opciones else "String", "name": nombre}
        if opciones:
            valores = []
            for o in opciones:
                n += 1
                valores.append({"value": o, "_links": {"self": {"href": f"/api/v3/custom_options/{n}", "title": o}}})
            campo["_embedded"] = {"allowedValues": valores}
        esquema[f"customField{i}"] = campo
    return esquema


def _personalizados(p, b):
    """Guarda en el proyecto los campos personalizados que vienen en el cuerpo (valores y enlaces)."""
    opciones = {v["_links"]["self"]["href"]: v["value"] for c in esquema_proyecto().values() if isinstance(c, dict)
                for v in c.get("_embedded", {}).get("allowedValues", [])}
    for k, v in b.items():
        if k.startswith("customField"):
            p[k] = v
    for k, v in b.get("_links", {}).items():
        if k.startswith("customField"):
            p["_links"][k] = {"href": v["href"], "title": opciones.get(v["href"])}


class Estado:
    def __init__(self, con_tipos: bool = True, con_campos: bool = True):
        self.con_campos = con_campos
        self.proyectos, self.paquetes, self.usuarios, self.miembros = [], [], [], []
        self.tipos = [self._tipo(1, "Task", False), self._tipo(2, "Milestone", True)]
        if con_tipos:
            for i, n in enumerate(["Informe de avance", "Informe final", "Boleta de garantía"], start=3):
                self.tipos.append(self._tipo(i, n, True))
        self.estados = [self._estado(1, "New", False, True), self._estado(7, "In progress", False),
                        self._estado(12, "Closed", True)]
        self.roles = [{"id": 3, "name": "Member", "_links": {"self": {"href": "/api/v3/roles/3", "title": "Member"}}}]
        self.usuarios.append({"id": 1, "login": "admin", "name": "OpenProject Admin", "email": "admin@example.net",
                              "_links": {"self": {"href": "/api/v3/users/1", "title": "OpenProject Admin"}}})

    @staticmethod
    def _tipo(i, n, hito):
        return {"id": i, "name": n, "isMilestone": hito, "_links": {"self": {"href": f"/api/v3/types/{i}", "title": n}}}

    @staticmethod
    def _estado(i, n, cerrado, defecto=False):
        return {"id": i, "name": n, "isClosed": cerrado, "isDefault": defecto,
                "_links": {"self": {"href": f"/api/v3/statuses/{i}", "title": n}}}


def _coleccion(elementos, q):
    size, off = int(q.get("pageSize", ["20"])[0]), int(q.get("offset", ["1"])[0])
    pagina = elementos[(off - 1) * size: off * size]
    return {"_type": "Collection", "total": len(elementos), "count": len(pagina), "_embedded": {"elements": pagina}}


def crear_manejador(st: Estado):
    class M(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _enviar(self, codigo, obj):
            cuerpo = json.dumps(obj).encode()
            self.send_response(codigo)
            self.send_header("Content-Type", "application/hal+json")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def _auth(self):
            esperado = "Basic " + base64.b64encode(f"apikey:{API_KEY}".encode()).decode()
            if self.headers.get("Authorization") != esperado:
                self._enviar(401, {"message": "You did not provide the correct credentials."})
                return False
            return True

        def _cuerpo(self):
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}")

        def _proyecto(self, ref):
            return next((p for p in st.proyectos if str(p["id"]) == str(ref) or p["identifier"] == ref), None)

        def _por_href(self, lista, href):
            return next((x for x in lista if x["_links"]["self"]["href"] == href), None)

        def do_GET(self):
            if not self._auth():
                return
            u = urlparse(self.path)
            q, r = parse_qs(u.query), u.path
            filtros = json.loads(q.get("filters", ["[]"])[0])
            if r == "/api/v3":
                return self._enviar(200, {"coreVersion": "17.9.7-simulador"})
            if r == "/api/v3/users/me":
                return self._enviar(200, st.usuarios[0])
            if r == "/api/v3/projects/schema":
                return self._enviar(200, esquema_proyecto() if st.con_campos else {"_type": "Schema"})
            if r == "/api/v3/projects":
                return self._enviar(200, _coleccion(st.proyectos, q))
            if r == "/api/v3/types":
                return self._enviar(200, _coleccion(st.tipos, q))
            if r == "/api/v3/statuses":
                return self._enviar(200, _coleccion(st.estados, q))
            if r == "/api/v3/roles":
                return self._enviar(200, _coleccion(st.roles, q))
            if r == "/api/v3/users":
                logins = [v.lower() for f in filtros for v in f.get("login", {}).get("values", [])]
                return self._enviar(200, _coleccion([x for x in st.usuarios if not logins or x["login"].lower() in logins], q))
            m = re.fullmatch(r"/api/v3/users/(\d+)", r)
            if m:
                x = next((x for x in st.usuarios if x["id"] == int(m.group(1))), None)
                return self._enviar(200, x) if x else self._enviar(404, {"message": "not found"})
            if r == "/api/v3/memberships":
                ids = [v for f in filtros for v in f.get("project", {}).get("values", [])]
                return self._enviar(200, _coleccion([x for x in st.miembros if not ids or
                                                     x["_links"]["project"]["href"].rsplit("/", 1)[1] in ids], q))
            m = re.fullmatch(r"/api/v3/projects/([^/]+)/work_packages", r)
            if m:
                p = self._proyecto(m.group(1))
                return self._enviar(200, _coleccion([w for w in st.paquetes if w["_links"]["project"]["href"] == p["_links"]["self"]["href"]], q))
            if r == "/api/v3/work_packages":
                elems = st.paquetes
                if any(f.get("status", {}).get("operator") == "o" for f in filtros):
                    cerrados = {e["_links"]["self"]["href"] for e in st.estados if e["isClosed"]}
                    elems = [w for w in elems if w["_links"]["status"]["href"] not in cerrados]
                return self._enviar(200, _coleccion(elems, q))
            m = re.fullmatch(r"/api/v3/work_packages/(\d+)", r)
            if m:
                w = next((w for w in st.paquetes if w["id"] == int(m.group(1))), None)
                return self._enviar(200, w) if w else self._enviar(404, {"message": "not found"})
            m = re.fullmatch(r"/api/v3/projects/([^/]+)", r)
            if m:
                p = self._proyecto(m.group(1))
                return self._enviar(200, p) if p else self._enviar(404, {"message": "The requested resource could not be found."})
            self._enviar(404, {"message": f"no simulado: {r}"})

        def do_POST(self):
            if not self._auth():
                return
            r, b = urlparse(self.path).path, self._cuerpo()
            if r == "/api/v3/projects":
                if not re.fullmatch(r"[a-z][a-z0-9\-_]*", b.get("identifier", "")):
                    return self._enviar(422, {"message": "Identifier is invalid."})
                if self._proyecto(b["identifier"]):
                    return self._enviar(422, {"message": "Identifier has already been taken."})
                pid = len(st.proyectos) + 1
                p = {"_type": "Project", "id": pid, "identifier": b["identifier"], "name": b["name"], "active": True,
                     "description": b.get("description"),
                     "_links": {"self": {"href": f"/api/v3/projects/{pid}", "title": b["name"]},
                                "parent": b.get("_links", {}).get("parent", {"href": None})}}
                _personalizados(p, b)
                st.proyectos.append(p)
                return self._enviar(201, p)
            if r == "/api/v3/users":
                if any(x["login"] == b["login"] for x in st.usuarios):
                    return self._enviar(422, {"message": "Username has already been taken."})
                if len(b.get("password", "")) < 10:
                    return self._enviar(422, {"message": "Password is too short."})
                uid = len(st.usuarios) + 1
                nombre = f"{b['firstName']} {b['lastName']}"
                x = {"id": uid, "login": b["login"], "email": b["email"], "name": nombre,
                     "_links": {"self": {"href": f"/api/v3/users/{uid}", "title": nombre}}}
                st.usuarios.append(x)
                return self._enviar(201, x)
            if r == "/api/v3/memberships":
                st.miembros.append({"id": len(st.miembros) + 1, "_links": b["_links"]})
                return self._enviar(201, st.miembros[-1])
            m = re.fullmatch(r"/api/v3/projects/([^/]+)/work_packages", r)
            if m:
                p = self._proyecto(m.group(1))
                enlaces = b.get("_links", {})
                tipo = self._por_href(st.tipos, enlaces["type"]["href"])
                if tipo["isMilestone"] and "date" not in b:
                    return self._enviar(422, {"message": "Date can't be blank."})
                responsable = enlaces.get("assignee")
                if responsable:
                    es_miembro = any(x["_links"]["principal"]["href"] == responsable["href"] and
                                     x["_links"]["project"]["href"] == p["_links"]["self"]["href"] for x in st.miembros)
                    if not es_miembro:
                        return self._enviar(422, {"message": "Assignee is invalid."})
                    responsable = {"href": responsable["href"], "title": self._por_href(st.usuarios, responsable["href"])["name"]}
                wid = len(st.paquetes) + 1
                w = {"_type": "WorkPackage", "id": wid, "lockVersion": 0, "subject": b["subject"], "date": b.get("date"),
                     "dueDate": b.get("dueDate"), "description": b.get("description"),
                     "_links": {"self": {"href": f"/api/v3/work_packages/{wid}"},
                                "project": {"href": p["_links"]["self"]["href"], "title": p["name"]},
                                "type": tipo["_links"]["self"], "assignee": responsable or {"href": None},
                                "status": enlaces.get("status", st.estados[0]["_links"]["self"])}}
                st.paquetes.append(w)
                return self._enviar(201, w)
            self._enviar(404, {"message": f"no simulado: {r}"})

        def do_PATCH(self):
            if not self._auth():
                return
            r, b = urlparse(self.path).path, self._cuerpo()
            m = re.fullmatch(r"/api/v3/projects/(\d+)", r)
            if m:
                p = self._proyecto(m.group(1))
                p["name"] = b.get("name", p["name"])
                p["description"] = b.get("description", p["description"])
                _personalizados(p, b)
                return self._enviar(200, p)
            m = re.fullmatch(r"/api/v3/work_packages/(\d+)", r)
            if m:
                w = next(w for w in st.paquetes if w["id"] == int(m.group(1)))
                if b.get("lockVersion") != w["lockVersion"]:
                    return self._enviar(409, {"message": "Could not update the resource because of conflicting modifications."})
                for k, v in b.get("_links", {}).items():
                    if k == "assignee":
                        v = {"href": v["href"], "title": self._por_href(st.usuarios, v["href"])["name"]}
                    if k == "type":
                        v = self._por_href(st.tipos, v["href"])["_links"]["self"]
                    w["_links"][k] = v
                if "description" in b:
                    w["description"] = b["description"]
                w["lockVersion"] += 1
                return self._enviar(200, w)
            self._enviar(404, {"message": f"no simulado: {r}"})
    return M


def iniciar(puerto: int = 0, con_tipos: bool = True, con_campos: bool = True):
    """Levanta el simulador en un hilo. Devuelve (servidor, estado, url)."""
    st = Estado(con_tipos, con_campos)
    srv = ThreadingHTTPServer(("127.0.0.1", puerto), crear_manejador(st))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, st, f"http://127.0.0.1:{srv.server_address[1]}"


if __name__ == "__main__":
    import sys
    import time
    _, _, url = iniciar(int(sys.argv[1]) if len(sys.argv) > 1 else 8099)
    print(f"Simulador en {url} (token: {API_KEY})")
    while True:
        time.sleep(3600)
