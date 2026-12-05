"""Chat de KPIs para el operador NOC."""
import base64
import os
from uuid import uuid4

import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st

import panel_monitoreo as panel
from panel_evaluacion import evaluacion

try:
    API = st.secrets.get("TTN_API_URL", os.getenv("TTN_API_URL", "http://127.0.0.1:5000"))
except Exception:
    # En desarrollo local puede no existir .streamlit/secrets.toml.
    API = os.getenv("TTN_API_URL", "http://127.0.0.1:5000")
API = str(API).rstrip("/")
st.set_page_config(page_title="Asistente de KPIs NOC", layout="wide")
def mostrar_fondo(inicio_sesion):
    """Aplica la imagen de fondo correspondiente al estado de la sesión."""
    imagen = "NOC.jpg" if inicio_sesion else "Noc_dibujo.jpg"
    base = "14, 17, 23" if st.context.theme.type == "dark" else "248, 250, 253"
    cobertura = .73 if inicio_sesion else .89
    st.html(f"""
        <style>
        [data-testid="stAppViewContainer"] {{
            background-image: linear-gradient(rgba({base}, {cobertura}), rgba({base}, {cobertura})),
                url("app/static/{imagen}");
            background-size: cover;
            background-position: center;
            background-attachment: fixed;
            background-repeat: no-repeat;
        }}
        [data-testid="stHeader"] {{ background-color: transparent; }}
        </style>
    """)


mostrar_fondo("token" not in st.session_state)
st.title("Asistente de KPIs NOC")
if "sesion" not in st.session_state:
    st.session_state.sesion = uuid4().hex
    st.session_state.conversacion = []

def grafica_kpi(tabla, eje, titulo_eje, objetivos, *, clave, orden=None):
    """Dibuja las series disponibles y sus objetivos aplicables en la leyenda."""
    if not tabla["porcentaje"].notna().any():
        st.info("No hay folios evaluables para graficar este período.")
        return

    colores = {"TTT": "#2369d5", "TTC": "#00826c", "TTN": "#8b49b3"}
    disponibles = [kpi for kpi in colores if kpi in tabla["kpi"].values]
    indicadores = disponibles

    figura = go.Figure()
    if indicadores:
        serie = tabla[tabla["kpi"].isin(indicadores)]
        colores_visibles = [kpi for kpi in disponibles if kpi in indicadores]
        if not serie["porcentaje"].notna().any():
            st.caption("Los indicadores seleccionados están sin datos en este período.")
        campo_eje = eje.split(":", 1)[0]
        serie = serie.sort_values(campo_eje)
        for kpi in colores_visibles:
            puntos = serie[serie["kpi"] == kpi]
            if puntos.empty:
                continue
            figura.add_trace(go.Scatter(
                x=puntos[campo_eje], y=puntos["porcentaje"], mode="lines+markers", name=kpi,
                line={"color": colores[kpi]},
                customdata=(puntos["tramo"] if "tramo" in puntos else puntos[campo_eje].astype(str)),
                hovertemplate="Período: %{customdata}<br>Indicador: " + kpi +
                              "<br>Cumplimiento: %{y:.2f}%<extra></extra>",
            ))
    metas = [meta for meta in objetivos if any(
        alcance.strip().split()[0] in indicadores
        for alcance in meta.get("alcance", "").split(",") if alcance.strip()
    )]
    metas_por_valor = {}
    for meta in metas:
        metas_por_valor.setdefault(meta["objetivo"], []).append(meta.get("alcance", ""))
    # En una consulta de un solo KPI se conserva una sola línea: la meta más
    # estricta. El hover explica las metas por severidad si aplican varias.
    objetivos_grafica = sorted(metas_por_valor)
    if len(indicadores) == 1 and objetivos_grafica:
        objetivos_grafica = [max(objetivos_grafica)]
    if objetivos_grafica:
        campo_eje = eje.split(":", 1)[0]
        valores_x = sorted(tabla[campo_eje].dropna().unique().tolist())
        detalle_objetivos = " · ".join(
            f"{valor}% ({', '.join(dict.fromkeys(alcances))})"
            for valor, alcances in sorted(metas_por_valor.items(), reverse=True)
        )
        for objetivo in objetivos_grafica:
            figura.add_trace(go.Scatter(
                x=valores_x, y=[objetivo] * len(valores_x), mode="lines",
                name=f"Objetivo {objetivo}%", line={"color": "#d42732", "dash": "dash"},
                customdata=[detalle_objetivos] * len(valores_x),
                hovertemplate="Objetivo mostrado: %{y}%<br>Metas por alcance: %{customdata}<extra></extra>",
            ))
    figura.update_layout(
        xaxis_title=titulo_eje, yaxis_title="Cumplimiento (%)", yaxis={"range": [0, 100]},
        hovermode="x unified", template="plotly_white",
        legend={"orientation": "h", "x": 0, "xanchor": "left", "y": 1.12, "yanchor": "bottom",
                "title_text": "", "itemclick": "toggleothers", "itemdoubleclick": "toggle"},
        margin={"l": 55, "r": 25, "t": 105, "b": 45},
    )
    if orden:
        figura.update_xaxes(categoryorder="array", categoryarray=orden)
    st.plotly_chart(figura, width="stretch", key=clave)
    if objetivos_grafica:
        st.caption("Las metas aplicables se muestran en la leyenda; en una consulta de un solo indicador se presenta la meta más estricta. Pasa el cursor por la línea para consultar los objetivos por severidad.")


def porcentaje(valor):
    """Formatea un porcentaje para mostrarlo al usuario."""
    return "Sin datos" if pd.isna(valor) else f"{valor:.2f} %"


def mostrar_bienvenida():
    """Presenta la cobertura del CSV y las tres semanas de indicadores."""
    datos = st.session_state.get("bienvenida")
    if datos is None:
        codigo, datos = api("GET", "/api/chat/inicio", espera=30)
        if codigo == 401:
            cerrar_sesion()
        if codigo != 200:
            st.warning(datos.get("reply", "No se pudo cargar el resumen."))
            return
        st.session_state.bienvenida = datos
    st.text(datos["reply"])
    st.text(datos["cobertura"])
    st.subheader("Indicadores de las últimas tres semanas completas")
    semanas = pd.DataFrame(datos["semanas"])
    serie = semanas.melt(id_vars=["semana", "inicio", "fin"], value_vars=["TTT", "TTC", "TTN"],
                         var_name="kpi", value_name="porcentaje")
    serie["tramo"] = serie["inicio"] + " – " + serie["fin"]
    grafica_kpi(serie, "semana:O", "Semana ISO", datos["objetivos"],
                clave="bienvenida", orden=semanas["semana"].tolist())
    for indicador in ("TTT", "TTC", "TTN"):
        semanas[indicador] = semanas[indicador].map(porcentaje)
    st.dataframe(semanas, hide_index=True)
    st.caption("Semanas de lunes a domingo. El cumplimiento se calcula sobre los folios evaluables del alcance NOC.")


def mostrar_tendencia(tendencia, referencia):
    """Dibuja la evolución del KPI y muestra sus tramos evaluables."""
    titulo = {"hora": "Evolución por hora", "dia": "Evolución por día", "semana": "Evolución por semana"}
    st.subheader(titulo[tendencia["grano"]])
    tabla = pd.DataFrame(tendencia["puntos"])
    tabla["inicio"] = pd.to_datetime(tabla["inicio"])
    grafica_kpi(tabla, "inicio:T", "Inicio del intervalo", tendencia["objetivos"], clave=f"tendencia-{referencia}")
    with st.expander("Ver porcentajes y folios evaluables"):
        detalle = tabla[["tramo", "kpi", "porcentaje", "evaluables"]].copy()
        detalle["porcentaje"] = detalle["porcentaje"].map(porcentaje)
        st.dataframe(detalle, hide_index=True)


def mostrar_respuesta(datos):
    """Renderiza el texto, los KPIs, la evidencia y las descargas del chat."""
    st.text(datos.get("reply", "No hay respuesta disponible."))
    if kpi := datos.get("kpi"):
        oficial, evidencia = st.columns(2)
        with oficial:
            st.subheader("TTN registrado")
            st.metric("Estado de SLA en el CSV", kpi["estado_sla"])
            st.text(kpi["folio"])
            if kpi["apertura"]:
                st.text("Apertura: " + kpi["apertura"])
            if kpi["prioridad"]:
                st.text("Prioridad: " + kpi["prioridad"])
        with evidencia:
            st.subheader("Validación de la bitácora")
            visual = datos["visual"]
            if captura := visual.get("captura_png"):
                st.image(base64.b64decode(captura), caption="Captura vinculada al folio")
            if "minutos" in visual:
                st.metric("Tiempo según OCR", f"{visual['minutos']:.2f} min")
                st.text(f"{visual['estado_sla']} · límite {visual['limite']} min")
                if visual.get("fecha_inicio"):
                    st.text("Inicio de alarma: " + visual["fecha_inicio"])
                if visual.get("fecha_fin"):
                    st.text("Notificación CCT: " + visual["fecha_fin"])
            if datos["status"] == "partial":
                st.warning(visual["mensaje"])
            else:
                st.text(visual["mensaje"])
            if visual.get("discrepancia"):
                st.warning("El estado obtenido de la captura difiere del CSV. Requiere revisión.")
    if folio := datos.get("folio"):
        st.text("Estatus del folio: " + folio["estado"])
        detalle = pd.DataFrame(folio["indicadores"]).rename(columns={
            "indicador": "Indicador", "estado_sla": "Estado del SLA", "fecha_inicio": "Fecha inicio",
            "fecha_fin": "Fecha fin", "minutos": "Tiempo (min)", "limite_minutos": "Límite (min)",
            "severidad": "Severidad", "motivo": "Detalle", "discrepancia": "Difiere del registro",
        })
        columnas = [c for c in ("Indicador", "Estado del SLA", "Fecha inicio", "Fecha fin", "Tiempo (min)",
                                "Límite (min)", "Severidad", "Detalle", "Difiere del registro") if c in detalle]
        st.dataframe(detalle[columnas], hide_index=True, width="stretch")
    if tendencia := datos.get("tendencia"):
        mostrar_tendencia(tendencia, datos["request_id"])
    if archivo := datos.get("folios_csv"):
        st.download_button("Descargar folios evaluados (CSV)", archivo["contenido"].encode("utf-8-sig"),
                           file_name=f"folios-{datos['request_id'][:8]}.csv", mime="text/csv",
                           key=f"folios-{datos['request_id']}", on_click="ignore")
    if referencia := datos.get("request_id"):
        st.caption(f"Referencia de consulta · {referencia}")

def api(metodo, ruta, datos=None, espera=10):
    """Envía una solicitud de Streamlit a Flask con el token de la sesión."""
    token = st.session_state.get("token")
    cabeceras = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        respuesta = requests.request(
            metodo, f"{API}{ruta}", json=datos, headers=cabeceras, timeout=(3, espera)
        )
        return respuesta.status_code, respuesta.json()
    except requests.Timeout:
        return 0, {"reply": "La solicitud tardó demasiado. Intenta de nuevo."}
    except (requests.RequestException, ValueError):
        return 0, {"reply": "No se pudo obtener una respuesta del servicio de KPIs."}


def cerrar_sesion():
    """Limpia el estado de la interfaz y vuelve al inicio de sesión."""
    for clave in ("token", "sesion", "conversacion", "ultimo_rol", "aviso_admin", "bienvenida"):
        st.session_state.pop(clave, None)
    st.rerun()


def resultado_operacion(codigo, respuesta, mensaje):
    """Informa si un cambio administrativo se guardó correctamente."""
    if 200 <= codigo < 300:
        st.session_state["aviso_admin"] = mensaje
        st.rerun()
    if codigo == 401:
        cerrar_sesion()
    st.error(respuesta.get("reply", "No se pudo completar la operación."))


def gestionar_usuarios():
    """Muestra los formularios para crear, restablecer y eliminar cuentas."""
    if aviso := st.session_state.pop("aviso_admin", None):
        st.success(aviso)
    codigo, respuesta = api("GET", "/api/admin/usuarios")
    if codigo != 200:
        st.error(respuesta["reply"])
        return
    usuarios = respuesta["usuarios"]
    st.dataframe(usuarios, hide_index=True)
    sin_correo = [usuario["nombre"] for usuario in usuarios
                  if usuario["rol"] == "admin" and not usuario.get("correo")]
    if sin_correo:
        st.warning("Asocia un correo a estas cuentas admin para que puedan recibir alertas: " + ", ".join(sin_correo))

    with st.form("alta_usuario", clear_on_submit=True):
        st.subheader("Crear usuario")
        nombre = st.text_input("Nombre de usuario", max_chars=40)
        rol = st.selectbox("Rol", ("usuario", "admin"))
        correo = st.text_input("Correo electrónico (obligatorio para admin)", max_chars=254)
        clave = st.text_input("Contraseña inicial", type="password", max_chars=128)
        confirmar = st.text_input("Confirma la contraseña inicial", type="password", max_chars=128)
        if st.form_submit_button("Crear cuenta"):
            if clave != confirmar:
                st.error("Las contraseñas no coinciden.")
            else:
                codigo, respuesta = api("POST", "/api/admin/usuarios",
                                        {"nombre": nombre, "rol": rol, "correo": correo, "clave": clave})
                resultado_operacion(codigo, respuesta, "Cuenta creada.")

    administradores = [usuario for usuario in usuarios if usuario["rol"] == "admin"]
    if administradores:
        nombres_admin = [usuario["nombre"] for usuario in administradores]
        cuenta_correo = st.selectbox("Cuenta admin para actualizar correo", nombres_admin, key="cuenta-correo-admin")
        correo_actual = next((usuario.get("correo", "") for usuario in administradores
                              if usuario["nombre"] == cuenta_correo), "")
        with st.form("correo_admin", clear_on_submit=True):
            st.subheader("Correo para alertas de sistema")
            correo_nuevo = st.text_input("Correo electrónico de la cuenta admin", value=correo_actual, max_chars=254)
            if st.form_submit_button("Guardar correo"):
                codigo, respuesta = api("PUT", f"/api/admin/usuarios/{cuenta_correo}/correo", {"correo": correo_nuevo})
                resultado_operacion(codigo, respuesta, "Correo de administrador actualizado.")

    nombres = [usuario["nombre"] for usuario in usuarios]
    with st.form("reset_usuario", clear_on_submit=True):
        st.subheader("Restablecer contraseña")
        nombre = st.selectbox("Cuenta", nombres)
        clave = st.text_input("Nueva contraseña", type="password", max_chars=128)
        confirmar = st.text_input("Confirma la nueva contraseña", type="password", max_chars=128)
        if st.form_submit_button("Restablecer contraseña"):
            if clave != confirmar:
                st.error("Las contraseñas no coinciden.")
            else:
                codigo, respuesta = api("PUT", f"/api/admin/usuarios/{nombre}/clave", {"clave": clave})
                resultado_operacion(codigo, respuesta, "Contraseña actualizada y sesiones revocadas.")

    candidatos = [nombre for nombre in nombres if nombre != identidad["nombre"]]
    if candidatos:
        with st.form("baja_usuario"):
            st.subheader("Eliminar usuario")
            nombre = st.selectbox("Cuenta que se eliminará", candidatos)
            confirmar = st.checkbox("Confirmo que quiero eliminar esta cuenta.")
            if st.form_submit_button("Eliminar cuenta"):
                if confirmar:
                    codigo, respuesta = api("DELETE", f"/api/admin/usuarios/{nombre}")
                    resultado_operacion(codigo, respuesta, "Cuenta eliminada.")
                else:
                    st.warning("Marca la confirmación para eliminar la cuenta.")


def mantenimiento():
    """Presenta el estado de los componentes y controla la pausa del chatbot."""
    codigo, estado = api("GET", "/api/admin/mantenimiento")
    if codigo != 200:
        st.error(estado["reply"])
        return
    st.subheader("Disponibilidad del chatbot")
    st.text("Modo de mantenimiento activo" if estado["activo"] else "Chatbot disponible")
    st.caption("Durante el mantenimiento, los administradores pueden seguir probando el chatbot.")
    for clave, nombre in (("csv", "CSV de KPIs"), ("bitacora", "Bitácora extraída"),
                          ("checkpoint", "Archivo del modelo visual"), ("tesseract", "Ejecutable de Tesseract"),
                          ("svm", "Clasificador de intenciones SVM")):
        st.text(f"{nombre} · " + ("Presente" if estado[clave] else "No encontrado"))
    etiqueta = "Reabrir el chatbot" if estado["activo"] else "Activar mantenimiento"
    if st.button(etiqueta):
        codigo, respuesta = api("PUT", "/api/admin/mantenimiento", {"activo": not estado["activo"]})
        if codigo == 200:
            st.rerun()
        else:
            st.error(respuesta["reply"])


if "token" not in st.session_state:
    with st.form("login"):
        nombre = st.text_input("Usuario", max_chars=40)
        clave = st.text_input("Contraseña", type="password", max_chars=128)
        if st.form_submit_button("Iniciar sesión"):
            codigo, datos = api("POST", "/api/login", {"nombre": nombre, "clave": clave})
            if codigo == 200:
                st.session_state.token = datos["token"]
                st.rerun()
            st.error(datos["reply"])
    st.stop()

codigo, identidad = api("GET", "/api/sesion")
if codigo == 401:
    cerrar_sesion()
if codigo != 200:
    if st.session_state.get("ultimo_rol") == "admin":
        panel.salud_api(api)
        st.button("Volver a comprobar")
    else:
        st.error(identidad["reply"])
    st.stop()

st.session_state.ultimo_rol = identidad["rol"]
st.sidebar.text(identidad["nombre"])
if st.sidebar.button("Cerrar sesión"):
    api("POST", "/api/logout")
    cerrar_sesion()

if identidad["rol"] == "admin":
    with st.sidebar:
        panel.alerta_admin(api)
    vista = st.sidebar.radio("Vista", ("Chatbot", "Usuarios", "Mantenimiento", "Rendimiento",
                                     "Errores y alertas", "Auditoría", "Evaluación"))
    paneles = {"Usuarios": gestionar_usuarios, "Mantenimiento": mantenimiento,
               "Rendimiento": lambda: panel.rendimiento(api), "Errores y alertas": lambda: panel.errores(api),
               "Auditoría": lambda: panel.auditoria(api), "Evaluación": lambda: evaluacion(api)}
    if vista in paneles:
        paneles[vista]()
        st.stop()

mostrar_bienvenida()
st.caption("Prueba con «261104-006» o «TTT de la primera semana de noviembre». Si una consulta genera una incidencia, su texto queda disponible para administración.")


def consultar(mensaje):
    """Envía la pregunta al agente con el identificador de conversación."""
    codigo, datos = api("POST", "/api/interact",
                        {"message": mensaje, "session_id": st.session_state.sesion}, espera=120)
    if codigo == 401:
        cerrar_sesion()
    return datos


for mensaje, resultado in st.session_state.conversacion:
    with st.chat_message("user"):
        st.text(mensaje)
    with st.chat_message("assistant"):
        mostrar_respuesta(resultado)

if consulta := st.chat_input("Escribe tu consulta de KPIs", max_chars=1000):
    with st.chat_message("user"):
        st.text(consulta)
    with st.chat_message("assistant"):
        with st.spinner("Consultando datos y evidencia disponible…"):
            resultado = consultar(consulta)
        mostrar_respuesta(resultado)
    st.session_state.conversacion.append((consulta, resultado))
    st.session_state.conversacion = st.session_state.conversacion[-20:]


