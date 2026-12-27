"""Harness del QE para CUALQUIER stack: los tests ocultos nunca dependen de lo que elija el Architect.

Dos tipos de tests ocultos (el QE elige; la caja negra es la base):

- **Caja negra** (`blackbox/`): siempre en el kit del QE (pytest + httpx + Playwright), contra la app
  arrancada con el `compose.yaml` del producto. Se ejecutan en un contenedor del QE unido a la red de
  la app (`APP_URL=http://qe-app:8080`). Sirven igual para Python, .NET, Java, Kotlin o TypeScript.
- **Nativos** (`native/`): en el framework del stack (pytest, Vitest, xUnit, JUnit…). Se copian a una copia
  DESECHABLE del repositorio, dentro de un contenedor con las herramientas del stack, y se borran al acabar.

El Developer nunca ve ninguno: viven fuera de su repositorio y su copia de trabajo no se toca.
Los resultados salen de informes JUnit XML o TRX, no de lo que diga nadie.
"""

from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from factory.contracts.models import QualityStrategy, TestResult
from factory.quality import qe_kit, visual
from factory.quality.harness import DETAIL_LIMIT, junit_messages, map_to_test_cases, parse_junit, parse_trx

# Contrato de empaquetado que todo producto cumple (lo exige el Developer y lo comprueba este harness).
APP_SERVICE = "app"
# Nombre con el que los tests llegan a la app. «app» no vale: Chromium lo trata como el dominio .app,
# que está en su lista de HTTPS obligatorio, y el navegador nunca abre http://app:8080 (FACT-2, 0.25.0).
APP_ALIAS = "qe-app"
HARNESS_TURN = threading.Lock()  # PAR-1: una ejecución con la app arrancada a la vez
APP_PORT = 8080
APP_HEALTH = "/health"
COMPOSE_FILES = ("compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml")
FAILURES_DIR = "failures"  # EYES-1 (0.174.0): capturas de la app en el momento de cada fallo
FAILURES_PLUGIN = Path(__file__).with_name("qe_failures.py")
DOUBLES_DIR = "doubles"  # dentro de la suite de caja negra: doubles/<dependencia>.py
APP_ENV_FILE = "app.env.json"  # APP-ENV-1 (0.61.0): configuración de la app bajo prueba que fija el QE
DOUBLES_CONTRACT = {
    "para_que": "simular una dependencia externa (apagada, con error, lenta o con otros datos) "
    "en los tests de caja negra",
    "fichero": "test_files con suite 'blackbox' y path 'doubles/<dependencia>.py' "
    "(el nombre de dependencias_externas)",
    "servidor": "script de Python (biblioteca estándar y el kit del QE) que sirve la API de la "
    "dependencia en el puerto de su constante PORT = <número> y con el prefijo de su constante "
    "PATH = '<ruta>' (o '')",
    "control": "tú defines el control en rutas /__qe/… del mismo puerto (p. ej. POST /__qe/mode); "
    "obligatorio GET /__qe/health → 200",
    "en_tus_tests": "variable QE_DOUBLE_<DEPENDENCIA en mayúsculas> con la URL base del doble "
    "(http://double-<dep>:<PORT>)",
    "la_app": "la fábrica pone la variable de entorno de la dependencia a http://double-<dep>:<PORT><PATH>",
}
_DOUBLE_PORT = re.compile(r"^PORT\s*=\s*(\d{2,5})\s*$", re.M)
_DOUBLE_PATH = re.compile(r"^PATH\s*=\s*[\"']([^\"']*)[\"']\s*$", re.M)

Exec = Callable[[Sequence[str], Path | None, int], int]


COPY_SKIP = (".git", ".scratch", ".qs")  # nunca viajan a la copia de pruebas


@dataclass(frozen=True)
class NativeRunner:
    image: str
    test_dir: str  # dónde se inyectan los tests ocultos dentro de la copia desechable
    command: str  # deja los informes en /out
    report_globs: tuple[str, ...] = ("/out/*.xml",)


_JVM_REPORTS = (
    "mkdir -p /out; cp target/surefire-reports/*.xml build/test-results/test/*.xml /out/ 2>/dev/null; true"
)
NATIVE: dict[str, NativeRunner] = {
    "python": NativeRunner(
        "python:3.12-slim",
        "tests/_qe_hidden",
        "pip install -q -e '.[dev]' 2>/dev/null || pip install -q -e . 2>/dev/null || true; "
        "pip install -q pytest hypothesis; "
        "PYTHONPATH=src:. python -m pytest tests/_qe_hidden -q -p no:cacheprovider "
        "--junitxml=/out/native.xml",
    ),
    "typescript": NativeRunner(
        "node:22",
        "tests/_qe_hidden",
        "npm ci --no-audit --no-fund && npx vitest run tests/_qe_hidden --reporter=junit "
        "--outputFile=/out/native.xml",
    ),
    "dotnet": NativeRunner(
        "mcr.microsoft.com/dotnet/sdk:10.0",
        "tests/QeHidden",
        "dotnet test tests/QeHidden --logger 'trx;LogFileName=/out/native.trx'",
        ("/out/*.trx",),
    ),
    "java": NativeRunner(
        "eclipse-temurin:25-jdk",
        "src/test/java/qehidden",
        "if [ -x ./gradlew ]; then ./gradlew test --tests 'qehidden.*'; "
        "else ./mvnw -q test -Dtest='qehidden.**' -Dsurefire.failIfNoSpecifiedTests=false; fi; "
        + _JVM_REPORTS,
    ),
    "kotlin": NativeRunner(
        "eclipse-temurin:25-jdk",
        "src/test/kotlin/qehidden",
        "./gradlew test --tests 'qehidden.*'; " + _JVM_REPORTS,
    ),
}


def native_dir(stack: str) -> str | None:
    """Dónde debe escribir el QE sus tests nativos para ese stack (None: solo caja negra)."""
    runner = NATIVE.get(stack)
    return runner.test_dir if runner else None


def _run(cmd: Sequence[str], cwd: Path | None, timeout_s: int) -> int:
    try:
        return subprocess.run(
            list(cmd), cwd=cwd, capture_output=True, timeout=timeout_s, check=False
        ).returncode
    except subprocess.TimeoutExpired:
        return 124


def read_dependencies(repo: Path) -> dict[str, str]:
    """Dependencias externas declaradas por el Architect: nombre → variable de entorno con su URL."""
    f = repo / "qa" / "dependencies.json"
    return dict(json.loads(f.read_text(encoding="utf-8"))) if f.is_file() else {}


CONTRACTS_DIR = "qa/dependencies"


def read_contracts(repo: Path) -> dict[str, dict[str, object]]:
    """Contratos reales grabados de las dependencias (0.46.0): nombre → resumen para los agentes."""
    from factory.integrations.mcp_record import digest

    folder = repo / CONTRACTS_DIR
    if not folder.is_dir():
        return {}
    return {f.stem: digest(json.loads(f.read_text(encoding="utf-8"))) for f in sorted(folder.glob("*.json"))}


CONTRACT_RULE = (
    "Contrato REAL grabado del servicio (manda sobre cualquier suposición): usa exactamente estas "
    "herramientas, argumentos y formas de respuesta. Tu simulador o doble responde como estas llamadas "
    f"grabadas; el fichero completo está en {CONTRACTS_DIR}/<dependencia>.json."
)


def collect_failures(out: Path, dest: Path) -> None:
    """EYES-1 (0.174.0): guarda en `dest` las capturas de los fallos de la última ejecución (o lo vacía)."""
    if dest.exists():
        shutil.rmtree(dest)
    shots = sorted((out / FAILURES_DIR).glob("*.png"))
    if shots:
        dest.mkdir(parents=True)
        for f in shots:
            shutil.copy2(f, dest / f.name)


def doubles_override(repo: Path, blackbox: Path) -> tuple[dict[str, object], dict[str, str]]:
    """Compose extra que arranca los dobles del QE y apunta la app a ellos; y las variables para los tests."""
    deps = read_dependencies(repo)
    services: dict[str, object] = {}
    app_env: dict[str, str] = {}
    test_env: dict[str, str] = {}
    folder = blackbox / DOUBLES_DIR
    for name, env in sorted(deps.items()):
        script = folder / f"{name}.py"
        if not script.is_file():
            continue
        text = script.read_text(encoding="utf-8")
        port = int(m.group(1)) if (m := _DOUBLE_PORT.search(text)) else 8000
        path = m.group(1) if (m := _DOUBLE_PATH.search(text)) else ""
        host = f"double-{name.replace('_', '-')}"
        services[host] = {
            "image": "__QE_IMAGE__",
            "command": ["python", f"/doubles/{name}.py"],
            "volumes": [f"{folder}:/doubles:ro"],
            "healthcheck": {
                "test": ["CMD", "python", "-c", "import urllib.request as u; "
                         f"u.urlopen('http://localhost:{port}/__qe/health', timeout=3)"],
                "interval": "2s", "timeout": "3s", "retries": 15,
            },
        }  # fmt: skip
        app_env[env] = f"http://{host}:{port}{path}"
        test_env[f"QE_DOUBLE_{name.upper()}"] = f"http://{host}:{port}"
    app: dict[str, object] = {"networks": {"default": {"aliases": [APP_ALIAS]}}}
    env_file = blackbox / APP_ENV_FILE
    if env_file.is_file():  # APP-ENV-1: p. ej. una caducidad corta para ver el paso del tiempo en la app
        fixed = json.loads(env_file.read_text(encoding="utf-8"))
        app_env |= {str(k): str(v) for k, v in fixed.items() if str(k) not in app_env}
    if app_env:
        app["environment"] = app_env
    if services:
        app["depends_on"] = {h: {"condition": "service_healthy"} for h in services}
    return {"services": {APP_SERVICE: app, **services}}, test_env


def read_stacks(repo: Path) -> list[str]:
    f = repo / "qa" / "stack.json"
    return list(json.loads(f.read_text(encoding="utf-8")).get("stacks", [])) if f.is_file() else []


@dataclass
class ContainerHarness:
    qe_image: str = "factory-qe-kit:latest"
    docker: str = "docker"
    exec: Exec = field(default=_run)
    timeout_s: int = 1800
    log: Callable[[str], None] | None = None

    def _say(self, msg: str) -> None:
        if self.log:
            self.log(msg)

    def run(self, repo: Path, hidden_dir: Path, strategy: QualityStrategy) -> list[TestResult]:
        # PAR-1 (0.88.0): con dos partes en paralelo, las pruebas con la app arrancada van de una en una: el
        # compose del producto publica su puerto (8080) y dos a la vez chocarían. Son minutos frente a horas.
        with HARNESS_TURN:
            return self._run(repo, hidden_dir, strategy)

    def _run(self, repo: Path, hidden_dir: Path, strategy: QualityStrategy) -> list[TestResult]:
        cases: dict[str, str] = {}
        self._details: dict[str, str] = {}
        self._why = ""  # por qué no se pudieron ni ejecutar (p. ej. la app no arranca), con su registro
        failed_files: set[str] = set()  # tests que no pudieron ni ejecutarse (cuentan como error)
        blackbox, native = hidden_dir / "blackbox", hidden_dir / "native"
        self._failures_dest = hidden_dir / FAILURES_DIR  # EYES-1: la app en el momento de cada fallo
        self._visual_dest = hidden_dir / "visual"  # VISUAL-1: capturas y medidas para el PO y la fábrica
        # Los contenedores pueden dejar ficheros de root: se limpian aparte (ver _cleanup).
        with tempfile.TemporaryDirectory(prefix="factory-qe-", ignore_cleanup_errors=True) as tmp:
            work = Path(tmp) / "repo"
            # Los enlaces se copian como enlaces (un entorno virtual suelto los tiene rotos) y los
            # borradores de los agentes no viajan.
            shutil.copytree(repo, work, symlinks=True, ignore=shutil.ignore_patterns(*COPY_SKIP))
            if _has_files(native):
                ok = self._native(work, native, Path(tmp) / "out-native", cases)
                if not ok:
                    failed_files |= _files(native)
            if _has_files(blackbox):
                ok = self._blackbox(work, blackbox, Path(tmp) / "out-blackbox", cases)
                if not ok:
                    failed_files |= _files(blackbox)
        self._cleanup(Path(tmp))
        results = {r.test_id: r for r in map_to_test_cases(cases, strategy, self._details)}
        for tc in strategy.payload.test_cases:
            if tc.id not in results and tc.path in failed_files:
                results[tc.id] = TestResult(test_id=tc.id, outcome="error", detail=self._why or None)
        return [results[tc.id] for tc in strategy.payload.test_cases if tc.id in results]

    def _cleanup(self, tmp: Path) -> None:
        if not tmp.exists():
            return
        self.exec([self.docker, "run", "--rm", "-v", f"{tmp}:/t", "--entrypoint", "sh", self.qe_image,
                   "-c", "rm -rf /t/* /t/.[!.]* 2>/dev/null; true"], None, 300)  # fmt: skip
        shutil.rmtree(tmp, ignore_errors=True)

    def _app_log(self, base: list[str], work: Path, out: Path) -> str:
        """Últimas líneas del registro de la app, para saber por qué no arranca."""
        out.mkdir(parents=True, exist_ok=True)
        log = out / "app.log"
        cmd = " ".join(shlex.quote(a) for a in [*base, "logs", "--no-color", "--tail", "60"])
        self.exec(["sh", "-c", f"{cmd} > {shlex.quote(str(log))} 2>&1"], work, 120)
        return log.read_text(errors="replace")[-DETAIL_LIMIT:] if log.is_file() else ""

    # ------------------------------------------------------------------ nativos
    def _native(self, work: Path, native: Path, out: Path, cases: dict[str, str]) -> bool:
        stack = next((s for s in read_stacks(work) if s in NATIVE), None)
        if stack is None:
            self._say("tests nativos sin runner para el stack: se marcan como error")
            return False
        runner = NATIVE[stack]
        target = work / runner.test_dir
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(native, target)
        nested = target / runner.test_dir  # el QE puso la carpeta en la ruta: no se duplica
        if nested.is_dir():
            shutil.copytree(nested, target, dirs_exist_ok=True)
            shutil.rmtree(target / Path(runner.test_dir).parts[0])
        _writable_dir(out)
        cmd = [self.docker, "run", "--rm", "-v", f"{work}:/work", "-v", f"{out}:/out", "-w", "/work",
               "--memory", "4g", "--pids-limit", "1024",
               runner.image, "sh", "-c", runner.command]  # fmt: skip
        self.exec(cmd, None, self.timeout_s)
        return _collect(out, cases, self._details)

    # ------------------------------------------------------------------ caja negra
    def _blackbox(self, work: Path, blackbox: Path, out: Path, cases: dict[str, str]) -> bool:
        compose = next((work / f for f in COMPOSE_FILES if (work / f).is_file()), None)
        if compose is None:
            self._say("el producto no tiene compose.yaml: la app no se puede arrancar")
            return False
        # VISUAL-1 (0.85.0): a la suite del QE se le suma la comprobación visual de la fábrica (en una copia)
        suite = out.parent / "qe-suite"
        shutil.copytree(blackbox, suite, dirs_exist_ok=True)
        (suite / visual.TEST_FILE).write_text(visual.TEST_SOURCE)
        if not (suite / qe_kit.FILE).exists():  # KIT-1 (0.174.0): los ayudantes de prueba de la fábrica
            shutil.copyfile(qe_kit.__file__, suite / qe_kit.FILE)
        shutil.copyfile(
            FAILURES_PLUGIN, suite / FAILURES_PLUGIN.name.replace("qe_failures", "fabrica_fallos")
        )
        blackbox = suite
        project = f"qe-{uuid.uuid4().hex[:10]}"
        base = [self.docker, "compose", "-p", project, "-f", str(compose)]
        override, test_env = doubles_override(work, blackbox)
        # nombre de red para los tests y, si los hay, dobles del QE en lugar de las dependencias reales
        extra = work / "compose.qe-doubles.json"  # JSON es YAML válido para compose
        extra.write_text(json.dumps(override).replace("__QE_IMAGE__", self.qe_image))
        base += ["-f", str(extra)]
        if test_env:
            self._say(f"dobles de prueba: {', '.join(sorted(test_env))}")
        try:
            if self.exec([*base, "up", "-d", "--build", "--wait"], work, self.timeout_s) != 0:
                self._say("la app no arranca o no pasa su healthcheck")
                log = self._app_log(base, work, out)
                self._why = "la app no arranca o no pasa su healthcheck" + (
                    f"; registro:\n{log}" if log else ""
                )
                return False
            _writable_dir(out)
            # EYES-1 (0.174.0): el plugin de la fábrica captura la app en el momento de cada fallo
            pytest = ("python -m pytest /qe -q -p no:cacheprovider -p fabrica_fallos --rootdir /qe "
                      f"--ignore=/qe/{DOUBLES_DIR} "
                      "--junitxml=/out/blackbox.xml > /out/pytest.log 2>&1")  # fmt: skip
            # SUITE-1 (0.75.0): sin búfer, para que pytest.log diga algo aunque el contenedor muera a mitad
            cmd = [self.docker, "run", "--rm", "--network", f"{project}_default", "-e", "PYTHONUNBUFFERED=1",
                   "-e", "PYTHONPATH=/qe",
                   "-e", f"APP_URL=http://{APP_ALIAS}:{APP_PORT}", "-e", f"APP_HEALTH={APP_HEALTH}",
                   *(a for k, v in sorted(test_env.items()) for a in ("-e", f"{k}={v}")),
                   "-v", f"{blackbox}:/qe:ro", "-v", f"{out}:/out", self.qe_image,
                   "sh", "-c", pytest]  # fmt: skip
            self.exec(cmd, None, self.timeout_s)
            visual.collect(out, getattr(self, "_visual_dest", out / "visual"))
            collect_failures(out, getattr(self, "_failures_dest", out / "failures-kept"))
            found = _collect(out, cases, self._details)
            if not found:
                output = out / "pytest.log"
                tail = output.read_text(errors="replace")[-DETAIL_LIMIT:] if output.is_file() else ""
                self._why = "los tests no llegaron a ejecutarse (sin informe)" + (
                    f"; salida:\n{tail}" if tail else ""
                )
            return found
        finally:
            self.exec([*base, "down", "-v", "--remove-orphans"], work, 300)


def _writable_dir(d: Path) -> None:
    """Carpeta de informes en la que puede escribir el contenedor aunque corra con otro usuario
    (el kit del QE usa el uid 1000 y el runner de GitHub el 1001)."""
    d.mkdir(parents=True, exist_ok=True)
    d.chmod(0o777)


def _has_files(d: Path) -> bool:
    return d.is_dir() and any(p.is_file() for p in d.rglob("*"))


def _files(d: Path) -> set[str]:
    return {str(p.relative_to(d)) for p in d.rglob("*") if p.is_file()}


def _collect(out: Path, cases: dict[str, str], details: dict[str, str] | None = None) -> bool:
    found = False
    for f in sorted(out.rglob("*")):
        if f.suffix == ".xml":
            parsed = parse_junit(f)
            if details is not None:
                details.update(junit_messages(f))
        elif f.suffix == ".trx":
            parsed = parse_trx(f)
        else:
            continue
        found = True
        for name, outcome in parsed.items():
            cases[name] = outcome if name not in cases else max(cases[name], outcome, key=_rank)
    return found


def _rank(o: str) -> int:
    return {"error": 3, "failed": 2, "skipped": 1, "passed": 0}[o]
