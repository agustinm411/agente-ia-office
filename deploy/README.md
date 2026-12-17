# Despliegue en el servidor (GCP + Nginx Proxy Manager)

## 1. Preparar

```bash
git clone <repositorio> ofiagente && cd ofiagente
```

```bash
cp .env.example .env && nano .env
```

Rellena en `.env`:
- `OFIAGENTE_PUBLIC_URL`: tu dominio real, solo aquí;
- `OFIAGENTE_SECRET_KEY`;
- `POSTGRES_PASSWORD`;
- `ANTHROPIC_API_KEY`;
- el administrador inicial;
- SMTP;
- Mercado Pago (opcional).

## 2. Construir los instaladores con tu dominio

```bash
python3 installers/build.py --server-url https://TU-DOMINIO --target deb,rpm,msi
```

El `.pkg` de macOS se construye en un Mac con el mismo comando y `--target pkg`. Después, copia el `.pkg` a `dist/` y vuelve a generar el manifiesto.

## 3. Levantar

```bash
docker network create proxy   # solo la primera vez, si NPM no usa ya esa red
```

```bash
docker compose up -d --build
```

```bash
docker compose logs -f servidor
```

El servidor solo escucha en `127.0.0.1:8000` y en la red `proxy`.

## 4. Nginx Proxy Manager

En NPM, abre **Proxy Hosts** y luego **Add Proxy Host**:

- **Domain Names**: tu dominio.
- **Scheme / Forward Hostname / Port**: `http` / `servidor` / `8000`. Si NPM no está en la red `proxy`, usa la IP del host y el puerto `8000`.
- Activa **Block Common Exploits** y **Websockets Support** (no hacen falta, pero no molestan).
- En **SSL**, pide un certificado Let's Encrypt y activa **Force SSL**, **HTTP/2** y **HSTS**.
- En **Advanced**, pega esto para que funcionen la espera larga del agente (25 s) y los adjuntos de 20 MB:

  ```nginx
  client_max_body_size 25m;
  proxy_read_timeout 360s;
  proxy_send_timeout 360s;
  ```

## 5. Primer ingreso

1. Entra en `https://TU-DOMINIO/login` con el administrador inicial.
2. Configura la verificación en dos pasos en **Mi cuenta**. Es obligatoria para usar `/admin`.
3. En `/admin`, revisa los planes, invita usuarios y ajusta la configuración global: modelo, límite de gasto y tipo de cambio.

## 6. Actualizar versiones

1. Sube la versión en `core/ofiagente_core/__init__.py`.
2. Reconstruye los instaladores (paso 2).
3. Reinicia: `docker compose restart servidor`.

Los agentes instalados actualizan la extensión solos. En Windows también actualizan el agente; en macOS abren el instalador, y en Linux dejan un aviso para usar el gestor de paquetes.

## Copias de seguridad

```bash
docker compose exec db pg_dump -U ofiagente ofiagente | gzip > respaldo-$(date +%F).sql.gz
```
