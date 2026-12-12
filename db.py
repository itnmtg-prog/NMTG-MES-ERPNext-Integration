"""
Database connection helper for Demo 2.
All route blueprints import get_connection() from this module.
"""

import os

import mysql.connector

# JMS_ENV_BOOTSTRAP
# Load .env relative to THIS file so the module works standalone
# (scripts/, deploy/, tests) and not only when app.py loaded it first.
# setdefault means real environment variables always win over the file.
_env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
if os.path.exists(_env_path):
    with open(_env_path, encoding="utf-8-sig") as _f:
        for _line in _f:
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _k, _, _v = _line.partition("=")
                os.environ.setdefault(_k.strip(), _v.strip())

if "DB_PASSWORD" not in os.environ:
    raise RuntimeError(
        "DB_PASSWORD is not set. Copy .env.example to .env and fill it in, "
        "or set DB_PASSWORD in the environment."
    )

DB_CONFIG = {
    "host": os.environ.get("DB_HOST", "127.0.0.1"),
    "port": int(os.environ.get("DB_PORT", 3306)),
    "database": os.environ.get("DB_NAME", "jms_demo2"),
    "user": os.environ.get("DB_USER", "root"),
    "password": os.environ["DB_PASSWORD"],
    "connection_timeout": 10,
    "auth_plugin": os.environ.get("DB_AUTH_PLUGIN", "mysql_native_password"),
}

# DigitalOcean's Managed MySQL requires SSL. Locally, DB_SSL_CA won't be set,
# so this block is simply skipped and nothing changes for your local setup.
DB_SSL_CA = os.environ.get("DB_SSL_CA")
if DB_SSL_CA:
    DB_CONFIG["ssl_ca"] = DB_SSL_CA
    DB_CONFIG["ssl_verify_cert"] = True


def get_connection():
    conn = mysql.connector.connect(**DB_CONFIG)
    conn.autocommit = False
    return conn
