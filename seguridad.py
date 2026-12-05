"""Usuarios, sesiones y operaciones administrativas persistentes."""
import hashlib
import os
import re
import secrets
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from time import time

from werkzeug.security import check_password_hash, generate_password_hash

from eventos import Eventos

USUARIO = re.compile(r"[a-z0-9][a-z0-9_.-]{2,39}")
CORREO = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
DURACION_SESION = 8 * 3600


def base_local():
    """Resuelve la ubicación de la base de cuentas y registros."""
    return Path(os.getenv("TTN_DB_PATH", "instancia/ttn.sqlite3"))


def usuario_valido(valor):
    """Normaliza y valida el nombre de una cuenta."""
    nombre = valor.strip().lower() if isinstance(valor, str) else ""
    if not USUARIO.fullmatch(nombre):
        raise ValueError("Usa de 3 a 40 caracteres: letras sin acentos, números, punto, guion o guion bajo.")
    return nombre


def correo_valido(valor, requerido=False):
    """Normaliza y valida una dirección de correo asociada a una cuenta."""
    correo = valor.strip().lower() if isinstance(valor, str) else ""
    if not correo and not requerido:
        return ""
    if not CORREO.fullmatch(correo):
        raise ValueError("Indica un correo electrónico válido." if correo else "El correo es obligatorio para las cuentas admin.")
    return correo


def hash_clave(clave):
    """Comprueba la longitud de la contraseña y genera un hash scrypt."""
    if not isinstance(clave, str) or not 12 <= len(clave) <= 128:
        raise ValueError("La contraseña debe tener de 12 a 128 caracteres.")
    return generate_password_hash(clave, method="scrypt")


def huella(token):
    """Obtiene la huella del token que se guarda en SQLite."""
    return hashlib.sha256(token.encode("ascii")).hexdigest()


class Seguridad:
    def __init__(self, ruta):
        """Prepara la base de usuarios, sesiones y configuración."""
        self.ruta = Path(ruta)
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self.hash_ficticio = hash_clave(secrets.token_urlsafe(24))
        with self.conexion() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS usuarios (
                    nombre TEXT PRIMARY KEY,
                    clave TEXT NOT NULL,
                    rol TEXT NOT NULL CHECK (rol IN ('usuario', 'admin')),
                    correo TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS sesiones (
                    huella TEXT PRIMARY KEY,
                    nombre TEXT NOT NULL REFERENCES usuarios(nombre) ON DELETE CASCADE,
                    vence REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ajustes (
                    clave TEXT PRIMARY KEY,
                    valor INTEGER NOT NULL
                );
            """)
            columnas_usuarios = {fila["name"] for fila in db.execute("PRAGMA table_info(usuarios)")}
            if "correo" not in columnas_usuarios:
                db.execute("ALTER TABLE usuarios ADD COLUMN correo TEXT NOT NULL DEFAULT ''")

        self.eventos = Eventos(self)

    def auditar_cambio(self, db, auditoria, accion, detalle, objetivo):
        """Escribe un cambio administrativo en la misma transacción."""
        if auditoria:
            actor, referencia = auditoria
            self.eventos.insertar(db, "admin", "info", accion, detalle, referencia, actor, objetivo)

    @contextmanager
    def conexion(self):
        """Abre y cierra una conexión SQLite con claves foráneas activas."""
        with closing(sqlite3.connect(self.ruta, timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    def crear(self, nombre, clave, rol="usuario", correo="", *, inicial=False, auditoria=None):
        """Agrega una cuenta con su rol y contraseña protegida."""
        nombre, clave = usuario_valido(nombre), hash_clave(clave)
        if rol not in ("usuario", "admin"):
            raise ValueError("El rol no es válido.")
        correo = correo_valido(correo, requerido=rol == "admin")
        with self.conexion() as db:
            db.execute("BEGIN IMMEDIATE")
            if inicial and db.execute("SELECT 1 FROM usuarios LIMIT 1").fetchone():
                raise ValueError("El administrador inicial ya fue configurado.")
            creado = db.execute("INSERT OR IGNORE INTO usuarios(nombre,clave,rol,correo) VALUES (?,?,?,?)",
                                (nombre, clave, rol, correo))
            if not creado.rowcount:
                raise ValueError("Ese nombre de usuario ya existe.")
            self.auditar_cambio(db, auditoria, "alta_usuario", f"Cuenta creada con rol {rol}.", nombre)

    def entrar(self, nombre, clave):
        """Valida credenciales y emite un token de sesión temporal."""
        nombre = nombre.strip().lower() if isinstance(nombre, str) else ""
        if not USUARIO.fullmatch(nombre) or not isinstance(clave, str) or not 1 <= len(clave) <= 128:
            return None
        with self.conexion() as db:
            cuenta = db.execute("SELECT * FROM usuarios WHERE nombre=?", (nombre,)).fetchone()
            if not check_password_hash(cuenta["clave"] if cuenta else self.hash_ficticio, clave) or not cuenta:
                return None
            token = secrets.token_urlsafe(32)
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM sesiones WHERE vence<=?", (time(),))
            guardada = db.execute("""
                INSERT INTO sesiones SELECT ?, nombre, ? FROM usuarios WHERE nombre=? AND clave=?
            """, (huella(token), time() + DURACION_SESION, nombre, cuenta["clave"]))
            if guardada.rowcount:
                return {"nombre": nombre, "rol": cuenta["rol"], "token": token}

    def identidad(self, token):
        """Recupera la cuenta asociada a un token vigente."""
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            return None
        with self.conexion() as db:
            fila = db.execute("""
                SELECT u.nombre,u.rol FROM sesiones s JOIN usuarios u ON u.nombre=s.nombre
                WHERE s.huella=? AND s.vence>?
            """, (huella(token), time())).fetchone()
            return dict(fila) if fila else None

    def salir(self, token):
        """Revoca el token presentado por el usuario."""
        with self.conexion() as db:
            db.execute("DELETE FROM sesiones WHERE huella=?", (huella(token),))

    def listar(self):
        """Lista los usuarios y roles sin exponer secretos."""
        with self.conexion() as db:
            return [dict(fila) for fila in db.execute("SELECT nombre,rol,correo FROM usuarios ORDER BY nombre")]

    def actualizar_correo(self, nombre, correo, *, auditoria=None):
        """Asocia un correo a una cuenta y exige dirección para toda cuenta admin."""
        nombre = usuario_valido(nombre)
        with self.conexion() as db:
            cuenta = db.execute("SELECT rol FROM usuarios WHERE nombre=?", (nombre,)).fetchone()
            if not cuenta:
                raise ValueError("El usuario ya no existe.")
            correo = correo_valido(correo, requerido=cuenta["rol"] == "admin")
            db.execute("UPDATE usuarios SET correo=? WHERE nombre=?", (correo, nombre))
            self.auditar_cambio(db, auditoria, "actualizar_correo", "Correo de la cuenta actualizado.", nombre)

    def correos_admin(self):
        """Devuelve los correos configurados para cuentas con rol admin."""
        with self.conexion() as db:
            return [fila[0] for fila in db.execute(
                "SELECT correo FROM usuarios WHERE rol='admin' AND correo<>'' ORDER BY nombre"
            )]

    def restablecer(self, nombre, clave, *, auditoria=None):
        """Cambia la contraseña y cierra las sesiones vigentes de la cuenta."""
        nombre, clave = usuario_valido(nombre), hash_clave(clave)
        with self.conexion() as db:
            cambio = db.execute("UPDATE usuarios SET clave=? WHERE nombre=?", (clave, nombre))
            if not cambio.rowcount:
                raise ValueError("El usuario ya no existe.")
            db.execute("DELETE FROM sesiones WHERE nombre=?", (nombre,))
            self.auditar_cambio(db, auditoria, "restablecer_clave", "Contraseña restablecida y sesiones revocadas.", nombre)

    def borrar(self, nombre, operador, *, auditoria=None):
        """Elimina una cuenta protegiendo al administrador activo y al último administrador."""
        nombre = usuario_valido(nombre)
        if nombre == operador:
            raise ValueError("No puedes eliminar tu propia cuenta.")
        with self.conexion() as db:
            db.execute("BEGIN IMMEDIATE")
            cuenta = db.execute("SELECT rol FROM usuarios WHERE nombre=?", (nombre,)).fetchone()
            if not cuenta:
                raise ValueError("El usuario ya no existe.")
            if cuenta["rol"] == "admin" and db.execute(
                "SELECT COUNT(*) FROM usuarios WHERE rol='admin'"
            ).fetchone()[0] <= 1:
                raise ValueError("Debe quedar al menos un administrador.")
            db.execute("DELETE FROM usuarios WHERE nombre=?", (nombre,))
            self.auditar_cambio(db, auditoria, "baja_usuario", "Cuenta eliminada.", nombre)

    def mantenimiento(self, valor=None, *, auditoria=None):
        """Consulta o actualiza la pausa del chatbot para usuarios."""
        with self.conexion() as db:
            if valor is not None:
                db.execute("""
                    INSERT INTO ajustes VALUES ('mantenimiento', ?)
                    ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor
                """, (int(valor),))
                self.auditar_cambio(db, auditoria, "mantenimiento",
                                    "Mantenimiento activado." if valor else "Mantenimiento desactivado.",
                                    "chatbot")
            fila = db.execute("SELECT valor FROM ajustes WHERE clave='mantenimiento'").fetchone()
            return bool(fila and fila[0])

