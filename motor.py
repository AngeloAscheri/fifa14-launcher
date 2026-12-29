#!/usr/bin/env python3
"""Motor del launcher de FIFA 14 Históricos: busca la última versión publicada (un depósito de restic) y la instala.

    motor.py comprobar      ¿hay versión nueva? (órdenes LOCAL/REMOTO/NOVEDAD/TAMANO + ALDIA|NUEVA|SINRED|SINSERVIDOR|TOPE|ERROR)
    motor.py actualizar     baja lo que cambió e instala (PROGRESO n texto ... LISTO | ERROR texto)
    motor.py reparar        como actualizar, pero lee entero cada archivo del parche y repone los dañados (ARREGLADOS n)
    motor.py informe        arma un .zip en el Escritorio con los registros, para mandarlo (INFORMEOK texto | INFORMEMAL texto)
    motor.py informe:enviar   lo mismo, pero lo envía (envio.py; INFORMEENVIADO texto). Si no hay destino o falla, queda en el Escritorio
    motor.py cierre:visto     no volver a preguntar por el último cierre del juego
    motor.py jugabilidad:14|recomendado|personalizado:VEL:INERCIA   ritmo del juego, en cl.ini de la carpeta del juego (lo llama el launcher)
    motor.py ajustes:auto|fijo:ANCHO:ALTO:CALIDAD:MSAA:VSYNC:COMPLETA:LIMITE   escribe los gráficos en fifasetup.ini (lo llama el launcher)
    motor.py perfil:volver:COPIA | perfil:nuevo   arregla el perfil del juego (PERFILOK texto | PERFILMAL texto)
    motor.py buscar-juego [carpeta Game o fifa14-3dm.exe]   encuentra el juego y lo anota (0 bien, 2 no está, 3 otra versión, 4 sin permiso, 5 hay varios)
    motor.py llaves         deja en config/ las llaves de solo lectura que vienen con el instalador (0 bien, 5 vino sin llaves)
    motor.py lutris poner|quitar   agrega/saca el launcher como "script antes de lanzar" de FIFA 14 en Lutris; los accesos que abrían
                            fifaconfig.exe pasan a abrir el launcher y el juego. "quitar" los deja como estaban
    motor.py lanzable       Linux: la dirección de Lutris y el ícono del juego
    motor.py estado         muestra todo en texto, para una persona
    motor.py desinstalar [--forzar]   saca el parche (el juego queda como estaba), Lutris vuelve a lo de antes y se borra el launcher;
                            quedan solo las copias del perfil. --forzar: aunque el juego ya no esté

Todo vive en ~/.local/share/fifa14-historicos/ (BASE; en Windows, %LOCALAPPDATA%/fifa14-historicos):
    bin/       restic, fifa14-launcher, motor.py, arranque.sh (se actualizan solos con cada versión)
    config/    deposito.env y restic-clave (dónde está el depósito, su llave y la contraseña del cifrado; nunca en el repo),
               juego (la carpeta Game) y exe (el que se abre)
    perfiles/  copias/ (perfiles sanos, se guardan solas) y apartados/ (lo que se sacó al arreglar; nunca se borra)
    espejo/    la última versión bajada: espejo/fifa14-historicos/{parche,scripts,launcher,VERSION}
    sin-siete-mandos   si existe, no se pone el modo de 7 mandos (docs/mandos.md); mandos.log dice qué pasó la última vez
    instalada  la versión que quedó puesta en el juego
    motor.log  registro
Sin deposito.env (todavía no hay dónde publicar) todo lo demás anda igual: gráficos, perfil, informe y abrir el juego.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
import zipfile
import zlib
from pathlib import Path

try:
    import partidas
except ImportError:                         # un corte justo mientras se copiaba el launcher: sin esto no abriría más; lo repone la próxima actualización o Reparar
    class partidas:                         # noqa: N801
        avisar = antes = despues = devolver = orden = staticmethod(lambda *_a: None)
try:
    import envio
except ImportError:                         # lo mismo: sin esto no pregunta ni envía, pero abre
    class envio:                            # noqa: N801
        avisar = marcar = codigo = mandar = staticmethod(lambda *_a: None)

WINDOWS = os.name == "nt"
if WINDOWS:
    import msvcrt
else:
    import fcntl

BASE = Path(os.environ.get("FIFA14H_BASE") or (Path(os.environ["LOCALAPPDATA"]) / "fifa14-historicos" if WINDOWS
                                               else Path.home() / ".local/share/fifa14-historicos"))
PYTHON = [sys.executable, "-X", "utf8"]      # en Windows, sin esto, los textos con acentos salen en cp1252
BIN, CFG, ESPEJO = BASE / "bin", BASE / "config", BASE / "espejo"
RAIZ = ESPEJO / "fifa14-historicos"
HOST = "fifa14-historicos"
LOG = BASE / "motor.log"
VERSION_LAUNCHER = 2


def log(msg: str):
    BASE.mkdir(parents=True, exist_ok=True)
    if LOG.exists() and LOG.stat().st_size > 2 << 20:
        LOG.replace(LOG.with_suffix(".log.1"))
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg.rstrip() + "\n")


def copiar(a: Path, b: Path):
    """Con fecha y permisos. shutil.copy2 usa CopyFile2 en Windows, que falta en algunos Wine."""
    shutil.copyfile(a, b)
    shutil.copystat(a, b)


def orden(*partes):
    """Una línea para el launcher (stdout)."""
    linea = " ".join(str(p) for p in partes)
    print(linea, flush=True)
    log("> " + linea)


def leer_env(texto: str) -> dict:
    return {k.strip(): v.strip() for k, _, v in (x.partition("=") for x in texto.splitlines() if "=" in x and not x.lstrip().startswith("#"))}


def ambiente() -> dict:
    """Para los programas que abre el motor. LD_PRELOAD: el overlay de Steam no tiene nada que hacer ahí. PYTHONPATH: yaml viene en bin/."""
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parent))
    env.pop("LD_PRELOAD", None)
    return env


class SinServidor(RuntimeError):
    def __init__(self):
        super().__init__("todavía no hay un servidor de descargas configurado")


def hay_servidor() -> bool:
    try:
        return bool(leer_env((CFG / "deposito.env").read_text()).get("RESTIC_REPOSITORY")) and (CFG / "restic-clave").stat().st_size > 0
    except OSError:
        return False


def entorno() -> dict:
    if not hay_servidor():
        raise SinServidor()
    return ambiente() | leer_env((CFG / "deposito.env").read_text()) | {"RESTIC_PASSWORD_FILE": str(CFG / "restic-clave"),
                                                                       "RESTIC_CACHE_DIR": str(BASE / "cache")}


def restic() -> str:
    r = BIN / ("restic.exe" if WINDOWS else "restic")
    return str(r) if r.exists() else (shutil.which("restic") or "restic")


class TopeError(RuntimeError):
    """El servidor cortó las descargas por un tope diario. restic reintenta callado hasta 15 minutos: hay que cortarlo."""
    def __init__(self):
        super().__init__(f"se agotó la descarga gratis de hoy. Vuelve a andar a las {hora_del_tope()}")


def hora_del_tope() -> str:
    """Los topes diarios se renuevan a las 00:00 GMT; en la hora de esta PC."""
    ahora = time.time()
    return time.strftime("%H:%M", time.localtime(ahora - ahora % 86400 + 86400))


def es_tope(linea: str) -> bool:
    return bool(re.search(r"(cap|quota|bandwidth|limit)[ _]?exceeded", linea, re.I))


class Vigia(threading.Thread):
    """Junta lo que restic escribe en stderr y lo corta apenas aparece el tope de descarga."""
    def __init__(self, p: subprocess.Popen):
        super().__init__(daemon=True)
        self.p, self.texto, self.tope = p, "", False
        self.start()

    def run(self):
        for linea in self.p.stderr:
            self.texto += linea
            if not self.tope and es_tope(linea):
                self.tope = True
                self.p.kill()


EN_MARCHA: list[subprocess.Popen] = []       # si se cierra el launcher a mitad de la búsqueda, restic no queda suelto


def abrir_restic(args: list[str]) -> tuple[subprocess.Popen, Vigia]:
    log("$ " + " ".join(args))
    p = subprocess.Popen(args, env=entorno(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         encoding="utf-8", errors="replace")
    EN_MARCHA[:] = [p]
    return p, Vigia(p)


def correr(args: list[str], timeout: float | None = None) -> subprocess.CompletedProcess:
    p, vigia = abrir_restic(args)
    reloj = threading.Timer(timeout, p.kill) if timeout else None
    if reloj:
        reloj.start()
    inicio = time.monotonic()
    try:
        salida = p.stdout.read()
        p.wait()
    finally:
        if reloj:
            reloj.cancel()
    vigia.join(5)
    if vigia.tope:
        log(vigia.texto)
        raise TopeError()
    if timeout and p.returncode != 0 and time.monotonic() - inicio >= timeout:
        log(vigia.texto)
        raise subprocess.TimeoutExpired(args, timeout)
    return subprocess.CompletedProcess(args, p.returncode, salida, vigia.texto)


def version_local() -> str:
    f = BASE / "instalada"
    return f.read_text().strip() if f.exists() else "?"


def sin_red(texto: str) -> bool:
    t = texto.lower()
    return any(s in t for s in ("dial tcp", "no such host", "network is unreachable", "connection refused", "timeout",
                                "i/o timeout", "temporary failure", "tls handshake", "connection reset"))


def error_restic(texto: str) -> str:
    """El último error de restic en una línea corta (con --json viene como JSON)."""
    linea = (texto.strip().splitlines() or ["restic falló"])[-1]
    try:
        linea = str(json.loads(linea).get("message", linea)).splitlines()[0]
    except (ValueError, AttributeError, IndexError):
        pass
    return linea[:120]


def ultima() -> dict:
    """La última instantánea publicada (o lanza RuntimeError/ConnectionError)."""
    try:
        r = correr([restic(), "snapshots", "--json", "--host", HOST, "--no-lock"], timeout=15)
    except subprocess.TimeoutExpired:
        raise ConnectionError("el servidor no contestó")
    if r.returncode != 0:
        log(r.stderr)
        if sin_red(r.stderr):
            raise ConnectionError(r.stderr.strip().splitlines()[-1] if r.stderr.strip() else "sin conexión")
        raise RuntimeError(error_restic(r.stderr))
    snaps = json.loads(r.stdout or "[]")
    if not snaps:
        raise RuntimeError("todavía no hay ninguna versión publicada")
    s = max(snaps, key=lambda x: x["time"])
    s["version"] = next((t for t in s.get("tags") or [] if t.startswith("v")), s["short_id"])
    return s


def ruta_en_snap(s: dict, rel: str) -> str:
    return "/" + Path(s["paths"][0]).name + "/" + rel


# ---------------------------------------------------------------- gráficos (fifasetup.ini de la carpeta Documentos)
# Claves y valores del configurador de FIFA 14 (leídos del código de fifaconfig.exe): calidad 0-3 (muy baja a alta), MSAA 0/2/4,
# WAITFORVSYNC 0 no, 1 sí, 2 la mitad de los Hz (él lo pone solo con calidad baja), SCREEN_SLEEP 0 sin límite, 16 = 60 y 33 = 30 cuadros.
# Los de acá son los que él supone cuando falta una clave.
AJUSTES = {"RESOLUTIONWIDTH": 1280, "RESOLUTIONHEIGHT": 720, "RENDERINGQUALITY": 1, "MSAA_LEVEL": 0, "WAITFORVSYNC": 1, "FULLSCREEN": 1,
           "SCREEN_SLEEP": 0}
# Juego sin estrenar: el archivo que deja fifaconfig.exe, con calidad alta. ASPECTRATIO lo escribe él (1.33333 también en 2560x1440).
INI_NUEVO = {"ASPECTRATIO": "1.33333", "CONTROLLER_DEFAULT": 0, "DISABLE_WINDAERO": 0, "VOICECHAT": 0, **AJUSTES, "RENDERINGQUALITY": 3}


def documentos_windows() -> Path:
    import ctypes
    buf = ctypes.create_unicode_buffer(1024)
    ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf)      # Documentos, también si está en OneDrive
    return Path(buf.value)


def prefijos_del_juego() -> list[Path]:
    """Linux: los prefijos de Wine donde corre el juego, primero el de la entrada de Lutris que se está abriendo (Lutris pone WINEPREFIX)
    o, si no la abrió Lutris, el de la principal."""
    import yaml
    mod, juego = instalador()
    principal = mod.lutris_principal(juego)
    cfgs = sorted(mod.configs_lutris(juego), key=lambda c: c != principal)
    p = [Path(str(((yaml.safe_load(c.read_text()) or {}).get("game") or {}).get("prefix") or "/nada")).expanduser() for c in cfgs]
    p += [x.parent for x in juego.parents if x.name == "drive_c"]
    abierto = Path(os.environ.get("WINEPREFIX") or "/nada")
    return sorted((x for x in dict.fromkeys(p or [abierto]) if x.is_dir()), key=lambda x: x.resolve() != abierto.resolve())


def ruta_ini() -> Path | None:
    """fifasetup.ini del juego. Puede no existir todavía: en un juego recién puesto lo creaba fifaconfig.exe, y ahora lo crea cmd_ajustes."""
    if WINDOWS:
        return documentos_windows() / "FIFA 14/fifasetup.ini"
    for p in prefijos_del_juego():                    # cuenta el primero que sirva: los otros son de otra entrada, con otro perfil
        # la carpeta personal del prefijo (steamuser con Proton; el usuario de la PC con Wine; a veces una es enlace de la otra)
        de = [c for d in ("drive_c", "pfx/drive_c") for c in p.glob(d + "/users/*") if c.is_dir() and c.name != "Public"]
        inis = {f.resolve() for c in de if (f := c / "Documents/FIFA 14/fifasetup.ini").exists()}
        if inis:
            return max(inis, key=lambda f: f.stat().st_mtime)
        if de:
            return min(de, key=lambda c: (c.name != "steamuser", c.name)).resolve() / "Documents/FIFA 14/fifasetup.ini"
    return None


def leer_ini(ini: Path) -> dict:
    v = dict(AJUSTES)
    for linea in ini.read_text(encoding="latin-1").splitlines():
        k, _, x = linea.partition("=")
        if k.strip() in v and x.strip().isdigit():
            v[k.strip()] = int(x)
    return v


def orden_ajustes():
    """Una línea AJUSTES con lo que hay hoy. Si algo falla, el launcher no muestra los gráficos y sigue."""
    try:
        ini = ruta_ini()
        if ini and not ini.exists():        # 0 x 0 no coincide con ninguna pantalla: el launcher lo escribe siempre al salir
            orden("AJUSTES", "auto", *dict(AJUSTES, RENDERINGQUALITY=3, RESOLUTIONWIDTH=0, RESOLUTIONHEIGHT=0).values())
        elif ini:
            orden("AJUSTES", "auto" if (CFG / "resolucion-auto").exists() else "fijo", *leer_ini(ini).values())
    except (Exception, SystemExit) as e:  # noqa: BLE001
        log(f"ajustes: {e!r}")


def cmd_ajustes(texto: str):
    modo, *nums = texto.split(":")
    v = dict(zip(AJUSTES, (int(x) for x in nums), strict=True))
    if (modo not in ("auto", "fijo") or not 640 <= v["RESOLUTIONWIDTH"] <= 7680 or not 480 <= v["RESOLUTIONHEIGHT"] <= 4320
            or v["RENDERINGQUALITY"] not in range(4) or v["MSAA_LEVEL"] not in (0, 2, 4) or v["WAITFORVSYNC"] not in range(3)
            or v["FULLSCREEN"] not in (0, 1) or v["SCREEN_SLEEP"] not in (0, 16, 33)):
        raise ValueError(f"ajustes inválidos: {texto}")
    ini = ruta_ini()
    if not ini:
        raise RuntimeError("no encuentro fifasetup.ini")
    nuevo = not ini.exists()
    ini.parent.mkdir(parents=True, exist_ok=True)
    crudo = "".join(f"{k} = {x}\r\n" for k, x in sorted(INI_NUEVO.items())) if nuevo else ini.read_bytes().decode("latin-1")
    fin = "\r\n" if "\r\n" in crudo else "\n"
    faltan, salida = dict(v), []
    for linea in crudo.splitlines():
        k = linea.partition("=")[0].strip()
        salida.append(f"{k} = {faltan.pop(k)}" if k in faltan else linea)      # lo demás (controles, voz...) queda igual
    salida += [f"{k} = {x}" for k, x in faltan.items()]
    bak = ini.with_name(ini.name + ".antes-launcher")
    if not nuevo and not bak.exists():
        copiar(ini, bak)
    tmp = ini.with_name(ini.name + ".nuevo")
    tmp.write_bytes((fin.join(salida) + fin).encode("latin-1"))
    os.replace(tmp, ini)
    marca = CFG / "resolucion-auto"
    if modo == "auto":
        marca.touch()
    else:
        marca.unlink(missing_ok=True)
    log(f"gráficos: {modo} {v} en {ini}")


# ---- jugabilidad: cl.ini, que el juego lee solo si está (EA no lo trae). Otras líneas que tenga el archivo no se tocan. Tres modos:
#   14                        como viene de fábrica
#   recomendado               menos inercia y un poco más de velocidad; "13", como se llamaba hasta la v0.6, es lo mismo
#   personalizado:VEL:INERCIA    VEL 0 a 4 (VELOCIDADES), INERCIA 1 la de FIFA 14, 0 baja
JUGABILIDAD = ("USE_STEP_LOCO", "USE_FIFA14_RUN_CURVES", "FIFA14_MIN_SPEED", "FIFA14_MAX_SPEED")
# velocidad del jugador más lento y del más rápido: la de FIFA 13, la de FIFA 14, y de ahí para arriba (0,42 y 0,505 son las de Game Speed "Fast")
VELOCIDADES = (("0.37", "0.45"), ("0.40", "0.48"), ("0.41", "0.4925"), ("0.42", "0.505"), ("0.43", "0.5175"))
RECOMENDADO = (2, 0)


def leer_cl(juego: Path) -> list[str]:
    f = juego / "cl.ini"
    return f.read_bytes().decode("latin-1").splitlines() if f.exists() else []


def clave_cl(linea: str) -> str:
    return linea.partition("=")[0].strip().upper()


def modo_jugabilidad(cual: str) -> tuple[str, int, int]:
    """(modo, velocidad, inercia); el 14 son la velocidad y la inercia de fábrica."""
    m = re.fullmatch(r"personalizado:([0-4]):([01])", cual)
    if m:
        return "personalizado", int(m[1]), int(m[2])
    if cual in ("recomendado", "13"):
        return "recomendado", *RECOMENDADO
    if cual == "14":
        return "14", 1, 1
    raise ValueError(f"jugabilidad inválida: {cual}")


def reponer_jugabilidad():
    """El parche trae su propio cl.ini: después de instalar, y por las dudas al abrir, vuelve lo que se eligió."""
    f = CFG / "jugabilidad"
    if f.exists():
        poner_jugabilidad(instalador()[1], f.read_text().strip())


def orden_jugabilidad():
    """JUGABILIDAD modo velocidad inercia. Sin elección guardada, 14 (o recomendado, si cl.ini tiene la inercia apagada)."""
    try:
        reponer_jugabilidad()
        f = CFG / "jugabilidad"
        if f.exists():
            cual = f.read_text().strip()
        else:
            v = {clave_cl(x): x.partition("=")[2].strip() for x in leer_cl(instalador()[1])}
            cual = "recomendado" if v.get(JUGABILIDAD[0]) == "0" else "14"
        orden("JUGABILIDAD", *modo_jugabilidad(cual))
    except (Exception, SystemExit) as e:  # noqa: BLE001
        log(f"jugabilidad: {e!r}")


def poner_jugabilidad(juego: Path, cual: str):
    modo, vel, inercia = modo_jugabilidad(cual)
    f = juego / "cl.ini"
    antes = leer_cl(juego)
    lineas = [x for x in antes if clave_cl(x) not in JUGABILIDAD]
    if modo != "14":
        lineas += [f"{k}={v}" for k, v in zip(JUGABILIDAD, (inercia, 1, *VELOCIDADES[vel]))]
    if lineas == antes:
        return
    if any(x.strip() for x in lineas):
        tmp = f.with_name("cl.ini.nuevo")
        tmp.write_bytes(("\r\n".join(lineas) + "\r\n").encode("latin-1"))
        os.replace(tmp, f)
    else:
        f.unlink(missing_ok=True)
    log(f"jugabilidad: {cual} en {f}")


# ---- perfil del juego: "Documentos/FIFA 14/Settings AAAAMMDDhhmmss#Nombre" (las carreras y los torneos van en otros archivos)
PERFILES = BASE / "perfiles"
COPIAS_POR_PERFIL = 5
# El perfil trae adentro tres bases chicas; si su formato no es el del juego, FIFA dice que el
# perfil está dañado. Comprobado con un perfil de FIFA 14: mismo control y mismos tres formatos que FIFA 13.
FORMATOS_PERFIL = {b"pRBh": "21e4f1df48f2", b"WpTz": "66e66c4db99e", b"JVoI": "5ab01cda563f"}


def perfil_sano(f: Path) -> bool:
    """CRC32 de 0x2c al final guardado en 0x10, y las tres bases con el formato del juego."""
    try:
        b = f.read_bytes()
        if not b.startswith(b"SaveType_Settin") or zlib.crc32(b[0x2c:]) != struct.unpack_from("<I", b, 16)[0]:
            return False
        vistos, o = {}, 0
        while (o := b.find(b"DB\0\x08", o)) >= 0:
            if struct.unpack_from("<I", b, o + 16)[0] == 1 and b[o + 24:o + 28] in FORMATOS_PERFIL:
                p = o + 36                        # cabecera de la tabla: 36 bytes; después, 16 por campo
                vistos[b[o + 24:o + 28]] = hashlib.sha1(b[p + 4:p + 8] + b[p + 36:p + 36 + 16 * b[p + 24]]).hexdigest()[:12]
            o += 4
        return vistos == FORMATOS_PERFIL
    except (OSError, struct.error, IndexError):
        return False


def nombre_perfil(f: Path) -> str:
    return f.name.partition("#")[2]


def perfiles_del_juego(docs: Path) -> list[Path]:
    return sorted((f for f in docs.glob("Settings *#*") if f.is_file()), key=lambda f: (f.stat().st_mtime, f.name), reverse=True)


def copias_perfil() -> list[Path]:
    """La más nueva primero. Una carpeta por copia: copias/AAAAMMDD-hhmmss/Settings ..."""
    return sorted((PERFILES / "copias").glob("*/Settings *#*"), key=lambda f: f.parent.name, reverse=True)


def cuidar_perfil(docs: Path):
    """Antes de cada partida: guarda una copia de cada perfil sano que haya cambiado."""
    for f in perfiles_del_juego(docs):
        mias = [c for c in copias_perfil() if nombre_perfil(c) == nombre_perfil(f)]
        if not perfil_sano(f) or any(c.read_bytes() == f.read_bytes() for c in mias):
            continue
        t = int(f.stat().st_mtime)
        while (d := PERFILES / "copias" / time.strftime("%Y%m%d-%H%M%S", time.localtime(t))).exists():
            t += 1
        tmp = PERFILES / "copias" / ".nueva"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        copiar(f, tmp / f.name)
        tmp.rename(d)
        log(f"perfil: copia de {f.name} en {d.name}")
        mias = [c for c in copias_perfil() if nombre_perfil(c) == nombre_perfil(f)]
        for vieja in mias[COPIAS_POR_PERFIL:]:
            shutil.rmtree(vieja.parent)


def orden_perfil():
    """PERFIL sano|roto|falta y una COPIA <id> <texto> por cada copia. El que cuenta es el último perfil usado."""
    try:
        ini = ruta_ini()
        if not ini:
            return
        cuidar_perfil(ini.parent)
        hay = perfiles_del_juego(ini.parent)
        orden("PERFIL", "falta" if not hay else "sano" if perfil_sano(hay[0]) else "roto")
        for c in copias_perfil()[:6]:
            d = c.parent.name
            orden("COPIA", d, f"{nombre_perfil(c)}, del {d[6:8]}/{d[4:6]}/{d[:4]} a las {d[9:11]}:{d[11:13]}")
    except (Exception, SystemExit) as e:  # noqa: BLE001
        log(f"perfil: {e!r}")


def cmd_perfil(que: str):
    """Aparta el perfil de ahora (no lo borra) y pone una copia, o ninguno para que el juego cree uno nuevo."""
    try:
        ini = ruta_ini()
        if not ini:
            raise RuntimeError("no encuentro la carpeta del perfil")
        docs, copia = ini.parent, None
        if que.startswith("volver:"):
            copia = next((c for c in copias_perfil() if c.parent.name == que[7:]), None)
            if not copia or not perfil_sano(copia):
                raise RuntimeError("esa copia no sirve")
        elif que != "nuevo":
            raise ValueError(que)
        # con una copia sale solo el perfil de ese nombre; con "nuevo", todos
        sacar = [f for f in perfiles_del_juego(docs) if not copia or nombre_perfil(f) == nombre_perfil(copia)]
        if sacar:
            t = int(time.time())
            while (aparte := PERFILES / "apartados" / time.strftime("%Y%m%d-%H%M%S", time.localtime(t))).exists():
                t += 1
            aparte.mkdir(parents=True)
            for f in sacar:                       # primero todas las copias y recién después se saca del juego
                copiar(f, aparte / f.name)
        if copia:
            tmp = docs / "perfil.nuevo"
            shutil.copyfile(copia, tmp)
            os.replace(tmp, docs / copia.name)    # con fecha de hoy: queda como el último usado
        for f in sacar:
            if not copia or f.name != copia.name:
                f.unlink()
        log(f"perfil: {que}; apartados {[f.name for f in sacar]}")
        orden("PERFILOK", "Volvió tu perfil guardado" if copia else "El juego te va a pedir crear un perfil nuevo")
        orden_perfil()
    except Exception as e:  # noqa: BLE001
        log(f"perfil: {e!r}")
        orden("PERFILMAL", str(e)[:150])


def cmd_comprobar():
    limpiar_viejos()
    cambiar_deposito()
    orden_ajustes()
    orden_jugabilidad()
    orden_perfil()
    partidas.avisar(sys.modules[__name__])
    envio.avisar(sys.modules[__name__])
    orden("LOCAL", version_local())
    try:
        s = ultima()
    except SinServidor:
        orden("SINSERVIDOR")
        return
    except TopeError:
        orden("TOPE", hora_del_tope())
        return
    except ConnectionError as e:
        log(f"sin red: {e}")
        orden("SINRED")
        return
    except Exception as e:  # noqa: BLE001
        orden("ERROR", str(e))
        return
    orden("REMOTO", s["version"])
    if s["version"] == version_local():
        orden("ALDIA")
        return
    try:
        r = correr([restic(), "dump", "--no-lock", s["id"], ruta_en_snap(s, "NOVEDADES.txt")], timeout=30)
        if r.returncode == 0:
            for linea in r.stdout.splitlines()[:8]:
                if linea.strip():
                    orden("NOVEDAD", linea.strip())
    except subprocess.TimeoutExpired:
        pass
    except TopeError:
        orden("TOPE", hora_del_tope())
        return
    try:
        r = correr([restic(), "restore", "--no-lock", s["id"], "--target", str(ESPEJO), "--dry-run", "--json",
                    "--overwrite", "if-changed", "--delete"], timeout=60)
        for linea in r.stdout.splitlines():
            try:
                d = json.loads(linea)
            except ValueError:
                continue
            if d.get("message_type") == "summary":
                orden("TAMANO", d.get("total_bytes", 0))      # ya viene sin lo que no cambia (bytes_skipped)
    except subprocess.TimeoutExpired:
        pass
    except TopeError:
        orden("TOPE", hora_del_tope())
        return
    orden("NUEVA")


def restaurar(s: dict, a_fondo: bool = False) -> list[str]:
    # a_fondo: restic lee entero cada archivo del espejo y baja solo los pedazos que no coinciden
    # --no-lock: las llaves de solo lectura no pueden escribir el bloqueo en el depósito
    args = [restic(), "restore", "--no-lock", s["id"], "--target", str(ESPEJO), "--overwrite", "always" if a_fondo else "if-changed", "--delete", "--json"]
    return args + ["--exclude-xattr", "*"] if WINDOWS else args      # los de SELinux no existen en NTFS


def separar_enlazados(s: dict, a_fondo: bool = False):
    """Windows: restic escribe encima de los archivos con enlaces duros y cambia también a los demás (en Linux los separa solo).
    Antes de bajar, se borran del espejo los enlazados que van a cambiar: restic los crea de nuevo."""
    if not WINDOWS or not RAIZ.exists():
        return
    r = correr([*restaurar(s, a_fondo), "--dry-run", "-vv"], timeout=3600 if a_fondo else 600)
    if r.returncode != 0:
        log(r.stderr)
        raise RuntimeError("no se pudo comparar con lo instalado")
    n = 0
    for linea in r.stdout.splitlines():
        try:
            d = json.loads(linea)
        except ValueError:
            continue
        if d.get("message_type") == "verbose_status" and d.get("action") == "updated":
            f = ESPEJO / d["item"].replace("\\", "/").lstrip("/")
            if f.is_file() and f.stat().st_nlink > 1:
                f.unlink()
                n += 1
    log(f"enlazados que cambian: {n}")


def aqui_instalado() -> bool:
    return Path(__file__).resolve().parent == BIN.resolve()


def es_mas_viejo(origen: Path) -> bool:
    """¿El launcher que trae esa versión del parche es anterior a este?"""
    m = re.search(r"^VERSION_LAUNCHER = (\d+)", (origen / "motor.py").read_text(encoding="utf-8"), re.M)
    return int(m[1] if m else 0) < VERSION_LAUNCHER


def poner_launcher(origen: Path):
    """Copia el launcher a bin/ (también estando abierto): solo los archivos que cambiaron."""
    BIN.mkdir(parents=True, exist_ok=True)
    if aqui_instalado() and es_mas_viejo(origen):
        log("el launcher instalado es más nuevo que el de esta versión: queda el instalado")
        return
    for f in sorted(origen.rglob("*")):
        rel = f.relative_to(origen)
        if not f.is_file() or rel.parts[0] == "llaves":
            continue
        dst = BIN / rel
        if dst.exists() and dst.stat().st_size == f.stat().st_size and dst.read_bytes() == f.read_bytes():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + ".nuevo")
        copiar(f, tmp)
        try:
            os.replace(tmp, dst)             # reemplazo atómico: el que está corriendo sigue con el viejo
        except PermissionError:              # Windows no deja pisar un .exe o .dll en uso, pero sí cambiarle el nombre
            os.replace(dst, dst.with_name(f"{dst.name}.{time.time_ns()}.viejo"))
            os.replace(tmp, dst)


def limpiar_viejos():
    for f in BIN.rglob("*.viejo") if WINDOWS else ():
        try:
            f.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------- llaves del instalador
# llaves.cif trae las llaves de solo lectura y su código: cualquiera que tenga el instalador puede bajar el parche. Va enmascarado solo
# para que no quede escrito tal cual; no es un secreto. Sin llaves.cif, el instalador se armó sin servidor (cifrar_llaves.py).
CIF = Path(__file__).resolve().parent / "llaves.cif"


def normalizar_codigo(c: str) -> bytes:
    c = "".join(x for x in c.upper() if x.isalnum())
    return c.translate(str.maketrans("OIL", "011")).encode()


def derivar(codigo: str, sal: bytes, largo: int) -> bytes:
    import hashlib
    return hashlib.scrypt(normalizar_codigo(codigo), salt=sal, n=1 << 16, r=8, p=1, maxmem=128 << 20, dklen=32 + largo)


def descifrar_llaves(cif: dict, codigo: str) -> dict | None:
    import hmac
    datos = bytes.fromhex(cif["datos"])
    k = derivar(codigo, bytes.fromhex(cif["sal"]), len(datos))
    if not hmac.compare_digest(hmac.digest(k[:32], datos, "sha256").hex(), cif["mac"]):
        return None
    return json.loads(bytes(a ^ b for a, b in zip(datos, k[32:])))


def escribir_privado(f: Path, texto: str):
    with os.fdopen(os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", newline="\n") as h:
        h.write(texto)


def leer_cif() -> dict | None:
    """Las llaves que vinieron con esta versión del launcher: {"deposito.env": ..., "restic-clave": ...}."""
    if not CIF.exists():
        return None
    datos = json.loads(CIF.read_text())
    return descifrar_llaves(datos, datos["codigo"])


def cmd_llaves() -> int:
    if not CIF.exists():
        print("Este instalador se armó sin servidor de descargas: no puede bajar el parche.")
        return 5
    llaves = leer_cif()
    if not llaves:
        print("El instalador está incompleto: bajalo de nuevo.")
        return 1
    CFG.mkdir(parents=True, exist_ok=True)
    for f in ("restic-clave", "deposito.env"):
        escribir_privado(CFG / f, llaves[f])
    return 0


def cambiar_deposito():
    """Cada versión trae en bin/ un llaves.cif con las llaves de lectura vigentes. Si no son las de esta PC y el depósito nuevo contesta y
    tiene versiones, se cambian; si no, queda como estaba y se prueba la próxima vez. Así un cambio de servidor les llega solo a todos."""
    try:
        llaves = leer_cif()
        if not llaves:
            return
        if not hay_servidor():
            cmd_llaves()
            log("depósito: puestas las llaves que vinieron con el launcher")
            return
        if all((CFG / f).read_text() == llaves[f] for f in ("deposito.env", "restic-clave")):
            return
        clave = CFG / "restic-clave.nuevo"
        escribir_privado(clave, llaves["restic-clave"])
        env = ambiente() | leer_env(llaves["deposito.env"]) | {"RESTIC_PASSWORD_FILE": str(clave), "RESTIC_CACHE_DIR": str(BASE / "cache")}
        r = subprocess.run([restic(), "snapshots", "--json", "--host", HOST, "--no-lock"], env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0 or not json.loads(r.stdout or "[]"):
            clave.unlink()
            log("depósito nuevo: todavía no contesta; sigue el de antes. " + r.stderr[-300:])
            return
        escribir_privado(CFG / "deposito.env.nuevo", llaves["deposito.env"])
        os.replace(clave, CFG / "restic-clave")
        os.replace(CFG / "deposito.env.nuevo", CFG / "deposito.env")
        log("depósito: cambiadas las llaves por las que vinieron con el launcher")
    except Exception as e:  # noqa: BLE001     nunca frena al launcher
        log(f"depósito nuevo: {e!r}")


# ---------------------------------------------------------------- encontrar el juego, poner y sacar
def se_puede_escribir(d: Path) -> bool:
    try:
        for sub in (d, d / "data"):
            if sub.is_dir():
                t = sub / f".prueba-{os.getpid()}"
                t.touch()
                t.unlink()
        with open(d / "data0.bh", "r+b") if (d / "data0.bh").exists() else open(os.devnull):
            pass
        return True
    except OSError:
        return False


def dar_permiso(d: Path):
    """El juego en Archivos de programa: permiso de escritura para este usuario (Windows lo pregunta una vez)."""
    quien = f"{os.environ.get('USERDOMAIN', '.')}\\{os.environ['USERNAME']}"
    orden_ = "Start-Process -Verb RunAs -Wait -WindowStyle Hidden icacls.exe -ArgumentList $env:L_ARGS"
    env = dict(os.environ, L_ARGS=f'"{d}" /grant "{quien}:(OI)(CI)M" /T /C /Q')
    subprocess.run(["powershell", "-NoProfile", "-Command", orden_], env=env, capture_output=True, timeout=300,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def cmd_buscar_juego(donde: str | None) -> int:
    mod = modulo_instalador()
    if donde:
        d = Path(donde).expanduser()
        d = d if d.is_dir() else d.parent
        casos = [x for x in (d, d / "Game") if (x / mod.EXE).exists() or (x / "fifa14.exe").exists()]
    else:
        casos = mod.buscar_juegos()
    if not casos:
        print("No encontré FIFA 14.")
        return 2
    sirven = [c for c in casos if (c / mod.MANIFEST).exists() or (c / mod.EXE).exists() and (c / mod.EXE).stat().st_size in mod.EXE_SOPORTADOS]
    if not sirven:
        print(mod.OTRA_VERSION[0].upper() + mod.OTRA_VERSION[1:] + ".")
        return 3
    con_parche = [c for c in sirven if (c / mod.MANIFEST).exists()]
    if len(sirven) > 1 and len(con_parche) != 1:      # nunca elegir por las dudas: el usuario dice cuál
        print("Hay más de un FIFA 14; indicá cuál:", *sirven, sep="\n  ")
        return 5
    juego = mod.resolver_juego(str((con_parche or sirven)[0]))
    CFG.mkdir(parents=True, exist_ok=True)
    (CFG / "juego").write_text(f"{juego}\n", encoding="utf-8")
    if WINDOWS and (juego / "fifapc.ico").exists():
        shutil.copyfile(juego / "fifapc.ico", BIN / "fifa14.ico")        # para los accesos directos
    print(juego)
    if not se_puede_escribir(juego):
        if WINDOWS:
            dar_permiso(juego)
        if not se_puede_escribir(juego):
            print("No se puede escribir en la carpeta del juego.")
            return 4
    return 0


def cmd_desinstalar(forzar: bool = False) -> int:
    """Saca el parche del juego, devuelve Lutris y borra el launcher. En Windows, lo último lo hace Desinstalar.exe."""
    donde = Path((CFG / "juego").read_text(encoding="utf-8").strip()) if (CFG / "juego").exists() else None
    mod = modulo_instalador()
    if mod.juego_abierto(donde):
        print("FIFA 14 está abierto: cerralo y probá de nuevo.")
        return 1
    if donde and ((donde / mod.EXE).exists() or (donde / mod.MANIFEST).exists()):
        partidas.devolver(sys.modules[__name__])
        try:
            poner_jugabilidad(donde, "14")
        except OSError as e:
            log(f"jugabilidad: {e!r}")
        r = subprocess.run([*PYTHON, mod.__file__, "todo-desinstalar", "--juego", str(donde)], capture_output=True, text=True, env=ambiente())
        log(r.stdout + r.stderr)
        print((r.stdout + r.stderr).strip())
        if r.returncode:
            return r.returncode
    elif donde and not forzar:
        print(f"No encuentro el juego en {donde}. Si está en otro disco, conectalo; si lo borraste, usá --forzar.")
        return 6
    elif donde:
        mod.lutris_quitar(donde)
    if WINDOWS:
        return 0
    if (BIN / "modo_juego.py").exists():
        subprocess.run([*PYTHON, str(BIN / "modo_juego.py"), "quitar"], env=ambiente())
    for f in accesos():
        f.unlink(missing_ok=True)
    for n in ("bin", "config", "espejo", "cache"):
        shutil.rmtree(BASE / n, ignore_errors=True)
    for f in [BASE / "instalada", BASE / "cierres-vistos", BASE / "cierre.txt", BASE / ".cerrojo", BASE / ".abrir", BASE / "sin-launcher", BASE / "sin-siete-mandos", BASE / "saltear-una-vez", *BASE.glob("*.log*")]:
        f.unlink(missing_ok=True)
    print("Listo: se quitó FIFA 14 Históricos." + (f" Las copias de tu perfil quedaron en {PERFILES}" if PERFILES.exists() else ""))
    if not any(BASE.iterdir()):
        BASE.rmdir()
    return 0


def accesos() -> list[Path]:
    """Los accesos directos que deja configurar.sh."""
    datos = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return [datos / "applications" / ACCESO, escritorio() / ACCESO]


ACCESO = "FIFA14-Historicos.desktop"


def primera_vez(s: dict):
    """Antes de la primera bajada: el juego cerrado, lugar en el disco y aprovechar el parche que ya esté puesto."""
    if RAIZ.exists():
        return
    mod, juego = instalador()
    if mod.juego_abierto(juego):
        raise RuntimeError("cerrá FIFA 14 y probá de nuevo")
    BASE.mkdir(parents=True, exist_ok=True)
    if (juego / mod.MANIFEST).exists():
        orden("PROGRESO", 0, "Revisando lo que ya está instalado...")
        cmd_sembrar()
        return
    try:
        r = correr([restic(), "stats", "--json", "--no-lock", "--mode", "restore-size", s["id"]], timeout=120)
        pesa = json.loads(r.stdout)["total_size"]
    except (subprocess.TimeoutExpired, ValueError, KeyError):
        return                                   # sin el dato se sigue: si falta lugar, avisa la bajada
    # la copia de acá y la del juego (en btrfs/xfs, en el mismo disco, la segunda no ocupa)
    juntos = os.stat(BASE).st_dev == os.stat(juego).st_dev
    doble = juntos and not mod._hay_reflink(Path(__file__), juego)
    for d in (BASE,) if juntos else (BASE, juego):
        if shutil.disk_usage(d).free < pesa * (2 if doble else 1) + (1 << 30):
            raise RuntimeError(f"hacen falta {(pesa * (2 if doble else 1) >> 30) + 2} GB libres en el disco de {d}")


def cmd_actualizar(a_fondo: bool = False):
    """a_fondo (reparar): lee todo el contenido, en el espejo y en el juego, y repone lo que no coincide."""
    bajando, instalando = ("Revisando la copia del parche...", "Revisando el juego...") if a_fondo else ("Descargando...", "Instalando en el juego...")
    BASE.mkdir(parents=True, exist_ok=True)
    cerrojo = open(BASE / ".cerrojo", "w")
    try:
        if WINDOWS:
            msvcrt.locking(cerrojo.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(cerrojo, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        orden("ERROR", "ya hay otra actualización en marcha")
        return 1
    try:
        orden("PROGRESO", 0, "Buscando la última versión...")
        cambiar_deposito()
        s = ultima()
        orden("REMOTO", s["version"])
        primera_vez(s)
        if a_fondo:
            orden("PROGRESO", 0, bajando)
        # 1) bajar al espejo solo lo que cambió (restic compara y reusa lo que ya está)
        partidas.antes(sys.modules[__name__])        # si no se pueden guardar las partidas, no se actualiza
        separar_enlazados(s, a_fondo)
        args = restaurar(s, a_fondo)
        p, vigia = abrir_restic(args)
        ultimo = -1
        for linea in p.stdout:
            try:
                d = json.loads(linea)
            except ValueError:
                continue
            if d.get("message_type") == "status":
                pct = int(d.get("percent_done", 0) * 70)
                total = d.get("total_bytes", 0)
                hecho = d.get("bytes_restored", 0)
                if pct != ultimo:
                    orden("PROGRESO", pct, f"{bajando} {hecho >> 20} de {total >> 20} MB" if total >= hecho else bajando)
                    ultimo = pct
            elif d.get("message_type") == "summary":
                log(f"restore: {json.dumps(d)}")
        p.wait()
        vigia.join(5)
        err = vigia.texto
        if vigia.tope:
            log(err)
            raise TopeError()
        if p.returncode != 0:
            log(err)
            if sin_red(err):
                raise ConnectionError("se cortó internet")
            raise RuntimeError("no se pudo bajar: " + error_restic(err))
        v = (RAIZ / "VERSION").read_text().strip()
        if "v" + v != s["version"]:
            raise RuntimeError(f"el espejo dice {v} y la versión es {s['version']}")
        # 2) instalar en el juego (solo lo que cambió)
        orden("PROGRESO", 70, instalando)
        nuevo = RAIZ / ("launcher-windows" if WINDOWS else "launcher")
        propio = Path(__file__).resolve().parent / "instalador.py"
        inst = propio if propio.exists() and es_mas_viejo(nuevo) else RAIZ / "scripts/instalador.py"
        args = [*PYTHON, str(inst), "todo-actualizar", str(RAIZ)]
        args += ["--juego", str(instalador()[1])]
        if a_fondo:
            args.append("--a-fondo")
        log("$ " + " ".join(args))
        p = subprocess.Popen(args, env=ambiente(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        salida = []
        for linea in p.stdout:
            if linea.startswith("progreso "):
                orden("PROGRESO", 70 + int(linea.split()[1]) * 28 // 100, instalando)
            else:
                salida.append(linea.rstrip())
                log(linea)
        if p.wait() != 0:
            raise RuntimeError("no se pudo instalar: " + (salida[-1] if salida else "instalador.py falló")[:150])
        reponer_jugabilidad()
        # 3) el launcher, el motor y restic se actualizan a sí mismos
        orden("PROGRESO", 99, "Terminando...")
        if nuevo.is_dir():
            poner_launcher(nuevo)
        (BASE / "instalada").write_text(s["version"] + "\n")
        partidas.despues(sys.modules[__name__])
        if a_fondo:
            m = re.search(r"^Actualizado: (\d+)", "\n".join(salida), re.M)
            orden("ARREGLADOS", m[1] if m else 0)
        orden("PROGRESO", 100, "Listo")
        orden("LISTO")
        return 0
    except TopeError as e:
        orden("ERROR", str(e))
    except ConnectionError as e:
        orden("ERROR", f"sin conexión ({e})"[:200])
    except (Exception, SystemExit) as e:  # noqa: BLE001     SystemExit: así avisa instalador.py que no encuentra el juego
        log(f"falló: {e!r}")
        orden("ERROR", str(e)[:200])
    return 1


# ---------------------------------------------------------------- informe de errores
def escritorio() -> Path:
    if WINDOWS:
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf)     # Escritorio, también si está en OneDrive
        d = Path(buf.value) if buf.value else Path.home() / "Desktop"
    else:
        f = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "user-dirs.dirs"
        m = re.search(r'^XDG_DESKTOP_DIR="(.+)"', f.read_text(), re.M) if f.exists() else None
        d = Path(m[1].replace("$HOME", str(Path.home()))) if m else Path.home() / "Desktop"
    return d if d.is_dir() else Path.home()


def sin_datos(b: bytes, mas: set[str] = frozenset()) -> bytes:
    """Tapa el nombre de usuario (con letras del mismo largo, así también sirve en los volcados), las llaves y lo de `mas`."""
    tapar = {Path.home().name, os.environ.get("USERNAME", ""), os.environ.get("USER", ""), os.environ.get("COMPUTERNAME", "")}
    if not WINDOWS:
        tapar.add(os.uname().nodename)
    tapar |= mas
    for f in ("deposito.env", "restic-clave", "informes.env"):
        if (CFG / f).exists():
            tapar |= {x.partition("=")[2] or x for x in (CFG / f).read_text().split()}
    for t in sorted((t.strip("\"'") for t in tapar), key=len, reverse=True):
        if len(t) > 2 and t.lower() not in ("steamuser", "user", "usuario"):
            for cod in ("utf-8", "utf-16-le"):
                viejo = t.encode(cod)
                b = re.sub(re.escape(viejo), "".join("x" for _ in range(len(viejo) // (2 if cod != "utf-8" else 1))).encode(cod), b,
                           flags=re.I)
    return b


def datos_pc() -> list[str]:
    r = []
    if WINDOWS:
        import ctypes
        import platform
        import winreg
        r.append(platform.platform())
        for k in range(4):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Class"
                                    rf"\{{4d36e968-e325-11ce-bfc1-08002be10318}}\{k:04d}") as c:
                    r.append("Placa de video: " + " ".join(str(winreg.QueryValueEx(c, n)[0]) for n in ("DriverDesc", "DriverVersion")))
            except OSError:
                pass
        mem = ctypes.create_string_buffer(64)
        struct.pack_into("<I", mem, 0, 64)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(mem)
        r.append(f"Memoria: {struct.unpack_from('<Q', mem, 8)[0] / (1 << 30):.1f} GB")
    else:
        m = re.search(r'^PRETTY_NAME="?([^"\n]+)', Path("/etc/os-release").read_text(), re.M)
        r += [f"{m[1] if m else 'Linux'}, núcleo {os.uname().release}", "Escritorio: " + os.environ.get("XDG_CURRENT_DESKTOP", "?")]
        if shutil.which("lspci"):
            r += ["Placa de video: " + x.partition(": ")[2] for x in subprocess.run(["lspci"], capture_output=True, text=True).stdout.splitlines()
                  if "VGA" in x or "3D controller" in x or "Display controller" in x]
        r.append(f"Memoria: {int(Path('/proc/meminfo').read_text().split()[1]) / (1 << 20):.1f} GB")
    return r


def revisar_archivos(juego: Path, manifest: Path) -> list[str]:
    """Los archivos del parche que faltan en el juego o tienen otro tamaño que en la copia (rápido: sin leer el contenido)."""
    m = json.loads(manifest.read_text())["archivos"]
    faltan, otros = [], []
    for rel, info in m.items():
        f = juego / rel
        if not f.exists():
            faltan.append(rel)
            continue
        e = RAIZ / info["grupo"] / rel
        if e.exists() and e.stat().st_size != f.stat().st_size and rel != "cl.ini":       # cl.ini cambia con la jugabilidad elegida
            otros.append(rel)
    return [f"{len(m)} archivos del parche anotados; faltan {len(faltan)}; con otro tamaño {len(otros)}",
            *(f"  falta {x}" for x in faltan[:200]), *(f"  distinto {x}" for x in otros[:200])]


def cmd_informe(enviar: bool = False):
    """Un .zip en el Escritorio (o enviado, si la persona lo aceptó en el launcher) con lo que hace falta para entender un error. Cada parte se saca por separado: si una falla, sale el resto."""
    try:
        partes, texto, juego, ini = {}, [], None, None

        def parte(titulo, hacer):
            texto.append(f"\n== {titulo}")
            try:
                texto.extend(str(x) for x in hacer() or [])
            except (Exception, SystemExit) as e:  # noqa: BLE001
                texto.append(f"no se pudo: {e!r}")

        def ver_juego():
            nonlocal juego
            mod, juego = instalador()
            r = [str(juego), f"Lugar libre: {shutil.disk_usage(juego).free >> 30} GB",
                 f"{mod.EXE}: {(juego / mod.EXE).stat().st_size} bytes, {hashlib.sha1((juego / mod.EXE).read_bytes()).hexdigest()}"]
            volcados = sorted(juego.glob("*.dmp"), key=lambda f: f.stat().st_mtime, reverse=True)
            r.append(f"Cierres con volcado: {len(volcados)}")
            for f in volcados[:3]:
                if f.stat().st_size < 8 << 20:
                    partes["volcados/" + f.name] = f.read_bytes()
            r += ["En la carpeta del juego: " + ", ".join(sorted(f.name for f in juego.iterdir() if f.suffix != ".dmp"))]
            return r + (revisar_archivos(juego, juego / mod.MANIFEST) if (juego / mod.MANIFEST).exists() else ["El juego no tiene el parche puesto"])

        def ver_perfil():
            nonlocal ini
            ini = ruta_ini()
            if not ini:
                return ["no encuentro la carpeta del perfil"]
            partes["fifasetup.ini"] = ini.read_bytes()
            r = [f"{i}: {'sano' if perfil_sano(f) else 'ROTO'}, {f.stat().st_size} bytes, {time.strftime('%Y-%m-%d %H:%M', time.localtime(f.stat().st_mtime))}"
                 for i, f in enumerate(perfiles_del_juego(ini.parent), 1)]
            return [*r, f"Copias guardadas: {len(copias_perfil())}"]

        def ver_lutris():
            import yaml
            mod, donde = instalador()
            for cfg in mod.configs_lutris(donde):
                d = yaml.safe_load(cfg.read_text()) or {}
                yield f"{cfg.name}: wine {d.get('wine')}, prelaunch {(d.get('system') or {}).get('prelaunch_command')}"

        parte("Versión", lambda: [f"Instalada: {version_local()}", f"Launcher: {VERSION_LAUNCHER}",
                                  f"Copia del parche: {(RAIZ / 'VERSION').read_text().strip() if (RAIZ / 'VERSION').exists() else 'no está'}"])
        if c := envio.codigo(sys.modules[__name__]):
            parte("Último cierre", lambda: [f"código {c[0]}, {time.strftime('%Y-%m-%d %H:%M', time.localtime(c[1]))}"])
        parte("PC", datos_pc)
        parte("Juego", ver_juego)
        parte("Perfil", ver_perfil)
        if not WINDOWS:
            parte("Lutris", ver_lutris)
        for f in (LOG, LOG.with_suffix(".log.1"), BASE / "launcher.log", BASE / "arranque.log", BASE / "mandos.log"):
            if f.exists():
                partes[f.name] = f.read_bytes()[-400_000:]
        partes["informe.txt"] = "\n".join([f"Informe de FIFA 14 Históricos, {time.strftime('%Y-%m-%d %H:%M')}", *texto]).encode()
        dst = escritorio() / f"informe-fifa14-{time.strftime('%Y%m%d-%H%M')}.zip"
        tmp = BASE / "informe.nuevo"
        # los nombres de los perfiles los escribe el jugador (suelen ser el suyo) y están en los registros
        perfiles = {nombre_perfil(f) for f in [*copias_perfil(), *(PERFILES / "apartados").glob("*/Settings *#*"),
                                               *(perfiles_del_juego(ini.parent) if ini else ())]}
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for n in sorted(partes):
                z.writestr(n, sin_datos(partes[n], perfiles))
        envio.marcar(sys.modules[__name__])          # por este cierre ya no se pregunta
        if enviar and (numero := envio.mandar(sys.modules[__name__], tmp)):
            tmp.unlink()
            orden("INFORMEENVIADO", f"Número de informe: {numero}")
            return
        shutil.move(tmp, dst)
        orden("INFORMEOK", f"{'No se pudo enviar. ' if enviar else ''}Quedó en {'tu carpeta personal' if dst.parent == Path.home() else 'el Escritorio'}: {dst.name}")
    except (Exception, SystemExit) as e:  # noqa: BLE001
        log(f"informe: {e!r}")
        orden("INFORMEMAL", str(e)[:150])


def modulo_instalador():
    """El instalador.py que vino con el launcher (bin/) o, si no, el del espejo."""
    import importlib.util
    inst = Path(__file__).resolve().parent / "instalador.py"
    if not inst.exists():
        inst = RAIZ / "scripts/instalador.py"
    spec = importlib.util.spec_from_file_location("instalador", inst)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def instalador():
    if not (CFG / "juego").exists():
        raise RuntimeError("no está anotado dónde está FIFA 14: volvé a abrir el instalador")
    mod = modulo_instalador()
    return mod, mod.resolver_juego((CFG / "juego").read_text(encoding="utf-8").strip())


def cmd_lutris(accion: str):
    mod, juego = instalador()
    if accion == "poner":
        if not mod.configs_lutris(juego):
            sys.exit("FIFA 14 no está en Lutris: no hay dónde poner el launcher.")
        mod.lutris_poner(juego, str(BIN / "arranque.sh"))
    else:
        mod.lutris_quitar(juego)


def cmd_sembrar():
    """Espejo inicial con los archivos ya instalados en el juego (reflink si el disco lo permite)."""
    mod, juego = instalador()
    if not (juego / mod.MANIFEST).exists():
        return
    m = json.loads((juego / mod.MANIFEST).read_text())["archivos"]
    n, enlaces = 0, {}
    for rel, info in m.items():
        if info["grupo"] != "parche":
            continue
        src, dst = juego / rel, RAIZ / "parche" / rel
        if dst.exists() or not src.is_file():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        st = src.stat()
        if st.st_nlink > 1 and st.st_ino in enlaces:      # caras repetidas: enlace duro, ocupan una sola vez
            os.link(enlaces[st.st_ino], dst)
        else:
            mod._clonar(src, dst)
            os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
            enlaces[st.st_ino] = dst
        n += 1
    log(f"espejo sembrado con {n} archivos del juego ({juego})")


def cmd_estado():
    print(f"Carpeta: {BASE}")
    print(f"Juego: {(CFG / 'juego').read_text().strip() if (CFG / 'juego').exists() else 'sin anotar'}")
    print(f"Instalada: {version_local()}")
    try:
        s = ultima()
        print(f"Última publicada: {s['version']} ({s['time'][:16].replace('T', ' ')})")
    except Exception as e:  # noqa: BLE001
        print(f"No se pudo buscar la última versión: {e}")


def cmd_lanzable() -> int:
    """Linux: cómo abrir el juego desde Lutris (lo usa abrir.sh). Escribe "lutris:rungameid/N" y el ícono."""
    import sqlite3
    try:
        mod, juego = instalador()
    except (SystemExit, RuntimeError) as e:
        print(e, file=sys.stderr)
        return 2
    cfg = mod.lutris_principal(juego)
    if not cfg:
        print("FIFA 14 no está en Lutris: agregalo a Lutris, abrilo una vez y volvé a correr esto.", file=sys.stderr)
        return 3
    slug, ident = re.sub(r"-\d+$", "", cfg.stem), None
    for db in (Path.home() / ".local/share/lutris/pga.db", Path.home() / ".var/app/net.lutris.Lutris/data/lutris/pga.db"):
        if db.exists() and ident is None:
            try:
                with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as c:
                    fila = c.execute("select id, slug from games where configpath = ? and installed = 1", (cfg.stem,)).fetchone()
                if fila:
                    ident, slug = fila
            except sqlite3.Error as e:
                log(f"lutris: {e!r}")
    print(f"lutris:rungameid/{ident}" if ident is not None else f"lutris:rungame/{slug}")
    print(f"lutris_{slug}")
    return 0


def cortar(*_):
    for p in EN_MARCHA:
        p.kill()
    os._exit(1)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "comprobar" and not WINDOWS:
        signal.signal(signal.SIGTERM, cortar)
    log(f"--- {cmd}")
    try:
        if cmd == "comprobar":
            cmd_comprobar()
        elif cmd == "actualizar":
            sys.exit(cmd_actualizar())
        elif cmd == "reparar":
            sys.exit(cmd_actualizar(a_fondo=True))
        elif cmd == "informe":
            cmd_informe()
        elif cmd == "informe:enviar":
            cmd_informe(enviar=True)
        elif cmd == "cierre:visto":
            envio.marcar(sys.modules[__name__])
        elif cmd.startswith("ajustes:"):
            cmd_ajustes(cmd[8:])
        elif cmd.startswith("jugabilidad:"):
            poner_jugabilidad(instalador()[1], cmd[12:])
            (CFG / "jugabilidad").write_text(cmd[12:] + "\n")
        elif cmd.startswith("perfil:"):
            cmd_perfil(cmd[7:])
        elif cmd.startswith("partidas:"):
            partidas.orden(sys.modules[__name__], cmd[9:])
        elif cmd == "llaves":
            sys.exit(cmd_llaves())
        elif cmd == "desinstalar":
            sys.exit(cmd_desinstalar("--forzar" in sys.argv))
        elif cmd == "buscar-juego":
            sys.exit(cmd_buscar_juego(sys.argv[2] if len(sys.argv) > 2 else None))
        elif cmd == "lanzable" and not WINDOWS:
            sys.exit(cmd_lanzable())
        elif cmd == "estado":
            cmd_estado()
        elif cmd == "lutris" and len(sys.argv) > 2 and sys.argv[2] in ("poner", "quitar"):
            cmd_lutris(sys.argv[2])
        else:
            print(__doc__)
    except Exception as e:  # noqa: BLE001  el launcher nunca se queda esperando
        log(f"falló: {e!r}")
        orden("ERROR", str(e)[:200])


if __name__ == "__main__":
    main()
