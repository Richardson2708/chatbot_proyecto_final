"""Registro persistente de incidencias y auditoría administrativa."""
from time import time


class Eventos:
    def __init__(self, seguridad):
        """Crea la tabla de eventos y aplica migraciones sin perder registros previos."""
        self.seguridad = seguridad
        with seguridad.conexion() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS eventos (
                    id INTEGER PRIMARY KEY, fecha REAL NOT NULL,
                    categoria TEXT NOT NULL, nivel TEXT NOT NULL,
                    accion TEXT NOT NULL, detalle TEXT NOT NULL,
                    referencia TEXT NOT NULL, actor TEXT NOT NULL,
                    objetivo TEXT NOT NULL, atendido INTEGER NOT NULL DEFAULT 0,
                    consulta TEXT NOT NULL DEFAULT '', resolucion TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_eventos_categoria ON eventos(categoria, id);
            """)
            db.execute("BEGIN IMMEDIATE")
            columnas = {fila["name"] for fila in db.execute("PRAGMA table_info(eventos)")}
            for nombre in ("consulta", "resolucion"):
                if nombre not in columnas:
                    db.execute(f"ALTER TABLE eventos ADD COLUMN {nombre} TEXT NOT NULL DEFAULT ''")

    @staticmethod
    def insertar(db, categoria, nivel, accion, detalle, referencia="", actor="", objetivo="", *, consulta=""):
        """Agrega un evento a una transacción y aplica el límite de conservación."""
        db.execute("""
            INSERT INTO eventos(fecha,categoria,nivel,accion,detalle,referencia,actor,objetivo,consulta)
            VALUES (?,?,?,?,?,?,?,?,?)
        """, (time(), categoria, nivel, accion, detalle, referencia, actor, objetivo, consulta))
        db.execute("""
            DELETE FROM eventos WHERE categoria=? AND id <= COALESCE(
                (SELECT id FROM eventos WHERE categoria=? ORDER BY id DESC LIMIT 1 OFFSET 4999),0
            ) - 1
        """, (categoria, categoria))

    def registrar(self, *args, **kwargs):
        """Guarda un evento mediante una conexión propia."""
        with self.seguridad.conexion() as db:
            self.insertar(db, *args, **kwargs)

    def pendientes(self, db=None):
        """Cuenta los errores del sistema y de interacción sin resolver."""
        if db is None:
            with self.seguridad.conexion() as conexion:
                return self.pendientes(conexion)
        return db.execute("SELECT COUNT(*) FROM eventos WHERE categoria IN ('incidencia','sistema','interaccion') AND atendido=0").fetchone()[0]

    def consultar(self, categoria, pendientes=False):
        """Recupera los eventos más recientes de la categoría solicitada."""
        filtro = " AND atendido=0" if pendientes else ""
        categorias = ("interaccion", "incidencia") if categoria == "interaccion" else (categoria,)
        clausula = ",".join("?" for _ in categorias)
        with self.seguridad.conexion() as db:
            filas = db.execute(f"""
                SELECT * FROM eventos WHERE categoria IN ({clausula}){filtro} ORDER BY id DESC LIMIT 500
            """, categorias).fetchall()
            conteo = sum(1 for fila in filas if not fila["atendido"])
        return {"eventos": [dict(fila) for fila in filas], "pendientes": conteo}

    def atender(self, identificador, actor, referencia, resolucion):
        """Guarda las acciones correctivas y audita quién cerró la incidencia."""
        with self.seguridad.conexion() as db:
            cambio = db.execute("""
                UPDATE eventos SET atendido=1, resolucion=?
                WHERE id=? AND categoria IN ('incidencia','sistema','interaccion') AND atendido=0
            """, (resolucion, identificador))
            if cambio.rowcount:
                self.insertar(db, "admin", "info", "atender_incidencia",
                              "Incidencia solucionada con acciones registradas.", referencia, actor, str(identificador))
            return bool(cambio.rowcount)

