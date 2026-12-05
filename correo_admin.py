"""Envío de avisos por correo a las cuentas administradoras."""
import os
import smtplib
import ssl
from datetime import datetime
from email.message import EmailMessage


def enviar_alerta_sistema(destinatarios, etapa, detalle, referencia):
    """Envía un aviso de error técnico usando la configuración SMTP del entorno."""
    destinatarios = list(dict.fromkeys(destinatarios))
    if not destinatarios:
        raise ValueError("No hay cuentas admin con correo asociado.")

    host = os.getenv("TTN_SMTP_HOST", "").strip()
    usuario = os.getenv("TTN_SMTP_USERNAME", "").strip()
    contrasena = os.getenv("TTN_SMTP_PASSWORD", "")
    remitente = os.getenv("TTN_SMTP_FROM", usuario).strip()
    puerto = int(os.getenv("TTN_SMTP_PORT", "587"))
    if not host or not remitente:
        raise ValueError("Configura TTN_SMTP_HOST y TTN_SMTP_FROM para enviar alertas.")

    mensaje = EmailMessage()
    mensaje["Subject"] = f"[Asistente KPI NOC] Error de sistema: {etapa}"
    mensaje["From"] = remitente
    mensaje["To"] = ", ".join(destinatarios)
    mensaje.set_content(
        "Se detectó un error de sistema en el Asistente de KPIs NOC.\n\n"
        f"Etapa: {etapa}\nDetalle: {detalle}\nReferencia: {referencia}\n"
        f"Fecha: {datetime.now().astimezone().isoformat(timespec='seconds')}\n\n"
        "Consulta la sección Errores y alertas para revisar el evento."
    )

    contexto = ssl.create_default_context()
    if puerto == 465:
        with smtplib.SMTP_SSL(host, puerto, context=contexto, timeout=15) as servidor:
            if usuario:
                servidor.login(usuario, contrasena)
            servidor.send_message(mensaje)
        return

    with smtplib.SMTP(host, puerto, timeout=15) as servidor:
        servidor.ehlo()
        if os.getenv("TTN_SMTP_STARTTLS", "1").lower() not in {"0", "false", "no"}:
            servidor.starttls(context=contexto)
            servidor.ehlo()
        if usuario:
            servidor.login(usuario, contrasena)
        servidor.send_message(mensaje)
