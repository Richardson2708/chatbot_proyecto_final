"""Mide las etapas ejecutadas dentro de una consulta."""
import json
from contextlib import contextmanager
from contextvars import ContextVar
from math import ceil
from statistics import mean, median
from time import perf_counter, time

mediciones = ContextVar("mediciones", default=None)
incidencias = ContextVar("incidencias", default=None)

CAUSAS = {
    "carga_modelo_visual": "Revisa el checkpoint de ResNet50 y la instalación de PyTorch.",
    "clasificador_visual": "Falló la inferencia de ResNet50. Revisa el modelo y su entorno.",
    "ocr": "Falló Tesseract. Comprueba el ejecutable y los idiomas eng y spa.",
    "clasificador_intenciones": "Falló el SVM al clasificar la intención.",
    "exportar_kpis": "Falló la exportación de KPIs. Comprueba el acceso a la carpeta de resultados.",
    "estatus_folio": "Falló la consulta de estatus del folio.",
    "consulta_kpis": "Falló el cálculo o la consulta al CSV de KPIs.",
    "busqueda_captura": "No se pudo acceder a la bitácora.",
    "analisis_visual_total": "Revisa que la captura se pueda abrir y que las dependencias visuales estén instaladas.",
    "miniatura": "El análisis terminó, pero no se pudo generar la vista previa.",
    "chatbot": "Falló el procesamiento de la consulta.",
}

ETAPAS_SISTEMA = {
    "carga_modelo_visual", "clasificador_visual", "ocr", "clasificador_intenciones",
    "exportar_kpis", "estatus_folio", "consulta_kpis", "analisis_visual_total",
    "miniatura", "chatbot",
}


def categoria_incidencia(etapa, causa):
    """Distingue fallas de infraestructura de problemas con una captura o consulta."""
    detalle = str(causa).casefold()
    if etapa in ETAPAS_SISTEMA:
        return "sistema"
    if etapa == "busqueda_captura":
        if any(palabra in detalle for palabra in ("carpeta", "acceso", "no disponible", "no se pudo acceder")):
            return "sistema"
        return "interaccion"
    if etapa == "validacion_visual" and any(
        palabra in detalle for palabra in ("csv", "archivo de kpi", "dependencia", "modelo no está disponible")
    ):
        return "sistema"
    return "interaccion"


def avisar(etapa, causa, nivel="aviso"):
    """Agrega una incidencia controlada a la consulta en curso."""
    eventos = incidencias.get()
    if eventos is not None:
        eventos["avisos"].append((nivel, etapa, causa))


def registrar_excepcion(etapa, error):
    """Traduce una excepción en un diagnóstico operativo sin guardar datos sensibles."""
    eventos = incidencias.get()
    if eventos is None or any(previo is error for previo in eventos["errores"]):
        return
    eventos["errores"].append(error)
    tipo = type(error).__name__
    if tipo == "TesseractNotFoundError":
        causa = "Tesseract no está disponible en el PATH de Flask. Configura la ruta y reinicia Flask."
    elif etapa == "ocr" and "timeout" in str(error).lower():
        causa = "Tesseract superó el tiempo límite de 30 segundos."
    elif etapa == "ocr" and ("traineddata" in str(error).lower() or "loading language" in str(error).lower()):
        causa = "Tesseract no pudo cargar los idiomas. Verifica eng y spa con tesseract --list-langs."
    elif etapa == "carga_modelo_visual" and isinstance(error, FileNotFoundError):
        causa = "Falta resnet50_ttn.pth. Coloca el checkpoint junto a api.py."
    elif isinstance(error, ImportError) and getattr(error, "name", "") in {"torch", "torchvision", "PIL", "pytesseract"}:
        causa = "Falta una dependencia visual. Revisa requirements.txt en el entorno de Flask."
    else:
        causa = CAUSAS.get(etapa, CAUSAS["chatbot"])
    avisar(etapa, f"{causa} Tipo: {tipo}.", "error")


@contextmanager
def medir(etapa):
    """Mide la duración de una etapa y registra sus fallos si los hay."""
    datos = mediciones.get()
    inicio = perf_counter()
    try:
        yield
    except Exception as exc:
        registrar_excepcion(etapa, exc)
        raise
    finally:
        if datos is not None:
            datos.setdefault(etapa, []).append(round((perf_counter() - inicio) * 1000, 2))


class Rendimiento:
    def __init__(self, seguridad):
        """Prepara la tabla de métricas y actualiza su esquema si es necesario."""
        self.seguridad = seguridad
        with seguridad.conexion() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS rendimiento (
                    id INTEGER PRIMARY KEY, fecha REAL NOT NULL, resultado TEXT NOT NULL,
                    ruta TEXT NOT NULL, etapas TEXT NOT NULL, fallo_tecnico INTEGER
                )
            """)
            db.execute("BEGIN IMMEDIATE")
            columnas = {fila["name"] for fila in db.execute("PRAGMA table_info(rendimiento)")}
            if "fallo_tecnico" not in columnas:
                db.execute("ALTER TABLE rendimiento ADD COLUMN fallo_tecnico INTEGER")

    def registrar(self, resultado, ruta, etapas, fallo_tecnico=None):
        """Guarda el resultado y los tiempos de una consulta."""
        with self.seguridad.conexion() as db:
            db.execute("INSERT INTO rendimiento(fecha,resultado,ruta,etapas,fallo_tecnico) VALUES (?,?,?,?,?)",
                       (time(), resultado, ruta, json.dumps(etapas), fallo_tecnico))
            db.execute("DELETE FROM rendimiento WHERE id <= (SELECT MAX(id)-5000 FROM rendimiento)")

    def resumen(self, horas):
        """Agrupa latencias, resultados y confiabilidad en la ventana elegida."""
        etapas, serie, modulos, resultados, rutas, recientes = {}, {}, {}, {}, {}, []
        grupos_latencia = {"CSV": [], "ResNet50/OCR": []}
        operativas = errores = muestras_error = visuales = parciales_visuales = aclaraciones = 0
        with self.seguridad.conexion() as db:
            filas = db.execute("SELECT * FROM rendimiento WHERE fecha>=? ORDER BY id DESC",
                               (time() - horas * 3600,)).fetchall()
        for i, fila in enumerate(filas):
            resultado, ruta = fila["resultado"], fila["ruta"]
            resultados[resultado] = resultados.get(resultado, 0) + 1
            rutas[ruta] = rutas.get(ruta, 0) + 1
            datos = json.loads(fila["etapas"])
            if resultado != "mantenimiento":
                operativas += 1
                aclaraciones += resultado == "clarification"
                if fila["fallo_tecnico"] is not None:
                    muestras_error += 1
                    errores += fila["fallo_tecnico"]
                if "busqueda_captura" in datos:
                    visuales += 1
                    parciales_visuales += resultado == "partial"
            if "analisis_visual_total" in datos:
                grupos_latencia["ResNet50/OCR"].extend(datos["respuesta_api"])
            elif "consulta_kpis" in datos:
                grupos_latencia["CSV"].extend(datos["respuesta_api"])
            for nombre, duraciones in datos.items():
                etapas.setdefault(nombre, []).extend(duraciones)
                puntos = serie.setdefault(nombre, [])
                if len(puntos) < 200:
                    puntos.append({"fecha": fila["fecha"], "ms": round(sum(duraciones), 2)})
                if i < 30 and nombre != "respuesta_api":
                    modulo = modulos.setdefault(nombre, {"consultas": 0, "tiempos": []})
                    modulo["consultas"] += 1
                    modulo["tiempos"].append(sum(duraciones))
            if i < 30:
                recientes.append({"fecha": fila["fecha"], "resultado": resultado, "ruta": ruta,
                                  "total_ms": datos["respuesta_api"][0]})
        tabla = []
        for etapa, muestras in sorted(etapas.items()):
            muestras.sort()
            tabla.append({"etapa": etapa, "muestras": len(muestras),
                          "promedio_ms": round(mean(muestras), 2),
                          "p50_ms": round(median(muestras), 2),
                          "p95_ms": muestras[ceil(len(muestras) * .95) - 1],
                          "max_ms": muestras[-1]})
        uso_reciente = [
            {"modulo": nombre, "consultas": valores["consultas"],
             "promedio_ms": round(mean(valores["tiempos"]), 2),
             "total_ms": round(sum(valores["tiempos"]), 2)}
            for nombre, valores in sorted(modulos.items(), key=lambda item: (-item[1]["consultas"], item[0]))
        ]
        comparativa = [
            {"flujo": nombre, "consultas": len(ms), "p50_ms": round(median(ms), 2),
             "p95_ms": sorted(ms)[ceil(len(ms) * .95) - 1]}
            for nombre, ms in grupos_latencia.items() if ms
        ]
        calidad = {"errores": errores, "muestras_error": muestras_error, "visuales": visuales,
                   "parciales_visuales": parciales_visuales, "aclaraciones": aclaraciones, "operativas": operativas,
                   "tasa_error": round(100 * errores / muestras_error, 2) if muestras_error else None,
                   "tasa_parcial_visual": round(100 * parciales_visuales / visuales, 2) if visuales else None}
        return {"calidad": calidad, "comparativa": comparativa, "series": serie, "uso_reciente": uso_reciente, "consultas": len(filas), "resultados": resultados, "rutas": rutas,
                "etapas": tabla, "recientes": recientes}

