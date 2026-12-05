"""Coordina el bot, el CSV, la bitácora y el análisis de una captura."""
import base64
import io
import logging
import re
from copy import copy
from datetime import timedelta
from functools import lru_cache
from time import perf_counter

from bot_kpis import (
    CALCULOS, BotKPIs, _analizar_imagen_ttn, buscar_imagen_folio,
    normalizar,
)

from rendimiento import avisar, medir, registrar_excepcion
from series_kpis import objetivos, resumen_semanal, tendencia

FOLIO = re.compile(r"\b[0-9]{6}-[0-9]{3,}\b")
TTN = re.compile(r"\b(?:ttn|time to notify)\b")
logger = logging.getLogger(__name__)


class AgenteTTN:
    def __init__(self, csv, bitacora, mostrar_capturas=False):
        """Carga el bot y prepara un índice para localizar folios en el CSV."""
        self.bot_base = BotKPIs(csv)
        self.bitacora = bitacora
        self.mostrar_capturas = mostrar_capturas
        self.registros = {}
        for fila in self.bot_base.filas:
            self.registros.setdefault(fila["CODIGO_FOLIO"].strip(), []).append(fila)

    def bienvenida(self):
        """Obtiene la cobertura y las tres semanas completas más recientes."""
        hoy = self.bot_base.reloj().replace(hour=0, minute=0, second=0, microsecond=0)
        return self.resumen_inicio(hoy - timedelta(days=hoy.weekday()))

    @lru_cache(maxsize=1)
    def resumen_inicio(self, lunes):
        """Calcula y reutiliza el resumen de bienvenida mientras siga en la misma semana."""
        return {"reply": "¡Bienvenido al asistente de KPIs NOC! Puedes consultar TTT, TTC y TTN por fecha o por folio.",
                "cobertura": self.bot_base.datos(),
                "semanas": resumen_semanal(self.bot_base, lunes), "objetivos": objetivos(CALCULOS)}

    def nueva_sesion(self):
        """Prepara un estado de conversación independiente con el mismo CSV."""
        bot = copy(self.bot_base)
        bot.historial = []
        return {"bot": bot, "espera_folio": False}

    def responder(self, mensaje, sesion, request_id):
        """Enruta la consulta y arma la respuesta, su gráfica y su descarga si corresponde."""
        texto = normalizar(mensaje)
        folios = list(dict.fromkeys(FOLIO.findall(texto)))
        consulta_individual = TTN.search(texto) and (
            folios or re.search(r"\b(?:fg|tt|folio|captura|imagen|alarma)\b", texto)
        )
        seguimiento = sesion["espera_folio"] and FOLIO.fullmatch(texto.strip())
        sesion["espera_folio"] = False

        if consulta_individual or seguimiento:
            sesion["interpretacion"] = {"intencion": "calculo_ttn_imagen", "kpis": ["TTN"],
                                        "folio": folios[0] if len(folios) == 1 else None, "severidad": None}
            if len(folios) != 1:
                sesion["espera_folio"] = True
                return {
                    "route": "ttn_individual", "status": "clarification",
                    "reply": "Indica un solo folio TT/FG con formato 261104-001.",
                }
            return self.validar_folio(folios[0], request_id)

        indicadores_mencionados = [
            kpi for kpi in CALCULOS
            if re.search(rf"\b{kpi.lower()}\b", texto)
        ]
        if len(folios) == 1 and any(kpi in indicadores_mencionados for kpi in ("TTT", "TTC")):
            seleccionados = [kpi for kpi in indicadores_mencionados if kpi in {"TTT", "TTC"}]
            sesion["interpretacion"] = {"intencion": "kpis_folio", "kpis": seleccionados,
                                        "folio": folios[0], "severidad": None}
            with medir("kpis_folio"):
                return self.resumir_folio(folios[0], seleccionados)

        if FOLIO.fullmatch(texto):
            sesion["interpretacion"] = {"intencion": "kpis_folio", "kpis": list(CALCULOS),
                                        "folio": texto, "severidad": None}
            with medir("kpis_folio"):
                return self.resumir_folio(texto)

        bot = sesion["bot"]
        anterior = bot.ultima
        with medir("chatbot"):
            respuesta = bot.responder(mensaje)
        sesion["interpretacion"] = bot.interpretacion
        bot.historial.clear()  # El historial visible vive en Streamlit.
        resultado = {"route": "chatbot", "status": "ok", "reply": respuesta}
        if bot.ultima is not anterior:
            with medir("serie_kpi"):
                resultado["tendencia"] = tendencia(bot, bot.ultima)
            with medir("exportar_kpis"), io.StringIO(newline="") as salida:
                if cantidad := bot.escribir_folios(salida, solo_evaluables=True):
                    resultado["folios_csv"] = {"contenido": salida.getvalue(), "filas": cantidad}
        return resultado

    def resumir_folio(self, folio, kpis=None):
        """Muestra el estado del folio y sus indicadores TTT, TTC y TTN."""
        registros = self.registros.get(folio, [])
        if len(registros) != 1:
            mensaje = ("No encontré ese folio en el CSV." if not registros else
                       "Ese folio tiene varios registros en el CSV. Revisa la duplicidad antes de consultar sus KPIs.")
            return {"route": "kpis_folio", "status": "clarification", "reply": mensaje}

        fila = registros[0]
        seleccionados = list(kpis or CALCULOS)
        prioridad = fila.get("DESC_PRIORIDAD", "")
        severidad = re.search(r"\bSF[1-4]\b", prioridad, re.I)
        sev = severidad.group().upper() if severidad else "Sin severidad"
        campos_tiempo = {
            "TTT": ("FECHA_INICIO_FALLA", "FECHA_APERTURA",
                    10 if sev in {"SF1", "SF2"} else 30 if sev in {"SF3", "SF4"} else None),
            "TTC": ("FECHA_INICIO_TTC", "FECHA_HORA_CIERRE", 20),
            "TTN": ("", "", None),
        }
        indicadores = []
        for kpi in seleccionados:
            calcular = CALCULOS[kpi]
            medicion = calcular(fila)
            estado = medicion.estado
            motivo = medicion.motivo
            if kpi == "TTN":
                estado = fila.get("TTN", "").strip() or "Sin dato"
                motivo = "Estado registrado en el CSV"
            inicio_col, fin_col, limite = campos_tiempo[kpi]
            dentro_sla = True if estado == "En tiempo" else False if estado == "Fuera de tiempo" else None
            if kpi == "TTN":
                estado_sla = estado
                dentro_sla = True if normalizar(estado) == "dentro de sla" else (
                    False if normalizar(estado) == "fuera de sla" else None)
            else:
                estado_sla = {"En tiempo": "Dentro del SLA", "Fuera de tiempo": "Fuera del SLA"}.get(estado, estado)
            indicadores.append({
                "indicador": kpi, "resultado": estado, "estado_sla": estado_sla,
                "dentro_sla": dentro_sla, "fecha_inicio": fila.get(inicio_col, "") if inicio_col else "",
                "fecha_fin": fila.get(fin_col, "") if fin_col else "", "minutos": medicion.minutos,
                "limite_minutos": limite, "severidad": sev, "motivo": motivo,
                "discrepancia": medicion.discrepancia,
            })
        lineas = []
        for indicador in indicadores:
            linea = f"{indicador['indicador']}: {indicador['estado_sla']}"
            if indicador["fecha_inicio"]:
                linea += f"; inicio: {indicador['fecha_inicio']}"
            if indicador["fecha_fin"]:
                linea += f"; fin: {indicador['fecha_fin']}"
            if indicador["minutos"] is not None:
                linea += f"; duración: {indicador['minutos']:.2f} min"
            if indicador["limite_minutos"] is not None:
                linea += f"; límite: {indicador['limite_minutos']} min"
            lineas.append(linea)
        return {"route": "kpis_folio", "status": "ok",
                "reply": f"Datos del folio {folio}:\n" + "\n".join(lineas),
                "folio": {"estado": fila.get("DESC_ESTADO") or "Sin dato",
                          "indicadores": indicadores}}

    def validar_folio(self, folio, request_id):
        """Busca la captura del folio y coordina la validación visual del TTN."""
        registros = self.registros.get(folio, [])
        if len(registros) != 1:
            aviso = ("No encontré el folio en Calculo_KPIs.csv." if not registros else
                     "El folio tiene varios registros en el CSV. Revisa la duplicidad antes de validar.")
            return {"route": "ttn_individual", "status": "clarification", "reply": aviso}

        registro = registros[0]
        resultado = {
            "route": "ttn_individual",
            "status": "partial",
            "reply": f"Consulta de TTN para el folio {folio}.",
            "kpi": {
                "folio": folio,
                "estado_sla": registro.get("TTN", "").strip() or "Sin dato",
                "apertura": registro.get("FECHA_APERTURA", ""),
                "prioridad": registro.get("DESC_PRIORIDAD", ""),
            },
            "visual": {},
        }
        visual = resultado["visual"]
        inicio = perf_counter()
        try:
            with medir("busqueda_captura"):
                ruta, aviso = buscar_imagen_folio(folio, self.bitacora)
            if aviso:
                causa = ("No se encontró una captura única para el folio. Revisa bitácora y nombres de archivo."
                         if self.bitacora.is_dir() else "La carpeta de la bitácora no está disponible.")
                avisar("busqueda_captura", causa)
                visual["mensaje"] = aviso
                return resultado

            from PIL import Image

            with medir("analisis_visual_total"), Image.open(ruta) as captura:
                visual["mensaje"] = _analizar_imagen_ttn(
                    captura, self.bot_base.ruta, folio, registro=registro,
                    evidencia=visual,
                )
                if self.mostrar_capturas and visual.get("folio_verificado"):
                    try:
                        visual["captura_png"] = miniatura(captura)
                    except OSError as exc:
                        registrar_excepcion("miniatura", exc)
                        logger.warning("request_id=%s miniatura_no_disponible", request_id)

            if "minutos" in visual:
                resultado["status"] = "ok"
                estado_csv = normalizar(resultado["kpi"]["estado_sla"])
                if estado_csv in {"dentro de sla", "fuera de sla"}:
                    visual["discrepancia"] = estado_csv != normalizar(visual["estado_sla"])
            else:
                avisar("validacion_visual", visual.pop("motivo_parcial", "El análisis visual quedó parcial. Revisa la captura y su registro."))
        except (OSError, ImportError, RuntimeError, ValueError) as exc:
            registrar_excepcion("analisis_visual_total", exc)
            logger.warning("request_id=%s analisis_visual_no_disponible", request_id)
            visual["mensaje"] = "El análisis visual no está disponible. El estado del CSV sigue visible."
        finally:
            logger.info("request_id=%s visual_ms=%.0f", request_id, (perf_counter() - inicio) * 1000)
        return resultado


def miniatura(captura):
    """Convierte la captura verificada en una miniatura PNG codificada para la API."""
    from PIL import ImageOps

    imagen = ImageOps.exif_transpose(captura).convert("RGB")
    imagen.thumbnail((1400, 1000))
    with io.BytesIO() as salida:
        imagen.save(salida, format="PNG")
        return base64.b64encode(salida.getvalue()).decode("ascii")

