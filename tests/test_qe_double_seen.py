"""SEEN-1 (0.153.0): FACT-70 se bloqueó porque la prueba del QE cambiaba el doble del INE con la app ya
arrancada; la app había guardado los datos al arrancar y nunca vio el cambio. Es el mismo tipo que FACT-55
(aprendizaje 163: las pruebas cambiaban los datos y la app nunca los veía). El QE recibe la regla general."""

from pathlib import Path

PROMPT = Path(__file__).resolve().parents[1] / "src" / "factory" / "agents" / "prompts" / "qe_strategy.md"


def test_the_qe_knows_a_double_change_only_counts_if_the_app_asks_again() -> None:
    text = PROMPT.read_text(encoding="utf-8")
    rule = text[text.index("(SEEN-1)") :].split("\n\n")[0]
    assert "precarga" in rule and "caché" in rule
    assert "vuelva a pedir los datos" in rule and "/__qe/calls" in rule and "app.env.json" in rule
