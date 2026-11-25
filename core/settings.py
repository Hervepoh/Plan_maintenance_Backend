from pathlib import Path
from datetime import timedelta
import os
from dotenv import load_dotenv
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / '.env')

AUTH_USER_MODEL = 'user.Utilisateur'


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ('1', 'true', 'yes', 'on')


def env_list(name, default=''):
    return [v.strip() for v in os.environ.get(name, default).split(',') if v.strip()]


def env_first(*names, default=None):
    """Retourne la première variable d'environnement définie parmi `names`."""
    for name in names:
        value = os.environ.get(name)
        if value not in (None, ''):
            return value
    return default


# ─────────────────────────────────────────────
# SÉCURITÉ
# ─────────────────────────────────────────────
# DEBUG est désactivé par défaut : il faut l'activer explicitement (DEBUG=1)
# dans le .env de développement. En production il doit rester à 0.
DEBUG = env_bool('DEBUG', False)

_DEV_SECRET_KEY = 'django-insecure-dev-only-change-me'
SECRET_KEY = os.environ.get('SECRET_KEY') or (_DEV_SECRET_KEY if DEBUG else None)
if not SECRET_KEY:
    raise ImproperlyConfigured(
        "SECRET_KEY doit être défini dans l'environnement lorsque DEBUG=0."
    )

ALLOWED_HOSTS = env_list('ALLOWED_HOSTS', 'localhost,127.0.0.1')

# APPLICATIONS
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    # Apps
    "corsheaders",
    'user.apps.UserConfig',
    'planning.apps.PlanningConfig',
    'pilotage.apps.PilotageConfig',
    'referentiel.apps.ReferentielConfig',
    'exploitation.apps.ExploitationConfig',
    'security.apps.SecurityConfig',

    # Third party
    'rest_framework',
    'rest_framework_simplejwt',
    'drf_spectacular',
    'rest_framework_simplejwt.token_blacklist',
]

# MIDDLEWARE
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',

    'corsheaders.middleware.CorsMiddleware',

    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

# CORS
CORS_ALLOWED_ORIGINS = env_list(
    'CORS_ALLOWED_ORIGINS',
    'http://localhost:3000,http://localhost:5173,http://localhost:5174'
)
CORS_ALLOW_CREDENTIALS = True

# URLS & TEMPLATES
ROOT_URLCONF = 'core.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'core.wsgi.application'

# ─────────────────────────────────────────────
# BASE DE DONNÉES
# ─────────────────────────────────────────────
# Les deux conventions de nommage sont acceptées : DJANGO_DATABASE_* (docker)
# et DB_* (fichier .env local).
_DB_ENGINE = env_first('DJANGO_DATABASE_ENGINE', 'DB_ENGINE', default='django.db.backends.mysql')

DATABASES = {
    'default': {
        'ENGINE': _DB_ENGINE,
        'NAME': env_first('DJANGO_DATABASE_NAME', 'DB_NAME', default='plan_maintenance_db'),
        'USER': env_first('DJANGO_DATABASE_USER', 'DB_USER', default='root'),
        'PASSWORD': env_first('DJANGO_DATABASE_PASSWORD', 'DB_PASSWORD', default='password'),
        'HOST': env_first('DJANGO_DATABASE_HOST', 'DB_HOST', default='127.0.0.1'),
        'PORT': env_first('DJANGO_DATABASE_PORT', 'DB_PORT', default='3306'),
    }
}
if 'mysql' in _DB_ENGINE:
    DATABASES['default']['OPTIONS'] = {
        'init_command': "SET sql_mode='STRICT_TRANS_TABLES'",
        'charset': 'utf8mb4',
    }

# LDAP
LDAP_SERVER = os.environ.get('LDAP_SERVER', '10.250.90.8')
LDAP_DOMAIN = os.environ.get('LDAP_DOMAIN', 'camlight.cm')
LDAP_PORT = int(os.environ.get('LDAP_PORT', 389))

# EMAIL
EMAIL_BACKEND = os.environ.get('DJANGO_EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend')
EMAIL_HOST = os.environ.get('DJANGO_EMAIL_HOST', '')
EMAIL_PORT = os.environ.get('DJANGO_EMAIL_PORT', '')
EMAIL_HOST_USER = os.environ.get('DJANGO_EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.environ.get('DJANGO_EMAIL_PASSWORD', '')

# Tests : hachage rapide (PBKDF2 rendrait la suite de tests 10x plus lente)
import sys  # noqa: E402
if len(sys.argv) > 1 and sys.argv[1] == 'test':
    PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']

# PASSWORD VALIDATION
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# ─────────────────────────────────────────────
# REST FRAMEWORK
# ─────────────────────────────────────────────
REST_FRAMEWORK = {
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    # Pagination opt-in : la réponse n'est paginée que si le client envoie
    # ?page_size=N. Sans ce paramètre, les listes restent des tableaux
    # (compatibilité avec les écrans existants).
    'DEFAULT_PAGINATION_CLASS': 'core.pagination.OptionalPageNumberPagination',
    'DEFAULT_THROTTLE_CLASSES': [
        'rest_framework.throttling.ScopedRateThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        # Limite les tentatives de connexion (anti brute-force) : par IP.
        'login': os.environ.get('LOGIN_THROTTLE_RATE', '10/min'),
    },
}

SPECTACULAR_SETTINGS = {
    'TITLE': 'Plan Maintenance Backend API',
    'DESCRIPTION': 'Documentation Swagger / OpenAPI pour l\'API du projet Plan Maintenance.',
    'VERSION': '1.0.0',
    'SERVE_INCLUDE_SCHEMA': False,
    'SWAGGER_UI_SETTINGS': {
        'deepLinking': True,
    },
    'SECURITY': [
        {'BearerAuth': []},
    ],
    'COMPONENT_SPLIT_REQUEST': True,
    'SCHEMA_PATH_PREFIX': r'/.*',
    'SECURITY_SCHEMES': {
        'BearerAuth': {
            'type': 'http',
            'scheme': 'bearer',
            'bearerFormat': 'JWT',
        },
    },
}

# JWT
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=int(os.environ.get('JWT_ACCESS_MINUTES', 60))),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=1),
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
    "AUTH_TOKEN_CLASSES": ("rest_framework_simplejwt.tokens.AccessToken",),
    "TOKEN_TYPE_CLAIM": "token_type",
    "AUTH_HEADER_TYPES": ("Bearer",),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "SIGNING_KEY": SECRET_KEY,
    "ALGORITHM": "HS256"
}

# ─────────────────────────────────────────────
# INTERNATIONALISATION
# ─────────────────────────────────────────────
# Fuseau du Cameroun (UTC+1) : les heures saisies dans l'application sont
# des heures locales. Les dates restent stockées en UTC en base (USE_TZ).
LANGUAGE_CODE = 'fr-fr'
TIME_ZONE = os.environ.get('TIME_ZONE', 'Africa/Douala')
USE_I18N = True
USE_TZ = True

# STATIC & MEDIA
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / "static"] if (BASE_DIR / "static").exists() else []
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# ─────────────────────────────────────────────
# RÈGLES MÉTIER CONFIGURABLES
# ─────────────────────────────────────────────
# Format de la référence des DDR / NAPT. Jetons disponibles :
#   {annee} (2026), {mois} (06), {seq} (numéro séquentiel du mois)
# À ajuster selon le mémo en vigueur sans toucher au code.
DDR_REFERENCE_FORMAT = os.environ.get('DDR_REFERENCE_FORMAT', 'DDR-{annee}{mois}-{seq:04d}')
NAPT_REFERENCE_FORMAT = os.environ.get('NAPT_REFERENCE_FORMAT', 'NAPT-{annee}{mois}-{seq:04d}')

# ─────────────────────────────────────────────
# DURCISSEMENT HTTP (actif hors DEBUG)
# ─────────────────────────────────────────────
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
SECURE_REFERRER_POLICY = 'same-origin'
if not DEBUG:
    # HTTPS n'est pas encore en place sur le serveur de recette : on
    # n'active ces options que si USE_HTTPS=1.
    if env_bool('USE_HTTPS', False):
        SECURE_SSL_REDIRECT = True
        SESSION_COOKIE_SECURE = True
        CSRF_COOKIE_SECURE = True
        SECURE_HSTS_SECONDS = int(os.environ.get('SECURE_HSTS_SECONDS', 31536000))
        SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# ─────────────────────────────────────────────
# JOURNALISATION
# ─────────────────────────────────────────────
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'simple': {'format': '%(asctime)s %(levelname)s %(name)s : %(message)s'},
    },
    'handlers': {
        'console': {'class': 'logging.StreamHandler', 'formatter': 'simple'},
    },
    'root': {'handlers': ['console'], 'level': os.environ.get('LOG_LEVEL', 'INFO')},
    'loggers': {
        'django.db.backends': {'level': 'WARNING'},
    },
}
