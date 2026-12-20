"""Configuración de GPI: config/gpi.json (versionado) + variables de entorno (.env, nunca versionado)."""
from __future__ import annotations

import json
import re
import os
import unicodedata
from pathlib import Path

RAIZ = Path(os.environ.get("GPI_RAIZ", Path(__file__).resolve().parents[2]))
RESULTADOS = RAIZ / "resultados"


CORREO = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def norm(texto: str) -> str:
    """Minúsculas, sin tildes ni espacios sobrantes: para comparar textos escritos a mano."""
    t = unicodedata.normalize("NFD", (texto or "").strip().lower())
    return " ".join("".join(c for c in t if unicodedata.category(c) != "Mn").split())


def _cargar_env(ruta: Path) -> None:
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        valor = valor.split(" #", 1)[0].strip().strip('"').strip("'")
        os.environ.setdefault(clave.strip(), valor)


class Config:
    def __init__(self, ruta: Path | None = None):
        _cargar_env(RAIZ / ".env")
        datos = json.loads((ruta or RAIZ / "config" / "gpi.json").read_text(encoding="utf-8"))
        self.fuentes: list[str] = datos["fuentes"]
        self.tipos_hito: dict[str, dict] = datos["tipos_hito"]
        av = datos.get("avisos", {})
        self.escalones: list[int] = sorted({int(x) for x in av.get("escalones_dias", [15, 10, 5, 3, 1]) if int(x) >= 0})
        self.repetir_vencidos: int = max(1, int(av.get("repetir_vencidos_dias", 7)))
        # Escalamiento: desde este número de días (y en los vencidos) el aviso va con copia a la coordinación.
        self.escalar_desde: int = int(av.get("escalar_a_coordinacion_desde_dias", 3))
        # Los hitos vencidos hace más de estos días dejan de generar correos (siguen visibles en el panel).
        self.max_dias_vencido: int = int(av.get("max_dias_vencido", 30))
        self.dias_por_rendir: int = int(datos.get("informe_rendicion", {}).get("dias_antes_del_termino", 30))
        self.estados_proyecto: list[str] = datos.get("estados_proyecto", ["Adjudicado", "Firma de convenio y resolución", "En proceso", "Cierre"])
        self.estado_defecto: str = datos.get("estado_proyecto_por_defecto", "En proceso")
        self.estados_cerrados: list[str] = datos.get("estados_proyecto_cerrados", ["Cierre"])
        self.panel: dict = datos.get("panel", {})
        self.resumen: dict = datos.get("resumen_semanal", {"dia_semana": 0, "horizonte_dias": 30})
        self.hora_avisos: str = datos.get("hora_avisos", "08:00")
        self.usuarios: dict = datos.get("usuarios", {})
        self.atributos: dict[str, str] = datos.get("atributos_proyecto", {})
        # entorno
        self.op_url = os.environ.get("OP_URL", "http://localhost:8080").rstrip("/")
        self.op_url_publica = os.environ.get("OP_URL_PUBLICA", self.op_url).rstrip("/")
        self.op_api_key = os.environ.get("OP_API_KEY", "")
        self.smtp_host = os.environ.get("SMTP_HOST", "")
        self.smtp_port = int(os.environ.get("SMTP_PORT", "1025") or 1025)
        self.smtp_user = os.environ.get("SMTP_USER", "")
        self.smtp_pass = os.environ.get("SMTP_PASS", "")
        self.smtp_tls = os.environ.get("SMTP_TLS", "false").lower() in ("1", "true", "si", "sí")
        self.remitente = os.environ.get("GPI_REMITENTE", "gpi@gpi.local")
        self.coordinacion = [c.strip() for c in os.environ.get("GPI_COORDINACION", "coordinacion@gpi.local").split(",") if c.strip()]
        # Si se define, TODOS los avisos van a estas direcciones (útil con usuarios anonimizados o en pruebas).
        self.destino_avisos = [c.strip() for c in os.environ.get("GPI_DESTINO_AVISOS", "").split(",") if c.strip()]
        self.panel_url = os.environ.get("GPI_PANEL_URL", "http://localhost:8090").rstrip("/")
        # Clave de acceso al panel. Vacía: el panel no pide clave (solo para uso local en 127.0.0.1).
        self.panel_clave = os.environ.get("GPI_PANEL_CLAVE", "")
        # Prefijo de ruta cuando el panel se publica detrás del proxy, por ejemplo "/panel".
        self.panel_base = "/" + os.environ.get("GPI_PANEL_BASE", "").strip("/") if os.environ.get("GPI_PANEL_BASE", "").strip("/") else ""

    # -- catálogos normalizados ------------------------------------------------
    # ---- usuarios del panel (mismo usuario y clave que en OpenProject; ./gpi usuario)
    @property
    def cuentas_panel(self):
        from .usuarios import Usuarios
        return Usuarios(Path(os.environ.get("GPI_USUARIOS") or RAIZ / "datos" / "usuarios.json"))

    # ---- destinatarios adicionales de los avisos (se administran desde el panel o con ./gpi correo)
    @property
    def ruta_destinatarios(self) -> Path:
        return RAIZ / "datos" / "destinatarios.json"

    def destinatarios(self) -> list[str]:
        try:
            return list(json.loads(self.ruta_destinatarios.read_text(encoding="utf-8")).get("correos", []))
        except (OSError, ValueError):
            return []

    def guardar_destinatarios(self, correos: list[str]) -> list[str]:
        limpios = sorted({c.strip().lower() for c in correos if CORREO.match(c.strip())})
        self.ruta_destinatarios.parent.mkdir(parents=True, exist_ok=True)
        self.ruta_destinatarios.write_text(json.dumps({"correos": limpios}, ensure_ascii=False, indent=1), encoding="utf-8")
        return limpios

    def agregar_destinatario(self, correo: str) -> bool:
        if not CORREO.match(correo.strip()) or len(correo) > 120:
            return False
        self.guardar_destinatarios([*self.destinatarios(), correo])
        return True

    def quitar_destinatario(self, correo: str) -> None:
        self.guardar_destinatarios([c for c in self.destinatarios() if c != correo.strip().lower()])

    def fuente_canonica(self, texto: str) -> str | None:
        alias = {norm(f): f for f in self.fuentes}
        alias.update({"interna": "Interno", "otro": "Otra", "otros": "Otra", "otras": "Otra"})
        return alias.get(norm(texto))

    def tipo_canonico(self, texto: str) -> str | None:
        n = norm(texto)
        for nombre, info in self.tipos_hito.items():
            if n == norm(nombre) or n in (norm(s) for s in info.get("sinonimos", [])):
                return nombre
        return None

    def estado_canonico(self, texto: str) -> str | None:
        alias = {norm(e): e for e in self.estados_proyecto}
        alias.update({"firma": "Firma de convenio y resolución", "firma de convenio": "Firma de convenio y resolución",
                      "en ejecucion": "En proceso", "ejecucion": "En proceso", "cerrado": "Cierre",
                      "en diseno": "En preparación", "en preparacion": "En preparación", "terminado": "Terminado",
                      "perdido": "No adjudicado"})
        e = alias.get(norm(texto))
        return e if e in self.estados_proyecto else None

    def proyecto_cerrado(self, estado: str | None) -> bool:
        return norm(estado or "") in {norm(e) for e in self.estados_cerrados}

    def escalon(self, dias: int) -> int | None:
        """Escalón de aviso vigente: el menor escalón que es mayor o igual a los días que faltan.

        Con [15, 10, 5, 3, 1]: faltan 12 días → escalón 15; faltan 4 → 5; faltan 0 o 1 → 1; faltan 16 → ninguno.
        """
        if dias < 0:
            return None
        return next((e for e in self.escalones if dias <= e), None)
