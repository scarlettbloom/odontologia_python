"""Configuración de Django para Odontología Dr. Wilson Montenegro.

Equivalente a application.yml / application-dev.yml del proyecto Spring Boot.
Todos los valores sensibles se leen de variables de entorno.
"""
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env(clave, defecto=None):
    return os.environ.get(clave, defecto)


SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-inseguro-cambiar-en-produccion")
DEBUG = env("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = env("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
CSRF_TRUSTED_ORIGINS = [o for o in env("CSRF_TRUSTED_ORIGINS", "").split(",") if o]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sites",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    "core",
    "accounts",
    "servicios",
    "citas",
    "inventario",
    "dashboard",
    "chatbot",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    # CSRF debe correr antes del override: solo busca el token del formulario
    # cuando el método sigue siendo POST. Si _method ya lo cambió a PUT/DELETE,
    # Django responde "CSRF token missing" aunque el formulario lo envíe.
    "django.middleware.csrf.CsrfViewMiddleware",
    "core.middleware.MethodOverrideMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "accounts.jwt.JWTBearerMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "core.middleware.SesionActivaPublicoMiddleware",
    "core.middleware.NoStoreCacheMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.contacto",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# ── Base de datos ───────────────────────────────────────────────────
db_engine = env("DB_ENGINE", "mysql").strip().lower()
if db_engine == "mysql":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.mysql",
            "NAME": env("DB_DATABASE", "drwilson_montenegro"),
            "USER": env("DB_USERNAME", "root"),
            "PASSWORD": env("DB_PASSWORD", ""),
            "HOST": env("DB_HOST", "127.0.0.1"),
            "PORT": env("DB_PORT", "3308"),
            "OPTIONS": {"charset": "utf8mb4"},
        }
    }
elif db_engine == "sqlite":
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}}
else:
    raise ImproperlyConfigured("DB_ENGINE debe ser 'mysql' o 'sqlite'.")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ── Usuarios y autenticación ────────────────────────────────────────
AUTH_USER_MODEL = "accounts.Usuario"
AUTHENTICATION_BACKENDS = [
    "accounts.backends.UsuarioBackend",  # acepta hashes BCrypt de Spring ($2a$...)
    "allauth.account.auth_backends.AuthenticationBackend",
]
LOGIN_URL = "/login"
LOGIN_REDIRECT_URL = "/post-login"
LOGOUT_REDIRECT_URL = "/login"
SESSION_COOKIE_AGE = 60 * 60 * 24  # 24 h, igual que la expiración del JWT
# Google OAuth vuelve al sitio desde un dominio externo mediante una navegación GET.
# Lax conserva la protección CSRF y permite que la cookie de sesión llegue al callback.
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = env("COOKIE_SECURE", "0") == "1"
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE

# Google OAuth2 (allauth). Las credenciales vienen del entorno, sin SocialApp en BD.
SITE_ID = 1
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*"]
ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
ACCOUNT_EMAIL_CONFIRMATION_ANONYMOUS_REDIRECT_URL = "/login?email_confirmed=1"
ACCOUNT_ADAPTER = "accounts.adapters.AccountAdapter"
PASSWORD_RESET_TIMEOUT = 60 * 60 * 24
SOCIALACCOUNT_LOGIN_ON_GET = True
SOCIALACCOUNT_EMAIL_AUTHENTICATION = True
SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = True
SOCIALACCOUNT_ADAPTER = "accounts.adapters.SocialAdapter"
SOCIALACCOUNT_PROVIDERS = {
    "google": {
        "APP": {
            "client_id": env("GOOGLE_CLIENT_ID", "dummy"),
            "secret": env("GOOGLE_CLIENT_SECRET", "dummy"),
            "key": "",
        },
        "SCOPE": ["profile", "email"],
        "AUTH_PARAMS": {"prompt": "select_account"},
    }
}

# JWT (solo para /api/auth/**)
JWT_SECRET = env("JWT_SECRET", "")
JWT_EXPIRACION_SEGUNDOS = 86400

# ── Internacionalización ────────────────────────────────────────────
LANGUAGE_CODE = "es"
TIME_ZONE = "America/Bogota"
# USE_TZ=False: Java guarda LocalDateTime sin zona; así se mantiene compatibilidad con datos existentes.
USE_TZ = False
USE_THOUSAND_SEPARATOR = True

# ── Archivos estáticos y subidas ────────────────────────────────────
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/uploads/"
MEDIA_ROOT = Path(env("UPLOADS_DIR", str(BASE_DIR / "uploads")))
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024

# ── Correo ──────────────────────────────────────────────────────────
MAIL_USERNAME = env("MAIL_USERNAME", "").strip()
GMAIL_API_CLIENT_ID = (
    env("GMAIL_API_CLIENT_ID", "").strip() or env("GOOGLE_CLIENT_ID", "").strip()
)
GMAIL_API_CLIENT_SECRET = (
    env("GMAIL_API_CLIENT_SECRET", "").strip() or env("GOOGLE_CLIENT_SECRET", "").strip()
)
GMAIL_API_REFRESH_TOKEN = env("GMAIL_API_REFRESH_TOKEN", "").strip()
DEFAULT_FROM_EMAIL = MAIL_USERNAME
EMAIL_BACKEND = env("EMAIL_BACKEND", "core.email_backends.GmailAPIEmailBackend")

# ── Reglas de negocio (app.horario.* y app.contacto.*) ──────────────
HORARIO_APERTURA = "08:00"
HORARIO_CIERRE = "19:00"
HORARIO_APERTURA_SABADO = "09:00"
HORARIO_CIERRE_SABADO = "15:00"
CONTACTO = {
    "telefono": "3185377946",
    "email": "wilsonmontenegroodontologia@gmail.com",
    "direccion": "Dg. 84 #79 - 36, Engativa, Bogota, Cundinamarca, Colombia",
}

# ── Asistente Claudio (IA) ──────────────────────────────────────────
# Sin API key funciona con NLU local (intenciones + herramientas).
# Con CLAUDIO_API_KEY usa un LLM compatible con OpenAI (opcional).
CLAUDIO_API_KEY = env("CLAUDIO_API_KEY", "")
CLAUDIO_API_BASE = env("CLAUDIO_API_BASE", "https://api.openai.com/v1")
CLAUDIO_MODEL = env("CLAUDIO_MODEL", "gpt-4o-mini")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
APPEND_SLASH = False
