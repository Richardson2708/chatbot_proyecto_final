"""Paneles de operaciones del administrador."""
import csv
import io
from datetime import datetime
from time import perf_counter

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

COMPONENTES = {"csv": "CSV de KPIs", "bitacora": "Bitácora", "checkpoint": "Checkpoint de ResNet50",
               "tesseract": "Ejecutable de Tesseract", "svm": "Clasificador de intenciones"}
ESTADOS = {"ok": "Operativa", "degradado": "Degradada", "no_disponible": "No disponible"}


def fecha_local(valor):
    """Formatea una marca de tiempo según la hora local del equipo."""
    return datetime.fromtimestamp(valor).strftime("%Y-%m-%d %H:%M:%S")


def salud_api(api):
    """Consulta la disponibilidad de Flask y muestra su tiempo de respuesta."""
    inicio = perf_counter()
    codigo, datos = api("GET", "/health", espera=3)
    st.subheader("Salud de la API")
    if codigo not in (200, 503) or datos.get("status") not in ESTADOS:
        st.error("Flask no respondió correctamente. Revisa el servicio y el puerto 5000.")
        return
    estado = datos["status"]
    ms = (perf_counter() - inicio) * 1000
    columnas = st.columns(3)
    columnas[0].metric("Estado", ESTADOS[estado])
    columnas[1].metric("Código HTTP", codigo)
    columnas[2].metric("Tiempo de la comprobación", f"{ms:.0f} ms")
    if estado != "ok":
        faltan = [nombre for clave, nombre in COMPONENTES.items() if not datos.get(clave)]
        st.warning("Componentes por revisar: " + ", ".join(faltan))
    st.caption("Los componentes indican disponibilidad básica. La consulta TTN permite confirmar la inferencia y el OCR.")


@st.fragment(run_every=5)
def salud_y_recursos(api):
    """Actualiza el estado de Flask y las gráficas de CPU y memoria."""
    salud_api(api)
    st.subheader("CPU y RAM del equipo de Flask")
    codigo, datos = api("GET", "/api/admin/recursos", espera=3)
    if codigo != 200:
        st.warning(datos["reply"])
        return
    if datos["error"]:
        st.warning(datos["error"])
    if not datos["muestras"]:
        st.info("Esperando la primera muestra de recursos.")
        return
    tabla = pd.DataFrame(datos["muestras"])
    tabla["fecha"] = pd.to_datetime(tabla["fecha"], unit="s", utc=True).dt.tz_convert("America/Mexico_City")
    ultima = tabla.iloc[-1]
    cpu, ram = st.columns(2)
    cpu.metric("Uso de CPU", f"{ultima['cpu_pct']:.1f} %")
    ram.metric("Uso de RAM", f"{ultima['ram_pct']} %",
               help=f"{ultima['ram_usada_gib']:.2f} de {ultima['ram_total_gib']:.2f} GiB")
    recursos = {"CPU": "cpu_pct", "RAM": "ram_pct"}
    figura = go.Figure()
    paleta = {"CPU": "#2369d5", "RAM": "#00826c"}
    for recurso, columna in recursos.items():
        figura.add_trace(go.Scatter(x=tabla["fecha"], y=tabla[columna], mode="lines+markers",
                                    name=recurso, line={"color": paleta[recurso]},
                                    hovertemplate="Fecha: %{x|%d/%m/%Y %H:%M:%S}<br>" +
                                                  recurso + ": %{y:.1f}%<extra></extra>"))
    figura.update_layout(title="Uso de CPU y RAM del equipo de Flask", xaxis_title="Fecha",
                         yaxis_title="Uso (%)", hovermode="x unified", template="plotly_white",
                         legend={"orientation": "h", "x": 0, "xanchor": "left", "y": 1.08,
                                 "yanchor": "bottom", "title_text": "",
                                 "itemclick": "toggleothers", "itemdoubleclick": "toggle"},
                         margin={"l": 55, "r": 25, "t": 85, "b": 45})
    st.plotly_chart(figura, width="stretch", key="recursos-cpu-ram")
    st.caption(f"Muestras cada {datos['intervalo']} segundos. Historial de hasta 30 minutos desde el arranque de Flask.")


def rendimiento(api):
    """Muestra tiempos, confiabilidad y uso de los módulos del chatbot."""
    salud_y_recursos(api)
    st.subheader("Rendimiento de consultas")
    horas = st.selectbox("Período", (1, 24, 168), index=1,
                         format_func=lambda h: {1: "Última hora", 24: "Últimas 24 horas", 168: "Últimos 7 días"}[h])
    st.button("Actualizar consultas")
    codigo, datos = api("GET", f"/api/admin/rendimiento?horas={horas}")
    if codigo != 200:
        st.error(datos["reply"])
        return
    total, parciales, errores = st.columns(3)
    total.metric("Consultas", datos["consultas"])
    parciales.metric("Resultados parciales", datos["resultados"].get("partial", 0))
    errores.metric("Solicitudes con error", datos["resultados"].get("error", 0))
    if not datos["consultas"]:
        st.info("Aún no hay consultas en este período.")
        return
    calidad = datos["calidad"]
    st.subheader("Confiabilidad operativa")
    tecnico, parciales, aclaraciones = st.columns(3)
    for columna, etiqueta, clave, numerador, denominador in (
        (tecnico, "Tasa de fallos técnicos", "tasa_error", "errores", "muestras_error"),
        (parciales, "Tasa de visuales parciales", "tasa_parcial_visual", "parciales_visuales", "visuales"),
    ):
        porcentaje = calidad[clave]
        columna.metric(etiqueta, "Sin datos" if porcentaje is None else f"{porcentaje:.2f} %",
                       help=f"{calidad[numerador]} de {calidad[denominador]} consultas.")
    aclaraciones.metric("Solicitudes de aclaración", calidad["aclaraciones"])
    st.caption("La tasa técnica usa consultas con diagnóstico instrumentado. Las consultas históricas sin ese dato se excluyen.")
    if datos["comparativa"]:
        st.subheader("Latencia de CSV frente a ResNet50 y OCR")
        st.dataframe(datos["comparativa"], hide_index=True)
    st.subheader("Tiempos por etapa")
    st.dataframe(datos["etapas"], hide_index=True)
    st.caption("Cada gráfica muestra hasta 200 ejecuciones recientes de la etapa. Si se ejecuta varias veces en una consulta, se suman esos tiempos. Las etapas pueden superponerse.")
    etapas_disponibles = [etapa["etapa"] for etapa in datos["etapas"]]
    figura_etapas = go.Figure()
    for nombre in etapas_disponibles:
        serie = pd.DataFrame(datos["series"][nombre]).sort_values("fecha").reset_index(drop=True)
        fechas = pd.to_datetime(serie["fecha"], unit="s", utc=True).dt.tz_convert(
            "America/Mexico_City").dt.strftime("%d/%m/%Y %H:%M:%S")
        figura_etapas.add_trace(go.Scatter(
            x=list(range(1, len(serie) + 1)), y=serie["ms"], mode="lines+markers",
            name=nombre.replace("_", " ").capitalize(), customdata=fechas,
            hovertemplate="Ejecución: %{x}<br>Duración: %{y:.2f} ms<br>Fecha: %{customdata}<extra></extra>",
        ))
    if etapas_disponibles:
        figura_etapas.update_layout(
            title="Duración por etapa", xaxis_title="Consulta en orden cronológico",
            yaxis_title="Duración (ms)", hovermode="x unified", template="plotly_white",
            legend={"orientation": "h", "x": 0, "xanchor": "left", "y": 1.08,
                    "yanchor": "bottom", "title_text": "Etapa",
                    "itemclick": "toggleothers", "itemdoubleclick": "toggle"},
            margin={"l": 55, "r": 25, "t": 90, "b": 45},
        )
        st.plotly_chart(figura_etapas, width="stretch", key="tiempos-por-etapa")
    st.subheader("Módulos usados en las consultas recientes")
    uso = pd.DataFrame(datos["uso_reciente"])
    if not uso.empty:
        graficas_modulos(uso)
        st.dataframe(uso, hide_index=True)
    st.caption("Frecuencia y duración calculadas sobre las mismas consultas que aparecen a continuación, hasta 30.")
    st.subheader("Consultas recientes")
    for fila in datos["recientes"]:
        fila["fecha"] = fecha_local(fila["fecha"])
    st.dataframe(datos["recientes"], hide_index=True)


def graficas_modulos(uso):
    """Compara la frecuencia y duración de los módulos seleccionados."""
    usos, duraciones = st.columns(2)
    with usos:
        ordenados = uso.sort_values("consultas", ascending=False)
        figura = go.Figure(go.Bar(x=ordenados["modulo"], y=ordenados["consultas"],
                                  hovertemplate="Módulo: %{x}<br>Consultas: %{y}<extra></extra>"))
        figura.update_layout(title="Consultas por módulo", xaxis_title="Módulo", yaxis_title="Consultas",
                             template="plotly_white", margin={"l": 20, "r": 20, "t": 45, "b": 20})
        usos.plotly_chart(figura, width="stretch", key="modulos-consultas")
    with duraciones:
        ordenados = uso.sort_values("consultas", ascending=False)
        figura = go.Figure(go.Bar(x=ordenados["modulo"], y=ordenados["promedio_ms"],
                                  hovertemplate="Módulo: %{x}<br>Promedio: %{y:.2f} ms<extra></extra>"))
        figura.update_layout(title="Tiempo promedio por módulo", xaxis_title="Módulo",
                             yaxis_title="Tiempo promedio (ms)", template="plotly_white",
                             margin={"l": 20, "r": 20, "t": 45, "b": 20})
        duraciones.plotly_chart(figura, width="stretch", key="modulos-duracion")


@st.fragment(run_every=15)
def alerta_admin(api):
    """Notifica al administrador cuántas incidencias requieren atención."""
    codigo, datos = api("GET", "/api/admin/alertas", espera=3)
    if codigo == 200 and datos["pendientes"]:
        st.warning(f"Incidencias pendientes: {datos['pendientes']}. Revisa «Errores y alertas».")


def mostrar_eventos(filas, archivo, campos):
    """Presenta los registros y prepara su descarga en CSV."""
    if not filas:
        st.info("No hay eventos en esta vista.")
        return
    tabla = [{campo: fecha_local(fila[campo]) if campo == "fecha" else fila[campo]
              for campo in campos} for fila in filas]
    st.dataframe(tabla, hide_index=True)
    texto = io.StringIO(newline="")
    escritor = csv.DictWriter(texto, fieldnames=campos)
    escritor.writeheader()
    for fila in tabla:
        escritor.writerow({k: "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                           else v for k, v in fila.items()})
    st.download_button("Exportar CSV", texto.getvalue().encode("utf-8-sig"),
                       file_name=archivo, mime="text/csv", key=archivo)


def errores(api):
    """Separa incidencias técnicas de problemas relacionados con la interacción."""
    st.subheader("Errores y alertas")
    if st.session_state.pop("incidencia_solucionada", False):
        st.success("Error marcado como atendido. Se guardaron las acciones realizadas.")
    st.caption("Los errores de sistema generan un aviso por correo a las cuentas admin con correo configurado.")
    pestañas = st.tabs(("Errores de sistema", "Errores de usuario o interacción"))
    for pestaña, categoria, nombre_archivo, etiqueta in (
        (pestañas[0], "sistema", "errores-sistema.csv", "Error de sistema"),
        (pestañas[1], "interaccion", "errores-interaccion.csv", "Error de interacción"),
    ):
        with pestaña:
            solo = st.checkbox("Mostrar solo pendientes", value=True, key=f"{categoria}-pendientes")
            st.button("Actualizar errores", key=f"actualizar-{categoria}")
            codigo, datos = api("GET", f"/api/admin/eventos/{categoria}?pendientes={int(solo)}")
            if codigo != 200:
                st.error(datos["reply"])
                continue
            if datos["pendientes"]:
                st.warning(f"Hay {datos['pendientes']} {etiqueta.lower()}(es) pendientes de revisión.")
            else:
                st.success(f"No hay {etiqueta.lower()}(es) pendientes.")
            filas = datos["eventos"]
            mostrar_eventos(filas, nombre_archivo,
                            ("id", "fecha", "nivel", "accion", "detalle", "consulta", "referencia", "atendido", "resolucion"))
            pendientes = [fila for fila in filas if not fila["atendido"]]
            if pendientes:
                opciones = {fila["id"]: f"{fila['id']} · {fila['accion']} · {fecha_local(fila['fecha'])}"
                            for fila in pendientes}
                identificador = st.selectbox("Evento pendiente", list(opciones), format_func=opciones.get,
                                             key=f"evento-{categoria}")
                resolucion = st.text_area("Acciones realizadas para solucionarlo",
                                          key=f"resolucion_{categoria}_{identificador}")
                palabras = len(resolucion.split())
                st.caption(f"{palabras} de 200 palabras")
                if palabras > 200:
                    st.error("Reduce la descripción a 200 palabras o menos.")
                if st.button("Marcar como solucionado", key=f"resolver-{categoria}-{identificador}",
                             disabled=not 1 <= palabras <= 200):
                    codigo, respuesta = api("POST", f"/api/admin/incidencias/{identificador}/atender",
                                            {"resolucion": resolucion})
                    if codigo == 200:
                        st.session_state["incidencia_solucionada"] = True
                        st.rerun()
                    st.error(respuesta["reply"])


def auditoria(api):
    """Alterna entre inicios de sesión y cambios administrativos."""
    st.subheader("Auditoría")
    vista = st.radio("Registro", ("Inicios y cierres de sesión", "Cambios administrativos"), horizontal=True)
    categoria = "login" if vista == "Inicios y cierres de sesión" else "admin"
    st.button("Actualizar registro")
    codigo, datos = api("GET", f"/api/admin/eventos/{categoria}")
    if codigo != 200:
        st.error(datos["reply"])
        return
    mostrar_eventos(datos["eventos"], f"auditoria-{categoria}.csv",
                    ("fecha", "actor", "accion", "objetivo", "detalle", "referencia"))
