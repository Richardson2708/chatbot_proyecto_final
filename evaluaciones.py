"""Ejecuta evaluaciones etiquetadas y conserva el último informe de cada tipo."""
import csv
import hashlib
import io
import json
import math
import os
import re
from functools import lru_cache
from pathlib import Path, PurePosixPath
from time import time
from zipfile import ZipFile

import bot_kpis as bot
from agente import FOLIO

MODOS = ("svm", "comparacion", "visual", "ocr", "chatbot")


def porcentaje(aciertos, total):
    """Expresa la proporción y deja vacío un resultado sin muestras."""
    return round(100 * aciertos / total, 2) if total else None


def clasificacion(reales, predichas):
    """Resume el desempeño global, por clase y en la matriz de confusión."""
    from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support

    etiquetas = sorted(set(reales) | set(predichas))
    clases = sorted(set(reales))
    p, r, f, soporte = precision_recall_fscore_support(
        reales, predichas, labels=clases, zero_division=0
    )
    por_clase = [
        {"clase": clase, "precision": float(p[i]), "recall": float(r[i]),
         "f1": float(f[i]), "casos": int(soporte[i])}
        for i, clase in enumerate(clases)
    ]
    return {"accuracy": accuracy_score(reales, predichas), "precision": float(p.mean()),
            "recall": float(r.mean()), "f1": float(f.mean()), "casos": len(reales),
            "etiquetas": etiquetas, "matriz": confusion_matrix(reales, predichas, labels=etiquetas).tolist(),
            "por_clase": por_clase}


@lru_cache(maxsize=1)
def cargar_beto(ruta):
    """Abre un BETO local ajustado para las etiquetas de intención."""
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    opciones = {"local_files_only": True, "trust_remote_code": False}
    tokenizador = AutoTokenizer.from_pretrained(ruta, **opciones)
    modelo = AutoModelForSequenceClassification.from_pretrained(ruta, use_safetensors=True, **opciones)
    modelo.eval()
    return tokenizador, modelo


def predecir_beto(ruta, frases, clases):
    """Predice las mismas frases evaluadas por SVM con el BETO configurado."""
    import torch

    tokenizador, modelo = cargar_beto(ruta)
    etiquetas = {k: str(v).strip().lower() for k, v in modelo.config.id2label.items()}
    if set(etiquetas.values()) != set(clases):
        raise ValueError("El id2label de BETO debe contener las mismas intenciones que el SVM.")
    predichas = []
    with torch.inference_mode():
        for inicio in range(0, len(frases), 16):
            entrada = tokenizador(frases[inicio:inicio + 16], padding=True, truncation=True,
                                  max_length=128, return_tensors="pt")
            predichas.extend(etiquetas[i] for i in modelo(**entrada).logits.argmax(dim=-1).tolist())
    return predichas


def corpus_svm(raiz):
    """Devuelve frases del corpus con una sola etiqueta por texto preprocesado."""
    frases, intenciones = bot.cargar_frases_intenciones(bot.buscar_documento("frases_intenciones.csv", raiz))
    claves = {}
    for frase, etiqueta in zip(frases, intenciones):
        clave = tuple(bot.preprocesar_intencion(frase))
        claves.setdefault(clave, {}).setdefault(etiqueta, frase)
    unicas = [(etiqueta, frase) for etiquetas in claves.values() if len(etiquetas) == 1
              for etiqueta, frase in etiquetas.items()]
    return frases, intenciones, unicas


def validar_casos(casos, limite):
    """Comprueba el tamaño y la estructura mínima de un lote de evaluación."""
    if not isinstance(casos, list) or not 1 <= len(casos) <= limite or not all(isinstance(c, dict) for c in casos):
        raise ValueError(f"Carga una lista JSON de 1 a {limite} objetos.")


def evaluar_nlp(raiz, casos=None):
    """Evalúa un SVM separado o compara los modelos activos en casos externos."""
    from sklearn.model_selection import train_test_split

    frases, intenciones, unicas = corpus_svm(raiz)
    clases = set(intenciones)
    if casos is None:
        etiquetas, textos = zip(*unicas)
        entrenamiento, prueba, y_train, y_test = train_test_split(
            list(textos), list(etiquetas), test_size=.25, random_state=42, stratify=etiquetas
        )
        modelo = bot.entrenar_clasificador_svm(entrenamiento, y_train)
        return {"origen": "Partición estratificada del corpus (25 % de prueba). SVM entrenado solo con el resto.",
                "modelos": {"SVM": clasificacion(y_test, modelo.predict(prueba).tolist())},
                "casos_entrenamiento": len(entrenamiento), "total_corpus": len(frases)}

    validar_casos(casos, 150)
    if bot.MODELO_INTENCIONES is None:
        raise ValueError("El SVM activo no está disponible.")
    entrenadas = {tuple(bot.preprocesar_intencion(frase)) for frase in frases}
    prueba, y_test = [], []
    vistas = set()
    for caso in casos:
        frase, etiqueta = caso.get("frase"), caso.get("intencion")
        if not isinstance(frase, str) or not 1 <= len(frase.strip()) <= 1000 or not isinstance(etiqueta, str) or etiqueta not in clases:
            raise ValueError("Cada caso NLP requiere frase e intencion válida del modelo.")
        clave = tuple(bot.preprocesar_intencion(frase))
        if clave in entrenadas or clave in vistas:
            raise ValueError("El conjunto contiene una frase de entrenamiento o una frase repetida tras el preprocesamiento.")
        vistas.add(clave)
        prueba.append(frase)
        y_test.append(etiqueta)
    modelos = {"SVM": clasificacion(y_test, bot.MODELO_INTENCIONES.predict(prueba).tolist())}
    ruta = os.getenv("TTN_BETO_DIR")
    nota = "BETO pendiente de configurar."
    if ruta:
        if not Path(ruta).is_dir():
            raise ValueError("TTN_BETO_DIR debe apuntar a una carpeta local con un BETO ajustado.")
        modelos["BETO"] = clasificacion(y_test, predecir_beto(ruta, prueba, clases))
        nota = "Ambos modelos recibieron las mismas frases en el mismo orden. Confirma que BETO tampoco las usó al entrenar."
    return {"origen": "Conjunto externo etiquetado. Se excluye solapamiento con el corpus del SVM.",
            "nota": nota, "modelos": modelos}


def huella_imagen(datos):
    """Identifica archivos idénticos de entrenamiento y validación."""
    return hashlib.sha256(datos).hexdigest()


def folio_imagen(nombre):
    """Extrae un folio reconocible del nombre de una captura."""
    coincidencia = re.search(r"(?<!\d)\d{6}-\d{3,}(?!\d)", nombre)
    return coincidencia.group() if coincidencia else None


def evaluar_visual(raiz):
    """Ejecuta el checkpoint sobre las imágenes etiquetadas del directorio val."""
    from PIL import Image

    reales, predichas, excluidas = [], [], 0
    with ZipFile(bot.buscar_documento("dataset_ttn.zip", raiz)) as zip_datos:
        muestras = {"train": [], "val": []}
        for entrada in zip_datos.infolist():
            ruta = PurePosixPath(entrada.filename)
            if entrada.is_dir() or ruta.suffix.lower() not in bot.TTN_EXT_IMAGENES:
                continue
            if len(ruta.parts) >= 3 and ruta.parts[-3] in muestras and ruta.parent.name in bot.TTN_CLASES:
                muestras[ruta.parts[-3]].append((entrada, ruta))
        if not muestras["val"] or not muestras["train"]:
            raise ValueError("dataset_ttn.zip necesita imágenes etiquetadas en train y val.")
        entrenadas = {huella_imagen(zip_datos.read(e)) for e, _ in muestras["train"]}
        folios = {f for _, r in muestras["train"] if (f := folio_imagen(r.stem))}
        _, _, clases_modelo, _ = bot._cargar_modelo_ttn()
        if set(clases_modelo) != set(bot.TTN_CLASES):
            raise ValueError("Las etiquetas del checkpoint visual no coinciden con las del dataset.")
        for entrada, ruta in muestras["val"]:
            datos = zip_datos.read(entrada)
            huella = huella_imagen(datos)
            folio = folio_imagen(ruta.stem)
            if huella in entrenadas or (folio and folio in folios):
                excluidas += 1
                continue
            entrenadas.add(huella)
            if folio:
                folios.add(folio)
            with Image.open(io.BytesIO(datos)) as imagen:
                clase, _ = bot._clasificar_imagen_ttn(imagen)
            reales.append(ruta.parent.name)
            predichas.append(clase)
    if not reales:
        raise ValueError("Ninguna captura de validación quedó tras excluir duplicados y folios de entrenamiento.")
    return {"origen": "Checkpoint activo sobre el conjunto val. Se excluyen duplicados por archivo o folio.",
            "excluidas": excluidas, "modelos": {"ResNet50": clasificacion(reales, predichas)}}


def evaluar_ocr(agente, casos):
    """Compara la lectura de folios y los minutos con referencias manuales."""
    validar_casos(casos, 10)
    detalle, errores = [], []
    esperados_minutos = 0
    vistos = set()
    for c in casos:
        folio, esperado = c.get("folio"), c.get("minutos")
        if not isinstance(folio, str) or not FOLIO.fullmatch(folio) or folio in vistos:
            raise ValueError("Cada caso OCR necesita un folio válido y único.")
        if esperado is not None and (type(esperado) not in (int, float) or not math.isfinite(esperado) or esperado < 0):
            raise ValueError("Los minutos esperados deben ser números no negativos o null.")
        vistos.add(folio)
        esperados_minutos += esperado is not None
        respuesta = agente.validar_folio(folio, "evaluacion")
        visual = respuesta.get("visual", {})
        obtenido = visual.get("minutos")
        if obtenido is not None and esperado is not None:
            errores.append(abs(obtenido - esperado))
        detalle.append({"folio": folio, "folio_leido": visual.get("folio_ocr", False),
                        "minutos_esperados": esperado, "minutos_obtenidos": obtenido})
    return {"total": len(detalle), "folios_correctos": porcentaje(sum(d["folio_leido"] for d in detalle), len(detalle)),
            "mae_minutos": round(sum(errores) / len(errores), 3) if errores else None,
            "pares_minutos": len(errores), "referencias_minutos": esperados_minutos,
            "sin_calculo": sum(d["minutos_obtenidos"] is None for d in detalle), "detalle": detalle}


def coincide(esperado, obtenido):
    """Compara únicamente campos esperados con tolerancia numérica de centésimas."""
    if isinstance(esperado, dict):
        return isinstance(obtenido, dict) and all(k in obtenido and coincide(v, obtenido[k]) for k, v in esperado.items())
    if type(esperado) is float:
        return type(obtenido) in (int, float) and math.isclose(esperado, obtenido, rel_tol=0, abs_tol=.01)
    return esperado == obtenido


def evaluar_chatbot(agente, casos):
    """Ejecuta cada caso en una sesión nueva y mide interpretación y exactitud."""
    validar_casos(casos, 25)
    detalle = []
    for i, caso in enumerate(casos, 1):
        texto = caso.get("consulta")
        campos, esperado = caso.get("campos"), caso.get("esperado")
        if (not isinstance(texto, str) or not 1 <= len(texto.strip()) <= 1000
                or (campos is not None and not isinstance(campos, dict))
                or (esperado is not None and not isinstance(esperado, dict))
                or not (campos or esperado)):
            raise ValueError("Cada caso del chatbot requiere consulta y expectativas en campos o esperado.")
        sesion = agente.nueva_sesion()
        respuesta = agente.responder(texto, sesion, "evaluacion")
        observados = sesion.get("interpretacion", {})
        salida = salida_evaluable(respuesta)
        correcto_campos = coincide(campos, observados) if campos else None
        correcto_e2e = (coincide(esperado, salida) and correcto_campos is not False) if esperado else None
        salida.pop("folios_csv")
        detalle.append({"caso": i, "campos_correctos": correcto_campos, "respuesta_correcta": correcto_e2e,
                        "primer_turno": (correcto_e2e and salida["estado"] == "ok") if esperado else None,
                        "aclaracion": salida["estado"] == "clarification",
                        "campos_obtenidos": observados, "resultado_obtenido": salida})
    return {"total": len(detalle), "detalle": detalle,
            **{clave: {"porcentaje": porcentaje(sum(d[campo] is True for d in detalle), sum(d[campo] is not None for d in detalle)),
                       "casos": sum(d[campo] is not None for d in detalle)}
               for clave, campo in (("interpretacion", "campos_correctos"), ("extremo_a_extremo", "respuesta_correcta"), ("primer_turno", "primer_turno"))},
            "aclaraciones": sum(d["aclaracion"] for d in detalle)}


def salida_evaluable(respuesta):
    """Reduce la respuesta a valores comparables y contrasta CSV con la gráfica."""
    tendencia = respuesta.get("tendencia", {})
    archivo = respuesta.get("folios_csv", {})
    filas = list(csv.DictReader(io.StringIO(archivo.get("contenido", ""))))
    totales = {}
    puntos = tendencia.get("puntos", [])
    for punto in puntos:
        kpi = punto["kpi"]
        acum = totales.setdefault(kpi, {"evaluables": 0, "dentro": 0})
        n = punto["evaluables"]
        acum["evaluables"] += n
        acum["dentro"] += round(n * (punto["porcentaje"] or 0) / 100)
    porcentajes = {kpi: porcentaje(v["dentro"], v["evaluables"]) for kpi, v in totales.items()}
    csv_consistente = bool(tendencia) and (
        all(sum(r["KPI"] == kpi for r in filas) == valores["evaluables"]
            and sum(r["KPI"] == kpi and r["CUMPLE_KPI"] == "Cumple" for r in filas) == valores["dentro"]
            for kpi, valores in totales.items())
        and all(r["KPI"] in totales and r["CUMPLE_KPI"] in {"Cumple", "No cumple"} for r in filas)
    )
    visual = respuesta.get("visual", {})
    folio = respuesta.get("folio", {})
    return {"estado": respuesta["status"], "ruta": respuesta["route"],
            "estatus_folio": folio.get("estado"), "sla_csv": respuesta.get("kpi", {}).get("estado_sla"),
            "minutos_ttn": visual.get("minutos"), "sla_visual": visual.get("estado_sla"),
            "porcentajes": porcentajes, "objetivos": [meta["objetivo"] for meta in tendencia.get("objetivos", [])],
            "folios_csv": {f"{r['KPI']}:{r['CODIGO_FOLIO']}": r["CUMPLE_KPI"] for r in filas},
            "total_csv": len(filas), "csv_consistente": csv_consistente}


class Evaluaciones:
    def __init__(self, seguridad, agente, raiz):
        """Configura el evaluador y crea su tabla de informes en SQLite."""
        self.seguridad, self.agente, self.raiz = seguridad, agente, raiz
        with seguridad.conexion() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS evaluaciones (
                modo TEXT PRIMARY KEY, fecha REAL NOT NULL, resultado TEXT NOT NULL
            )""")

    def ejecutar(self, modo, casos):
        """Ejecuta la evaluación solicitada y guarda solo su último resultado."""
        tareas = {"svm": lambda: evaluar_nlp(self.raiz),
                  "comparacion": lambda: evaluar_nlp(self.raiz, casos),
                  "visual": lambda: evaluar_visual(self.raiz),
                  "ocr": lambda: evaluar_ocr(self.agente, casos),
                  "chatbot": lambda: evaluar_chatbot(self.agente, casos)}
        datos = tareas[modo]()
        fecha = time()
        with self.seguridad.conexion() as db:
            db.execute("REPLACE INTO evaluaciones VALUES (?, ?, ?)", (modo, fecha, json.dumps(datos, allow_nan=False)))
        return {"fecha": fecha, "informe": datos}

    def consultar(self, modo):
        """Recupera el último informe disponible sin ejecutar modelos."""
        with self.seguridad.conexion() as db:
            fila = db.execute("SELECT fecha, resultado FROM evaluaciones WHERE modo=?", (modo,)).fetchone()
        return {"fecha": fila["fecha"], "informe": json.loads(fila["resultado"])} if fila else {"informe": None}
