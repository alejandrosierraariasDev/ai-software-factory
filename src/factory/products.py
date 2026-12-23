"""Registro de productos: la fábrica (padre) trabaja sobre varios repositorios de producto (hijos).

Cada producto tiene su repositorio en GitHub y una copia local que GESTIONA LA FÁBRICA
(`<FACTORY_HOME>/products/<nombre>`): la persona no la abre ni la toca; la verdad está en GitHub.
Los tests ocultos del QE de cada producto viven aparte (`<FACTORY_HOME>/hidden-tests/<nombre>/<item>`),
fuera de la copia que ve el Developer.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from factory.control_plane import identity

Exec = Callable[[list[str]], str]
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
# Lo que el Developer puede escribir mientras el Architect no fije otra cosa.
DEFAULT_ALLOWED = ("src/*", "tests/*")
# Nunca escribe en ellas el Developer, decida lo que decida el Architect.
NEVER_DEVELOPER = (".github/", "qa/", ".git/")  # `.env` sí: se edita en local y nunca se sube


class ProductError(RuntimeError):
    pass


def _run(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", check=False)
    if proc.returncode != 0:
        raise ProductError(f"{' '.join(cmd[:3])}…: {proc.stderr.strip()[-800:]}")
    return proc.stdout.strip()


class Product(BaseModel):
    name: str
    github_repo: str = Field(description="owner/nombre")
    jira_project: str | None = None
    stacks: list[str] = Field(default_factory=list, description="Lo fija el Architect en el primer item")
    allowed_paths: list[str] = Field(default_factory=lambda: list(DEFAULT_ALLOWED))
    gdd: bool = Field(
        False, description="0.131.0: medidas tomadas de gdd activas (se encienden al acabar las historias)"
    )
    domain: Literal["pagos", "salud", "datos_publicos", "interna"] | None = Field(
        None,
        description="0.136.0 (DOMAIN-1): dominio que elige la persona; cambia las pruebas obligatorias",
    )
    protected_paths: list[str] = Field(
        default_factory=list,
        description="0.135.0 (ZONE-1): zona protegida que declara la persona; ahí no hay atajos",
    )

    @property
    def has_stack(self) -> bool:
        return bool(self.stacks)


# Muestras de rutas protegidas: un patrón que cubra cualquiera de ellas (p. ej. `*`, `q*`) se rechaza.
_PROTECTED_SAMPLES = (
    "qa/gates.json",
    "qa/phases/python/F1.sh",
    ".github/workflows/pipeline.yml",
    ".git/config",
)


def developer_paths_ok(paths: list[str]) -> list[str]:
    """Rutas que el Architect no puede conceder al Developer (devuelve las prohibidas)."""
    from fnmatch import fnmatchcase

    bad = []
    for p in paths:
        clean = p.removeprefix("./")
        covers = any(fnmatchcase(sample, clean) for sample in _PROTECTED_SAMPLES)
        if covers or any(clean.startswith(n) for n in NEVER_DEVELOPER):
            bad.append(p)
    return bad


class ProductStore:
    """Fichero `products.json` en FACTORY_HOME (legible por una persona, sin secretos)."""

    def __init__(self, home: Path) -> None:
        self.home = home.expanduser()
        self.file = self.home / "products.json"

    def _load(self) -> dict[str, Product]:
        if not self.file.is_file():
            return {}
        raw = json.loads(self.file.read_text(encoding="utf-8"))
        return {k: Product.model_validate(v) for k, v in raw.items()}

    def _save(self, products: dict[str, Product]) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        data = {k: v.model_dump() for k, v in sorted(products.items())}
        self.file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def all(self) -> list[Product]:
        return list(self._load().values())

    def get(self, name: str) -> Product:
        products = self._load()
        if name not in products:
            known = ", ".join(sorted(products)) or "ninguno"
            raise ProductError(f"Producto desconocido: {name} (registrados: {known})")
        return products[name]

    def add(self, product: Product) -> Product:
        if not NAME.match(product.name):
            raise ProductError("Nombre de producto: minúsculas, números y guiones")
        if not re.match(r"^[\w.-]+/[\w.-]+$", product.github_repo):
            raise ProductError("El repositorio de GitHub debe ser owner/nombre")
        products = self._load()
        products[product.name] = product
        self._save(products)
        return product

    def update(self, name: str, **changes: object) -> Product:
        products = self._load()
        current = self.get(name)
        products[name] = current.model_copy(update=changes)
        self._save(products)
        return products[name]

    # ------------------------------------------------------------------ rutas gestionadas
    def clone_dir(self, name: str, slot: int = 0) -> Path:
        """Copia local del producto. PAR-1 (0.88.0): cada parte en paralelo trabaja en su propia copia."""
        return self.home / "products" / name if slot == 0 else self.home / "parallel" / f"{name}-{slot}"

    def hidden_dir(self, name: str, item: str) -> Path:
        return self.home / "hidden-tests" / name / item


def sync_clone(store: ProductStore, product: Product, exec: Exec = _run, slot: int = 0) -> Path:
    """Deja la copia local idéntica a GitHub en `dev` (la crea si no existe). Nunca hay trabajo local
    que conservar: lo que no está en GitHub no existe para la fábrica."""
    path = store.clone_dir(product.name, slot)
    if not (path / ".git").is_dir():
        path.parent.mkdir(parents=True, exist_ok=True)
        exec(["gh", "repo", "clone", product.github_repo, str(path)])
    git = ["git", "-C", str(path)]
    exec([*git, "fetch", "--prune", "origin"])
    exec([*git, "checkout", "-B", "dev", "origin/dev"])
    exec([*git, "reset", "--hard", "origin/dev"])
    exec([*git, "clean", "-fdx"])
    return path


def create_on_github(
    store: ProductStore, product: Product, *, protect: Callable[[str], None] | None = None, exec: Exec = _run
) -> Path:
    """Crea el repositorio PÚBLICO del producto con el esqueleto, ramas main y dev, y su protección."""
    from factory.product_template import write_skeleton

    path = store.clone_dir(product.name)
    if path.exists():
        raise ProductError(f"Ya existe una copia local en {path}")
    path.mkdir(parents=True)
    git = ["git", "-C", str(path)]
    exec([*git, "init", "-q", "-b", "main"])
    write_skeleton(path, product.name)
    exec([*git, "add", "-A"])
    orch = identity.IDENTITIES["orchestrator"]
    exec(
        [*git, "-c", f"user.name={orch.display_name}", "-c", f"user.email={orch.email}", "commit", "-q", "-m",
         f"Esqueleto del producto {product.name}\n\nFactory-Role: orchestrator\nFactory-Item: bootstrap"]
    )  # fmt: skip
    exec([*git, "branch", "dev"])
    exec(
        ["gh", "repo", "create", product.github_repo, "--public", "--source", str(path), "--remote", "origin"]
    )
    exec([*git, "push", "-q", "-u", "origin", "main", "dev"])
    if protect:
        protect(product.github_repo)
    return path


PRODUCT_CHECKS = (
    "gitflow",
    "stack declarado",
    "plan de gates íntegro",
    "gates de entrada en pre (dev)",
    "gates de paso a pro (main)",
)


def protect_branches(repo: str, checks: tuple[str, ...] = PRODUCT_CHECKS) -> None:
    """dev y main: PR obligatoria, checks en verde, sin force-push ni borrado (también admins). «Al día con
    la base» solo en dev (0.43.0): main solo recibe de dev, y cada merge de release deja en main un commit
    que dev no tiene; con «al día» en main, desde la segunda release la PR queda bloqueada («BEHIND»)."""
    for branch in ("dev", "main"):
        _protect(repo, branch, checks, up_to_date=branch == "dev")


def _protect(repo: str, branch: str, checks: tuple[str, ...], *, up_to_date: bool) -> None:
    body = {
        "required_status_checks": {"strict": up_to_date, "checks": [{"context": c} for c in checks]},
        "enforce_admins": True,
        "required_pull_request_reviews": None,
        "restrictions": None,
        "allow_force_pushes": False,
        "allow_deletions": False,
        "required_conversation_resolution": True,
    }
    proc = subprocess.run(
        ["gh", "api", "-X", "PUT", f"repos/{repo}/branches/{branch}/protection", "--input", "-"],
        input=json.dumps(body),
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        raise ProductError(f"No se pudo proteger {repo}@{branch}: {proc.stdout[-300:]} {proc.stderr[-300:]}")
