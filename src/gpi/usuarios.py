"""Usuarios del panel (RF-12, RNF-02). La clave nunca se guarda: solo su derivación PBKDF2 con sal propia.

Cada usuario del panel tiene, con el mismo nombre de usuario y la misma clave, una cuenta en OpenProject
(la crea ./gpi usuario). El archivo datos/usuarios.json no se versiona.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from pathlib import Path

ITERACIONES = 200_000
LARGO_MINIMO = 10  # el mismo mínimo que exige OpenProject


def _derivar(clave: str, sal: bytes, iteraciones: int = ITERACIONES) -> str:
    return hashlib.pbkdf2_hmac("sha256", clave.encode("utf-8"), sal, iteraciones).hex()


class Usuarios:
    def __init__(self, ruta: Path):
        self.ruta = ruta

    def _leer(self) -> dict:
        try:
            return json.loads(self.ruta.read_text(encoding="utf-8")).get("usuarios", {})
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def _escribir(self, usuarios: dict) -> None:
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps({"usuarios": usuarios}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.ruta)
        try:
            os.chmod(self.ruta, 0o600)
        except OSError:
            pass

    @staticmethod
    def normalizar(login: str) -> str:
        return (login or "").strip().lower()

    @staticmethod
    def login_valido(login: str) -> bool:
        return bool(re.fullmatch(r"[a-z0-9._-]{2,40}", Usuarios.normalizar(login)))

    def hay(self) -> bool:
        return bool(self._leer())

    def listar(self) -> list[dict]:
        return [{"login": k, "nombre": v.get("nombre", k)} for k, v in sorted(self._leer().items())]

    def fijar(self, login: str, clave: str, nombre: str = "") -> None:
        clave_ok = len(clave) >= LARGO_MINIMO
        if not self.login_valido(login):
            raise ValueError("El usuario solo puede tener letras sin tilde, números, punto, guion o guion bajo.")
        if not clave_ok:
            raise ValueError(f"La clave debe tener al menos {LARGO_MINIMO} caracteres.")
        usuarios = self._leer()
        k = self.normalizar(login)
        sal = os.urandom(16)
        usuarios[k] = {"nombre": nombre.strip() or login.strip(), "sal": sal.hex(), "iteraciones": ITERACIONES,
                       "clave": _derivar(clave, sal)}
        self._escribir(usuarios)

    def quitar(self, login: str) -> bool:
        usuarios = self._leer()
        if usuarios.pop(self.normalizar(login), None) is None:
            return False
        self._escribir(usuarios)
        return True

    def verificar(self, login: str, clave: str) -> str | None:
        """Devuelve el nombre para mostrar si el usuario y la clave son correctos."""
        u = self._leer().get(self.normalizar(login))
        if not u:
            _derivar(clave or "x", b"\0" * 16)  # mismo costo de tiempo que un usuario existente
            return None
        calculada = _derivar(clave or "", bytes.fromhex(u["sal"]), int(u.get("iteraciones", ITERACIONES)))
        return u.get("nombre", login) if hmac.compare_digest(calculada, u["clave"]) else None

    def nombre(self, login: str) -> str:
        return self._leer().get(self.normalizar(login), {}).get("nombre", login)
