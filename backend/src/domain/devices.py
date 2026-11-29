"""Dispositivos de una cuenta: validacion del identificador y lectura ligera del User-Agent.

El `device_id` lo genera el navegador y lo guarda en localStorage. No es un secreto ni una
credencial: solo agrupa las sesiones de un mismo navegador para poder listarlas y cerrarlas.
"""

import re
from uuid import uuid4

DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
STATES = ("active", "revoked", "blocked")
MAX_NAME = 80


def new_device_id():
    return uuid4().hex


def valid_device_id(value):
    return bool(value) and DEVICE_ID_RE.match(value) is not None


def clean_name(value):
    """Nombre sin espacios sobrantes ni caracteres de control; None si queda vacio."""
    text = "".join(c for c in (value or "") if c.isprintable()).strip()
    return text[:MAX_NAME] or None


def parse_user_agent(user_agent):
    """Devuelve (navegador, sistema, tipo). Reconocimiento ligero, sin dependencias."""
    ua = user_agent or ""
    if "Edg/" in ua or "EdgA/" in ua:
        browser = "Edge"
    elif "OPR/" in ua or "Opera" in ua:
        browser = "Opera"
    elif "Firefox/" in ua or "FxiOS" in ua:
        browser = "Firefox"
    elif "Chrome/" in ua or "CriOS" in ua:
        browser = "Chrome"
    elif "Safari/" in ua:
        browser = "Safari"
    elif ua.startswith("python-") or "curl/" in ua:
        browser = "Cliente de línea de comandos"
    else:
        browser = "Navegador"
    if "iPhone" in ua or "iPad" in ua or "iPod" in ua:
        system = "iOS"
    elif "Android" in ua:
        system = "Android"
    elif "Windows" in ua:
        system = "Windows"
    elif "Mac OS X" in ua or "Macintosh" in ua:
        system = "macOS"
    elif "CrOS" in ua:
        system = "ChromeOS"
    elif "Linux" in ua or "X11" in ua:
        system = "Linux"
    else:
        system = "otro sistema"
    if "iPad" in ua or "Tablet" in ua or ("Android" in ua and "Mobile" not in ua):
        kind = "tablet"
    elif "iPhone" in ua or "iPod" in ua or "Mobile" in ua:
        kind = "mobile"
    else:
        kind = "desktop"
    return browser, system, kind


def default_name(user_agent):
    browser, system, _ = parse_user_agent(user_agent)
    return f"{browser} en {system}"
