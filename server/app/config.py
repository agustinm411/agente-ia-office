"""Configuración por variables de entorno.

Todos los valores tienen ejemplos genéricos; el dominio real se define solo en
el archivo ``.env`` del despliegue (nunca en el código).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def _bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "si", "sí", "on")


@dataclass
class Settings:
    # URL pública del servicio (ejemplo). Se usa en enlaces de correos y del agente.
    public_url: str = field(default_factory=lambda: _env("OFIAGENTE_PUBLIC_URL", "https://oficina.example.com"))
    database_url: str = field(default_factory=lambda: _env("OFIAGENTE_DATABASE_URL", "sqlite:///./data/ofiagente.db"))
    secret_key: str = field(default_factory=lambda: _env("OFIAGENTE_SECRET_KEY", ""))
    # Anthropic
    anthropic_api_key: str = field(default_factory=lambda: _env("ANTHROPIC_API_KEY", ""))
    default_model: str = field(default_factory=lambda: _env("OFIAGENTE_MODEL", "claude-sonnet-5-5"))
    # Cookies seguras (desactivar solo en desarrollo local sin HTTPS)
    secure_cookies: bool = field(default_factory=lambda: _bool("OFIAGENTE_SECURE_COOKIES", True))
    # Administrador inicial (se crea al arrancar si no existe ninguno)
    bootstrap_admin_email: str = field(default_factory=lambda: _env("OFIAGENTE_ADMIN_EMAIL", ""))
    bootstrap_admin_password: str = field(default_factory=lambda: _env("OFIAGENTE_ADMIN_PASSWORD", ""))
    # Correo del sistema (invitaciones y avisos de pago)
    smtp_host: str = field(default_factory=lambda: _env("OFIAGENTE_SMTP_HOST", ""))
    smtp_port: int = field(default_factory=lambda: int(_env("OFIAGENTE_SMTP_PORT", "587")))
    smtp_security: str = field(default_factory=lambda: _env("OFIAGENTE_SMTP_SECURITY", "starttls"))
    smtp_user: str = field(default_factory=lambda: _env("OFIAGENTE_SMTP_USER", ""))
    smtp_password: str = field(default_factory=lambda: _env("OFIAGENTE_SMTP_PASSWORD", ""))
    smtp_from: str = field(default_factory=lambda: _env("OFIAGENTE_SMTP_FROM", "OfiAgente <no-responder@example.com>"))
    # Mercado Pago
    mp_access_token: str = field(default_factory=lambda: _env("MERCADOPAGO_ACCESS_TOKEN", ""))
    mp_webhook_secret: str = field(default_factory=lambda: _env("MERCADOPAGO_WEBHOOK_SECRET", ""))
    mp_api_base: str = field(default_factory=lambda: _env("MERCADOPAGO_API_BASE", "https://api.mercadopago.com"))
    # Archivos de versiones (instaladores y extensión) para actualización automática
    releases_dir: str = field(default_factory=lambda: _env("OFIAGENTE_RELEASES_DIR", "./releases"))
    data_dir: str = field(default_factory=lambda: _env("OFIAGENTE_DATA_DIR", "./data"))
    # Tareas periódicas (vencimientos). Se desactivan en pruebas.
    scheduler: bool = field(default_factory=lambda: _bool("OFIAGENTE_SCHEDULER", True))

    def validate(self) -> None:
        if len(self.secret_key) < 32:
            raise RuntimeError(
                "OFIAGENTE_SECRET_KEY debe tener al menos 32 caracteres "
                "(genere uno con: python -c 'import secrets;print(secrets.token_urlsafe(48))')."
            )


settings = Settings()

# Valores por defecto de la configuración global editable desde el panel.
DEFAULT_GLOBAL_CONFIG = {
    "model": None,  # None = settings.default_model
    "effort": "medium",
    "monthly_spend_limit_usd": 50.0,
    "confirm_kinds": ["send", "delete", "overwrite"],
    "max_message_chars": 20000,
    "max_tool_iterations": 25,
    "max_tokens": 16000,
    # Precios en USD por millón de tokens (para calcular el costo real)
    "price_input": 2.0,
    "price_output": 10.0,
    "price_cache_read": 0.10,
    "price_cache_write": 2.50,
    "usd_to_clp": 950.0,
    "alert_ratio": 0.8,
    "grace_days": 3,
    "expiring_notice_days": 5,
    # Alta de usuarios: invite (solo por invitación), open (registro abierto)
    # o approval (registro con aprobación del administrador).
    "signup_mode": "invite",
    # Plan que reciben quienes se registran sin invitación (None = sin plan).
    "signup_plan_id": None,
}
