"""Entrada de peticiones: texto libre, documento funcional o transcripción → un ticket en la cola de Jira.

La fábrica no interpreta nada aquí: guarda la petición LITERAL como ticket (el texto corto en la
descripción; lo largo, como adjunto). El triaje y el troceado los hace después la cola.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from factory.integrations.jira import DESIGN_GUIDE, JiraGateway

# DESIGN-2 (0.93.0): una guía de diseño se adjunta aunque sea corta, para que llegue a cada parte
INLINE_LIMIT = 20_000  # por encima, la petición viaja como adjunto (la descripción de Jira tiene límite)
TEXT_SUFFIXES = (".txt", ".md", ".markdown", ".vtt", ".srt", ".csv", ".json", ".html")


class IntakeError(ValueError):
    pass


def read_document(path: Path) -> str:
    """Texto de un documento funcional o una transcripción (texto, Markdown, subtítulos, Word o PDF)."""
    suffix = path.suffix.lower()
    if suffix in TEXT_SUFFIXES:
        return path.read_text(encoding="utf-8", errors="replace")
    if suffix == ".docx":
        with zipfile.ZipFile(path) as z:
            root = ElementTree.fromstring(z.read("word/document.xml"))
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paragraphs = ["".join(t.text or "" for t in p.iter(f"{ns}t")) for p in root.iter(f"{ns}p")]
        return "\n".join(paragraphs).strip() + "\n"
    if suffix == ".pdf":
        if shutil.which("pdftotext") is None:
            raise IntakeError("Para leer PDF hace falta `pdftotext` (paquete poppler-utils)")
        out = subprocess.run(
            ["pdftotext", "-layout", str(path), "-"],
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        )
        if out.returncode != 0:
            raise IntakeError(f"No se pudo leer el PDF: {out.stderr.strip()[:300]}")
        return out.stdout
    raise IntakeError(f"Formato no admitido: {path.name} (usa texto, Markdown, subtítulos, Word o PDF)")


def _title(text: str) -> str:
    first = next((line.strip(" #*-\t") for line in text.splitlines() if line.strip()), "Petición")
    first = re.sub(r"\s+", " ", first)
    return first if len(first) <= 90 else first[:87].rstrip() + "…"


def submit(
    jira: JiraGateway,
    *,
    text: str = "",
    documents: list[Path] | None = None,
    title: str | None = None,
    priority: str | None = None,
) -> str:
    """Crea el ticket de la petición en la cola. Devuelve su clave."""
    from factory.control_plane.queue import REQUEST

    docs = [(p.name, read_document(p)) for p in documents or []]
    if not text.strip() and not any(body.strip() for _, body in docs):
        raise IntakeError("La petición está vacía")
    inline = [text.strip()] if text.strip() else []
    attachments: list[tuple[str, str]] = []
    for name, body in docs:
        guide = Path(name).name.lower().startswith(DESIGN_GUIDE)  # DESIGN-2: la guía viaja siempre adjunta
        if not guide and len(body) <= INLINE_LIMIT and sum(map(len, inline)) + len(body) <= INLINE_LIMIT:
            inline.append(f"Documento «{name}»:\n\n{body.strip()}")
        else:
            attachments.append((f"{Path(name).stem}.md", body))
    description = "\n\n".join(inline) or "La petición completa está en los documentos adjuntos."
    if attachments:
        description += "\n\nDocumentos adjuntos: " + ", ".join(n for n, _ in attachments)
    summary = title or _title(text or docs[0][1])
    issue = jira.create_issue("po", summary, description, labels=(REQUEST,), priority=priority)
    key = str(issue["key"])
    for name, body in attachments:
        jira.attach("po", key, name, body)
    return key
