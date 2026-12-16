"""VISUAL-1 (0.85.0): la fábrica mira la página en móvil y escritorio, con capturas para el PO."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from factory.quality import visual
from factory.quality.container_harness import ContainerHarness
from tests.test_release_harness import JUNIT, _hidden, _product, strategy

# Lo que midió la comprobación en la web real de FACT-16 (16-12, a 375 px)
FACT_16 = {
    "375": {
        "overflow": 0,
        "repeated": ["Fuente: Instituto Nacional de Estadística (INE). Operaciones estadísticas del INE"],
        "overlaps": ["«2018» / «2019»", "«2019» / «2020»"],
    },
    "1280": {"overflow": -15, "repeated": [], "overlaps": []},
}


def test_each_kind_of_visual_problem_is_reported_in_plain_words() -> None:
    found = visual.problems(FACT_16 | {"768": {"overflow": 40}})
    assert any("aparece repetido" in p and p.startswith("a 375 px") for p in found)
    assert any("se pisan o se pegan: «2018» / «2019»" in p for p in found)
    assert any("se sale 40 px" in p for p in found)
    assert not any(p.startswith("a 1280 px") for p in found)  # en escritorio estaba bien


def test_the_check_looks_for_overflow_repeated_and_overlapping_text() -> None:
    compile(visual.TEST_SOURCE, visual.TEST_FILE, "exec")
    for what in ("scrollWidth", "repeated", "overlaps", "svg text"):
        assert what in visual.CHECK_JS
    assert "test_tc_" not in visual.TEST_SOURCE  # no se confunde con una prueba del QE


def test_the_harness_adds_the_check_and_keeps_the_screenshots(tmp_path: Path) -> None:
    hidden = _hidden(tmp_path, "blackbox")
    suites: list[set[str]] = []

    def docker(cmd: Sequence[str], cwd: Path | None, timeout: int) -> int:
        if "run" in cmd and any(a.endswith(":/out") for a in cmd):
            qe = Path(next(a for a in cmd if a.endswith(":/qe:ro")).removesuffix(":/qe:ro"))
            suites.append({p.name for p in qe.iterdir()})
            out = Path(next(a.split(":")[0] for a in cmd if a.endswith(":/out")))
            (out / "blackbox.xml").write_text(JUNIT.format(a="test_tc_calc_1_a", b="test_tc_calc_2_b"))
            (out / "visual.json").write_text(json.dumps(FACT_16))
            (out / "visual-375.png").write_bytes(b"png")
        return 0

    ContainerHarness(exec=docker).run(_product(tmp_path), hidden, strategy())
    assert suites and visual.TEST_FILE in suites[0]
    assert not (hidden / "blackbox" / visual.TEST_FILE).exists()  # la suite del QE no se toca
    looks, shots = visual.read(hidden / "visual")
    assert shots == ["visual-375.png"] and any("repetido" in p for p in looks)


def test_pytest_really_collects_the_check(tmp_path: Path) -> None:
    """0.89.0 (VISUAL-2): se llamaba zz_factory_visual.py y pytest no la recogía: en la nube no se ejecutó
    nunca y la prueba anterior solo miraba que el fichero estuviera. Ahora la recoge el pytest de verdad."""
    import subprocess
    import sys

    (tmp_path / visual.TEST_FILE).write_text(visual.TEST_SOURCE)
    cmd = [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"]
    out = subprocess.run([*cmd, "--rootdir", str(tmp_path), str(tmp_path)], capture_output=True, text=True)
    assert "test_factory_visual" in out.stdout, out.stdout + out.stderr


def test_a_check_that_left_no_result_is_reported(tmp_path: Path) -> None:
    (tmp_path / "out").mkdir()
    visual.collect(tmp_path / "out", tmp_path / "visual")
    assert visual.missing(tmp_path / "visual") and visual.read(tmp_path / "visual") == ([], [])
    (tmp_path / "out" / "visual.json").write_text("{}")  # sin página: hay resultado, vacío
    visual.collect(tmp_path / "out", tmp_path / "visual")
    assert not visual.missing(tmp_path / "visual")
