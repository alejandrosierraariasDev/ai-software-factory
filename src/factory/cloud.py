"""La fábrica en la nube (GitHub Actions): estado cifrado y puesta en marcha.

El repositorio es público, así que la memoria de la fábrica (registro de productos, auditoría completa,
trinquetes y paradas de línea) viaja CIFRADA con una clave que solo está en tu equipo y en los secretos
de GitHub. Se guarda como un único archivo en la rama `fabrica-estado` (un solo commit, que se reescribe).
"""

from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import tarfile
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path

STATE_BRANCH = "fabrica-estado"
STATE_FILE = "estado.tar.gz.enc"
KEY_ENV = "FACTORY_STATE_KEY"
# Lo que se guarda: la memoria de la fábrica, nunca copias de productos ni tests ocultos.
KEEP = ("products.json", "factory.db", "checkpoints.db", "pausa.json")
MUTATION_CACHE = "mutation-cache"  # INCR-1 (0.162.0): resultados de la mutación por producto
# tests ocultos del QE (nunca en el repo público), las conversaciones de los agentes por historia
# (`factory conversaciones`) y lo ya probado de la mutación, para que la prueba previa no empiece de cero
KEEP_DIRS = ("hidden-tests", "conversaciones", MUTATION_CACHE)

Run = Callable[[Sequence[str], bytes | None], bytes]


class CloudError(RuntimeError):
    pass


def _run(cmd: Sequence[str], data: bytes | None = None) -> bytes:
    proc = subprocess.run(list(cmd), input=data, capture_output=True, check=False)
    if proc.returncode != 0:
        raise CloudError(
            f"{cmd[0]} {cmd[1] if len(cmd) > 1 else ''}: {proc.stderr.decode(errors='replace')[-500:]}"
        )
    return proc.stdout


def pack(home: Path) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name in KEEP:
            if (home / name).is_file():
                tar.add(home / name, arcname=name)
        for d in KEEP_DIRS:
            if (home / d).is_dir():
                tar.add(home / d, arcname=d)
    return buf.getvalue()


def unpack(data: bytes, home: Path) -> list[str]:
    home.mkdir(parents=True, exist_ok=True)
    restored = []
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar.getmembers():
            path = Path(member.name)
            safe = not path.is_absolute() and ".." not in path.parts
            wanted = member.name in KEEP or (path.parts and path.parts[0] in KEEP_DIRS)
            if safe and wanted and member.isfile():
                src = tar.extractfile(member)
                assert src is not None
                (home / path).parent.mkdir(parents=True, exist_ok=True)
                (home / path).write_bytes(src.read())
                restored.append(member.name)
    return restored


def _openssl(args: Sequence[str], data: bytes, key: str, run: Run) -> bytes:
    if not key:
        raise CloudError(f"Falta la clave del estado ({KEY_ENV})")
    env_cmd = ["env", f"{KEY_ENV}={key}", "openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000",
               *args, "-pass", f"env:{KEY_ENV}"]  # fmt: skip
    return run(env_cmd, data)


def encrypt(data: bytes, key: str, run: Run = _run) -> bytes:
    return _openssl(["-salt"], data, key, run)


def decrypt(data: bytes, key: str, run: Run = _run) -> bytes:
    try:
        out = _openssl(["-d"], data, key, run)
    except CloudError as exc:
        raise CloudError("No se pudo descifrar el estado: ¿la clave es la correcta?") from exc
    # 0.78.0: con una clave equivocada, el relleno sale válido 1 de cada 256 veces y openssl no se queja;
    # el estado es un tar.gz, así que sin su cabecera gzip la clave no era la buena.
    if not out.startswith(b"\x1f\x8b"):
        raise CloudError("No se pudo descifrar el estado: ¿la clave es la correcta?")
    return out


def factory_repo(run: Run = _run) -> str:
    repo = os.environ.get("GITHUB_REPOSITORY")
    if repo:
        return repo
    from factory.settings import FACTORY_ROOT

    url = run(["git", "-C", str(FACTORY_ROOT), "remote", "get-url", "origin"], None).decode().strip()
    return url.removesuffix(".git").split("github.com")[-1].lstrip(":/")


def _api(
    run: Run, path: str, body: dict[str, object] | None = None, method: str = "GET"
) -> dict[str, object]:
    cmd = ["gh", "api", "-X", method, path]
    if body is not None:
        cmd += ["--input", "-"]
    out = run(cmd, json.dumps(body).encode() if body is not None else None)
    return json.loads(out) if out.strip() else {}


STATE_TRIES = 4
STATE_PAUSE_S = 15.0
PART_BYTES = 20 * 1024 * 1024  # STATE-2 (0.163.0): GitHub rechaza un fichero mayor en una sola petición


def _part(n: int) -> str:
    return f"{STATE_FILE}.{n:03d}"


def upload_state(
    home: Path,
    key: str,
    repo: str,
    run: Run = _run,
    part_bytes: int = PART_BYTES,
    pause_s: float | None = None,
) -> None:
    """STATE-2 (0.163.0): el 26-12 el estado pasó de 42 MB y GitHub lo rechazó entero («input too large»):
    la vuelta perdió todo su registro. Se sube en partes; el tamaño ya no tiene techo.
    STATE-3 (0.168.0): esa noche un «Bad credentials (401)» pasajero al guardar perdió otra vuelta. Guardar
    se reintenta igual que bajar (STATE-1): un fallo pasajero de GitHub no puede costar el registro."""
    blob = encrypt(pack(home), key, run)
    pause = STATE_PAUSE_S if pause_s is None else pause_s
    for n in range(1, STATE_TRIES + 1):
        try:
            return _upload(blob, repo, run, part_bytes)
        except CloudError as exc:
            if n == STATE_TRIES:
                raise CloudError(f"no se pudo guardar el estado tras {n} intentos: {exc}") from exc
            time.sleep(pause * n)


def _upload(blob: bytes, repo: str, run: Run, part_bytes: int) -> None:
    entries = []
    for n, start in enumerate(range(0, max(len(blob), 1), part_bytes)):
        chunk = blob[start : start + part_bytes]
        b = _api(
            run,
            f"repos/{repo}/git/blobs",
            {"content": base64.b64encode(chunk).decode(), "encoding": "base64"},
            "POST",
        )
        entries.append({"path": _part(n), "mode": "100644", "type": "blob", "sha": b["sha"]})
    tree = _api(run, f"repos/{repo}/git/trees", {"tree": entries}, "POST")
    message = "Estado cifrado de la fábrica"
    commit = _api(
        run, f"repos/{repo}/git/commits", {"message": message, "tree": tree["sha"], "parents": []}, "POST"
    )
    try:
        _api(
            run, f"repos/{repo}/git/refs/heads/{STATE_BRANCH}", {"sha": commit["sha"], "force": True}, "PATCH"
        )
    except CloudError:
        _api(
            run, f"repos/{repo}/git/refs", {"ref": f"refs/heads/{STATE_BRANCH}", "sha": commit["sha"]}, "POST"
        )


def download_state(
    home: Path, key: str, repo: str, run: Run = _run, pause_s: float = STATE_PAUSE_S
) -> list[str]:
    """Recupera el estado. Lista vacía solo si aún no hay ninguno guardado (GitHub responde 404).
    STATE-1 (0.156.0): el 25-12 un fallo pasajero de GitHub al bajarlo se tomó por «aún no hay estado» y la
    vuelta arrancó sin productos. Si además hubiera guardado al final, habría borrado el estado de verdad.
    Cualquier otro error se reintenta y, si sigue, para la vuelta."""
    parts: list[bytes] = []
    while (chunk := _fetch(_part(len(parts)), repo, run, pause_s)) is not None:  # STATE-2: en partes
        parts.append(chunk)
    if parts:
        data = b"".join(parts)
    elif (whole := _fetch(STATE_FILE, repo, run, pause_s)) is not None:  # guardado antes de 0.163.0
        data = whole
    else:
        return []
    return unpack(decrypt(data, key, run), home)


def _fetch(path: str, repo: str, run: Run, pause_s: float) -> bytes | None:
    """Un fichero de la rama del estado; None solo si no existe (404)."""
    for n in range(1, STATE_TRIES + 1):
        try:
            return run(["gh", "api", "-H", "Accept: application/vnd.github.raw",
                        f"repos/{repo}/contents/{path}?ref={STATE_BRANCH}"], None)  # fmt: skip
        except CloudError as exc:
            if "404" in str(exc) or "Not Found" in str(exc):
                return None
            if n == STATE_TRIES:
                raise CloudError(f"no se pudo bajar el estado tras {n} intentos: {exc}") from exc
            time.sleep(pause_s * n)
    return None


def new_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


def set_secret(name: str, value: str, repo: str, run: Run = _run) -> None:
    """Guarda un secreto en GitHub sin que el valor aparezca en la línea de órdenes."""
    run(["gh", "secret", "set", name, "--repo", repo], value.encode())


def set_variable(name: str, value: str, repo: str, run: Run = _run) -> None:
    run(["gh", "variable", "set", name, "--repo", repo, "--body", value], None)


def temp_home() -> Path:
    return Path(tempfile.mkdtemp(prefix="factory-home-"))
