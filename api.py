"""API REST local para la consulta de KPIs."""
import argparse
import logging
import os
from collections import OrderedDict, deque
from functools import wraps
from getpass import getpass
from pathlib import Path
from shutil import which
from threading import Lock
from time import perf_counter
from uuid import UUID, uuid4

from flask import Flask, g, jsonify, request

import bot_kpis
from agente import AgenteTTN
from correo_admin import enviar_alerta_sistema
from evaluaciones import Evaluaciones, MODOS
from rendimiento import Rendimiento, categoria_incidencia, incidencias, mediciones, registrar_excepcion
from recursos import Recursos
from seguridad import Seguridad, base_local, huella, usuario_valido

logger = logging.getLogger(__name__)


def crear_app(agente, seguridad, recursos=None, raiz_datos=None):
    """Configura Flask, la autenticación y las rutas de consultas y administración."""
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 8192
    sesiones = OrderedDict()
    lock_sesiones = Lock()
    intentos = deque()
    lock_intentos = Lock()
    rendimiento = Rendimiento(seguridad)
    eventos = seguridad.eventos
    evaluaciones = Evaluaciones(seguridad, agente, raiz_datos or Path("datos"))
    evaluacion_en_curso = Lock()
    recursos = recursos if recursos is not None else Recursos()
    app.extensions["recursos"] = recursos

    def auditar_login(nivel, accion, detalle, nombre=""):
        """Intenta registrar un evento de acceso sin interrumpir la sesión."""
        try:
            eventos.registrar("login", nivel, accion, detalle, g.request_id, actor=nombre)
        except Exception:
            logger.exception("request_id=%s error_registro_acceso", g.request_id)

    def auditoria():
        """Devuelve el administrador autenticado y la referencia de la solicitud."""
        return g.identidad["nombre"], g.request_id

    def correo_error_sistema(etapa, detalle, referencia):
        """Notifica los errores técnicos sin afectar la respuesta del chatbot."""
        try:
            enviar_alerta_sistema(seguridad.correos_admin(), etapa, detalle, referencia)
        except Exception as exc:
            logger.error("request_id=%s fallo_envio_alerta_sistema tipo=%s", referencia, type(exc).__name__)

    def error(mensaje, codigo):
        """Genera una respuesta JSON de error con su referencia de seguimiento."""
        return jsonify(reply=mensaje, request_id=g.request_id), codigo

    def proteger(rol=None):
        """Crea un decorador que exige una sesión y, si se indica, un rol."""
        def decorar(funcion):
            """Aplica la comprobación de acceso a una función de Flask."""
            @wraps(funcion)
            def ejecutar(*args, **kwargs):
                """Verifica el token y el rol antes de llamar a la operación protegida."""
                tipo, _, token = request.headers.get("Authorization", "").partition(" ")
                identidad = seguridad.identidad(token) if tipo.lower() == "bearer" else None
                if not identidad:
                    return error("Inicia sesión para continuar.", 401)
                if rol and identidad["rol"] != rol:
                    return error("Esta operación requiere permisos de administrador.", 403)
                g.identidad, g.token = identidad, token
                return funcion(*args, **kwargs)
            return ejecutar
        return decorar

    def datos_json():
        """Lee un objeto JSON de la solicitud o devuelve un objeto vacío."""
        datos = request.get_json(silent=True)
        return datos if isinstance(datos, dict) else {}

    @app.post("/api/login")
    def login():
        """Verifica credenciales y entrega un token temporal si el acceso es válido."""
        ahora = perf_counter()
        with lock_intentos:
            while intentos and ahora - intentos[0] >= 60:
                intentos.popleft()
            if len(intentos) >= 15:
                return error("Demasiados intentos de inicio de sesión. Espera un minuto.", 429)
            intentos.append(ahora)
        datos = datos_json()
        cuenta = seguridad.entrar(datos.get("nombre"), datos.get("clave"))
        if not cuenta:
            try:
                nombre = usuario_valido(datos.get("nombre"))
            except ValueError:
                nombre = ""
            auditar_login("aviso", "inicio_rechazado", "Credenciales incorrectas.", nombre)
            return error("Usuario o contraseña incorrectos.", 401)
        auditar_login("info", "inicio_sesion", f"Acceso concedido al rol {cuenta['rol']}.", cuenta["nombre"])
        return jsonify(cuenta)

    @app.get("/api/sesion")
    @proteger()
    def identidad_actual():
        """Devuelve la cuenta y el rol asociados al token en uso."""
        return jsonify(g.identidad)

    @app.post("/api/logout")
    @proteger()
    def logout():
        """Invalida el token con el que el usuario inició sesión."""
        seguridad.salir(g.token)
        auditar_login("info", "cierre_sesion", "Sesión cerrada.", g.identidad["nombre"])
        return jsonify(ok=True)

    @app.get("/api/admin/usuarios")
    @proteger("admin")
    def usuarios():
        """Lista las cuentas y sus roles para la administración."""
        return jsonify(usuarios=seguridad.listar())

    @app.post("/api/admin/usuarios")
    @proteger("admin")
    def alta():
        """Crea una cuenta y su contraseña inicial."""
        datos = datos_json()
        try:
            seguridad.crear(datos.get("nombre"), datos.get("clave"), datos.get("rol", "usuario"),
                            datos.get("correo", ""), auditoria=auditoria())
        except ValueError as exc:
            return error(str(exc), 400)
        return jsonify(ok=True), 201

    @app.put("/api/admin/usuarios/<nombre>/correo")
    @proteger("admin")
    def actualizar_correo_usuario(nombre):
        """Actualiza el correo asociado a una cuenta."""
        try:
            seguridad.actualizar_correo(nombre, datos_json().get("correo", ""), auditoria=auditoria())
        except ValueError as exc:
            return error(str(exc), 400)
        return jsonify(ok=True)

    @app.put("/api/admin/usuarios/<nombre>/clave")
    @proteger("admin")
    def reset(nombre):
        """Restablece la contraseña de una cuenta y revoca sus sesiones."""
        try:
            seguridad.restablecer(nombre, datos_json().get("clave"), auditoria=auditoria())
        except ValueError as exc:
            return error(str(exc), 400)
        return jsonify(ok=True)

    @app.delete("/api/admin/usuarios/<nombre>")
    @proteger("admin")
    def baja(nombre):
        """Elimina la cuenta seleccionada con las protecciones para administradores."""
        try:
            seguridad.borrar(nombre, g.identidad["nombre"], auditoria=auditoria())
        except ValueError as exc:
            return error(str(exc), 400)
        return jsonify(ok=True)

    @app.route("/api/admin/mantenimiento", methods=["GET", "PUT"])
    @proteger("admin")
    def estado_mantenimiento():
        """Consulta o cambia el modo de mantenimiento y muestra el estado de los insumos."""
        valor = datos_json().get("activo") if request.method == "PUT" else None
        if request.method == "PUT" and not isinstance(valor, bool):
            return error("El campo activo debe ser verdadero o falso.", 400)
        return jsonify(activo=seguridad.mantenimiento(valor, auditoria=auditoria()), csv=agente.bot_base.ruta.is_file(),
                       bitacora=agente.bitacora.is_dir(), checkpoint=bot_kpis.TTN_MODELO_PATH.is_file(),
                       tesseract=bool(which("tesseract")), svm=bot_kpis.MODELO_INTENCIONES is not None)

    @app.get("/api/admin/rendimiento")
    @proteger("admin")
    def resumen():
        """Devuelve las métricas agregadas del período solicitado."""
        horas = request.args.get("horas", 24, type=int)
        if horas not in (1, 24, 168):
            return error("Elige un período de 1, 24 o 168 horas.", 400)
        return jsonify(rendimiento.resumen(horas))

    @app.get("/api/admin/alertas")
    @proteger("admin")
    def alertas():
        """Informa cuántas incidencias están pendientes de revisión."""
        return jsonify(pendientes=eventos.pendientes())

    @app.get("/api/admin/recursos")
    @proteger("admin")
    def estado_recursos():
        """Devuelve las muestras de CPU y memoria recolectadas por Flask."""
        return jsonify(recursos.estado())

    @app.get("/api/admin/eventos/<categoria>")
    @proteger("admin")
    def consultar_eventos(categoria):
        """Consulta los registros de incidencias o auditoría según el filtro."""
        if categoria not in ("incidencia", "sistema", "interaccion", "login", "admin"):
            return error("Categoría de eventos no válida.", 404)
        return jsonify(eventos.consultar(categoria, request.args.get("pendientes") == "1" and categoria == "incidencia"))

    @app.post("/api/admin/incidencias/<int:identificador>/atender")
    @proteger("admin")
    def atender(identificador):
        """Valida la nota de resolución y cierra la incidencia."""
        resolucion = datos_json().get("resolucion")
        if not isinstance(resolucion, str) or not 1 <= len(resolucion.split()) <= 200:
            return error("Describe las acciones realizadas en un máximo de 200 palabras.", 400)
        if identificador > 2**63 - 1 or not eventos.atender(identificador, *auditoria(), resolucion.strip()):
            return error("La incidencia ya fue solucionada o no existe.", 404)
        return jsonify(ok=True)

    @app.route("/api/admin/evaluaciones/<modo>", methods=["GET", "POST"])
    @proteger("admin")
    def evaluar(modo):
        """Consulta o ejecuta una evaluación autorizada de manera exclusiva."""
        if modo not in MODOS:
            return error("Evaluación desconocida.", 404)
        if request.method == "GET":
            return jsonify(evaluaciones.consultar(modo))
        if not evaluacion_en_curso.acquire(blocking=False):
            return error("Ya hay una evaluación en curso.", 409)
        try:
            request.max_content_length = 64 * 1024
            casos = datos_json().get("casos")
            if modo in ("comparacion", "ocr", "chatbot") and casos is None:
                return error("Carga el archivo con las referencias de prueba.", 400)
            return jsonify(evaluaciones.ejecutar(modo, casos))
        except (ValueError, FileNotFoundError, ImportError) as exc:
            logger.warning("request_id=%s evaluacion=%s error_tipo=%s", g.request_id, modo, type(exc).__name__)
            mensaje = str(exc) if isinstance(exc, ValueError) else (
                "Falta un archivo o una dependencia para esta evaluación. Revisa la guía."
            )
            return error(mensaje, 400)
        except Exception as exc:
            logger.error("request_id=%s evaluacion=%s error_tipo=%s", g.request_id, modo, type(exc).__name__)
            return error("No se pudo ejecutar la evaluación. Revisa el modelo y los insumos.", 500)
        finally:
            evaluacion_en_curso.release()

    @app.before_request
    def iniciar():
        """Inicializa el identificador y los datos de seguimiento de la solicitud."""
        g.request_id = uuid4().hex
        g.inicio = perf_counter()
        g.ruta_agente = "-"
        g.etapas = None
        g.resultado = "error"
        g.incidentes = None

    @app.after_request
    def registrar(respuesta):
        """Guarda tiempos e incidencias y agrega encabezados comunes a la respuesta."""
        if g.etapas is not None:
            g.etapas["respuesta_api"] = [round((perf_counter() - g.inicio) * 1000, 2)]
            try:
                fallo = respuesta.status_code >= 500 and g.resultado != "mantenimiento"
                fallos_etapa = g.incidentes and any(nivel == "error" for nivel, _, _ in g.incidentes["avisos"])
                rendimiento.registrar(g.resultado, g.ruta_agente, g.etapas, fallo or bool(fallos_etapa))
            except Exception:
                logger.exception("request_id=%s error_registro_rendimiento", g.request_id)
        if g.incidentes:
            try:
                fallos_sistema = []
                with seguridad.conexion() as db:
                    for nivel, etapa, causa in g.incidentes["avisos"]:
                        categoria = categoria_incidencia(etapa, causa)
                        eventos.insertar(db, categoria, nivel, etapa, causa, g.request_id,
                                        consulta=g.incidentes["consulta"])
                        if categoria == "sistema":
                            fallos_sistema.append((etapa, causa))
                if fallos_sistema:
                    detalle = "\n".join(f"- {etapa}: {causa}" for etapa, causa in fallos_sistema)
                    correo_error_sistema(", ".join(dict.fromkeys(etapa for etapa, _ in fallos_sistema)),
                                        detalle, g.request_id)
            except Exception:
                logger.exception("request_id=%s error_registro_incidencia", g.request_id)
        respuesta.headers["Cache-Control"] = "no-store"
        respuesta.headers["X-Request-ID"] = g.request_id
        logger.info(
            "request_id=%s endpoint=%s flujo=%s http=%s ms=%.0f",
            g.request_id, request.endpoint, g.ruta_agente, respuesta.status_code,
            (perf_counter() - g.inicio) * 1000,
        )
        return respuesta

    @app.get("/health")
    def salud():
        """Comprueba la presencia de los componentes básicos y el estado de la API."""
        componentes = {"csv": agente.bot_base.ruta.is_file(), "bitacora": agente.bitacora.is_dir(),
                       "checkpoint": bot_kpis.TTN_MODELO_PATH.is_file(), "tesseract": bool(which("tesseract")),
                       "svm": bot_kpis.MODELO_INTENCIONES is not None}
        estado = "ok" if all(componentes.values()) else "degradado"
        if not componentes["csv"]:
            estado = "no_disponible"
        return jsonify(status=estado, **componentes), 200 if componentes["csv"] else 503

    @app.errorhandler(413)
    def demasiado_grande(_error):
        """Devuelve un error legible cuando la solicitud supera el límite."""
        return jsonify(reply="La solicitud es demasiado grande.", request_id=g.request_id), 413

    @app.get("/api/chat/inicio")
    @proteger()
    def inicio_chat():
        """Entrega la bienvenida y los indicadores de las últimas semanas."""
        if g.identidad["rol"] != "admin" and seguridad.mantenimiento():
            return error("Chatbot en mantenimiento. Intenta más tarde.", 503)
        return jsonify(agente.bienvenida())

    @app.post("/api/interact")
    @proteger()
    def interactuar():
        """Atiende una pregunta autenticada y actualiza la sesión del chatbot."""
        g.etapas = {}
        if g.identidad["rol"] != "admin" and seguridad.mantenimiento():
            g.resultado = "mantenimiento"
            return error("Chatbot en mantenimiento. Intenta más tarde.", 503)
        datos = request.get_json(silent=True)
        mensaje = datos.get("message") if isinstance(datos, dict) else None
        if not isinstance(mensaje, str) or not 1 <= len(mensaje.strip()) <= 1000:
            return jsonify(reply="Escribe una consulta de 1 a 1000 caracteres.", request_id=g.request_id), 400

        try:
            valor = datos.get("session_id")
            if not isinstance(valor, str):
                raise ValueError
            sesion_id = (huella(g.token), UUID(valor).hex)
        except ValueError:
            return jsonify(reply="La sesión no es válida.", request_id=g.request_id), 400

        with lock_sesiones:
            if sesion_id not in sesiones:
                sesiones[sesion_id] = (agente.nueva_sesion(), Lock())
            sesion, lock = sesiones[sesion_id]
            sesiones.move_to_end(sesion_id)
            if len(sesiones) > 200:
                sesiones.popitem(last=False)

        g.incidentes = {"avisos": [], "errores": [], "consulta": mensaje.strip()}
        contexto = mediciones.set(g.etapas)
        contexto_incidentes = incidencias.set(g.incidentes)
        try:
            with lock:
                resultado = agente.responder(mensaje.strip(), sesion, g.request_id)
        except Exception as exc:
            registrar_excepcion("chatbot", exc)
            logger.error("request_id=%s error_tipo=%s", g.request_id, type(exc).__name__)
            return jsonify(reply="No pude procesar la consulta. Intenta de nuevo.", request_id=g.request_id), 500
        finally:
            mediciones.reset(contexto)
            incidencias.reset(contexto_incidentes)
        g.ruta_agente = resultado["route"]
        g.resultado = resultado["status"]
        return jsonify(**resultado, request_id=g.request_id)

    return app


def iniciar_desde_entorno():
    """Localiza los insumos, prepara el SVM e inicia la aplicación Flask."""
    raiz = Path(os.getenv("BOT_DOCUMENTS_DIR", "datos")).resolve()
    seguridad = Seguridad(base_local())
    try:
        csv = bot_kpis.buscar_documento("Calculo_KPIs.csv", raiz)
    except FileNotFoundError as exc:
        detalle = "No se encontró Calculo_KPIs.csv. Revisa la carpeta de datos configurada."
        seguridad.eventos.registrar("sistema", "error", "csv_kpis", detalle, "inicio")
        try:
            enviar_alerta_sistema(seguridad.correos_admin(), "csv_kpis", detalle, "inicio")
        except Exception as error_correo:
            logger.error("fallo_envio_alerta_inicio tipo=%s", type(error_correo).__name__)
        raise exc
    bitacora = raiz / "bitacora_extraida"
    alertas_inicio = []
    if not bitacora.is_dir():
        try:
            zip_bitacora = bot_kpis.buscar_documento("bitacora.zip", raiz)
            bot_kpis._extraer_zip_seguro(zip_bitacora, bitacora)
        except FileNotFoundError:
            logger.warning("Bitácora no disponible; se podrá consultar el CSV.")
            alertas_inicio.append(("bitacora", "No se encontró bitacora.zip ni la carpeta extraída de bitácoras."))
    try:
        ruta_frases = bot_kpis.buscar_documento("frases_intenciones.csv", raiz)
        frases, intenciones = bot_kpis.cargar_frases_intenciones(ruta_frases)
        bot_kpis.MODELO_INTENCIONES = bot_kpis.entrenar_clasificador_svm(frases, intenciones)
    except (FileNotFoundError, ImportError, ValueError):
        logger.warning("SVM no disponible; se usarán las reglas del chatbot.")
        alertas_inicio.append(("clasificador_intenciones", "El clasificador SVM no está activo; se usarán las reglas de respaldo."))
    if not bot_kpis.TTN_MODELO_PATH.is_file():
        alertas_inicio.append(("carga_modelo_visual", "Falta el checkpoint resnet50_ttn.pth del clasificador de imágenes."))
    if not which("tesseract"):
        alertas_inicio.append(("ocr", "No se encontró Tesseract en el PATH del servicio Flask."))
    for etapa, detalle in alertas_inicio:
        seguridad.eventos.registrar("sistema", "error", etapa, detalle, "inicio")
    if alertas_inicio:
        detalle = "\n".join(f"- {etapa}: {causa}" for etapa, causa in alertas_inicio)
        try:
            enviar_alerta_sistema(seguridad.correos_admin(), ", ".join(etapa for etapa, _ in alertas_inicio),
                                  detalle, "inicio")
        except Exception as error_correo:
            logger.error("fallo_envio_alerta_inicio tipo=%s", type(error_correo).__name__)
    return crear_app(AgenteTTN(csv, bitacora, os.getenv("TTN_MOSTRAR_CAPTURAS") == "1"), seguridad,
                     raiz_datos=raiz)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser()
    cuentas = parser.add_mutually_exclusive_group()
    cuentas.add_argument("--crear-admin", metavar="USUARIO", help="Configura el primer administrador")
    cuentas.add_argument("--restablecer-clave", metavar="USUARIO", help="Recuperación desde la consola local")
    args = parser.parse_args()
    if args.crear_admin or args.restablecer_clave:
        clave = getpass("Nueva contraseña: ")
        if clave != getpass("Repite la contraseña: "):
            parser.exit(1, "Las contraseñas no coinciden.\n")
        try:
            seguridad = Seguridad(base_local())
            if args.crear_admin:
                correo = input("Correo electrónico del administrador: ").strip()
                seguridad.crear(args.crear_admin, clave, "admin", correo,
                                inicial=True, auditoria=("consola_local", ""))
            else:
                seguridad.restablecer(args.restablecer_clave, clave, auditoria=("consola_local", ""))
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
        print("Administrador inicial creado." if args.crear_admin else "Contraseña restablecida.")
    else:
        app = iniciar_desde_entorno()
        recursos = app.extensions["recursos"]
        recursos.iniciar()
        try:
            app.run(host="127.0.0.1", port=5000)
        finally:
            recursos.cerrar()


