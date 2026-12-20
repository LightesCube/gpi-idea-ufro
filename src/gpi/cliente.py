"""Cliente de la API REST v3 de OpenProject (HAL+JSON, autenticación por token)."""
from __future__ import annotations

import json
from typing import Any, Iterator

import requests


class ErrorOpenProject(RuntimeError):
    def __init__(self, mensaje: str, estado: int = 0):
        super().__init__(mensaje)
        self.estado = estado


class OpenProject:
    def __init__(self, url: str, api_key: str, timeout: int = 60):
        if not api_key:
            raise ErrorOpenProject("Falta OP_API_KEY en .env. Ejecuta ./gpi configurar para generarlo.")
        self.url = url.rstrip("/")
        self.s = requests.Session()
        self.s.auth = ("apikey", api_key)
        self.s.headers.update({"Content-Type": "application/json", "Accept": "application/hal+json"})
        self.timeout = timeout
        self._cache: dict[str, Any] = {}

    # ------------------------------------------------------------------ HTTP
    def _req(self, metodo: str, ruta: str, **kw) -> dict[str, Any]:
        url = ruta if ruta.startswith("http") else f"{self.url}{ruta}"
        try:
            r = self.s.request(metodo, url, timeout=self.timeout, **kw)
        except requests.RequestException as e:
            raise ErrorOpenProject(f"No se pudo conectar con OpenProject en {self.url}: {e}") from e
        if r.status_code >= 400:
            try:
                det = r.json()
                msg = det.get("message", r.text)
                errores = det.get("_embedded", {}).get("errors", [])
                if errores:
                    msg += " | " + "; ".join(e.get("message", "") for e in errores)
            except ValueError:
                msg = r.text[:300]
            raise ErrorOpenProject(f"{metodo} {ruta} → HTTP {r.status_code}: {msg}", r.status_code)
        return r.json() if r.content else {}

    def get(self, ruta: str, **params) -> dict[str, Any]:
        return self._req("GET", ruta, params=params or None)

    def post(self, ruta: str, cuerpo: dict, **params) -> dict[str, Any]:
        return self._req("POST", ruta, data=json.dumps(cuerpo), params=params or None)

    def patch(self, ruta: str, cuerpo: dict, **params) -> dict[str, Any]:
        return self._req("PATCH", ruta, data=json.dumps(cuerpo), params=params or None)

    def _sin_proyectos(self) -> bool:
        try:
            # Solo cuentan los proyectos activos: los de demostración quedan archivados y no dan permisos.
            datos = self.get("/api/v3/projects", pageSize=1,
                             filters=self.filtros({"active": {"operator": "=", "values": ["t"]}}))
        except ErrorOpenProject:
            return False
        return not datos.get("total", 0)

    def paginar(self, ruta: str, page_size: int = 100, **params) -> Iterator[dict[str, Any]]:
        offset = 1
        while True:
            try:
                datos = self.get(ruta, pageSize=page_size, offset=offset, **params)
            except ErrorOpenProject as e:
                # Mientras no hay ningún proyecto activo (instalación nueva sin la muestra), OpenProject
                # niega con 403 las colecciones que dependen de permisos de proyecto, como estados y
                # paquetes de trabajo. En ese caso la colección está vacía; cualquier otro 403 se informa.
                if e.estado == 403 and not ruta.startswith("/api/v3/projects") and self._sin_proyectos():
                    return
                raise
            elementos = datos.get("_embedded", {}).get("elements", [])
            yield from elementos
            if not elementos or offset * page_size >= datos.get("total", 0):
                break
            offset += 1

    @staticmethod
    def filtros(*condiciones: dict) -> str:
        return json.dumps(list(condiciones))

    @staticmethod
    def href(recurso: dict) -> str:
        return recurso["_links"]["self"]["href"]

    # ------------------------------------------------------------ catálogos
    def yo(self) -> dict[str, Any]:
        return self.get("/api/v3/users/me")

    def version(self) -> str:
        return self.get("/api/v3").get("coreVersion") or "desconocida"

    def _lista(self, clave: str, ruta: str) -> list[dict[str, Any]]:
        if clave not in self._cache:
            self._cache[clave] = list(self.paginar(ruta))
        return self._cache[clave]

    def tipos(self) -> list[dict[str, Any]]:
        return self._lista("tipos", "/api/v3/types")

    def estados(self) -> list[dict[str, Any]]:
        return self._lista("estados", "/api/v3/statuses")

    def roles(self) -> list[dict[str, Any]]:
        return self._lista("roles", "/api/v3/roles")

    def estado_cerrado(self) -> dict[str, Any] | None:
        cerrados = [e for e in self.estados() if e.get("isClosed")]
        for nombre in ("closed", "cerrado", "cerrada"):
            for e in cerrados:
                if e.get("name", "").lower() == nombre:
                    return e
        return cerrados[0] if cerrados else None

    def estado_inicial(self) -> dict[str, Any] | None:
        for e in self.estados():
            if e.get("isDefault"):
                return e
        abiertos = [e for e in self.estados() if not e.get("isClosed")]
        return abiertos[0] if abiertos else None

    def hrefs_cerrados(self) -> set[str]:
        return {self.href(e) for e in self.estados() if e.get("isClosed")}

    def rol_miembro(self) -> dict[str, Any] | None:
        roles = self.roles()
        for nombre in ("member", "miembro", "project admin", "administrador del proyecto"):
            for r in roles:
                if r.get("name", "").lower() == nombre:
                    return r
        return None

    # -------------------------------------------------------------- proyectos
    def proyectos(self) -> list[dict[str, Any]]:
        return list(self.paginar("/api/v3/projects"))

    def proyecto(self, ref: str | int) -> dict[str, Any] | None:
        try:
            return self.get(f"/api/v3/projects/{ref}")
        except ErrorOpenProject as e:
            if e.estado == 404:
                return None
            raise

    def crear_proyecto(self, cuerpo: dict) -> dict[str, Any]:
        return self.post("/api/v3/projects", cuerpo)

    def actualizar_proyecto(self, id_proyecto: int, cuerpo: dict) -> dict[str, Any]:
        return self.patch(f"/api/v3/projects/{id_proyecto}", cuerpo)

    def atributos_proyecto(self) -> dict[str, dict[str, Any]]:
        """{nombre visible: {clave, tipo, opciones{texto: href}}} según /api/v3/projects/schema."""
        if "atributos" in self._cache:
            return self._cache["atributos"]
        resultado: dict[str, dict[str, Any]] = {}
        try:
            esquema = self.get("/api/v3/projects/schema")
        except ErrorOpenProject:
            esquema = {}
        for clave, info in esquema.items():
            if not clave.startswith("customField") or not isinstance(info, dict):
                continue
            opciones: dict[str, str] = {}
            permitidos = info.get("_embedded", {}).get("allowedValues")
            if permitidos is None:
                enlace = info.get("_links", {}).get("allowedValues")
                if isinstance(enlace, list):
                    permitidos = [{"value": l.get("title"), "_links": {"self": {"href": l.get("href")}}} for l in enlace]
                elif isinstance(enlace, dict) and enlace.get("href"):
                    try:
                        permitidos = self.get(enlace["href"]).get("_embedded", {}).get("elements", [])
                    except ErrorOpenProject:
                        permitidos = []
            for op in permitidos or []:
                texto = op.get("value") or op.get("name") or op.get("title")
                enlace = op.get("_links", {}).get("self", {}).get("href")
                if texto and enlace:
                    opciones[texto] = enlace
            resultado[info.get("name", clave)] = {"clave": clave, "tipo": info.get("type"), "opciones": opciones}
        self._cache["atributos"] = resultado
        return resultado

    # ---------------------------------------------------------------- usuarios
    def usuario_por_login(self, login: str) -> dict[str, Any] | None:
        f = self.filtros({"login": {"operator": "=", "values": [login]}})
        elementos = self.get("/api/v3/users", filters=f).get("_embedded", {}).get("elements", [])
        return next((u for u in elementos if u.get("login", "").lower() == login.lower()), None)

    def usuarios(self) -> list[dict[str, Any]]:
        if "usuarios" not in self._cache:
            self._cache["usuarios"] = list(self.paginar("/api/v3/users"))
        return self._cache["usuarios"]

    def crear_usuario(self, cuerpo: dict) -> dict[str, Any]:
        return self.post("/api/v3/users", cuerpo)

    def usuario(self, href: str) -> dict[str, Any]:
        if href not in self._cache:
            self._cache[href] = self.get(href)
        return self._cache[href]

    def miembros(self, id_proyecto: int) -> set[str]:
        f = self.filtros({"project": {"operator": "=", "values": [str(id_proyecto)]}})
        return {m["_links"]["principal"]["href"] for m in self.paginar("/api/v3/memberships", filters=f)}

    def agregar_miembro(self, href_proyecto: str, href_usuario: str, href_rol: str) -> dict[str, Any]:
        # sendNotification=false: agregar a alguien a decenas de proyectos en una carga no debe mandarle un correo por cada uno
        return self.post("/api/v3/memberships", {"_links": {
            "project": {"href": href_proyecto}, "principal": {"href": href_usuario}, "roles": [{"href": href_rol}]},
            "_meta": {"sendNotification": False}})

    # ---------------------------------------------------- paquetes de trabajo
    def paquetes(self, id_proyecto: int | None = None, filtros: str | None = None) -> list[dict[str, Any]]:
        ruta = f"/api/v3/projects/{id_proyecto}/work_packages" if id_proyecto else "/api/v3/work_packages"
        return list(self.paginar(ruta, filters=filtros if filtros is not None else "[]"))

    def crear_paquete(self, id_proyecto: int, cuerpo: dict) -> dict[str, Any]:
        # notify=false: la carga masiva no debe generar una avalancha de correos
        return self.post(f"/api/v3/projects/{id_proyecto}/work_packages", cuerpo, notify="false")

    def paquete(self, id_paquete: int) -> dict[str, Any]:
        return self.get(f"/api/v3/work_packages/{int(id_paquete)}")

    def actualizar_paquete(self, paquete: dict, cambios: dict) -> dict[str, Any]:
        cuerpo = {"lockVersion": paquete.get("lockVersion", 0), **cambios}
        return self.patch(f"/api/v3/work_packages/{paquete['id']}", cuerpo, notify="false")
