"""Cierres del juego y envío del informe (lo usa motor.py; es el mismo archivo en FIFA 13 y FIFA 14).

El juego terminó mal si apareció un volcado (.dmp) que no estaba la última vez o si, en Windows, el launcher lo vio salir con un código de error
(BASE/cierre.txt). La vez siguiente que se abre el launcher se pregunta UNA vez si se quiere enviar el informe. Nada sale sin esa respuesta.

A dónde se envía: informes.env, en config/ (a mano, para probar) o adentro de llaves.cif (así viaja con cada versión). Una de las dos formas:
    INFORMES_URL=https://...        se hace PUT de <INFORMES_URL>/<nombre>.zip     INFORMES_CLAVE=...   opcional: Authorization: Bearer
    INFORMES_B2_ID=...              llave de Backblaze que SOLO sube (writeFiles) y SOLO a una carpeta
    INFORMES_B2_CLAVE=...
Sin informes.env no hay destino: el informe queda en el Escritorio. Lo que va acá lo puede leer cualquiera que tenga el instalador:
nunca una llave que lea, borre o escriba en el depósito del parche.
"""
import base64
import hashlib
import json
import secrets
import threading
import time
import urllib.parse
import urllib.request

DATOS = ("INFORMES_URL", "INFORMES_CLAVE", "INFORMES_B2_ID", "INFORMES_B2_CLAVE")
B2 = "https://api.backblazeb2.com"
MAXIMO = 20 << 20
ESPERA = 25             # segundos en total: el juego está esperando


# ---------------------------------------------------------------- cierres
def _volcados(M) -> dict:
    juego = M.instalador()[1]
    return {"juego": str(juego), "volcados": sorted(f"{f.name}|{int(f.stat().st_mtime)}" for f in juego.glob("*.dmp"))}


def _vistos(M) -> dict:
    try:
        d = json.loads((M.BASE / "cierres-vistos").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def codigo(M) -> tuple[str, float] | None:
    """Con qué código vio el launcher de Windows que salió el juego, y cuándo. Solo está si fue un error."""
    f = M.BASE / "cierre.txt"
    try:
        return f.read_text().strip()[:20], f.stat().st_mtime
    except (OSError, ValueError):
        return None


def marcar(M):
    """Lo que hay hasta ahora ya se preguntó o ya se mandó."""
    try:
        tmp = M.BASE / "cierres-vistos.nuevo"
        tmp.write_text(json.dumps(_volcados(M)), encoding="utf-8")
        tmp.replace(M.BASE / "cierres-vistos")
    except (Exception, SystemExit) as e:  # noqa: BLE001
        M.log(f"cierres: {e!r}")
    try:
        (M.BASE / "cierre.txt").unlink(missing_ok=True)
    except OSError as e:
        M.log(f"cierres: {e!r}")


def avisar(M):
    """Al empezar "comprobar": DESTINO si hay a dónde enviar y CIERRE <cuándo> si la última vez el juego terminó mal."""
    try:
        if hay_destino(M):
            M.orden("DESTINO")
        if M.version_local() == "?":
            return
        cuando, vistos, hay = [], _vistos(M), _volcados(M)
        if vistos.get("juego") == hay["juego"]:
            cuando = [int(v.rpartition("|")[2]) for v in hay["volcados"] if v not in vistos.get("volcados", [])]
        if c := codigo(M):
            cuando.append(c[1])
        if cuando:
            M.orden("CIERRE", time.strftime("%d/%m a las %H:%M", time.localtime(max(cuando))))
        elif vistos != hay:                  # la primera vez (o con otro juego), los volcados viejos no se preguntan
            marcar(M)
    except (Exception, SystemExit) as e:  # noqa: BLE001     nunca frena al launcher
        M.log(f"cierres: {e!r}")


# ---------------------------------------------------------------- destino
def _cif(M) -> dict:
    try:
        return json.loads((M.BIN / "llaves.cif").read_text())
    except (OSError, ValueError):
        return {}


def hay_destino(M) -> bool:
    f = M.CFG / "informes.env"
    return completo(M.leer_env(f.read_text())) if f.exists() else bool(_cif(M).get("informes"))


def completo(d: dict) -> bool:
    return bool(d.get("INFORMES_URL") or d.get("INFORMES_B2_ID") and d.get("INFORMES_B2_CLAVE"))


def destino(M) -> dict:
    f = M.CFG / "informes.env"
    if f.exists():
        return M.leer_env(f.read_text())
    cif = _cif(M)
    return M.leer_env((M.descifrar_llaves(cif, cif["codigo"]) or {}).get("informes.env", "")) if cif.get("informes") else {}


def para_el_paquete(carpeta, leer_env) -> str | None:
    """El informes.env de ~/.config que va adentro de llaves.cif (cifrar_llaves.py), o None si no hay. Corta si tiene algo que no puede viajar."""
    f = carpeta / "informes.env"
    if not f.is_file():
        return None
    d = leer_env(f.read_text())
    if not completo(d):
        return None
    if set(d) - set(DATOS):
        raise SystemExit(f"{f}: sobra {', '.join(sorted(set(d) - set(DATOS)))}. Ese archivo lo recibe todo el mundo: solo {', '.join(DATOS)}")
    if d.get("INFORMES_URL") and not d["INFORMES_URL"].startswith("https://"):
        raise SystemExit(f"{f}: INFORMES_URL tiene que empezar con https://")
    if mal := [k for k, v in d.items() if "<" in v]:
        raise SystemExit(f"{f}: falta completar {', '.join(mal)}")
    ajenas = {v.strip("\"'") for o in carpeta.rglob("*.env") if o != f for v in leer_env(o.read_text()).values() if len(v) > 7}
    if ajenas & {v.strip("\"'") for v in d.values()}:
        raise SystemExit(f"{f}: usa una llave o dirección que ya es de otro archivo de {carpeta} (el depósito del parche). Tiene que ser una aparte")
    return "".join(f"{k}={d[k]}\n" for k in DATOS if d.get(k))


# ---------------------------------------------------------------- envío
class _SinVueltas(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_a):         # que el informe no termine en otra dirección
        return None


def _pedir(url: str, metodo: str, cabeceras: dict, datos: bytes | None = None) -> bytes:
    if not url.startswith(("https://", "http://127.0.0.1:")):
        raise ValueError("la dirección de envío no es https")
    pedido = urllib.request.Request(url, data=datos, method=metodo, headers={"User-Agent": "launcher/1"} | cabeceras)
    with urllib.request.build_opener(_SinVueltas).open(pedido, timeout=10) as r:
        return r.read(1 << 20)


def _a_b2(d: dict, nombre: str, datos: bytes):
    quien = base64.b64encode(f"{d['INFORMES_B2_ID']}:{d['INFORMES_B2_CLAVE']}".encode()).decode()
    s = json.loads(_pedir(B2 + "/b2api/v3/b2_authorize_account", "GET", {"Authorization": "Basic " + quien}))
    a = s["apiInfo"]["storageApi"]
    if set(a["capabilities"]) != {"writeFiles"} or not a.get("bucketId") or not a.get("namePrefix"):
        raise ValueError("la llave de informes puede hacer más que subir a su carpeta: no se usa")
    u = json.loads(_pedir(a["apiUrl"] + "/b2api/v3/b2_get_upload_url", "POST", {"Authorization": s["authorizationToken"]},
                          json.dumps({"bucketId": a["bucketId"]}).encode()))
    _pedir(u["uploadUrl"], "POST", {"Authorization": u["authorizationToken"], "X-Bz-File-Name": urllib.parse.quote(a["namePrefix"] + nombre),
                                    "Content-Type": "application/zip", "X-Bz-Content-Sha1": hashlib.sha1(datos).hexdigest()}, datos)


def _a_url(d: dict, nombre: str, datos: bytes):
    cab = {"Content-Type": "application/zip"} | ({"Authorization": "Bearer " + d["INFORMES_CLAVE"]} if d.get("INFORMES_CLAVE") else {})
    _pedir(d["INFORMES_URL"].rstrip("/") + "/" + nombre, "PUT", cab, datos)


def mandar(M, archivo) -> str | None:
    """Envía el .zip y devuelve su número, o None si no se pudo (y el informe queda en el Escritorio). Nunca tarda más que ESPERA."""
    numero, fin = secrets.token_hex(4), []

    def hacer():
        try:
            d = destino(M)
            if not completo(d):
                raise ValueError("no hay destino configurado")
            datos = archivo.read_bytes()
            if len(datos) > MAXIMO:
                raise ValueError(f"pesa {len(datos)} bytes")
            nombre = f"{M.HOST.partition('-')[0]}-{time.strftime('%Y%m%d-%H%M%S')}-{numero}.zip"
            (_a_url if d.get("INFORMES_URL") else _a_b2)(d, nombre, datos)
            fin.append(True)
        except Exception as e:  # noqa: BLE001
            M.log(f"envío: {type(e).__name__}: {str(e)[:200]}")

    h = threading.Thread(target=hacer, daemon=True)
    h.start()
    h.join(ESPERA)
    if h.is_alive():
        M.log("envío: no terminó a tiempo")
    M.log(f"envío: {'mandado ' + numero if fin else 'no se mandó'}")
    return numero if fin else None
