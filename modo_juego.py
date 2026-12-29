#!/usr/bin/env python3
"""Modo juego de Steam: la capa Vulkan de gamescope cierra el juego con el DXVK de FIFA 14 (assert de vkroots). La apaga solo para el Wine
de este juego, con el archivo de ajustes del cargador de Vulkan; sin variables y sin tocar Lutris, Wine ni DXVK. Lo llama arranque.sh.

    modo_juego.py poner     deja el ajuste (solo dentro de gamescope) y sigue de fondo hasta que el juego se cierra, para sacarlo
    modo_juego.py quitar    lo saca, si es el nuestro
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

MARCA = "fifa14-historicos"
CASA = Path.home()
DATOS = Path(os.environ.get("XDG_DATA_HOME") or CASA / ".local/share")
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or CASA / ".config")
RESTO = "vulkan/loader_settings.d/vk_loader_settings.json"
ARCHIVO = DATOS / RESTO


def nuestro() -> bool:
    try:
        return json.loads(ARCHIVO.read_text(encoding="utf-8")).get("hecho_por") == MARCA
    except (OSError, ValueError, AttributeError):
        return False


def capas() -> list[dict]:
    r, vistas = [], set()
    dirs = [DATOS, *map(Path, (os.environ.get("XDG_DATA_DIRS") or "").split(":")), Path("/usr/local/share"), Path("/usr/share"), Path("/etc"), Path("/usr/lib/extensions/vulkan/gamescope/share")]
    for d in dirs:
        if not d.is_absolute():
            continue
        for f in sorted((d / "vulkan/implicit_layer.d").glob("*.json")):
            try:
                nombre = json.loads(f.read_text(encoding="utf-8"))["layer"]["name"]
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if "gamescope_wsi" in nombre and (nombre, f.resolve()) not in vistas:
                vistas.add((nombre, f.resolve()))
                r.append({"name": nombre, "path": str(f), "control": "off", "treat_as_implicit_manifest": True})
    return r


def poner() -> str:
    if os.environ.get("ENABLE_GAMESCOPE_WSI") != "1" or os.environ.get("DISABLE_GAMESCOPE_WSI") == "1":
        return ""
    wine = os.environ.get("WINE", "")
    if not os.path.isabs(wine) or not Path(wine).exists():
        return f"modo juego: no sé qué Wine usa el juego ({wine or 'sin WINE'})"
    if any(f.exists() for f in (ARCHIVO, CONFIG / RESTO)) and not nuestro():
        return "modo juego: ya hay ajustes de Vulkan de otro programa, no los toco"
    apagar = capas()
    if not apagar:
        return "modo juego: no está la capa de gamescope"
    bins = dict.fromkeys((Path(wine).parent, Path(wine).parent.resolve(), Path(wine).resolve().parent))
    programas = [str(b / n) for b in bins for n in ("wine-preloader", "wine64-preloader", "wine", "wine64")]
    ARCHIVO.parent.mkdir(parents=True, exist_ok=True)
    nuevo = ARCHIVO.with_name(ARCHIVO.name + ".nuevo")
    nuevo.write_text(json.dumps({"file_format_version": "1.0.0", "hecho_por": MARCA,
                                 "settings_array": [{"app_keys": programas, "layers": [*apagar, {"control": "unordered_layer_location"}]}]}, indent=1), encoding="utf-8")
    nuevo.replace(ARCHIVO)
    return f"modo juego: capa de gamescope apagada para {Path(wine).parent}"


def quitar():
    if nuestro():
        ARCHIVO.unlink(missing_ok=True)
        for d in (ARCHIVO.parent, ARCHIVO.parent.parent):       # solo si quedan vacías
            try:
                d.rmdir()
            except OSError:
                break


def abierto() -> bool:
    for p in Path("/proc").iterdir():
        if p.name.isdigit():
            try:
                if re.search(rb"fifa14[^/\\]*\.exe$", (p / "cmdline").read_bytes().split(b"\0")[0], re.I):
                    return True
            except OSError:
                pass
    return False


def cuidar(espera: float = 60):
    fin = time.time() + espera
    while not abierto():
        if time.time() > fin:
            return quitar()
        time.sleep(.5)
    faltas = 0
    while faltas < 3:
        time.sleep(1)
        faltas = 0 if abierto() else faltas + 1
    quitar()


if __name__ == "__main__":
    que = sys.argv[1] if len(sys.argv) > 1 else ""
    if que == "poner":
        dicho = poner()
        if dicho:
            print(dicho)
        if nuestro():
            subprocess.Popen([sys.executable, __file__, "cuidar"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    elif que == "cuidar":
        cuidar()
    elif que == "quitar":
        quitar()
    else:
        sys.exit(__doc__)
