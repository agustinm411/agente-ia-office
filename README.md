# OfiAgente: asistente de IA para LibreOffice y Microsoft Office

OfiAgente es un asistente de IA autoalojado para Writer, Calc, Impress y Base, y para Word, Excel y PowerPoint de escritorio (Microsoft 365 y Office 2024). Pensado para personas ciegas (lector de pantalla y teclado) y videntes. Funciona en Windows, Linux y macOS (Microsoft Office: Windows y macOS).

| Pieza | Carpeta | Qué hace |
|---|---|---|
| Servidor | `server/` | API, chat web, panel de administración, cuotas, pagos y llamada al modelo de Claude |
| Núcleo | `core/` | Acciones sobre documentos vía UNO. Lo comparten la extensión y el agente |
| Extensión | `extension/` | Ventana y panel lateral de chat, menú «Asistente IA» y atajos |
| Complemento de Office | `server/app/static/office/`, `server/app/routes/office.py` | Panel accesible en Word, Excel y PowerPoint. El servidor lo publica en `/office/panel` y su manifiesto en `/office/manifest.xml` |
| Agente local | `agent/` | Trabaja con archivos cerrados y se usa desde el chat web, sin LibreOffice abierto |
| Instaladores | `installers/` | MSI (Windows), deb/rpm (Linux) y pkg (macOS). Instalan el agente y la extensión; en Windows y macOS el agente registra además el complemento de Office |
| Despliegue | `Dockerfile`, `docker-compose.yml`, `deploy/` | Servidor + PostgreSQL detrás de Nginx Proxy Manager |

Las decisiones que el documento de concepto dejaba abiertas están en [docs/decisiones.md](docs/decisiones.md).

> La dirección del servidor no está en el código: se usa `https://oficina.example.com` como ejemplo. La real va en `.env` (servidor) y en `--server-url` al construir los instaladores.

## Microsoft Office (Word, Excel y PowerPoint)

- **Instalación:** el mismo instalador. Al iniciarse, el agente registra el complemento solo para el usuario, sin administrador (Windows: registro `HKCU\Software\Microsoft\Office\16.0\Wef\Developer`; macOS: carpeta `wef` de cada app). A mano: `ofiagente-agente office`. Para toda una organización, el administrador de Microsoft 365 puede subir `https://oficina.example.com/office/manifest.xml` en Aplicaciones integradas.
- **Abrir:** pestaña Inicio, botón «Asistente IA» (Alt, la letra de Inicio y la del botón). F6 alterna entre el documento y el panel.
- **Vincular:** igual que la extensión de LibreOffice: botón «Vincular este equipo», código en el navegador.
- **Qué hace:** las acciones sobre el documento abierto (leer, escribir, formatos, tablas, celdas, ordenar, limpiar, gráficos, diapositivas) y enviar correo sin adjuntos. No abre ni guarda archivos del equipo.
- **Atajos:** dentro del panel, los mismos Ctrl+Alt+Mayús + A, S, L, X, E, N, M y H.

## Atajos de teclado

En LibreOffice funcionan en todas las aplicaciones. En macOS, Ctrl es Cmd y Alt es Opción.

| Atajo | Acción |
|---|---|
| Ctrl+Alt+Mayús+A | Abrir el asistente |
| Ctrl+Alt+Mayús+S | Preguntar sobre la selección |
| Ctrl+Alt+Mayús+L | Leer la última respuesta |
| Ctrl+Alt+Mayús+X | Cancelar la petición |
| Ctrl+Alt+Mayús+E | Estado y peticiones restantes |
| Ctrl+Alt+Mayús+N | Nueva conversación |
| Ctrl+Alt+Mayús+M | Modo lector de pantalla |
| Ctrl+Alt+Mayús+H | Ayuda de atajos |

Cada persona los cambia en el menú Asistente IA, «Cambiar atajos de teclado». El diálogo avisa si LibreOffice ya usa la combinación.

En la ventana del asistente:
- Enter envía y Escape cierra.
- Alt+letra subrayada activa el control.
- Ctrl+Z deshace cada acción del asistente en un solo paso.

En el chat web:
- Alt+Mayús + M (mensaje), L (leer respuesta), N (nueva), C (conversaciones), X o Escape (cancelar), E (estado), H (ayuda).

La página `/ayuda` del servidor tiene la lista completa.

## Desarrollo rápido

```bash
python3 -m venv .venv && .venv/bin/pip install -r server/requirements.txt pytest
```

```bash
cp .env.example .env   # edita los valores
```

```bash
cd server && set -a && . ../.env && set +a && OFIAGENTE_SECURE_COOKIES=false ../.venv/bin/uvicorn app.main:app --reload
```

### Pruebas

Servidor (23 pruebas; una usa un LibreOffice real sin interfaz si `python3-uno` está instalado y otra ejecuta las pruebas de Office.js con Node.js):

```bash
.venv/bin/python -m pytest server/tests
```

Para probar contra PostgreSQL, define `OFIAGENTE_TEST_DATABASE_URL=postgresql+psycopg://usuario:clave@host/base`.

Núcleo contra LibreOffice real (necesita `python3-uno` y `libreoffice-base`):

```bash
python3 -m pytest core/tests
```

### Construir extensión e instaladores

```bash
python3 extension/build.py --server-url https://oficina.example.com
```

```bash
python3 installers/build.py --server-url https://oficina.example.com --target all
```

Esto genera en `dist/`:
- `ofiagente-<v>.oxt`;
- `OfiAgente-<v>.msi` (necesita `wixl` del paquete msitools, o WiX 3 en Windows);
- `.deb` y `.rpm` (necesitan [nfpm](https://nfpm.goreleaser.com));
- `.pkg` (solo si se construye en macOS);
- `manifest.json` para la actualización automática.

El servidor publica `dist/` en `/descargas/`, y el agente lo consulta cada 6 horas.
