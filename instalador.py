#!/usr/bin/env python3
"""Instalador de FIFA 14 Históricos: archivos sueltos + data4.big/.bh + los índices (.bh) del juego sin las entradas de esos sueltos.

Uso:
    instalador.py estado --juego RUTA/Game
    instalador.py todo-actualizar <carpeta con parche/> --juego RUTA/Game [--a-fondo]
                  instala o actualiza: copia solo lo que cambió y saca lo que ya no está (lo usa el launcher)
    instalador.py todo-desinstalar --juego RUTA/Game [--sin-lutris]
    instalador.py archivo-poner <grupo> <ruta/interna> <archivo> --juego RUTA/Game
    instalador.py carpeta-poner <grupo> <carpeta con estructura de Game/> --juego RUTA/Game
    instalador.py grupo-quitar <grupo> --juego RUTA/Game

- Todo lo que copia queda en Game/.fifa14-historicos.manifest. Si pisa algo, guarda el original en Game/.fifa14-historicos-backup/ y lo
  repone al desinstalar; borra solo las carpetas que creó. El juego vuelve byte a byte a como estaba.
- Nunca pone ni pisa ejecutables, .dll ni .asi: el parche no lleva cargador.
- Lutris: solo el launcher (lo pide motor.py), nunca Wine, DXVK, prefijo ni variables. Guarda la configuración original al lado
  (.antes-fifa14h) y al quitar la repone; lo que se haya cambiado a mano después se respeta.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

try:                      # en Windows (Python incluido con el launcher) no están ni hacen falta: no hay Lutris ni reflink
    import fcntl
except ImportError:
    fcntl = None
try:
    import yaml
except ImportError:
    yaml = None

WINDOWS = os.name == "nt"
EXE = "fifa14-3dm.exe"                          # = juego.EXE_ABRIR (el instalador viaja solo, sin fifatools)
EXE_SOPORTADOS = {29347328: "el del repack", 29351424: "el del repack, modificado"}      # = juego.EXE_SOPORTADOS
OTRA_VERSION = f"este FIFA 14 no es el que hace falta: tiene que tener {EXE} de {' o '.join(f'{n:,}'.replace(',', '.') for n in EXE_SOPORTADOS)} bytes"
INTACTA = "fifa-14-backup-original"             # la copia de la que se lee todo: nunca se instala ahí

LUTRIS_GAMES = [Path.home() / ".local/share/lutris/games", Path.home() / ".config/lutris/games",
                Path.home() / ".var/app/net.lutris.Lutris/data/lutris/games", Path.home() / ".var/app/net.lutris.Lutris/config/lutris/games"]
MANIFEST = ".fifa14-historicos.manifest"
BACKUP = ".fifa14-historicos-backup"
ANTES, PUESTO = ".antes-fifa14h", ".puesto-fifa14h"      # al lado del .yml de Lutris: como estaba y como lo dejamos
PROHIBIDOS = (".exe", ".dll", ".asi")           # lo que el parche nunca lleva


# ---------------------------------------------------------------- utilidades
def carpeta_de_config(cfg: Path) -> Path | None:
    """Carpeta Game (la que tiene fifa14-3dm.exe) a la que apunta una configuración de Lutris."""
    try:
        g = (yaml.safe_load(cfg.read_text()) or {}).get("game") or {}
        exe = Path(str(g.get("exe") or "")).expanduser()
        if not exe.is_absolute():
            exe = Path(str(g.get("prefix") or "")).expanduser() / exe
        for cand in (exe.parent, exe.parent.parent, exe.parent / "Game"):
            if cand.is_absolute() and (cand / EXE).exists():
                return cand
    except (OSError, yaml.YAMLError, AttributeError):
        pass
    return None


def configs_lutris(juego: Path | None = None) -> list[Path]:
    """Configuraciones de Lutris que abren FIFA 14 (las de `juego`, si se indica)."""
    out = []
    if WINDOWS:
        return out
    if yaml is None:
        sys.exit("Falta PyYAML (python3-pyyaml).")
    for d in LUTRIS_GAMES:
        for cfg in sorted(d.glob("*.yml")):
            c = carpeta_de_config(cfg)
            if c and (juego is None or c.resolve() == juego.resolve()):
                out.append(cfg)
    return out


def juegos_en_disco() -> list[Path]:
    """Busca los FIFA 14 que sirven en la carpeta personal y en los discos montados (hasta 7 niveles)."""
    vistos: dict[Path, Path] = {}
    bases = [Path.home(), Path("/run/media"), Path("/var/mnt"), Path("/mnt")]
    if WINDOWS:
        bases = [Path(f"{c}:/") for c in "CDEFGHIJKLMNOPQRSTUVWXYZ" if Path(f"{c}:/").exists()]
    for base in bases:
        for raiz, dirs, archivos in os.walk(base, onerror=lambda e: None):
            if len(Path(raiz).relative_to(base).parts) >= 7:
                dirs[:] = []
            dirs[:] = [x for x in dirs if x not in ("proc", "dosdevices", "compatibilitytools.d", "node_modules", ".git", ".cache", "drive_c/windows",
                                                     "Windows", "ProgramData", "$Recycle.Bin", "System Volume Information", "WinSxS")
                       and x != INTACTA and not x.startswith(".Trash") and not os.path.islink(os.path.join(raiz, x))]
            if EXE in archivos and (Path(raiz) / EXE).stat().st_size in EXE_SOPORTADOS:
                vistos.setdefault(Path(raiz).resolve(), Path(raiz))
    return list(vistos.values())


def buscar_juegos() -> list[Path]:
    """Los FIFA 14 de Lutris o, si no hay ninguno, los que estén en los discos."""
    casos = {c.resolve(): c for c in (carpeta_de_config(x) for x in configs_lutris()) if c}
    return list(casos.values()) or juegos_en_disco()


def resolver_juego(arg: str | None) -> Path:
    if not arg:                 # nunca elegir solo el juego del usuario: motor.py buscar-juego lo busca y lo deja anotado
        sys.exit("Indicá la carpeta Game con --juego.")
    g = Path(arg).expanduser()
    if (g / MANIFEST).exists():      # ya tiene el parche: se puede actualizar y quitar aunque el usuario haya cambiado su ejecutable
        return g
    if not (g / EXE).exists() and not (g / "fifa14.exe").exists():
        sys.exit("No encuentro la carpeta Game de FIFA 14 (pasala con --juego).")
    if INTACTA in g.resolve().parts:
        sys.exit(f"{INTACTA} es la copia intacta: ahí no se instala.")
    if not (g / EXE).exists() or (g / EXE).stat().st_size not in EXE_SOPORTADOS:
        sys.exit(OTRA_VERSION[0].upper() + OTRA_VERSION[1:])
    return g


def juego_abierto(juego: Path | None = None) -> bool:
    """¿Está abierto FIFA 14? Con `juego`, no cuenta el que corre en otra carpeta (una copia de pruebas, por ejemplo)."""
    exes = (EXE, "fifa14.exe")
    def otro(p: Path) -> bool:
        try:
            cwd = (p / "cwd").resolve(strict=True)
            return juego is not None and (cwd / EXE).exists() and cwd != juego.resolve()
        except OSError:
            return False
    if WINDOWS:
        try:                      # por nombre exacto: el launcher también empieza con "fifa14"
            r = subprocess.run(["tasklist", "/nh"], capture_output=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired):
            return False
        return any(x.strip().lower().startswith(e.encode()) for x in r.stdout.splitlines() for e in exes)
    for p in Path("/proc").glob("[0-9]*"):
        try:
            nombres = ((p / "comm").read_text().strip().lower().encode(), (p / "cmdline").read_bytes().split(b"\0")[0].lower())
            if any(n.endswith(e.encode()) for n in nombres for e in exes) and not otro(p):
                return True
        except OSError:
            pass
    return False


class Manifest:
    def __init__(self, juego: Path):
        self.juego = juego
        self.path = juego / MANIFEST
        self.enlaces: dict[int, Path] = {}
        self.data = json.loads(self.path.read_text()) if self.path.exists() else {"archivos": {}}

    def anotar_carpetas(self, d: Path):
        """Anota las que todavía no están: al quitar se borran esas y ninguna otra."""
        mias = self.data.setdefault("carpetas", [])
        while not d.exists():
            if (rel := d.relative_to(self.juego).as_posix()) not in mias:
                mias.append(rel)
            d = d.parent

    def limpiar_carpetas(self):
        """Saca las carpetas nuestras que quedaron vacías."""
        quedan = []
        for rel in sorted(self.data.get("carpetas", []), key=lambda r: -r.count("/")):
            d = self.juego / rel
            if d.is_dir() and any(d.iterdir()):
                quedan.append(rel)
            elif d.is_dir():
                d.rmdir()
        self.data["carpetas"] = quedan
        for f in [*self.juego.glob(".prueba-*"), *(self.juego / BACKUP).rglob("*.copiando")]:      # de una vez que se cortó
            f.unlink()
        _borrar_vacias(self.juego / BACKUP)

    def guardar(self):
        if self.data["archivos"]:
            tmp = self.path.with_name(self.path.name + ".nuevo")
            tmp.write_text(json.dumps(self.data, indent=1, ensure_ascii=False))
            os.replace(tmp, self.path)
        else:
            self.path.unlink(missing_ok=True)
            self.path.with_name(self.path.name + ".nuevo").unlink(missing_ok=True)      # de una vez que se cortó

    def copiar(self, rel: str, contenido: bytes, grupo: str):
        dst = self.juego / rel
        if dst.suffix.lower() in PROHIBIDOS:
            sys.exit(f"{rel}: el parche nunca pone ni pisa ejecutables, .dll ni .asi")
        bk, info = self.juego / BACKUP / rel, self.data["archivos"].get(rel)
        # anotado con respaldo pero sin él: una desinstalación cortada ya lo repuso, así que lo que hay es el original
        if dst.exists() and (not info or info["respaldado"] and not bk.exists()):
            bk.parent.mkdir(parents=True, exist_ok=True)
            if not bk.exists():          # si ya está, es de una instalación cortada: esa es la original
                tmp = bk.with_name(bk.name + ".copiando")
                _clonar(dst, tmp)
                shutil.copystat(dst, tmp)
                os.replace(tmp, bk)
            respaldado = True
            self.data["archivos"][rel] = {"grupo": grupo, "respaldado": True}
            self.guardar()
        else:
            respaldado = self.data["archivos"].get(rel, {}).get("respaldado", False)
        self.anotar_carpetas(dst.parent)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            dst.unlink()             # puede ser un enlace duro compartido: nunca escribir encima
        if isinstance(contenido, Path):
            self._copiar_archivo(contenido, dst)
        else:
            dst.write_bytes(contenido)
        self.data["archivos"][rel] = {"grupo": grupo, "respaldado": respaldado}

    def _copiar_archivo(self, src: Path, dst: Path):
        """Copia conservando los enlaces duros (las caras repetidas ocupan disco una sola vez)."""
        st = src.stat()
        primero = self.enlaces.get(st.st_ino) if st.st_nlink > 1 else None
        if primero:
            try:
                os.link(primero, dst)
                return
            except OSError:
                pass
        _clonar(src, dst)
        os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))   # misma fecha que el origen: todo-actualizar compara rápido
        if st.st_nlink > 1:
            self.enlaces.setdefault(st.st_ino, dst)

    def quitar(self, rel: str):
        dst, bk = self.juego / rel, self.juego / BACKUP / rel
        if self.data["archivos"][rel]["respaldado"]:
            if bk.exists():              # si no está, una desinstalación cortada ya repuso el original
                os.replace(bk, dst)
        else:
            dst.unlink(missing_ok=True)
        del self.data["archivos"][rel]

    def quitar_grupo(self, grupo: str) -> int:
        n = 0
        for rel, info in list(self.data["archivos"].items()):
            if info["grupo"] != grupo:
                continue
            self.quitar(rel)
            n += 1
        self.limpiar_carpetas()
        return n


FICLONE = 0x40049409


def _clonar(src: Path, dst: Path):
    """En btrfs/xfs la copia es un reflink: instantánea y sin ocupar disco de más. Si no se puede, copia normal."""
    try:
        if fcntl is None:
            raise OSError
        with open(src, "rb") as f, open(dst, "wb") as g:
            fcntl.ioctl(g.fileno(), FICLONE, f.fileno())
        return
    except OSError:
        pass
    shutil.copyfile(src, dst)


def _hay_reflink(src: Path, carpeta: Path) -> bool:
    """¿Copiar de src a esa carpeta no ocupa lugar?"""
    t = carpeta / f".prueba-{os.getpid()}"
    try:
        with open(src, "rb") as f, open(t, "wb") as g:
            fcntl.ioctl(g.fileno(), FICLONE, f.fileno())
        return True
    except (OSError, AttributeError):
        return False
    finally:
        t.unlink(missing_ok=True)


def _igual(src: Path, dst: Path, a_fondo: bool = False) -> bool:
    """¿dst ya tiene el contenido de src? Por tamaño y fecha; si la fecha difiere, compara los bytes (y deja la fecha igualada).
    a_fondo: compara siempre los bytes (un disco que falla rompe el contenido sin tocar la fecha)."""
    try:
        a, b = src.stat(), dst.stat()
    except FileNotFoundError:
        return False
    if a.st_size != b.st_size:
        return False
    if a.st_mtime_ns == b.st_mtime_ns and not a_fondo:
        return True
    with open(src, "rb") as f, open(dst, "rb") as g:
        while True:
            x, y = f.read(1 << 20), g.read(1 << 20)
            if x != y:
                return False
            if not x:
                break
    os.utime(dst, ns=(b.st_atime_ns, a.st_mtime_ns))
    return True


def _borrar_vacias(d: Path):
    """Las carpetas vacías de adentro de d, y d si queda vacía."""
    if d.exists():
        for sub in sorted((x for x in d.rglob("*") if x.is_dir()), key=lambda p: -len(p.parts)):
            if not any(sub.iterdir()):
                sub.rmdir()
        if not any(d.iterdir()):
            d.rmdir()


# ---------------------------------------------------------------- Lutris: poner lo nuestro y poder volver exactamente a lo de antes
def _yml(b: bytes) -> dict:
    return yaml.safe_load(b.decode()) or {}


def _volver(ahora, puesto, antes):
    """Lo de ahora sin lo que pusimos: cada valor que sigue como lo dejamos vuelve al de antes; lo que tocó el usuario queda."""
    if not (isinstance(ahora, dict) and isinstance(puesto, dict)):
        return antes if ahora == puesto else ahora
    antes, d = antes if isinstance(antes, dict) else {}, {}
    for k in [*ahora, *(k for k in antes if k not in ahora and k not in puesto)]:      # las que sacamos nosotros vuelven
        if k not in ahora:
            d[k] = antes[k]
        elif k not in puesto:
            d[k] = ahora[k]
        elif ahora[k] != puesto[k] or k in antes:
            d[k] = _volver(ahora[k], puesto[k], antes.get(k))
    return d


def lutris_original(cfg: Path) -> bytes:
    """El .yml sin nada nuestro."""
    ahora, antes, puesto = cfg.read_bytes(), cfg.with_name(cfg.name + ANTES), cfg.with_name(cfg.name + PUESTO)
    if not (antes.exists() and puesto.exists()):
        return ahora
    if ahora == puesto.read_bytes():
        return antes.read_bytes()
    d = _volver(_yml(ahora), _yml(puesto.read_bytes()), _yml(antes.read_bytes()))
    return antes.read_bytes() if d == _yml(antes.read_bytes()) else yaml.safe_dump(d, sort_keys=False, allow_unicode=True).encode()


def _pisar(f: Path, b: bytes):
    tmp = f.with_name(f.name + ".nuevo")
    tmp.write_bytes(b)
    if f.exists():
        shutil.copymode(f, tmp)
    os.replace(tmp, f)


def _abre_config(d: dict) -> bool:
    return str((d.get("game") or {}).get("exe") or "").lower().replace("\\", "/").endswith("fifasetup/fifaconfig.exe")


def lutris_principal(juego: Path) -> Path | None:
    """La entrada de Lutris con la que se juega: la que abre fifa14-3dm.exe y, si hay varias, la del prefijo donde está."""
    def orden(cfg: Path):
        d = _yml(lutris_original(cfg))
        prefijo = Path(str((d.get("game") or {}).get("prefix") or "/nada")).expanduser().resolve()
        return _abre_config(d), Path(str((d.get("game") or {}).get("exe"))).name != EXE, prefijo not in juego.resolve().parents, cfg.name
    return min(configs_lutris(juego), key=orden, default=None)


def lutris_poner(juego: Path, launcher: str):
    """Que las entradas de Lutris de este juego corran `launcher` antes de abrirlo, y que las que abrían fifaconfig.exe abran el juego.
    Nada más: ni Wine, ni DXVK, ni prefijo, ni variables (la configuración del usuario es la única con la que el juego anda)."""
    listos = []
    for cfg in configs_lutris(juego):         # primero se arman todas: si una no se puede, no se toca ninguna
        base = lutris_original(cfg)
        d = _yml(base)
        sis = d["system"] = d.get("system") or {}
        if sis.get("prelaunch_command"):
            sys.exit(f"{cfg.name} ya tiene otro script antes de lanzar ({sis['prelaunch_command']}): no lo piso.")
        sis["prelaunch_command"], sis["prelaunch_wait"] = launcher, True
        if _abre_config(d):
            g = d["game"]
            g["exe"] = str(carpeta_de_config(cfg) / EXE)
            if Path(str(g.get("working_dir") or "")).name == "fifasetup":      # el juego busca sus archivos desde ahí
                g["working_dir"] = str(Path(g["working_dir"]).parent)
        listos.append((cfg, base, d))
    for cfg, base, d in listos:
        antes, puesto = cfg.with_name(cfg.name + ANTES), cfg.with_name(cfg.name + PUESTO)
        if d == _yml(cfg.read_bytes()):
            print(f"Lutris: {cfg.name} ya estaba bien")
            continue
        nuevo = yaml.safe_dump(d, sort_keys=False, allow_unicode=True).encode()
        _pisar(antes, base)
        _pisar(puesto, nuevo)
        _pisar(cfg, nuevo)
        print(f"Lutris: {cfg.name} listo, con el launcher")


def lutris_quitar_de(cfg: Path):
    base = lutris_original(cfg)
    if base != cfg.read_bytes():
        _pisar(cfg, base)
    for suf in (ANTES, PUESTO):
        cfg.with_name(cfg.name + suf).unlink(missing_ok=True)


def lutris_quitar(juego: Path):
    """Todas las entradas que tocamos de este juego quedan como estaban."""
    if WINDOWS or yaml is None:
        return
    for d in LUTRIS_GAMES:
        for antes in sorted(d.glob("*.yml" + ANTES)):
            cfg = antes.with_name(antes.name[:-len(ANTES)])
            if not cfg.exists():              # la borraron de Lutris
                antes.unlink()
                cfg.with_name(cfg.name + PUESTO).unlink(missing_ok=True)
            elif (any(c and c.resolve() == juego.resolve() for c in map(carpeta_de_config, (cfg, antes)))
                  or str((_yml(antes.read_bytes()).get("game") or {}).get("exe")).startswith(f"{juego}/")):      # el juego ya no está
                lutris_quitar_de(cfg)
                print(f"Lutris: {cfg.name} quedó como estaba")


# ---------------------------------------------------------------- comandos
def cmd_estado(a):
    juego = resolver_juego(a.juego)
    tam = (juego / EXE).stat().st_size if (juego / EXE).exists() else 0
    print(f"Juego: {juego}  ({EXE}: {tam} bytes, {EXE_SOPORTADOS.get(tam, 'no es ninguno de los conocidos')})")
    for cfg in configs_lutris(juego):
        print(f"Lutris {cfg.name}: {'con' if cfg.with_name(cfg.name + PUESTO).exists() else 'sin'} el launcher")
    m = Manifest(juego)
    grupos: dict[str, int] = {}
    for info in m.data["archivos"].values():
        grupos[info["grupo"]] = grupos.get(info["grupo"], 0) + 1
    print("Instalado:", ", ".join(f"{g} ({n} archivos)" for g, n in grupos.items()) or "nada")


def cmd_archivo_poner(a):
    juego = resolver_juego(a.juego)
    m = Manifest(juego)
    m.copiar(a.ruta.replace("\\", "/").lstrip("/"), Path(a.archivo).read_bytes(), a.grupo)
    m.guardar()
    print(f"[{a.grupo}] {a.ruta} <- {a.archivo}")


def _filas_bh(datos: bytes) -> set[bytes]:
    """Las entradas de un índice "ViV4": posición, tamaño y hash64 del nombre, 20 bytes cada una."""
    if datos[:4] != b"ViV4":
        raise ValueError("no es un .bh")
    return {datos[16 + 20 * i:36 + 20 * i] for i in range(struct.unpack(">I", datos[8:12])[0])}


def bh_es_parte(nuevo: bytes, original: bytes) -> bool:
    """Cada entrada del .bh nuevo está igual (posición, tamaño, nombre) en el del juego: es el mismo .big con entradas de menos."""
    try:
        return _filas_bh(nuevo) <= _filas_bh(original)
    except ValueError:
        return False


def revisar_bh(base: Path, juego: Path, m: Manifest):
    """Antes de tocar nada: un .bh del parche tiene que ser el del juego con entradas de menos o venir con su .big (data4). Si no, el juego leería
    cualquier cosa del .big."""
    def original(rel: str) -> Path:
        bk = juego / BACKUP / rel
        return bk if m.data["archivos"].get(rel, {}).get("respaldado") and bk.exists() else juego / rel
    for f in sorted([*base.rglob("*.bh"), *base.rglob("*.big")]):
        rel, par = f.relative_to(base).as_posix(), f.with_suffix(".big" if f.suffix == ".bh" else ".bh")
        if f.suffix == ".big":                 # los .big sueltos de la interfaz no llevan índice
            if not par.exists() and original(par.relative_to(base).as_posix()).exists():
                sys.exit(f"{rel} viene sin su índice (.bh): no se instala nada")
        elif par.exists():
            tam = par.stat().st_size
            if any(sum(struct.unpack(">II", x[:8])) > tam for x in _filas_bh(f.read_bytes())):
                sys.exit(f"{rel} no corresponde a {par.name}: no se instala nada")
        elif not original(rel).exists() or not bh_es_parte(f.read_bytes(), original(rel).read_bytes()):
            sys.exit(f"{rel}: los archivos de este juego no son los originales de FIFA 14 (¿otro parche?): no se instala nada")


def revisar_parche(base: Path, juego: Path, m: Manifest):
    if malos := [f.name for f in base.rglob("*") if f.suffix.lower() in PROHIBIDOS]:
        sys.exit(f"El parche no puede traer ejecutables ni .dll ni .asi ({', '.join(malos[:5])}): no se instala nada")
    revisar_bh(base, juego, m)


def cmd_carpeta_poner(a):
    juego = resolver_juego(a.juego)
    m = Manifest(juego)
    base = Path(a.carpeta)
    revisar_parche(base, juego, m)
    n = 0
    for f in sorted(base.rglob("*")):
        if f.is_file():
            m.copiar(f.relative_to(base).as_posix(), f, a.grupo)
            n += 1
    m.guardar()
    print(f"[{a.grupo}] {n} archivos instalados desde {base}")


def cmd_grupo_quitar(a):
    juego = resolver_juego(a.juego)
    m = Manifest(juego)
    print(f"quitados {m.quitar_grupo(a.grupo)} archivos del grupo {a.grupo}")
    m.guardar()


def cmd_todo_actualizar(a):
    """Lleva el juego a la versión de <carpeta> tocando solo lo que cambió.
    Imprime 'progreso N' (0-100) para el launcher."""
    juego = resolver_juego(a.juego)
    base = Path(a.carpeta)
    raiz = base / "parche"
    nuevos = {f.relative_to(raiz).as_posix(): f for f in sorted(raiz.rglob("*")) if f.is_file()}
    if not nuevos:
        sys.exit(f"{base} está vacía o incompleta.")
    m = Manifest(juego)
    falta = 0
    if not _hay_reflink(next(iter(nuevos.values())), juego):
        ya = {r for r, i in m.data["archivos"].items() if i["grupo"] == "parche" and (juego / r).exists()}
        falta = sum({(st := f.stat()).st_ino: st.st_size for r, f in nuevos.items() if r not in ya}.values())
    if shutil.disk_usage(juego).free < falta + (1 << 30):
        sys.exit(f"Hacen falta {(falta >> 30) + 2} GB libres en el disco del juego.")
    revisar_parche(raiz, juego, m)
    archivos = m.data["archivos"]
    cambiados = sacados = 0
    try:
        viejos = [r for r, i in archivos.items() if i["grupo"] == "parche" and r not in nuevos]
        for rel in viejos:                     # lo que la versión nueva ya no trae
            m.quitar(rel)
        sacados = len(viejos)
        # anotar antes lo que se va a agregar: si se corta, desinstalar sabe sacarlo
        for rel in nuevos:
            if rel not in archivos and not (juego / rel).exists():
                archivos[rel] = {"grupo": "parche", "respaldado": False}
        for d in {(juego / rel).parent for rel in nuevos}:
            m.anotar_carpetas(d)
        m.guardar()
        total, ultimo = len(nuevos), -1
        for n, (rel, src) in enumerate(nuevos.items(), 1):
            if not (archivos.get(rel, {}).get("grupo") == "parche" and _igual(src, juego / rel, a.a_fondo)):
                m.copiar(rel, src, "parche")
                cambiados += 1
            pct = n * 100 // total
            if pct != ultimo:
                print(f"progreso {pct}", flush=True)
                ultimo = pct
                m.guardar()              # si se corta la luz, se sabe qué quedó puesto
        m.limpiar_carpetas()
    finally:
        m.guardar()
    print(f"Juego: {juego}")
    print(f"Actualizado: {cambiados} archivos nuevos o cambiados, {sacados} quitados, {total - cambiados} ya estaban")


def cmd_todo_desinstalar(a):
    juego = resolver_juego(a.juego)
    m = Manifest(juego)
    n = sum(m.quitar_grupo(g) for g in sorted({i["grupo"] for i in m.data["archivos"].values()}))
    m.guardar()
    print(f"Quitados {n} archivos. El juego quedó como antes del parche.")
    if not a.sin_lutris:
        lutris_quitar(juego)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for nombre in ("estado", "archivo-poner", "grupo-quitar", "carpeta-poner", "todo-actualizar", "todo-desinstalar"):
        p = sub.add_parser(nombre)
        p.add_argument("--juego")
        if nombre in ("archivo-poner", "grupo-quitar", "carpeta-poner"):
            p.add_argument("grupo")
        if nombre == "todo-desinstalar":
            p.add_argument("--sin-lutris", action="store_true")
        if nombre in ("carpeta-poner", "todo-actualizar"):
            p.add_argument("carpeta")
        if nombre == "todo-actualizar":
            p.add_argument("--a-fondo", action="store_true", help="comparar el contenido de cada archivo y reponer los dañados")
        if nombre == "archivo-poner":
            p.add_argument("ruta")
            p.add_argument("archivo")
    a = ap.parse_args()
    if a.cmd != "estado" and juego_abierto(Path(a.juego) if a.juego else None):
        sys.exit("FIFA 14 está abierto: cerralo antes de instalar o quitar archivos.")
    {"estado": cmd_estado, "archivo-poner": cmd_archivo_poner, "grupo-quitar": cmd_grupo_quitar, "carpeta-poner": cmd_carpeta_poner,
     "todo-actualizar": cmd_todo_actualizar, "todo-desinstalar": cmd_todo_desinstalar}[a.cmd](a)


if __name__ == "__main__":
    main()
