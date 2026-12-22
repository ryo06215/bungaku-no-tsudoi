"""
Django settings for config project.（ゆるり文庫）

授業教材と同じ流儀で、最小構成にしています。
"""

from pathlib import Path

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# 作品データ（CSVと本文テキスト）の置き場所
DATA_DIR = BASE_DIR / 'data'

# 注意：SECRET_KEY と DEBUG は試作品段階の設定のままにしています。
# 本番運用するときは、SECRET_KEY を推測できない値に変え、DEBUG = False にしてください。
SECRET_KEY = 'django-insecure-bungaku-no-tsudoi-dev-only-key'

DEBUG = True

# ローカル（自分のパソコン）と PythonAnywhere のドメインで動くようにしています。
# '.pythonanywhere.com' は「○○.pythonanywhere.com」の全部を許可する書き方です。
ALLOWED_HOSTS = ['127.0.0.1', 'localhost', '.pythonanywhere.com']

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'works',
]

MIDDLEWARE = [
    # 本文HTML（吾輩は約2.9MB）を圧縮して送り、スマホ回線でも速く開く
    'django.middleware.gzip.GZipMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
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

WSGI_APPLICATION = 'config.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

LANGUAGE_CODE = 'ja'

TIME_ZONE = 'Asia/Tokyo'

USE_I18N = True

USE_TZ = True

STATIC_URL = 'static/'

# collectstatic で集めた静的ファイル（管理画面のCSSなど）の置き場所。
# PythonAnywhere などサーバーに公開するときに必要です。
STATIC_ROOT = BASE_DIR / 'staticfiles'

# 手書き感想の画像（紙に書いて撮った文字の抜き取りPNG）の置き場所。
# 配信は config/urls.py の media パターンで行うので、PythonAnywhere の
# Webタブで静的ファイルの対応付けを追加しなくても表示できる。
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

# 手書きPNGは base64 で送られてくるため、既定の2.5MBでは少し足りない。
DATA_UPLOAD_MAX_MEMORY_SIZE = 4 * 1024 * 1024

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# ログイン・ログアウト後の行き先
LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'index'
LOGOUT_REDIRECT_URL = 'index'
