#!/usr/bin/env python3
"""Linux: pone el modo de 7 mandos cuando se abre FIFA 14 (docs/mandos.md). Lo deja de fondo arranque.sh, justo antes del juego.

    mandos.py [--mirar | --solo-publico] [--programa siete-mandos.exe] [--registro archivo] [carpeta Game]     sin carpeta, la de config/juego

Espera a que Lutris abra fifa14-3dm.exe de ESA carpeta y corre siete-mandos.exe con el mismo Wine, el mismo prefijo y las mismas variables que tiene el
juego, copiados del proceso: no se elige ni se cambia nada de Wine. Adentro de Wine puede escribir en la memoria del juego sin permisos del sistema.
Si algo no sale, el juego sigue como siempre. Para apagar los 7 mandos: crear el archivo `sin-siete-mandos` en ~/.local/share/fifa14-historicos;
el arreglo del público (docs/defectos-visuales.md) se pone igual."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(os.environ.get("FIFA14H_BASE") or Path.home() / ".local/share/fifa14-historicos")
EXE, ESPERA = "fifa14-3dm.exe", 180


def en_linux(arg: str, env: dict) -> str:
    """ruta de Windows -> la del disco, por las unidades del prefijo"""
    if len(arg) > 2 and arg[1] == ":" and arg[2] in "\\/":
        return str(Path(env.get("WINEPREFIX") or Path.home() / ".wine") / "dosdevices" / arg[:2].lower() / arg[3:].replace("\\", "/"))
    return arg


def buscar(exe: Path) -> tuple[int, str, dict] | None:
    """(pid, wine, entorno) del primer proceso que es Wine abriendo ese juego, o el juego ya abierto"""
    for p in Path("/proc").glob("[0-9]*"):
        try:
            args = [os.fsdecode(a) for a in (p / "cmdline").read_bytes().split(b"\0")]
            if not any(a.lower().endswith(EXE) for a in args[:3]):
                continue
            env = dict(v.split("=", 1) for v in os.fsdecode((p / "environ").read_bytes()).split("\0") if "=" in v)
            por_wine = os.path.basename(args[0]).startswith("wine")       # gamescope, env o sh también llevan la ruta, pero no el entorno del juego
            for a in args[1:3] if por_wine else args[:1]:
                if a.lower().endswith(EXE) and os.path.samefile(en_linux(a, env), exe):
                    wine = args[0].replace("-preloader", "") if por_wine else env.get("WINE") or env.get("WINELOADER") or ""
                    wine = shutil.which(wine, path=env.get("PATH")) if wine else None
                    return int(p.name), wine or "", env
        except (OSError, ValueError):
            pass
    return None


def steam_sin_avisar(env: dict) -> bool:
    """modo juego (o Big Picture) abierto y el juego sin la variable de Steam: Lutris ya estaba abierto de antes. Los mandos virtuales de Steam no se ven"""
    if env.get("SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD") == "1":
        return False
    for p in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            args = p.read_bytes().split(b"\0")
        except OSError:
            continue
        if os.path.basename(args[0]) == b"steam" and b"-gamepadui" in args:      # -steamdeck no sirve: Bazzite lo pone también en el escritorio
            return True
    return False


def main() -> int:
    if (mj := BASE / "bin/modo_juego.py").is_file() and "--programa" not in sys.argv:       # recién actualizado: el arranque.sh que está corriendo es el viejo y no lo llama
        subprocess.run([sys.executable, str(mj), "poner"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    args, op = sys.argv[1:], {"--programa": str(BASE / "bin/siete-mandos.exe"), "--registro": str(BASE / "mandos.log")}
    mirar = "--mirar" in args
    solo_publico = "--solo-publico" in args or "--programa" not in args and (BASE / "sin-siete-mandos").exists()
    args = [a for a in args if a not in ("--mirar", "--solo-publico")]
    for o in op:
        if o in args:
            i = args.index(o)
            op[o] = args[i + 1]
            del args[i:i + 2]
    with open(op["--registro"], "w", encoding="utf-8") as reg:
        def anotar(s): print(s, file=reg, flush=True)  # noqa: E704
        anotar(time.strftime("=== %Y-%m-%d %H:%M:%S"))
        if solo_publico:
            anotar("7 mandos apagados: solo el arreglo del público")
        if not Path(op["--programa"]).is_file():
            anotar(f"falta {op['--programa']}")
            return 1
        try:
            exe = Path(args[0] if args else (BASE / "config/juego").read_text(encoding="utf-8").strip()) / EXE
        except OSError:
            anotar("no está anotado dónde está el juego")
            return 1
        fin = time.monotonic() + ESPERA
        while not (hay := buscar(exe)):
            if time.monotonic() > fin or not (exe.parent.is_dir() and Path(op["--registro"]).exists()):      # también si desinstalaron mientras tanto
                anotar("el juego no se abrió")
                return 1
            time.sleep(0.02)
        pid, wine, env = hay
        # Proton (umu) corre en su propia caja: entrar ahí con otro programa no está probado, así que no se intenta
        if not wine or not os.path.basename(wine).startswith("wine"):
            anotar(f"no se sabe con qué Wine se abrió ({wine or 'nada'}): queda el modo de siempre")
            return 1
        try:
            anotar(f"ptrace_scope {Path('/proc/sys/kernel/yama/ptrace_scope').read_text().strip()}")
        except OSError:
            pass
        anotar(f"juego en el proceso {pid}, {wine}")
        if steam_sin_avisar(env):
            anotar("el juego no recibió las variables de Steam (¿Lutris ya estaba abierto?): los mandos que pasan por Steam pueden faltar. Cerrar Lutris y abrir de nuevo")
        try:
            r = subprocess.run([wine, op["--programa"], *(["--mirar"] if mirar else ["--solo-publico"] if solo_publico else [])], env=env, cwd=Path(op["--programa"]).parent,
                               stdin=subprocess.DEVNULL, stdout=reg, stderr=subprocess.DEVNULL, timeout=ESPERA + 60).returncode
        except (OSError, subprocess.TimeoutExpired) as e:
            anotar(f"no se pudo: {e!r}")
            return 1
        anotar(f"terminó con {r}")
        return r


if __name__ == "__main__":
    sys.exit(main())
