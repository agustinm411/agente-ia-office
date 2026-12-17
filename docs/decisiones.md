# Decisiones tomadas

El documento de concepto (v0.2) dejaba estos puntos abiertos. Los resolví así, y todos se pueden cambiar.

## Producto

| Tema | Decisión | Dónde se cambia |
|---|---|---|
| Nombre | «OfiAgente» (confirmado) | `core/ofiagente_core/__init__.py` (`PRODUCT_NAME`) y textos |
| Dominio | Nunca en el código. Ejemplo: `https://oficina.example.com` | `.env` y `--server-url` al construir |
| Inicio de sesión | Correo y contraseña. TOTP opcional para usuarios y obligatorio para administradores | — |
| Alta de usuarios | Se elige en el panel: solo por invitación (valor inicial), registro abierto o registro con aprobación del administrador. Quienes se registran sin invitación reciben el plan elegido en el panel (o ninguno) | Panel → Configuración → Alta de usuarios |
| Versión mínima de LibreOffice | 24.2 | `extension/description.xml` y dependencias de los paquetes |
| Modelo | `claude-sonnet-5-5`, el que nombra el documento. Effort `medium`, pensamiento adaptativo y respaldo automático en el servidor ante rechazos | Panel → Configuración, o `OFIAGENTE_MODEL` |
| Correo saliente | SMTP genérico por usuario (contraseña cifrada), con ayudas para Gmail y Outlook. Solo para enviar documentos | Mi cuenta → Correo |

## Planes

No hay planes predefinidos. El administrador los crea desde el panel (Planes) con su precio en CLP, su cuota mensual y las aplicaciones habilitadas.

El administrador inicial se crea sin plan. Para usar el chat, debe crear un plan y asignárselo en Usuarios. Mientras un usuario no tenga plan, el chat le avisa que falta asignarle uno.

## Alta de usuarios

- **Solo por invitación:** el administrador invita desde Usuarios.
- **Registro abierto:** la página de inicio de sesión muestra «Crear una cuenta». La cuenta queda activa cuando la persona confirma su correo.
- **Con aprobación:** después de confirmar el correo, la cuenta queda «Pendiente de aprobación» y no puede entrar. Se avisa por correo a los administradores; en Usuarios aparece «Solicitudes de cuenta por aprobar» con Aprobar y Rechazar. Al aprobar se avisa por correo a la persona.
- **Confirmación de correo** (en ambos modos de registro):
  - se envía un enlace firmado que vale 48 horas; la página `/verificar` permite pedir otro;
  - mientras no se confirme, la cuenta aparece como «Correo sin confirmar» y no puede entrar;
  - si alguien vuelve a registrarse con un correo aún sin confirmar, el registro nuevo reemplaza al anterior e invalida sus enlaces, para que nadie pueda «ocupar» un correo ajeno;
  - usa el correo del sistema (`OFIAGENTE_SMTP_*` en `.env`). Sin SMTP configurado, el registro sin invitación se rechaza y el panel muestra un aviso.
- Se limitan los registros y los reenvíos a 8 por IP cada 15 minutos.

## Cuotas, pagos y seguridad

- **Cuotas:**
  - una petición es un mensaje del usuario, sin importar cuántas acciones genere;
  - alerta al 80 % y bloqueo al 100 %;
  - los ajustes manuales suman o restan peticiones del mes.
- **Gasto real:** se calcula por tokens con precios configurables. Si se supera el límite global en USD del mes, se bloquean las peticiones nuevas.
- **Tope de gasto y valor del dólar:** se configuran en Panel → Configuración («Límite total de gasto mensual (USD)» y «Tipo de cambio USD a CLP»). Al instalar valen 50 USD y 950 CLP solo como punto de partida.
- **Pagos:**
  - Mercado Pago con suscripción (preapproval) y firma HMAC verificada;
  - pagos manuales que valida el administrador, con comprobante adjunto.
- **Estados de la suscripción:**
  - aviso 5 días antes del vencimiento;
  - 3 días de gracia;
  - después, suspensión.
- **Confirmaciones:** antes de enviar, borrar o sobrescribir. En la extensión es un cuadro Sí/No con «No» por defecto; en la web, un diálogo con el foco en «Rechazar». Los tipos se configuran en el panel.
- **Contraseñas:**
  - hash con argon2;
  - inicio de sesión con límite de intentos;
  - cookies `HttpOnly` con protección CSRF.
- **Equipos:** se vinculan con un código de 8 caracteres que se aprueba en la web (`/vincular`). En el servidor solo se guarda el hash del token. Cada equipo se puede revocar.

## Arquitectura

- **Lenguaje:** Python en todo. El núcleo solo usa la biblioteca estándar y sirve para Python 3.8 o superior, porque corre con el Python que trae LibreOffice en cada sistema.
- **Quién ejecuta las acciones:**
  - con el documento abierto, la extensión, sobre el documento real (se deshace con Ctrl+Z);
  - desde el chat web, el agente local, en un LibreOffice sin interfaz con perfil propio.
- **Carpetas autorizadas:** cada persona elige en su propio equipo las carpetas que el agente puede usar: en LibreOffice, menú Asistente IA, «Carpetas autorizadas…» (agregar con selector de carpetas, quitar con confirmación), o con `ofiagente-agente carpetas [agregar|quitar RUTA]`. Se guardan en `roots` de `config.json`. Si nunca se configuró, se usa Documentos; una lista vacía significa ningún acceso. Con varias carpetas, el agente ve rutas completas. El servidor y el panel web no ven ni cambian estas carpetas.
- **Comunicación:** el agente no abre puertos. Pregunta al servidor por HTTPS con espera larga de 25 s.
- **Servidor:** FastAPI y SQLAlchemy 2, con PostgreSQL en Docker (SQLite para desarrollo).
- **Interfaz de la extensión:** ventana no modal más un panel lateral con los mismos controles. En el panel, los botones de abajo se apilan en una columna si el espacio es estrecho.
- **Atajos:** Ctrl/Cmd+Alt/Opción+Mayús + A, S, L, X, E, N, M, H. Son combinaciones que LibreOffice 24.2 no usa. Las letras C, G, K, P y V ya estaban ocupadas. Revisión de choques: ninguno con LibreOffice 24.2 (Writer, Calc, Impress, Draw ni Base), NVDA (guía de usuario oficial), Orca (código fuente: solo usa Ctrl+Alt+Mayús+Q) ni VoiceOver (sus órdenes llevan siempre Control+Opción; aquí en macOS es Cmd+Opción+Mayús). JAWS solo usa Ctrl+Alt+Mayús con flechas, según listas publicadas. Riesgo conocido: en Windows, Ctrl+Alt equivale a AltGr y en algunas distribuciones de teclado (por ejemplo, EE. UU. internacional) AltGr+Mayús+letra escribe un carácter.
- **Cambiar atajos:** cada persona los cambia en el menú Asistente IA, «Cambiar atajos de teclado…» (se guardan en su perfil de LibreOffice). El diálogo rechaza combinaciones que ya use LibreOffice o el propio asistente y tiene «Restablecer los de fábrica». Los comandos del asistente no aparecen en Herramientas > Personalizar > Teclado, por eso existe este diálogo.

## Microsoft Office (Microsoft 365 y Office 2024)

- **Tipo de complemento:** complemento web de Office (Office.js) con manifiesto XML de panel. Funciona en Word, Excel y PowerPoint de escritorio en Windows y Mac, tanto Microsoft 365 como Office 2024. Se descartaron COM/VSTO porque solo sirven en Windows.
- **Autenticación sin cambios:** el panel usa la misma vinculación por código y el mismo token de equipo que la extensión de LibreOffice (tipo `extension`). En la web el equipo aparece como «Complemento de Office». El token se guarda en el almacenamiento local del panel.
- **Herramientas:** las mismas acciones del catálogo (`writer_*` en Word, `calc_*` en Excel, `impress_*` en PowerPoint), implementadas con Office.js en `server/app/static/office/acciones.js`. El permiso es el de la app equivalente del plan: Writer habilita Word, Calc habilita Excel e Impress habilita PowerPoint. Se envían al modelo sin el parámetro `doc` (siempre el documento activo).
- **Qué no está en Office:** abrir, crear o guardar archivos, PDF, plantillas, tablas dinámicas, Base, adjuntos de correo y notas del orador. Si el modelo las pidiera, el servidor las rechaza.
- **Estilos de Word:** los nombres en inglés ('Heading 1', 'Title', 'Normal'…) se aplican como estilos integrados, así funcionan en Word en cualquier idioma.
- **Instalación sin administrador:** el agente escribe el manifiesto en la carpeta de configuración y lo registra al iniciar (Windows: `HKCU\Software\Microsoft\Office\16.0\Wef\Developer`; macOS: carpeta `wef` de cada app), con la dirección de servidor configurada. Es el mismo mecanismo que usa la herramienta oficial de Microsoft. El MSI quita el registro al desinstalar.
- **Atajos:** Office no deja a un complemento de panel crear atajos globales en las tres apps sin un tiempo de ejecución compartido, que Office 2024 no garantiza. Por eso el panel se abre desde la pestaña Inicio (con KeyTips de Alt) y los atajos Ctrl+Alt+Mayús + letra funcionan dentro del panel. F6 lleva del documento al panel.
- **Seguridad del panel:** carga Office.js desde la CDN de Microsoft, con una CSP propia para `/office/` que solo permite ese origen. Puede mostrarse dentro de Office en la web (frame-ancestors de Microsoft); el resto del sitio sigue sin poder mostrarse en marcos.

## Instalación y actualización

| Sistema | Instalador | Arranque del agente | Actualización del agente |
|---|---|---|---|
| Windows | MSI por usuario (no pide administrador) | Clave `Run` del usuario. Accesos en el menú Inicio: iniciar, vincular y estado | Automática y silenciosa (msiexec) |
| macOS | pkg (se construye en un Mac) | LaunchAgent | Se abre el instalador |
| Linux | deb y rpm | Autoarranque de la sesión gráfica (`/etc/xdg/autostart`). En el menú: «Vincular OfiAgente» | Por el gestor de paquetes (queda un aviso en el registro) |

En los tres sistemas:
- **Extensión:** el agente la instala por usuario la primera vez y la actualiza sola (`unopkg add --force`), con verificación SHA-256.
- **Vinculación:** si no hay token, el agente abre el navegador en `/vincular` con el código ya escrito.

## Pendiente o sin probar

- **macOS:** el instalador `.pkg` y el lanzador no se pudieron probar porque no hay un Mac disponible.
- **Windows:** el MSI se construyó con wixl, pero no se instaló en un Windows real.
- **Lectores de pantalla:** falta probar con NVDA, JAWS, Orca y VoiceOver. La interfaz usa controles nativos de LibreOffice con etiquetas, así que debería leerse bien, pero hay que verificarlo.
- **Microsoft Office:** el complemento no se probó en Word, Excel ni PowerPoint reales; aquí no hay Windows ni Mac. Se probó con dobles de Office.js (Node.js) y el panel en Chromium, con vinculación, una petición completa y los atajos. El manifiesto no pasó por el validador de Microsoft (`npx office-addin-manifest validate`), que necesita conexión a sus servicios. Tampoco se probó con NVDA, JAWS ni VoiceOver.
- **Docker:** la imagen no se construyó porque no había Docker disponible. El servidor sí se probó con el mismo comando de arranque y con PostgreSQL 16.
- **Firma de código:** los instaladores no están firmados. Windows SmartScreen y Gatekeeper de macOS mostrarán avisos.
