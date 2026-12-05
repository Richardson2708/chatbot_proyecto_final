"""Panel de evaluación supervisada del chatbot y sus modelos."""
import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from panel_monitoreo import fecha_local

OPCIONES = {
    "SVM · partición de prueba": ("svm", None),
    "SVM y BETO · conjunto externo": ("comparacion", "nlp.json"),
    "ResNet50 · validación visual": ("visual", None),
    "OCR y cálculo de TTN": ("ocr", "ocr.json"),
    "Chatbot · consultas de referencia": ("chatbot", "chatbot.json"),
}
REFERENCIAS = Path(__file__).with_name("referencias")


def como_porcentaje(valor):
    """Presenta un porcentaje o indica que faltan referencias."""
    return "Sin datos" if valor is None else f"{valor:.2f} %"


def matriz_confusion(informe, modelo):
    """Dibuja las clases reales y predichas, con el conteo en cada celda."""
    etiquetas = informe["etiquetas"]
    z = informe["matriz"]
    figura = go.Figure(go.Heatmap(
        z=z, x=etiquetas, y=etiquetas, colorscale="Blues", showscale=True,
        text=z, texttemplate="%{text}",
        hovertemplate="Real: %{y}<br>Predicha: %{x}<br>Casos: %{z}<extra></extra>",
    ))
    figura.update_layout(xaxis_title="Predicha", yaxis_title="Real", template="plotly_white",
                         height=max(240, 55 * len(etiquetas)), margin={"l": 20, "r": 20, "t": 20, "b": 20})
    st.plotly_chart(figura, width="stretch", key=f"matriz-grafica-{modelo}")
    with st.expander("Ver matriz como tabla"):
        tabla = pd.DataFrame(informe["matriz"], index=etiquetas, columns=etiquetas)
        tabla.index.name = "Clase real"
        st.dataframe(tabla)


def mostrar_clasificacion(datos):
    """Presenta métricas globales, F1 por clase y matrices por modelo."""
    st.text(datos["origen"])
    if nota := datos.get("nota"):
        st.info(nota)
    if "excluidas" in datos:
        st.caption(f"Capturas excluidas por archivo o folio repetido: {datos['excluidas']}.")
    for modelo, informe in datos["modelos"].items():
        st.subheader(modelo)
        columnas = st.columns(4)
        for columna, (etiqueta, clave) in zip(
            columnas, (("Accuracy", "accuracy"), ("Precision macro", "precision"),
                       ("Recall macro", "recall"), ("F1-score macro", "f1"))
        ):
            columna.metric(etiqueta, como_porcentaje(informe[clave] * 100))
        st.caption(f"{informe['casos']} ejemplos etiquetados. Las medias macro dan el mismo peso a cada clase presente en la referencia.")
        tabla = pd.DataFrame(informe["por_clase"])
        for medida in ("precision", "recall", "f1"):
            tabla[medida] = tabla[medida].map(lambda valor: como_porcentaje(valor * 100))
        st.dataframe(tabla, hide_index=True)
        st.markdown("**Matriz de confusión**")
        matriz_confusion(informe, modelo)


def mostrar_ocr(datos):
    """Resume la lectura de folios y el error absoluto en minutos."""
    folios, mae, pendientes = st.columns(3)
    folios.metric("Folios leídos correctamente", como_porcentaje(datos["folios_correctos"]))
    mae.metric("Error absoluto medio", "Sin datos" if datos["mae_minutos"] is None else f"{datos['mae_minutos']} min")
    pendientes.metric("Capturas sin cálculo", f"{datos['sin_calculo']} de {datos['total']}")
    st.caption(f"Error evaluado en {datos['pares_minutos']} pares de {datos['referencias_minutos']} referencias con minutos.")
    st.dataframe(datos["detalle"], hide_index=True)


def mostrar_chatbot(datos):
    """Presenta exactitud de campos, respuestas y resolución en el primer turno."""
    columnas = st.columns(3)
    for columna, clave, nombre in zip(
        columnas, ("interpretacion", "extremo_a_extremo", "primer_turno"),
        ("Consultas con todos los campos correctos", "Respuestas correctas", "Resueltas en el primer turno")
    ):
        metrica = datos[clave]
        columna.metric(nombre, como_porcentaje(metrica["porcentaje"]), help=f"Referencias evaluadas: {metrica['casos']}")
    st.caption(f"Casos: {datos['total']}. Solicitudes de aclaración: {datos['aclaraciones']}.")
    st.dataframe([{k: v for k, v in fila.items() if k not in ("campos_obtenidos", "resultado_obtenido")}
                  for fila in datos["detalle"]], hide_index=True)
    with st.expander("Ver campos y resultados obtenidos"):
        st.json(datos["detalle"], expanded=False)


def evaluacion(api):
    """Abre el panel, ejecuta un lote de referencia y muestra el último informe."""
    st.subheader("Evaluación de modelos y chatbot")
    vista = st.selectbox("Evaluación", tuple(OPCIONES))
    modo, archivo = OPCIONES[vista]
    casos = None
    puede_ejecutar = True
    if archivo:
        plantilla = (REFERENCIAS / archivo).read_bytes()
        st.download_button("Descargar archivo de referencia", plantilla, file_name=archivo, mime="application/json")
        usar_ejemplo = modo != "comparacion" and st.checkbox("Usar casos de ejemplo del proyecto", value=True)
        if usar_ejemplo:
            casos = json.loads(plantilla)
        else:
            subido = st.file_uploader("Referencias etiquetadas (JSON)", type="json", key=f"referencia-{modo}")
            puede_ejecutar = subido is not None
            if subido is not None:
                try:
                    datos = subido.getvalue()
                    if len(datos) > 60 * 1024:
                        raise ValueError("El archivo supera 60 KiB.")
                    casos = json.loads(datos.decode("utf-8-sig"))
                except (ValueError, UnicodeError) as exc:
                    puede_ejecutar = False
                    st.error(f"No se pudo leer el JSON. {exc}")
        if modo == "comparacion":
            st.caption("Usa frases ajenas al entrenamiento. BETO se compara si hay un modelo ajustado configurado en Flask.")
    if st.button("Ejecutar evaluación", disabled=not puede_ejecutar):
        with st.spinner("Ejecutando la evaluación…"):
            codigo, respuesta = api("POST", f"/api/admin/evaluaciones/{modo}", {"casos": casos}, espera=600)
            if codigo != 200:
                st.error(respuesta.get("reply", "La evaluación no se completó."))
                return
    else:
        codigo, respuesta = api("GET", f"/api/admin/evaluaciones/{modo}")
        if codigo != 200:
            st.error(respuesta.get("reply", "No se pudo cargar el informe."))
            return
    informe = respuesta.get("informe")
    if informe is None:
        st.info("Todavía no hay una evaluación guardada para este tipo.")
        return
    st.caption(f"Última ejecución · {fecha_local(respuesta['fecha'])}")
    if modo in ("svm", "visual", "comparacion"):
        mostrar_clasificacion(informe)
    elif modo == "ocr":
        mostrar_ocr(informe)
    else:
        mostrar_chatbot(informe)

