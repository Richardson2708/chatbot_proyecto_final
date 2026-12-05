ASISTENTE DE KPIs NOC
Guía de ejecución local en Windows con PowerShell

La instalación se realiza una vez. Para volver a abrir la aplicación, ve al
paso 5. Puedes probar el chat con el CSV antes de configurar ResNet50 y OCR.

1. EXTRAER EL PROYECTO Y ABRIR POWERSHELL

   Extrae ttn-web-graficas.zip. En el Explorador, abre la carpeta interior ttn-web,
   donde están api.py, app_streamlit.py, preparar_datos.py y requirements.txt.
   Escribe powershell en la barra de direcciones del Explorador y pulsa Enter.

   Comprueba que estás en la carpeta correcta:

       Get-Location
       Get-ChildItem -Name api.py, app_streamlit.py, preparar_datos.py, requirements.txt

   Abre las demás terminales de la misma forma o usa Set-Location -LiteralPath
   seguido de la ruta completa de ttn-web entre comillas.

2. CREAR EL ENTORNO E INSTALAR DEPENDENCIAS

   Comprueba que tienes Python 3.11:

       py -3.11 --version

   Si falta, instala Python para Windows desde el sitio oficial. Si usas
   Python Install Manager, ejecuta py install 3.11 y vuelve a verificar.
   Si py no está disponible pero python --version muestra 3.11, usa
   python -m venv .venv311 en el primer comando del bloque siguiente.

       py -3.11 -m venv .venv311
       .\.venv311\Scripts\python.exe -m pip install -r requirements.txt
       .\.venv311\Scripts\python.exe -c "import flask, streamlit, requests; print('Dependencias web listas')"

   Si ya tienes una carpeta .venv de un intento anterior, puedes conservarla.
   Usa .venv311 para todos los pasos de esta guía. Comprueba que los paquetes
   del entorno nuevo sean compatibles y que Python pueda cargar PyTorch:

       .\.venv311\Scripts\python.exe -m pip check
       .\.venv311\Scripts\python.exe -c "import torch, torchvision, pandas; print('PyTorch:', torch.__version__); print('Importaciones correctas')"

   Espera que pip check indique que no hay dependencias rotas y que la segunda
   prueba imprima «Importaciones correctas». Si alguna prueba falla, revisa
   el paso 7 antes de intentar entrenar.

   Usa el ejecutable del entorno como en los ejemplos. Así puedes trabajar
   sin ejecutar Activate.ps1 ni cambiar la política de PowerShell.

   Documentación de Python para Windows
   https://docs.python.org/3/using/windows.html

3. PREPARAR EL CSV Y LA BITÁCORA

   Extrae el ZIP original «Ejecución con Google Colab.zip» con el Explorador.
   Dentro está documentos.zip. Copia ese archivo, todavía comprimido, a la
   carpeta ttn-web junto a preparar_datos.py.

       Test-Path -LiteralPath .\documentos.zip
       .\.venv311\Scripts\python.exe preparar_datos.py .\documentos.zip
       Get-ChildItem .\datos -Recurse -Filter Calculo_KPIs.csv
       Get-ChildItem .\datos\bitacora_extraida -Recurse -Filter '*261104-006*'

   El primer comando debe devolver True. Al terminar debe aparecer una copia
   de Calculo_KPIs.csv y una captura cuyo nombre incluya 261104-006. También
   se extrae frases_intenciones.csv para entrenar el SVM al iniciar Flask.
   Si quieres probar primero las consultas al CSV, pasa al paso 5.

4. HABILITAR EL ANÁLISIS VISUAL

   A. Obtener resnet50_ttn.pth

      Si entrenaste ResNet50 en Colab, ejecuta esto en una celda después de
      completar el entrenamiento:

          from google.colab import files
          files.download("resnet50_ttn.pth")

      Coloca el archivo descargado en ttn-web, junto a api.py. Si el navegador
      le añadió un sufijo como (1), renómbralo a resnet50_ttn.pth.

      Si prefieres entrenarlo localmente, confirma primero que la prueba de
      importación del paso 2 funcionó. Desde ttn-web, ejecuta este comando.
      Usa el dataset del ZIP y puede descargar los pesos iniciales.

          .\.venv311\Scripts\python.exe preparar_datos.py .\documentos.zip --entrenar

      Comprueba el archivo y la carga del modelo antes de iniciar Flask:

          Test-Path -LiteralPath .\resnet50_ttn.pth
          .\.venv311\Scripts\python.exe -c "from bot_kpis import _cargar_modelo_ttn; _, _, clases, dispositivo = _cargar_modelo_ttn(); print(clases, dispositivo)"

      La salida debe incluir las dos clases y el dispositivo cpu o cuda.
      Usa el checkpoint de tu entrenamiento o de una fuente de confianza.

   B. Instalar y comprobar Tesseract OCR

      Usa el instalador para Windows enlazado en la documentación de
      Tesseract. Instala los datos de idioma inglés y español. Si tu
      instalación ya existe y falta un idioma, la documentación indica
      cómo colocar el archivo .traineddata en el directorio tessdata.
      https://tesseract-ocr.github.io/tessdoc/Installation.html

      En la terminal donde iniciarás Flask, ejecuta:

          Get-Command tesseract
          tesseract --version
          tesseract --list-langs

      La lista debe incluir eng y spa. Si PowerShell no encuentra Tesseract
      y se instaló en la ruta habitual, agrégalo al PATH de esa terminal:

          $env:Path = "C:\Program Files\Tesseract-OCR;$env:Path"
          tesseract --list-langs

      Si lo instalaste en otra ruta, usa la carpeta que contiene
      tesseract.exe. Ejecuta Flask en esa misma terminal.

5. INICIAR FLASK Y STREAMLIT

   Antes de tu primer arranque, crea el administrador desde ttn-web:

       .\.venv311\Scripts\python.exe .\api.py --crear-admin admin

   Escribe una contraseña de al menos 12 caracteres cuando se solicite,
   repítela y proporciona el correo del administrador. PowerShell puede
   ocultar la contraseña. Este comando se ejecuta una vez por base de
   usuarios. Consulta el paso 8 si necesitas recuperar una cuenta existente.

   Para que Flask envíe alertas de errores de sistema, configura en la
   Terminal 1 las variables SMTP de tu proveedor antes de iniciar Flask:

       $env:TTN_SMTP_HOST = "servidor-smtp"
       $env:TTN_SMTP_PORT = "587"
       $env:TTN_SMTP_USERNAME = "cuenta-remitente"
       $env:TTN_SMTP_PASSWORD = "contraseña-o-clave-de-aplicación"
       $env:TTN_SMTP_FROM = "correo-remitente"

   Usa las credenciales de SMTP que proporciona tu institución o proveedor.
   El puerto 587 utiliza STARTTLS y el 465 utiliza SMTP sobre SSL. Estas
   variables deben estar definidas cada vez que se inicia Flask. Si una
   cuenta admin ya existía antes de esta versión, asígnale su correo desde
   Usuarios antes de esperar que reciba alertas.

   Terminal 1, desde ttn-web. Para habilitar el análisis visual, agrega
   Tesseract al PATH en esta misma ventana antes de iniciar Flask.
   Si lo instalaste en otra ubicación, sustituye la carpeta de la primera
   línea por la que contiene tesseract.exe.

       $env:Path = "C:\Program Files\Tesseract-OCR;$env:Path"
       tesseract --list-langs
       $env:TTN_MOSTRAR_CAPTURAS = "1"
       .\.venv311\Scripts\python.exe .\api.py

   La lista de idiomas debe incluir eng y spa. La variable
   TTN_MOSTRAR_CAPTURAS controla la miniatura. Usa "0" para ocultarla.
   Si solo quieres consultar el CSV, puedes iniciar Flask directamente
   con la última línea.

   Debe aparecer http://127.0.0.1:5000. Deja esta terminal abierta.
   Si Flask ya estaba en ejecución y aparece «El análisis visual no está
   disponible», detén Flask con Ctrl+C y vuelve a ejecutar el bloque.
   Repite la configuración del PATH cada vez que abras una ventana
   nueva para Flask. Puedes dejar Streamlit abierto mientras lo reinicias.

   Terminal 2, también desde ttn-web. Antes de iniciar Streamlit, verifica
   la API:

       Invoke-RestMethod -Uri 'http://127.0.0.1:5000/health'

   Espera csv=True. status=ok indica que todos los componentes básicos
   están disponibles. status=degradado indica que falta un componente
   auxiliar. bitacora indica si existe la carpeta extraída
   y checkpoint indica si existe el archivo de pesos. Ambos pueden ser
   False sin impedir consultas al CSV. Este endpoint comprueba presencia,
   mientras que el paso 4 verifica la carga del modelo y los idiomas.

   Inicia la interfaz en la terminal 2:

       .\.venv311\Scripts\python.exe -m streamlit run app_streamlit.py --server.address 127.0.0.1

   Abre http://127.0.0.1:8501 e inicia sesión con tu cuenta. Para cerrar la aplicación,
   pulsa Ctrl+C en cada terminal. Reinicia Flask si cambias los datos,
   el checkpoint o la opción de miniaturas.

6. PROBAR LA DEMOSTRACIÓN

   a. Escribe «Hola» para comprobar que el chat puede comunicarse con Flask.
   b. Escribe «Datos» para comprobar la cobertura de fechas del CSV.
   c. Escribe «¿Cuál es el TTN del folio 261104-006?». Ese folio coincide
      en el CSV y la bitácora. Debe aparecer el estado de SLA del CSV.
      Si OCR confirma el folio y obtiene los tiempos, también verás los
      minutos y el SLA calculado a partir de la captura. Si el análisis
      queda incompleto, verás el estado del CSV y un aviso.
   d. Escribe «TTT del folio 261104-006» o «TTC del folio 261104-006» para
      ver las fechas de inicio y fin, el tiempo calculado, el estado de SLA,
      la severidad y el límite aplicable cuando se encuentre disponible.
   e. Escribe «TTN del folio» y, cuando el bot pida el número, responde
      «261104-006» para validar el seguimiento en el mismo chat.

   Para probar el servicio directamente desde otra terminal:

       $credencial = Get-Credential -UserName 'admin' -Message 'Cuenta del chatbot'
       $entrada = @{
           nombre = $credencial.UserName
           clave = $credencial.GetNetworkCredential().Password
       } | ConvertTo-Json
       $sesionApi = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:5000/api/login' -ContentType 'application/json' -Body $entrada
       Remove-Variable entrada, credencial
       $cabeceras = @{ Authorization = "Bearer $($sesionApi.token)" }
       $cuerpo = @{
           message = 'TTN del folio 261104-006'
           session_id = [guid]::NewGuid().ToString()
       } | ConvertTo-Json
       $respuesta = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:5000/api/interact' -ContentType 'application/json' -Headers $cabeceras -Body $cuerpo
       $respuesta | Select-Object status, route, request_id, reply
       $respuesta.kpi
       $respuesta.visual | Select-Object mensaje, minutos, estado_sla, folio_verificado

   status=ok indica que el análisis visual se completó en la ruta
   ttn_individual. partial conserva el dato del CSV con un aviso visual.
   clarification indica que debes revisar o proporcionar el folio.
   Reutiliza el mismo session_id si pruebas un segundo turno por la API.

7. DIAGNOSTICAR PROBLEMAS

   • «No se pudo obtener una respuesta del servicio de KPIs».
     Comprueba que Flask sigue abierto y que /health responde. Ejecuta
     Flask y Streamlit desde la carpeta ttn-web. Si el puerto 5000 ya está
     en uso, identifica qué proceso lo ocupa con este comando y cierra
     desde su terminal una instancia anterior de Flask si corresponde.

         Get-NetTCPConnection -LocalPort 5000 -State Listen

   • «No encontré Calculo_KPIs.csv» al arrancar Flask.
     Comprueba Get-Location y repite el paso 3 desde ttn-web.

   • WinError 126 al importar torch o cargar torch_python.dll.
     En el entorno anterior se verificó que Python 3.11 tenía paquetes
     compilados para Python 3.14. Usa el entorno nuevo .venv311 del paso 2
     y su Python para instalar los paquetes, entrenar y arrancar la app.
     El comando siguiente debe mostrar Python 3.11 y una ruta dentro de
     .venv311. Si las pruebas del paso 2 siguen fallando en el entorno
     nuevo, conserva la salida completa para diagnosticar la causa.

         .\.venv311\Scripts\python.exe -c "import sys; print(sys.version); print(sys.executable)"

   • «El análisis visual no está disponible».
     Repite las comprobaciones del paso 4. Si cambiaste PATH, confirma
     tesseract --list-langs en la terminal de Flask. Si el modelo no carga,
     revisa el nombre del archivo y el error mostrado por la prueba de carga.

   • Hay estado del CSV, pero OCR no reconoce el folio o los tiempos.
     Comprueba que el folio sea visible y que la captura incluya las marcas
     de tiempo y el texto NOTIFICACION_CCT. El bot devuelve un resultado
     parcial cuando la evidencia es insuficiente. La miniatura requiere
     TTN_MOSTRAR_CAPTURAS=1 y coincidencia del folio en OCR.

   • El SLA de OCR difiere del CSV.
     Revisa la captura y las marcas de tiempo antes de decidir. La extracción
     de fechas aplica heurísticas que pueden fallar si hay varias marcas de
     tiempo. El puntaje CNN indica la salida del modelo y no es una
     probabilidad calibrada.

   • La consulta falla y aparece una referencia.
     Busca el request_id en la terminal de Flask para localizar el flujo,
     el estado HTTP y la duración de esa solicitud.

La configuración está pensada para uso local. Las capturas pueden contener
información operativa o personal. Antes de ofrecer acceso a otros usuarios,
protege el acceso al equipo y define autorización por folio. Los dos roles
comparten el mismo alcance de datos del chatbot en esta versión.

8. ROLES, MANTENIMIENTO Y MONITOREO

   Actualizar una instalación local existente

   Detén Flask y Streamlit con Ctrl+C. Extrae ttn-web-graficas.zip en una
   carpeta temporal. Copia los catorce archivos .py, requirements.txt y
   README.txt desde el ZIP a tu carpeta ttn-web actual. Copia también la
   carpeta static, la carpeta referencias y .streamlit\config.toml. Si tienes una configuración
   personalizada de Streamlit, conserva sus opciones y agrega
   enableStaticServing = true en la sección [server]. Así conservas
   .venv311, documentos.zip, datos y resnet50_ttn.pth. Si ya existe una
   carpeta instancia, consérvala también. En ttn-web, ejecuta:

       .\.venv311\Scripts\python.exe -m pip install -r .\requirements.txt

   Sigue el paso 5 para crear el administrador inicial e iniciar servicios.

   Administrar cuentas

   En el navegador, inicia sesión con el administrador inicial y selecciona
   Usuarios en la barra lateral. Puedes crear cuentas con rol usuario o
   admin, asociar o actualizar su correo, restablecer contraseñas y eliminar cuentas. El rol usuario ve
   el chatbot con las consultas de KPIs. El rol admin ve además Usuarios,
   Mantenimiento y Rendimiento, además de Errores y alertas y Auditoría. Flask verifica
   el rol para cada operación.

   Cada contraseña debe tener entre 12 y 128 caracteres y se guarda como
   hash scrypt con sal. Las sesiones duran ocho horas. Al restablecer
   una contraseña o borrar una cuenta, se cierran sus sesiones existentes.
   Si olvidaste la contraseña de tu administrador y tienes acceso local
   autorizado a la carpeta de la aplicación, ejecuta:

       .\.venv311\Scripts\python.exe .\api.py --restablecer-clave admin

   Sustituye admin si elegiste otro nombre. Escribe la contraseña cuando
   se solicite. Los usuarios, ajustes, sesiones y métricas se guardan en
   instancia\ttn.sqlite3. El ZIP se distribuye sin esa base y sin usuarios
   preconfigurados.

   Todas las cuentas admin nuevas requieren un correo válido. Las cuentas
   admin de bases anteriores aparecen en Usuarios y deben recibir un correo
   desde el formulario «Correo para alertas de sistema».

   Mantenimiento

   El panel muestra la presencia del CSV, la bitácora, el archivo del
   modelo y el ejecutable de Tesseract. También indica si el SVM se cargó.
   Activa mantenimiento antes de actualizar insumos. Las cuentas de usuario
   reciben un aviso y los administradores pueden seguir probando el chatbot.
   Para cambiar el CSV o el checkpoint, reinicia Flask después de actualizarlo.
   Cuando acabes las pruebas, selecciona Reabrir el chatbot.

   Rendimiento

   El panel resume la última hora, las últimas 24 horas o los últimos siete
   días. Guarda hasta 5 000 solicitudes autorizadas al chatbot, incluidas las
   respuestas parciales y las rechazadas por mantenimiento. Los registros
   guardan fecha, etapa, duración y estado de cada solicitud.

   La latencia de respuesta se mide en Flask hasta construir la respuesta.
   El panel incluye cantidad de muestras, promedio, percentil 95 y máximo.
   Las etapas se registran cuando se ejecutan. Una consulta agregada suele
   generar mediciones del SVM y del cálculo de KPIs. Para ver ResNet50 y OCR,
   consulta el folio 261104-006 con el análisis visual habilitado.

9. MONITOREO, INCIDENCIAS Y AUDITORÍA

   Inicia sesión como administrador. En la barra lateral, abre Rendimiento.
   Salud de la API ejecuta GET /health y muestra el estado, el código HTTP
   y el tiempo que tardó la comprobación desde Streamlit. Si Flask no
   responde, verás un aviso. Si falta un componente auxiliar, la API
   puede seguir atendiendo el CSV en estado degradado.

   Las gráficas de CPU y RAM muestran el equipo Windows que ejecuta Flask,
   con nuevas muestras cada 5 segundos y hasta 30 minutos de historial.
   Espera una primera muestra tras arrancar Flask. Reiniciar Flask limpia
   este historial. Las métricas de las consultas se conservan en SQLite.

   Consulta un KPI agregado para registrar SVM y cálculo de KPIs.
   Consulta «TTN 261104-006» para registrar búsqueda, ResNet50 y OCR.
   En Tiempos por etapa puedes comparar en una sola gráfica las etapas
   seleccionadas. Cada línea muestra hasta 200 consultas de esa etapa.
   En Módulos usados en las consultas recientes, las gráficas comparan
   cuántas veces se usó cada módulo y su tiempo promedio sobre las mismas
   30 consultas que aparecen en la tabla. Los módulos anidados pueden
   aparecer en la misma consulta y sus duraciones se superponen.

   Errores y alertas

   La sección Errores y alertas separa errores de sistema de errores de
   usuario o interacción. Entre los errores de sistema se registran la
   ausencia del CSV o de la bitácora, la falta del checkpoint o de Tesseract,
   y fallas del SVM, OCR o API. Los problemas de interacción incluyen una
   captura no asociada al folio o datos que no se pudieron leer en ella.
   Cada pestaña permite filtrar pendientes, exportar a CSV y documentar
   cómo se atendió el evento.

   Cuando se identifica un error de sistema, Flask envía un correo a las
   direcciones asociadas a las cuentas admin. Para que el envío funcione,
   configura las variables SMTP del paso 5. Los errores de usuario o de
   interacción quedan registrados para revisión, sin enviar correo.

   Ejemplo: si Flask no encuentra Tesseract, el registro indica que debes
   agregarlo al PATH en la terminal de Flask y reiniciar (paso 5).
   Si OCR no reconoce el folio o las marcas de tiempo, revisa la captura.
   Para ver la miniatura habilita TTN_MOSTRAR_CAPTURAS=1 antes del arranque
   y comprueba que OCR pueda verificar el folio.

   Auditoría

   Usa la vista Auditoría para alternar entre accesos de usuarios y
   cambios administrativos. Se registran los inicios aceptados y los
   rechazados por credenciales incorrectas, los cierres explícitos,
   las altas, bajas, restablecimientos, correos de cuenta y cambios de mantenimiento.
   También se registra quién marcó una incidencia como atendida.
   Cada vista puede descargarse como CSV. Se guardan fecha, acción,
   referencia, usuario y cuenta afectada cuando corresponde.

   Se conservan hasta 5 000 registros por categoría. La vista y el CSV
   incluyen hasta los 500 registros más recientes del filtro seleccionado.
   Los registros excluyen las credenciales de inicio de sesión, tokens e imágenes.
   Las incidencias guardan el texto de la consulta. La
   auditoría empieza con la instalación de esta versión. Conserva la
   carpeta instancia para mantener cuentas e historial en actualizaciones.

10. BIENVENIDA, FOLIOS Y TENDENCIAS

   Después de iniciar sesión, abre Chatbot. La bienvenida muestra el
   número de registros, el alcance NOC y las fechas que cubre el CSV.
   El gráfico y la tabla de inicio presentan TTT, TTC y TTN de las tres
   últimas semanas ISO completas, de lunes a domingo, con fechas de
   inicio y fin. Se usa la fecha actual de Ciudad de México. Si el CSV
   no cubre una semana, verás «Sin datos» para los KPIs sin folios evaluables.

   Ejemplos de consultas:

       261104-006
       TTN 261104-006
       TTT de la primera semana de noviembre
       TTC del 4 al 10 de noviembre
       TTN del 4 de noviembre de 2026
       TTC de noviembre de 2026
       TTT de la semana 45 de 2026

   El folio solo muestra TTT, TTC, TTN y el estado del folio. El TTN
   de ese resumen procede de la etiqueta del CSV. «TTN 261104-006»
   inicia además la validación de la captura. Si el chatbot había
   solicitado un folio para TTN, el número completa esa consulta.

   En rangos, se incluye el último día. Si omites el año, se usa el
   año actual. «Primera semana de noviembre» significa del 1 al 7 de
   noviembre. La segunda es del 8 al 14. Usa «semana 45 de 2026» para
   pedir una semana ISO específica de lunes a domingo. También puedes
   usar rangos como «del 04/11/2026 al 10/11/2026».

   Desglose en las gráficas de evolución:

       Un día                  Por hora
       Una semana              Por día
       Un mes                  Por semana de lunes a domingo
       Rango de 2 a 7 días     Por día
       Rango de más de 7 días  Por semana de lunes a domingo

   Los tramos respetan los límites de la consulta. Por ejemplo, el primer
   tramo de un mes puede ser una semana parcial. Los porcentajes se
   calculan sobre los folios evaluables de cada tramo con los mismos
   filtros de la respuesta. Los tramos sin datos aparecen sin porcentaje.
   Abre «Ver porcentajes y folios evaluables» para revisar el detalle.

   En Errores y alertas, la columna consulta muestra el texto que originó
   la incidencia, incluida la exportación a CSV. Solo los administradores
   pueden ver ese registro. Las incidencias registradas antes de esta
   versión mantienen la columna vacía. La migración se aplica al arrancar
   Flask y conserva las cuentas y los registros previos de instancia.

11. OBJETIVOS, DESCARGA DE FOLIOS Y RESOLUCIÓN DE INCIDENCIAS

   Objetivos de cumplimiento

   Las respuestas de TTT, TTC y TTN muestran el objetivo junto a cada
   severidad. Se usa 99 % para SF1 y SF2, y 98 % para SF3 y SF4 en los
   tres indicadores. La comparación usa el porcentaje sin redondear.
   El objetivo se indica también si no hay folios evaluables.

   Las gráficas de bienvenida y evolución muestran las referencias
   con líneas rojas punteadas. En consultas sin filtro de severidad
   aparecen las referencias de 99 % y 98 %. Si pides una severidad,
   se muestra solo la referencia aplicable. Ejemplo:

       TTC SF3 del 4 al 10 de noviembre de 2026

   Descargar folios evaluados

   Después de una consulta por período con folios evaluables, pulsa
   Descargar folios evaluados (CSV) debajo de la respuesta. El archivo
   contiene los folios incluidos en el cálculo con sus filtros y una
   fila por folio e indicador. CUMPLE_KPI indica Cumple o No cumple
   según la regla individual del KPI. Los registros sin evaluación
   quedan fuera de esta descarga.

   Resolver una incidencia

   En Errores y alertas, selecciona una incidencia pendiente. Escribe las
   acciones realizadas en el cuadro de texto, de 1 a 200 palabras, y pulsa
   Marcar como solucionada. Puedes ver la nota en la columna resolucion
   al desactivar Mostrar solo pendientes. La nota se incluye en el CSV
   de incidencias. El cambio se conserva en SQLite y queda registrado
   en la auditoría administrativa.

   Fondos de Streamlit

   El inicio de sesión usa static\NOC.jpg. Las vistas del chatbot y de
   administración usan static\Noc_dibujo.jpg. La presentación translúcida
   se aplica en la interfaz y conserva los JPG originales. Inicia
   Streamlit desde ttn-web para que lea .streamlit\config.toml, que
   habilita la entrega local de las dos imágenes.

12. EVALUACIÓN DE MODELOS Y DEL CHATBOT

   Inicia sesión como administrador y abre Evaluación en la barra lateral.
   Selecciona la evaluación y pulsa Ejecutar evaluación. El último informe
   de cada tipo se guarda en instancia\ttn.sqlite3. Puedes volver a verlo
   sin ejecutar los modelos. Las pruebas usan conversaciones nuevas y
   quedan fuera de las métricas de operación.

   SVM · partición de prueba
   Se separa el 25 % del corpus etiquetado con una división estratificada
   y semilla fija. Antes de dividir, se agrupan las frases idénticas tras
   el preprocesamiento y se excluyen las de etiqueta contradictoria.
   Se entrena un SVM de evaluación solo con el resto. El informe muestra
   Accuracy, Precision macro, Recall macro, F1 macro, métricas por clase
   y matriz de confusión. El SVM que atiende el chat sigue usando el
   entrenamiento completo al iniciar Flask.

   SVM y BETO · conjunto externo
   Descarga el JSON de ejemplo y reemplaza o amplía las frases con casos
   confirmados que no hayan participado en el entrenamiento. Cada objeto
   contiene frase e intencion. Se rechazan filas que coinciden con el
   preprocesamiento del corpus del SVM o que se repitan en el lote.
   Las frases de ejemplo sirven para verificar el formato. Para comparar
   modelos, incluye ejemplos variados de cada intención.

   BETO es opcional y se usa solo para comparar dentro de este panel.
   Requiere un BETO ajustado para las intenciones de este chatbot,
   guardado localmente con tokenizador, config.json, model.safetensors y
   un id2label que coincida con las etiquetas del SVM. En tu entorno:

       .\.venv311\Scripts\python.exe -m pip install transformers
       $env:TTN_BETO_DIR = "C:\ruta\beto-ajustado"

   Configura la variable antes de iniciar Flask. Con ambos modelos
   disponibles, se ejecutan sobre exactamente las mismas frases.
   Verifica que estas frases tampoco se hayan usado para entrenar BETO.
   El modelo base de BETO sin ajuste no se puede usar para esta comparación.
   La ruta de TTN visual se prueba en la evaluación del chatbot completo.

   ResNet50 · validación visual
   Usa el checkpoint activo y las clases de train y val del dataset_ttn.zip
   original. Elimina de val los archivos o folios repetidos en train y
   en la propia evaluación. Incluye la matriz de confusión y F1 por clase.
   El conjunto incluido es pequeño. Sus resultados describen esa muestra.

   OCR y cálculo de TTN
   Usa el archivo ocr.json de ejemplo o carga tu propio archivo con
   folio y minutos de referencia revisados manualmente. Usa null si
   puedes verificar el folio pero careces del tiempo esperado. Las
   capturas se buscan en la bitácora de la aplicación. El informe muestra
   el porcentaje de folios leídos, el error absoluto medio de los pares
   con tiempo esperado y calculado, y el número de capturas sin cálculo.

   Chatbot · consultas de referencia
   Puedes ejecutar los casos del CSV de ejemplo o cargar un JSON propio.
   En campos, anota todos los valores aplicables a la consulta. Por
   ejemplo, kpis, folio, severidad, inicio y fin_exclusivo. En esperado,
   anota el resultado validado, como estatus_folio, porcentajes,
   objetivos, total_csv, csv_consistente o folios_csv. La fecha final
   de una consulta inclusiva aparece como la medianoche del día siguiente
   en fin_exclusivo. El CSV se compara con los totales de la gráfica,
   y puedes comprobar folios concretos usando la clave KPI:FOLIO.
   Personaliza las referencias si cambiaste el CSV de ejemplo.

   El porcentaje de interpretación usa casos con campos anotados.
   La exactitud de extremo a extremo usa casos con resultado esperado.
   El primer turno cuenta respuestas correctas que se resuelven sin
   pedir aclaración. Una solicitud de aclaración esperada puede ser
   correcta y se reporta aparte como consulta pendiente de resolución.

   Rendimiento y confiabilidad
   En Rendimiento verás p50 y p95 para la respuesta API y cada etapa,
   además de la comparación entre consultas al CSV y consultas que
   iniciaron el análisis visual. La tasa de fallos técnicos incluye
   fallos de etapas aunque la API haya entregado una respuesta parcial.
   Su denominador utiliza consultas nuevas con diagnóstico disponible.
   La tasa visual parcial se calcula sobre consultas que llegaron a la
   búsqueda de captura, excluyendo solicitudes de aclaración previas.
   La aplicación conserva el historial de tiempos de versiones anteriores.

13. INTERACTUAR CON LAS GRÁFICAS

   Todas las gráficas usan Plotly y permiten pasar el puntero para consultar
   valores, acercar y descargar una imagen. En las gráficas de líneas, haz
   clic en una etiqueta de la leyenda superior para aislar esa serie; vuelve
   a hacer clic en ella para restablecer las demás líneas. Un doble clic
   oculta o muestra solo esa línea. Las gráficas del chatbot muestran los
   indicadores disponibles sin controles desplegables; las líneas de
   objetivo corresponden a los indicadores de la consulta. Si se solicita
   un solo indicador, se muestra una referencia única y el detalle de las
   metas por severidad aparece al pasar el puntero sobre ella.

   En Rendimiento, CPU y RAM se muestran siempre y pueden aislarse desde
   la leyenda. Las etapas y módulos disponibles se incluyen sin controles
   desplegables. Las matrices de confusión muestran todas las clases.

   Los gráficos no modifican el cálculo de KPIs, las métricas guardadas ni
   los CSV del chatbot.

14. OPCIONES DE DESPLIEGUE

   Para publicar la interfaz en Streamlit Cloud y conectar la API Flask
   local mediante Cloudflare Tunnel, sigue DESPLIEGUE_HIBRIDO.md. Para que
   todo funcione sin depender de una computadora encendida, consulta
   DESPLIEGUE_NUBE.md, que requiere una VM cloud para alojar la API.
