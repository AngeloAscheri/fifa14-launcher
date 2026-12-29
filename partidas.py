#!/usr/bin/env python3
"""Partidas guardadas (torneos, carreras y planteles editados) que sobreviven a una actualización del parche.

Por qué se rompen: la partida lleva adentro 29 a 33 tablas de la base (jugadores, equipos, planteles...) y el juego, antes de leerla, calcula
cuánto tiene que medir con la base que tiene puesta. Con una fila de más o de menos el tamaño no coincide y dice que está dañada. Agrandarla no
alcanza: los nombres de los jugadores no viajan en la partida, y cambian de número de una versión a otra (docs/plan-partidas-guardadas.md).

Lo que hace: cada partida se anota con los datos con los que se hizo (huella de la base y los torneos). Antes de actualizar se guardan esos datos,
una sola vez por versión y solo si hay partidas que los usan. Las partidas de otra versión salen de la carpeta del juego, así no aparecen como
dañadas ni el juego ofrece borrarlas, y vuelven cuando se eligen sus datos ("usar"). Lo demás del parche (caras, camisetas, estadios) no se toca.

Lo usa motor.py:   avisar(M) al abrir   antes(M) y despues(M) alrededor de una actualización   orden(M, "usar:HUELLA" | "nueva" |
"recuperar:COPIA")   devolver(M) al desinstalar.   M es el módulo motor.

    BASE/partidas/registro.json         con qué datos se hizo cada partida, y qué datos trae la versión instalada
                  datos/HUELLA/         info.json y archivos/ (los de DATOS, con su ruta)
                  apartadas/HUELLA/     las partidas que esperan sus datos
                  copias/VERSION-HUELLA/  copia comprimida de cada partida, las últimas COPIAS_POR_PARTIDA de cada nombre
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
import struct
import time
import zlib
from pathlib import Path

try:
    import fcntl
except ImportError:              # Windows
    fcntl = None

# ---------------------------------------------------------------- lo único distinto entre FIFA 13 y FIFA 14
JUEGO = "FIFA 14"
# Filas libres que el juego agrega a cada tabla al guardar (torneos y planteles), medidas con partidas hechas con bases conocidas.
RESERVA = {"CZUM": 3932, "RrqT": 4009, "ZrAO": 980, "LbKk": 632, "rIsB": 1423, "DFeB": 634, "Knen": 222}
DATOS_PROPIOS = ()               # los textos van adentro de data4.big


def abierto(mod, juego: Path) -> bool:
    return mod.juego_abierto(juego)


# ---------------------------------------------------------------- igual en los dos
ESENCIALES = ("data/db/fifa_ng_db.db", "dlc/dlc_FootballCompEng/dlc/FootballCompEng/data/compdata/*.txt")
CARRERA = "dlc/dlc_FootballCompEng/dlc/FootballCompEng/data/**/*"        # torneos, .ini y guiones de la carrera: sin los suyos, sale dañada
INDICES = ("*.bh", "data/ui/imgAssets/heads/*.bh")               # qué archivos del juego original quedan ocultos: se combinan (indice)
DATOS = (*ESENCIALES, CARRERA, "data4.big", *INDICES, *DATOS_PROPIOS)      # data4: escudos, fotos y textos de los equipos de esa versión
RESERVA_FIJA = {"lyxL": 64, "qdZF": 64, "kISL": 60, "onMQ": 5, "FroO": 5, "mDGw": 76, "TKgq": 700}      # también en las carreras
PERFIL = ("bBVN", "JVoI")        # canciones: si cambia la cantidad, el que sale dañado es el perfil
TIPOS = {b"SaveType_Tourna": "torneo", b"SaveType_Career": "carrera", b"SaveType_Squads": "planteles"}
CABECERA = 0x2C
AJUSTES = 0x234C                  # en el perfil: 123 números, en el orden de los ajustes del juego
COPIAS_POR_PARTIDA = 3


# ---------------------------------------------------------------- formato
def filas(d: bytes, o: int = 0) -> dict[str, int]:
    """{tabla: filas} de una base t3db (las de una partida cuentan también las libres)."""
    n = struct.unpack_from("<I", d, o + 16)[0]
    base, r = o + 28 + 8 * n, {}
    for i in range(n):
        corto, donde = struct.unpack_from("<4sI", d, o + 24 + 8 * i)
        r[corto.decode("latin-1")] = struct.unpack_from("<H", d, base + donde + 16)[0]
    return r


def tipo(b: bytes) -> str | None:
    """Tipo de partida, o None si no es una o está dañada: CRC32 de 0x2C al final, guardado en 0x10."""
    t = TIPOS.get(b[:15])
    return t if t and len(b) > CABECERA and zlib.crc32(b[CABECERA:]) == struct.unpack_from("<I", b, 16)[0] else None


def filas_partida(b: bytes) -> dict[str, int]:
    """Las de la base de equipos y jugadores que va adentro ({} si no se encuentra)."""
    o = 0
    while (o := b.find(b"DB\0\x08\0\0\0\0", o)) >= 0:
        try:
            if o + struct.unpack_from("<I", b, o + 8)[0] <= len(b) and "lyxL" in (f := filas(b, o)):
                return f
        except struct.error:
            pass
        o += 4
    return {}


def hecha_con(b: bytes, base: dict[str, int]) -> bool:
    """¿La partida pudo hacerse con una base de esas filas? Si no, el juego la da por dañada."""
    mias = filas_partida(b)
    reserva = RESERVA_FIJA if b.startswith(b"SaveType_Career") else RESERVA_FIJA | RESERVA
    return bool(mias) and all(mias.get(t, 0) - n == base.get(t) for t, n in reserva.items())


def de_noche(b: bytes) -> bytes | None:
    """El perfil con los partidos a las 21:00, si todavía tiene las 15:00 de fábrica (docs/clima.md). None si no hay nada que cambiar."""
    if b[:15] != b"SaveType_Settin" or len(b) < AJUSTES + 4 * 123 or zlib.crc32(b[CABECERA:]) != struct.unpack_from("<I", b, 16)[0]:
        return None
    a = struct.unpack_from("<123i", b, AJUSTES)          # 0 minutos por tiempo, 1 dificultad, 4 horario, 5 clima, 94 hora, 95 estación
    if not (0 <= a[1] <= 6 and 0 <= a[4] <= 5 and 0 <= a[5] <= 3 and a[94] == 1500 and 0 <= a[95] <= 4):
        return None
    n = bytearray(b)
    struct.pack_into("<i", n, AJUSTES + 4 * 94, 2100)
    struct.pack_into("<I", n, 16, zlib.crc32(n[CABECERA:]))
    return bytes(n)


# ---------------------------------------------------------------- archivos
def clonar(a: Path, b: Path):
    """En btrfs/xfs no ocupa lugar hasta que el original cambia. Con la fecha del original: el instalador compara por tamaño y fecha."""
    try:
        if fcntl is None:
            raise OSError
        with open(a, "rb") as f, open(b, "wb") as g:
            fcntl.ioctl(g.fileno(), 0x40049409, f.fileno())
    except OSError:
        shutil.copyfile(a, b)
    st = a.stat()
    os.utime(b, ns=(st.st_atime_ns, st.st_mtime_ns))


def poner_archivo(a: Path, b: Path):
    """Reemplazo atómico. El destino puede ser un enlace duro compartido: nunca se escribe encima."""
    b.parent.mkdir(parents=True, exist_ok=True)
    tmp = b.with_name(b.name + ".partidas")
    clonar(a, tmp)
    os.replace(tmp, b)


def mover(a: Path, b: Path) -> bool:
    """Copia, compara y recién entonces saca el original. False si allá hay otra cosa con ese nombre."""
    if b.exists() and b.read_bytes() != a.read_bytes():
        return False
    if not b.exists():
        poner_archivo(a, b)
        if b.read_bytes() != a.read_bytes():
            raise OSError(f"no se pudo copiar {a.name}")
    a.unlink()
    return True


def los_de(raiz: Path, patrones) -> dict[str, Path]:
    return {f.relative_to(raiz).as_posix(): f for p in patrones for f in sorted(raiz.glob(p)) if f.is_file()}


def clave(ruta: str) -> int:
    """La de los .bh: djb2 de 64 bits de la ruta en minúsculas."""
    h = 5381
    for c in ruta.lower().encode("latin-1", "replace"):
        h = (h * 33 + c) & 0xFFFFFFFFFFFFFFFF
    return h


def entradas(b: bytes) -> dict[int, bytes] | None:
    """{clave: entrada} de un .bh, o None si no es uno."""
    if b[:4] != b"ViV4" or len(b) != 16 + 20 * struct.unpack_from(">I", b, 8)[0]:
        return None
    return {struct.unpack_from(">Q", b, o + 12)[0]: b[o:o + 20] for o in range(16, len(b), 20)}


def nombres(raiz: Path) -> set[int]:
    """Claves de lo que trae esa versión entre sus datos: los sueltos y lo de adentro de data4."""
    bh = raiz / "data4.bh"
    return {clave(r) for r in los_de(raiz, (*ESENCIALES, CARRERA))} | set((entradas(bh.read_bytes()) if bh.is_file() else None) or ())


def indice(viejo: bytes, inst: bytes, de_vieja: set[int], de_inst: set[int]) -> bytes:
    """El .bh para jugar con los datos de una versión y las caras, camisetas y estadios de la instalada. El juego lee un archivo suelto solo si
    ningún .bh lo nombra, y si no está ni suelto ni nombrado se cierra: cada archivo se oculta según la versión de la que sale."""
    v, i = entradas(viejo), entradas(inst)
    if v is None or i is None:
        return viejo
    r = {k: e for k, e in i.items() if k not in de_vieja} | {k: e for k, e in v.items() if k in de_inst - de_vieja}
    fs = sorted(r.values())                              # van por su lugar en el .big
    tam = 16 + 20 * len(fs)
    return b"ViV4" + struct.pack("<I", tam) + struct.pack(">II", len(fs), tam) + b"".join(fs)


def huella(raiz: Path) -> str:
    h, hay = hashlib.sha1(), los_de(raiz, ESENCIALES)
    if ESENCIALES[0] not in hay:
        raise RuntimeError("falta la base de datos del juego")
    for rel, f in sorted(hay.items()):
        h.update(f"{rel}\0{f.stat().st_size}\0".encode() + f.read_bytes())
    return h.hexdigest()[:16]


class Partidas:
    def __init__(self, base: Path, docs: Path, juego: Path, version: str, log=print):
        self.dir, self.docs, self.juego, self.version, self.log = base / "partidas", docs, juego, version, log
        self.freg = self.dir / "registro.json"
        try:
            self.reg = json.loads(self.freg.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.reg = {}
        self.reg = {"partidas": {}, "instalada": None, "poniendo": None, "agregados": []} | self.reg
        if self.reg["poniendo"]:                         # se cortó a mitad de un cambio de datos: se termina
            self.poner(self.reg["poniendo"])

    def guardar_registro(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.freg.with_name("registro.nuevo")
        tmp.write_text(json.dumps(self.reg, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.freg)

    # ---- datos de cada versión
    def info(self, h: str) -> dict | None:
        try:
            return json.loads((self.dir / "datos" / h / "info.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def guardados(self) -> dict[str, dict]:
        """{huella: info}, los más nuevos primero."""
        r = {f.parent.name: i for f in (self.dir / "datos").glob("*/info.json") if (i := self.info(f.parent.name))}
        return dict(sorted(r.items(), key=lambda x: -x[1]["cuando"]))

    def actual(self) -> str:
        """Huella de lo que está puesto. Si no son datos viejos elegidos acá, son los de la versión instalada."""
        h, inst = huella(self.juego), self.reg["instalada"]
        if not inst or inst["huella"] != h and not self.info(h):
            self.reg["instalada"] = {"huella": h, "version": self.version}
            self.guardar_registro()
        return h

    def guardar_datos(self, raiz: Path, version: str) -> str:
        """Guarda los datos que hay en raiz: la carpeta del juego o la de un parche armado (sirve para traer los de una versión anterior)."""
        h = huella(raiz)
        if self.info(h):
            return h
        d, hay = self.dir / "datos" / h, los_de(raiz, DATOS)
        pesa = sum(f.stat().st_size for f in hay.values())
        self.dir.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(self.dir).free < pesa + (200 << 20):
            raise RuntimeError(f"hacen falta {(pesa >> 20) + 200} MB libres para guardar tus partidas")
        shutil.rmtree(d, ignore_errors=True)             # sin info.json: de una vez que se cortó
        for rel, f in hay.items():
            poner_archivo(f, d / "archivos" / rel)
        if huella(d / "archivos") != h:
            raise RuntimeError("no se pudieron guardar los datos de tus partidas")
        (d / "info.json").write_text(json.dumps({"version": version, "cuando": time.time(), "bytes": pesa}), encoding="utf-8")
        self.log(f"partidas: guardados los datos de {version} ({h}, {pesa >> 20} MB)")
        return h

    def poner(self, h: str):
        """Pone en el juego los datos guardados h. Si se corta, la próxima vez se termina."""
        origen = self.dir / "datos" / h / "archivos"
        if not self.info(h):
            raise RuntimeError("no están guardados los datos de esa versión")
        nuevos, hay = los_de(origen, DATOS), los_de(self.juego, DATOS)
        self.reg["poniendo"] = h
        self.reg["agregados"] = sorted({*self.reg["agregados"], *(nuevos.keys() - hay.keys())})
        self.guardar_registro()
        propios = los_de(self.juego, (*ESENCIALES, CARRERA))
        for rel in hay.keys() - nuevos.keys():           # los trae la otra versión, que quedó guardada
            if rel in propios or rel in self.reg["agregados"]:
                hay[rel].unlink()
        inst = self.dir / "datos" / self.reg["instalada"]["huella"] / "archivos" if self.reg["instalada"] else origen
        combinar = los_de(origen, INDICES).keys() - {"data4.bh"} if inst != origen and inst.is_dir() else set()
        claves = (nombres(origen), nombres(inst)) if combinar else ()
        for rel, f in nuevos.items():
            if rel in combinar and (inst / rel).is_file():
                tmp = self.juego / (rel + ".partidas")
                tmp.write_bytes(indice(f.read_bytes(), (inst / rel).read_bytes(), *claves))
                os.replace(tmp, self.juego / rel)
            else:
                poner_archivo(f, self.juego / rel)
        if huella(self.juego) != h:
            raise RuntimeError("los datos no quedaron bien puestos: usá Reparar")
        self.reg["agregados"] = [r for r in self.reg["agregados"] if r in nuevos]
        self.reg["poniendo"] = None
        self.guardar_registro()
        self.log(f"partidas: puestos los datos {h}")

    # ---- partidas
    def en_el_juego(self) -> list[Path]:
        r = []
        for f in sorted(self.docs.glob("* *#*")):
            if f.is_file():
                with open(f, "rb") as a:
                    if a.read(15) in TIPOS:
                        r.append(f)
        return r

    def apartadas(self, h: str) -> list[Path]:
        return sorted(f for f in (self.dir / "apartadas" / h).glob("*") if f.is_file() and f.suffix != ".partidas")

    def revisar(self) -> str:
        """Anota con qué datos se hizo cada partida nueva o cambiada, y le saca una copia. Devuelve la huella de lo que está puesto."""
        h, antes, ahora = self.actual(), self.reg["partidas"], {}
        bases, sin_dueno = None, h if self.reg.get("revisado") else ""      # lo escrito desde la última revisión se hizo con lo que está puesto
        for f in self.en_el_juego():
            st = f.stat()
            if (x := antes.get(f.name)) and x["archivo"] == [st.st_size, st.st_mtime_ns]:
                ahora[f.name] = x
                continue
            b = f.read_bytes()
            if not tipo(b):                              # dañada de verdad: no pisa ninguna copia buena
                self.log(f"partidas: {f.name} está dañada")
                continue
            if bases is None:
                bases = {h: filas((self.juego / ESENCIALES[0]).read_bytes())}
                bases |= {k: filas((self.dir / "datos" / k / "archivos" / ESENCIALES[0]).read_bytes()) for k in self.guardados() if k != h}
            de = next((k for k, base in bases.items() if hecha_con(b, base)), sin_dueno)      # "": de una versión que no se guardó
            ahora[f.name] = {"archivo": [st.st_size, st.st_mtime_ns], "huella": de}
            self.copiar(f, b, de)
        self.reg["partidas"], self.reg["revisado"] = ahora, True
        self.guardar_registro()
        return h

    def nombre_version(self, h: str) -> str:
        inst = self.reg["instalada"] or {}
        return (self.info(h) or (inst if inst.get("huella") == h else {})).get("version") or "?"

    def copiar(self, f: Path, b: bytes, h: str):
        d = self.dir / "copias" / (f"{self.nombre_version(h)}-{h}".replace("?", "") if h else "sin-version")
        d.mkdir(parents=True, exist_ok=True)
        dst = d / f"{f.name}.{zlib.crc32(b):08x}.gz"
        if not dst.exists():
            tmp = d / "copia.nueva"
            tmp.write_bytes(gzip.compress(b, 6))
            if gzip.decompress(tmp.read_bytes()) != b:
                raise RuntimeError(f"no se pudo copiar {f.name}")
            shutil.copystat(f, tmp)
            os.replace(tmp, dst)
        clase = (f.name.partition(" ")[0], f.name.partition("#")[2])
        mias = [c for c in self.copias() if (c.name.partition(" ")[0], c.name.partition("#")[2].rsplit(".", 2)[0]) == clase]
        for vieja in mias[COPIAS_POR_PARTIDA:]:
            vieja.unlink()

    def copias(self) -> list[Path]:
        """La más nueva primero."""
        return sorted((self.dir / "copias").glob("*/*#*.gz"), key=lambda c: (c.stat().st_mtime, c.name), reverse=True)

    def recuperar(self, copia: str):
        """copia: VERSION-HUELLA/archivo.gz. Vuelve al juego, o a esperar sus datos si es de otra versión."""
        c = next((c for c in self.copias() if c.relative_to(self.dir / "copias").as_posix() == copia), None)
        if not c:
            raise RuntimeError("esa copia no está")
        b, h, nombre = gzip.decompress(c.read_bytes()), c.parent.name.rpartition("-")[2], c.name.rsplit(".", 2)[0]
        if not tipo(b):
            raise RuntimeError("esa copia no sirve")
        dst = (self.dir / "apartadas" / h if self.info(h) and h != huella(self.juego) else self.docs) / nombre
        if dst.exists() and dst.read_bytes() != b:
            raise RuntimeError("ya hay otra partida con ese nombre")
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + ".partidas")
        tmp.write_bytes(b)
        os.replace(tmp, dst)

    def acomodar(self):
        """En la carpeta del juego quedan solo las partidas que abren con lo que está puesto. Las que no tienen datos guardados no se mueven."""
        h = self.revisar()
        for f in self.en_el_juego():
            de = (self.reg["partidas"].get(f.name) or {}).get("huella")
            if de and de != h and self.info(de) and mover(f, self.dir / "apartadas" / de / f.name):
                self.log(f"partidas: {f.name} espera los datos de {self.nombre_version(de)}")
        for f in self.apartadas(h):
            if mover(f, self.docs / f.name):
                self.log(f"partidas: vuelve {f.name}")
        self.revisar()
        # se borran los datos que no espera ninguna partida; los de la versión instalada solo hacen falta mientras están puestos otros
        inst = self.reg["instalada"]["huella"]
        usados = {x["huella"] for x in self.reg["partidas"].values()} - {h} | ({h, inst} if h != inst else set())
        for k in self.guardados():
            if k not in usados and not self.apartadas(k):
                shutil.rmtree(self.dir / "datos" / k)
                self.log(f"partidas: borrados los datos {k}, ninguna partida los usa")

    def hora_de_noche(self):
        """Una sola vez por perfil: si después el jugador elige las 15:00, queda."""
        for f in sorted(self.docs.glob("Settings *")):
            quien = f.name.partition("#")[2]
            if quien in self.reg.setdefault("de_noche", []):
                continue
            b = f.read_bytes()
            if n := de_noche(b):
                poner_archivo(f, self.dir / "perfil-antes" / f.name)
                tmp = f.with_name("perfil.nuevo")
                tmp.write_bytes(n)
                os.replace(tmp, f)
                self.log(f"partidas: {quien}, los partidos arrancan de noche")
            self.reg["de_noche"].append(quien)
            self.guardar_registro()

    # ---- lo que pide el motor
    def antes_de_actualizar(self):
        """Vuelve a los datos de la versión instalada y, si alguna partida los usa, los guarda."""
        self.nueva()
        h = self.revisar()
        if any(x["huella"] == h for x in self.reg["partidas"].values()):
            self.guardar_datos(self.juego, self.reg["instalada"]["version"])

    def despues_de_actualizar(self):
        self.reg["instalada"] = {"huella": huella(self.juego), "version": self.version}
        self.guardar_registro()
        self.acomodar()

    def usar(self, h: str):
        """Seguir las partidas de otra versión: pone sus datos y las devuelve a la carpeta del juego."""
        if (ahora := self.revisar()) == h:
            return
        if not self.info(h):
            raise RuntimeError("no están guardados los datos de esa versión")
        a, b = (filas((d / ESENCIALES[0]).read_bytes()) for d in (self.juego, self.dir / "datos" / h / "archivos"))
        if any(a.get(t) != b.get(t) for t in PERFIL):
            raise RuntimeError("esa versión tiene otra cantidad de canciones y tu perfil no abriría")
        if ahora == self.reg["instalada"]["huella"]:
            self.guardar_datos(self.juego, self.reg["instalada"]["version"])      # para poder volver
        self.poner(h)
        self.acomodar()

    def nueva(self):
        """Vuelve a los datos de la versión instalada."""
        h = self.actual()
        if h != self.reg["instalada"]["huella"]:
            self.usar(self.reg["instalada"]["huella"])

    def devolver(self):
        """Al desinstalar: todas las partidas a la carpeta del juego y ningún archivo de más en el juego."""
        self.nueva()
        for d in (self.dir / "apartadas").glob("*"):
            for f in self.apartadas(d.name):
                mover(f, self.docs / f.name)

    def lineas(self) -> list[tuple]:
        """PARTIDAS nueva|vieja VERSION, y una VIEJAS HUELLA CANTIDAD VERSION NOMBRES por cada versión con partidas esperando."""
        h = self.actual()
        r = [("PARTIDAS", "nueva" if h == self.reg["instalada"]["huella"] else "vieja", self.nombre_version(h))]
        for k, i in self.guardados().items():
            if k != h and (p := self.apartadas(k)):
                r.append(("VIEJAS", k, len(p), i["version"], ", ".join(f.name.partition("#")[2] for f in p)[:120]))
        return r


# ---------------------------------------------------------------- para motor.py
def de_motor(M) -> Partidas | None:
    ini = M.ruta_ini()
    if not ini or not ini.parent.is_dir():
        return None
    juego = M.instalador()[1]
    return Partidas(M.BASE, ini.parent, juego, M.version_local(), M.log) if (juego / ESENCIALES[0]).is_file() else None


def avisar(M):
    """Al abrir el launcher. Nunca lo frena."""
    try:
        if p := de_motor(M):
            if not abierto(*M.instalador()):
                p.hora_de_noche()
            p.acomodar()
            for x in p.lineas():
                M.orden(*x)
    except (Exception, SystemExit) as e:  # noqa: BLE001
        M.log(f"partidas: {e!r}")


def antes(M):
    """Antes de bajar nada. Si las partidas no se pueden guardar no se actualiza: la excepción llega al launcher como ERROR."""
    if p := de_motor(M):
        p.antes_de_actualizar()


def despues(M):
    """Con la versión nueva puesta y BASE/instalada escrito."""
    try:
        if p := de_motor(M):
            p.despues_de_actualizar()
    except (Exception, SystemExit) as e:  # noqa: BLE001     ya está todo guardado: se acomoda al abrir el launcher
        M.log(f"partidas: {e!r}")


def orden(M, que: str):
    """partidas:usar:HUELLA | partidas:nueva | partidas:recuperar:COPIA  ->  PARTIDASOK texto | PARTIDASMAL texto"""
    try:
        p = de_motor(M)
        if not p:
            raise RuntimeError("no encuentro el juego con el parche o la carpeta de las partidas")
        if abierto(*M.instalador()):
            raise RuntimeError(f"cerrá {JUEGO} y probá de nuevo")
        accion, _, cual = que.partition(":")
        if accion == "usar":
            p.usar(cual)
            texto = f"Ya podés seguir tus partidas de la {p.nombre_version(cual)}"
        elif accion == "nueva":
            p.nueva()
            texto = f"Volvió la {p.reg['instalada']['version']}"
        elif accion == "recuperar":
            p.recuperar(cual)
            texto = "Volvió tu partida guardada"
        else:
            raise ValueError(que)
        M.orden("PARTIDASOK", texto)
        for x in p.lineas():
            M.orden(*x)
    except (Exception, SystemExit) as e:  # noqa: BLE001
        M.log(f"partidas: {e!r}")
        M.orden("PARTIDASMAL", str(e)[:150])


def devolver(M):
    try:
        if p := de_motor(M):
            p.devolver()
    except (Exception, SystemExit) as e:  # noqa: BLE001
        M.log(f"partidas: {e!r}")
