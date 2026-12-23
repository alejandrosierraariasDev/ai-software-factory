"""GATE-FIG-1 (0.131.0, idea de gdd): de quién fue cada fallo y cifras por comprobación, sin agentes."""

from __future__ import annotations

from pathlib import Path

from factory.quality.gate_figures import attribute, figures, judge_of, zone_of, zones


def run(gate: str, result: str, sha: str, judge: str = "j1") -> dict[str, str]:
    return {"gate": gate, "result": result, "sha": sha, "judge": judge}


def test_each_failure_is_blamed_on_what_changed_before_the_next_pass() -> None:
    runs = [
        run("QE REQ-1", "fail", "a"), run("QE REQ-1", "pass", "b"),  # cambió el código: producto
        run("QE REQ-2", "fail", "a"), run("QE REQ-2", "pass", "a", "j2"),  # solo cambió la prueba
        run("previa lint", "fail", "a"), run("previa lint", "pass", "a"),  # nada cambió: entorno
        run("QE REQ-3", "fail", "a"),  # sin pase posterior: abierto
    ]  # fmt: skip
    assert [(f["gate"], f["cause"]) for f in attribute(runs)] == [
        ("QE REQ-1", "producto"), ("QE REQ-2", "prueba"), ("previa lint", "entorno"), ("QE REQ-3", "abierto"),
    ]  # fmt: skip


def test_figures_propose_quarantine_lowering_and_stronger_tests() -> None:
    runs = [run("previa lint", "fail", "a"), run("previa lint", "pass", "a")]  # inestable
    runs += [run("QE REQ-1", "pass", str(i)) for i in range(10)]  # silenciosa
    for i in range(3):  # tres fallos que fueron de la propia prueba
        runs += [run("QE REQ-2", "fail", "x", f"j{i}"), run("QE REQ-2", "pass", "x", f"j{i + 1}")]
    got = figures(runs)
    assert got["previa lint"]["inestable"] and "cuarentena" in got["previa lint"]["propuestas"][0]
    assert any("rebajar" in p for p in got["QE REQ-1"]["propuestas"])
    assert got["QE REQ-2"]["por_causa"] == {"prueba": 3}
    assert any("pruebas más fuertes" in p for p in got["QE REQ-2"]["propuestas"])


def test_the_judge_changes_when_the_tests_change(tmp_path: Path) -> None:
    (tmp_path / "t.py").write_text("a")
    first = judge_of(tmp_path)
    (tmp_path / "t.py").write_text("b")
    assert first and judge_of(tmp_path) != first
    assert judge_of(tmp_path / "no") == ""


def test_zones_earn_trust_with_clean_changes_and_the_protected_one_never_does() -> None:
    """ZONE-1 (0.135.0, idea de gdd): la zona protegida la declara la persona y nunca gana confianza; las
    demás la ganan tras 10 cambios limpios seguidos y la pierden con uno que no lo fue."""
    assert zone_of("src/pay/card.ts", ("src/pay",)) == "protegida"
    assert zone_of("src/pay/card.ts", ("src/pay/*",)) == "protegida"
    assert zone_of("web/app.ts", ("src/pay",)) == "web"
    changes = [{"zones": ["web", "protegida"], "clean": True}] * 10
    st = zones(changes)
    assert st["web"]["estado"] == "verde" and st["web"]["propuestas"]
    assert st["protegida"]["estado"] == "roja" and not st["protegida"]["propuestas"]
    assert zones([*changes, {"zones": ["web"], "clean": False}])["web"]["estado"] == "amarilla"
