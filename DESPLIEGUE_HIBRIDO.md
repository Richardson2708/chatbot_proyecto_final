# Despliegue híbrido: Streamlit Cloud + Flask local + Cloudflare Tunnel

Esta alternativa publica la interfaz en Streamlit Community Cloud y mantiene la API Flask, los archivos de datos y SQLite en tu computadora Windows. Cloudflare Tunnel crea el acceso HTTPS a la API local.

```text
Usuario → interfaz pública de Streamlit Community Cloud
                    ↓ solicitud HTTPS
          Cloudflare Tunnel → Flask en tu computadora
                                      ↓
                        CSV · bitácora · SQLite · modelos
```

La computadora que ejecuta Flask debe permanecer encendida, conectada a Internet y sin entrar en suspensión. Si se apaga, la interfaz de Streamlit seguirá abriendo, pero el chatbot no podrá comunicarse con la API.

## 1. Preparar GitHub

1. Crea un repositorio en GitHub. Si el código o las referencias no deben ser públicos, usa un repositorio privado y autoriza su acceso desde Streamlit Community Cloud.
2. Sube el contenido de esta carpeta `ttn-web` directamente a la raíz del repositorio: `app_streamlit.py`, `api.py`, los módulos `.py`, `requirements.txt`, `.streamlit/config.toml`, `static/` y `referencias/`.
3. No subas `.venv311/`, `instancia/`, la base SQLite, contraseñas, archivos SMTP, bitácoras sensibles ni `.streamlit/secrets.toml`.
4. Conserva `Calculo_KPIs.csv`, `frases_intenciones.csv`, `bitacora.zip` o `bitacora_extraida/` y `resnet50_ttn.pth` localmente en tu computadora. El backend usa los datos que están en la carpeta indicada por `BOT_DOCUMENTS_DIR`; el checkpoint `resnet50_ttn.pth` se busca desde la carpeta del proyecto.

El código de `app_streamlit.py` ya lee `TTN_API_URL` desde `st.secrets` al desplegarse y conserva la dirección local `127.0.0.1:5000` como valor de desarrollo.

## 2. Crear el administrador local (solo la primera vez)

Abre PowerShell y cambia el directorio por la carpeta del proyecto:

```powershell
Set-Location "C:\ruta\completa\a\ttn-web"
$env:BOT_DOCUMENTS_DIR = (Join-Path (Get-Location) "datos")
$env:TTN_DB_PATH = (Join-Path (Get-Location) "instancia\ttn.sqlite3")
New-Item -ItemType Directory -Force -Path (Split-Path $env:TTN_DB_PATH) | Out-Null
.\.venv311\Scripts\python.exe api.py --crear-admin admin
```

El comando solicita una contraseña y el correo del administrador. No lo ejecutes de nuevo si ya existe la cuenta o la base de datos con usuarios.

## 3. Iniciar la API Flask

En una primera ventana de PowerShell, desde la carpeta del proyecto, configura las rutas de datos y ejecuta Flask:

```powershell
Set-Location "C:\ruta\completa\a\ttn-web"
$env:BOT_DOCUMENTS_DIR = (Join-Path (Get-Location) "datos")
$env:TTN_DB_PATH = (Join-Path (Get-Location) "instancia\ttn.sqlite3")
.\.venv311\Scripts\python.exe api.py
```

Mantén esta ventana abierta. La API escucha en `http://127.0.0.1:5000`. Comprueba localmente `http://127.0.0.1:5000/health` antes de iniciar el túnel.

Si usarás alertas de correo, configura las variables SMTP en esta misma ventana **antes** de ejecutar Flask:

```powershell
$env:TTN_SMTP_HOST = "servidor-smtp"
$env:TTN_SMTP_PORT = "587"
$env:TTN_SMTP_USERNAME = "cuenta-remitente"
$env:TTN_SMTP_PASSWORD = "secreto-smtp"
$env:TTN_SMTP_FROM = "correo-remitente"
```

No publiques esos valores en GitHub ni en las capturas de pantalla.

## 4. Publicar la API con Cloudflare Tunnel

### Prueba temporal con Quick Tunnel

En una segunda ventana de PowerShell ejecuta:

```powershell
cloudflared tunnel --url http://127.0.0.1:5000
```

Si `cloudflared` no está en el PATH, ejecuta el archivo usando su ruta, por ejemplo `C:\Cloudflare\cloudflared.exe tunnel --url http://127.0.0.1:5000`.

La consola mostrará un hostname HTTPS como `https://nombre-aleatorio.trycloudflare.com`. Mantén esa ventana abierta y comprueba `https://nombre-aleatorio.trycloudflare.com/health`.

Un Quick Tunnel es temporal: al detenerlo o reiniciarlo, puede cambiar el hostname. Si cambia, actualiza el secreto `TTN_API_URL` en Streamlit Cloud.

### URL estable con dominio propio

Para evitar un hostname aleatorio, usa un dominio configurado en Cloudflare y crea un túnel nombrado desde **Cloudflare Dashboard → Networking → Tunnels**. Instala el conector de Windows siguiendo el comando del panel, añade una ruta **Published application** como `api.tudominio.com` hacia `http://localhost:5000` y mantén `cloudflared` como servicio de Windows. Flask también debe iniciar automáticamente o permanecer en ejecución. Consulta la [guía oficial de Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/get-started/create-remote-tunnel/) y [cómo instalarlo como servicio en Windows](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/local-management/as-a-service/windows/).

## 5. Configurar `TTN_API_URL` en Streamlit Community Cloud

1. Entra a `share.streamlit.io` con la cuenta de GitHub que tiene acceso al repositorio.
2. Selecciona **Create app** y elige el repositorio, la rama `main` y el archivo `app_streamlit.py`.
3. En **Advanced settings**, selecciona Python 3.11 para aproximarlo al entorno `.venv311` del proyecto.
4. En **Secrets**, agrega el hostname público de Cloudflare, sin `/health` ni `/api`:

   ```toml
   TTN_API_URL = "https://nombre-aleatorio.trycloudflare.com"
   ```

   Para el túnel estable, usa `https://api.tudominio.com`.

5. Selecciona **Deploy** y espera a que Streamlit instale `requirements.txt`. La URL pública de la interfaz tendrá la forma `https://nombre-de-app.streamlit.app`.

La URL `streamlit.app` es la que compartirás con quienes usarán el chatbot. La URL de Cloudflare solo funciona como dirección de conexión de la API.

## 6. Verificar y mantener el servicio

1. Confirma que Flask siga activo en la primera terminal y que Cloudflare Tunnel siga conectado en la segunda, o revisa el estado del servicio nombrado en el panel de Cloudflare.
2. Abre el hostname de Cloudflare seguido de `/health` y confirma la respuesta.
3. Abre la URL `streamlit.app`, inicia sesión y prueba una consulta de KPI y una consulta de folio.
4. Revisa los registros de la app en **Manage app → Logs** si Streamlit no se comunica con Flask.
5. Desactiva la suspensión automática de Windows mientras brindas acceso, o configura las opciones de energía para que el equipo no duerma. No cierres las terminales del API ni del Quick Tunnel durante la prueba.

## Seguridad y alcance

- La API queda accesible desde Internet a través del hostname de Cloudflare. Mantén las rutas protegidas por el inicio de sesión del proyecto y usa contraseñas fuertes.
- No agregues un desafío interactivo de Cloudflare Access delante de la API sin adaptar la autenticación del cliente: Streamlit necesita invocar las rutas automáticamente.
- No compartas la dirección temporal de la API por separado; comparte la URL de Streamlit.
- Esta configuración es híbrida, no completamente cloud: los datos, SQLite y el proceso Flask permanecen en la computadora local. Para operación continua sin una PC encendida, se necesita mover el backend y sus datos a un servidor cloud.

## Enlaces oficiales

- [Desplegar una app en Streamlit Community Cloud](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy)
- [Secretos de Streamlit Community Cloud](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management)
- [Quick Tunnels de Cloudflare](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)
