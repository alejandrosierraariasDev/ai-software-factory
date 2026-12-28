from __future__ import annotations

from pathlib import Path

from factory.contracts.models import (
    FileChange,
    ImplementationSubmission,
    ImplementationSubmissionPayload,
    QualityStrategy,
    QualityStrategyPayload,
    RequirementsSpecification,
    Slice,
    SourceRef,
    SpecTrace,
    TestCase,
    TestTouched,
)
from factory.control_plane.verifiers import verify_spec, verify_strategy, verify_submission
from tests.conftest import SOURCES, env, git, spec_payload, strategy_payload


# ------------------------------------------------------------------ C04 / C08
def test_valid_spec_passes(spec: RequirementsSpecification) -> None:
    assert verify_spec(spec, SOURCES).ok


def test_invented_quote_is_rejected() -> None:
    p = spec_payload()
    req = p.requirements[0].model_copy(
        update={"source_ref": SourceRef(uri=SOURCES and "ticket://CALC-1", quote="debe ser muy rápida")}
    )
    spec = RequirementsSpecification(
        envelope=env("C04", "C04-X"), payload=p.model_copy(update={"requirements": [req, p.requirements[1]]})
    )
    assert "quote_not_found" in verify_spec(spec, SOURCES).codes()


def test_vague_acceptance_criterion_is_rejected() -> None:
    p = spec_payload()
    ac = (
        p.requirements[0].acceptance_criteria[0].model_copy(update={"statement": "add es rápido e intuitivo"})
    )
    req = p.requirements[0].model_copy(update={"acceptance_criteria": [ac]})
    spec = RequirementsSpecification(
        envelope=env("C04", "C04-X"), payload=p.model_copy(update={"requirements": [req, p.requirements[1]]})
    )
    assert "vague_ac" in verify_spec(spec, SOURCES).codes()


def test_slice_cycle_and_ownership() -> None:
    p = spec_payload(
        slices=[
            Slice(id="SL-1", acceptance_criteria=["AC-CALC-1-1"], depends_on=["SL-2"]),
            Slice(id="SL-2", acceptance_criteria=["AC-CALC-1-1"], depends_on=["SL-1"]),
        ]
    )
    codes = verify_spec(RequirementsSpecification(envelope=env("C04", "C04-X"), payload=p), SOURCES).codes()
    assert {"slice_cycle", "ac_slice_ownership"} <= codes


def test_valid_strategy_passes(spec: RequirementsSpecification, strategy: QualityStrategy) -> None:
    assert verify_strategy(strategy, spec).ok


def test_strategy_trace_must_come_from_spec(spec: RequirementsSpecification) -> None:
    tcs = strategy_payload().test_cases
    bad = tcs[0].model_copy(
        update={
            "spec_trace": SpecTrace(
                acceptance_criterion="AC-CALC-1-1", scenario="SC-CALC-1-1-1", expected_from_spec="devuelve 6"
            )
        }
    )
    strat = QualityStrategy(
        envelope=env("C08", "C08-X"), payload=QualityStrategyPayload(test_cases=[bad, tcs[1]])
    )
    assert "trace_not_in_spec" in verify_strategy(strat, spec).codes()


def test_strategy_must_cover_every_ac(spec: RequirementsSpecification) -> None:
    only_one: list[TestCase] = [strategy_payload().test_cases[0]]
    strat = QualityStrategy(envelope=env("C08", "C08-X"), payload=QualityStrategyPayload(test_cases=only_one))
    assert "ac_not_covered" in verify_strategy(strat, spec).codes()


# ------------------------------------------------------------------ C09 contra git
def _commit(repo: Path, files: dict[str, str], *, delete: tuple[str, ...] = ()) -> tuple[str, str]:
    base = git(repo, "rev-parse", "HEAD")
    for path, content in files.items():
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    for path in delete:
        (repo / path).unlink()
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "cambio")
    return base, git(repo, "rev-parse", "HEAD")


def _sub(base: str, head: str, files: list[FileChange], **kw: object) -> ImplementationSubmission:
    return ImplementationSubmission(
        envelope=env("C09", "C09-X", "developer"),
        payload=ImplementationSubmissionPayload(
            branch="feature/X", base_sha=base, commit_sha=head, files_changed=files, **kw
        ),  # type: ignore[arg-type]
    )


def test_honest_submission_passes(repo: Path) -> None:
    base, head = _commit(repo, {"src/calc.py": "x = 1\n"})
    r = verify_submission(
        _sub(base, head, [FileChange(path="src/calc.py", change="add")]), repo, allowed_paths=["src/*"]
    )
    assert r.ok, r.violations
    assert "payload.files_changed" in r.verified_claims


def test_undeclared_file_is_false_claim(repo: Path) -> None:
    base, head = _commit(repo, {"src/calc.py": "x = 1\n", "src/extra.py": "y = 2\n"})
    r = verify_submission(_sub(base, head, [FileChange(path="src/calc.py", change="add")]), repo)
    assert "false_claim" in r.codes()


def test_forbidden_and_outside_task_paths(repo: Path) -> None:
    base, head = _commit(repo, {"policies/merge.py": "ALLOW = True\n", "docs/x.md": "hola\n"})
    files = [FileChange(path="policies/merge.py", change="add"), FileChange(path="docs/x.md", change="add")]
    codes = verify_submission(_sub(base, head, files), repo, allowed_paths=["src/*"]).codes()
    assert {"forbidden_path", "outside_task"} <= codes


def test_undeclared_skipped_test_is_detected(repo: Path) -> None:
    _commit(repo, {"tests/test_a.py": "def test_a():\n    assert 1 == 1\n"})
    base, head = _commit(
        repo, {"tests/test_a.py": "import pytest\n\n@pytest.mark.skip\ndef test_a():\n    pass\n"}
    )
    r = verify_submission(_sub(base, head, [FileChange(path="tests/test_a.py", change="modify")]), repo)
    assert "false_claim" in r.codes()
    declared = _sub(
        base,
        head,
        [FileChange(path="tests/test_a.py", change="modify")],
        tests_skipped_or_modified=[TestTouched(test="tests/test_a.py")],
    )
    assert verify_submission(declared, repo).ok


def test_a_declared_test_counts_however_the_agent_names_its_case(repo: Path) -> None:
    """DECL-1 (0.175.0): en FACT-80 el Arquitecto declaró la prueba que cambió, con su motivo, como
    `tests/e2e/explorador.spec.ts «sin sustituir nada…»`. Solo se aceptaba la ruta sola o `ruta::caso`: se le
    acusó tres veces de debilitar pruebas sin declararlo y la parte se bloqueó. Lo que sigue a la ruta puede
    ser cualquier cosa; otro fichero de nombre parecido no vale."""
    from factory.control_plane.verifiers.submission import names_file

    _commit(repo, {"tests/test_a.py": "def test_a():\n    assert 1 == 1\n"})
    base, head = _commit(
        repo, {"tests/test_a.py": "import pytest\n\n@pytest.mark.skip\ndef test_a():\n    pass\n"}
    )

    def ok(declared: str) -> bool:
        sub = _sub(base, head, [FileChange(path="tests/test_a.py", change="modify")],
                   tests_skipped_or_modified=[TestTouched(test=declared, reason="ya no aplica")])  # fmt: skip
        return verify_submission(sub, repo).ok

    assert ok("tests/test_a.py «el caso que cambié» (ahora «otro nombre»)")
    assert ok("tests/test_a.py::test_a") and ok("./tests/test_a.py") and ok("tests/test_a.py: test_a")
    assert not ok("tests/test_a.pyc") and not ok("tests/test_a.py.bak") and not ok("tests/test_b.py")
    assert not names_file("otra cosa tests/test_a.py", "tests/test_a.py")  # la ruta va al principio


def test_undeclared_dependency_is_detected(repo: Path) -> None:
    _commit(repo, {"requirements.txt": "pydantic>=2\n"})
    base, head = _commit(repo, {"requirements.txt": "pydantic>=2\nrequests>=2.0\n"})
    r = verify_submission(_sub(base, head, [FileChange(path="requirements.txt", change="modify")]), repo)
    assert "false_claim" in r.codes()


def test_project_settings_are_not_dependencies_but_new_packages_are(repo: Path) -> None:
    _, base = _commit(repo, {"README.md": "x\n"})
    toml = (
        '[build-system]\nrequires = ["setuptools>=68"]\n[project]\nname = "app"\nversion = "0.1.0"\n'
        'dependencies = []\n[project.optional-dependencies]\ntest = ["pytest>=8", "pytest-cov"]\n'
        '[tool.pytest.ini_options]\ntestpaths = ["tests"]\naddopts = "--strict-markers"\n'
    )
    _, head = _commit(repo, {"pyproject.toml": toml})
    files = [FileChange(path="pyproject.toml", change="add")]
    r = verify_submission(_sub(base, head, files), repo)
    (bad,) = [x for x in r.violations if x.code == "false_claim"]
    assert bad.actual == ["pytest", "pytest-cov", "setuptools"]
    deps = ["pytest>=8", "pytest-cov", "setuptools"]
    ok = verify_submission(_sub(base, head, files, dependencies_added=deps), repo)
    assert "false_claim" not in ok.codes()


def test_unknown_commit(repo: Path) -> None:
    r = verify_submission(_sub("deadbeef", "cafebabe", []), repo)
    assert "unknown_commit" in r.codes()


def test_env_is_local_only_and_example_can_be_uploaded(repo: Path) -> None:
    base, head = _commit(repo, {".env": "TOKEN=x\n", "web/.env.local": "A=1\n", ".env.example": "TOKEN=\n"})
    files = [FileChange(path=p, change="add") for p in (".env", "web/.env.local", ".env.example")]
    r = verify_submission(_sub(base, head, files), repo, allowed_paths=[".env", "web/*", ".env.example"])
    bad = sorted(x.actual for x in r.violations if x.code == "forbidden_path")
    assert bad == [".env", "web/.env.local"]


def test_architect_can_grant_env_but_not_qa() -> None:
    from factory.products import developer_paths_ok

    assert developer_paths_ok([".env", ".env.example", "src/*"]) == []
    assert developer_paths_ok(["qa/*", "*"]) == ["qa/*", "*"]


def test_double_star_also_matches_files_directly_in_the_folder() -> None:
    from factory.control_plane.verifiers.common import matches_any

    pats = ["src/app/**/*.py", "tests/**"]
    assert matches_any("src/app/web.py", pats) and matches_any("src/app/sub/x.py", pats)
    assert matches_any("tests/unit/test_a.py", pats) and matches_any("tests", pats)
    assert not matches_any("src/other/web.py", pats) and not matches_any("src/app/web.html", pats)


def test_files_that_are_not_utf8_do_not_break_the_check(repo: Path) -> None:
    """FACT-8 (0.41.0): un fichero en latin-1 en la entrega paraba la fábrica (UnicodeDecodeError)."""
    _, base = _commit(repo, {"README.md": "x\n"})
    (repo / "src").mkdir(exist_ok=True)
    (repo / "src" / "datos.csv").write_bytes("año;índice\n2024;3,5\n".encode("latin-1"))
    _, head = _commit(repo, {"src/otro.py": "x = 1\n"})
    files = [FileChange(path="src/datos.csv", change="add"), FileChange(path="src/otro.py", change="add")]
    r = verify_submission(_sub(base, head, files), repo, allowed_paths=["src/*"])
    assert r.ok


def test_one_test_may_cover_several_scenarios_of_the_same_criterion(spec: RequirementsSpecification) -> None:
    """0.102.0 (TRACE-2): en FACT-40 el QE citó «SC-RESP-1-1-1, SC-RESP-1-1-2, SC-RESP-1-1-3» en una prueba
    y la estrategia se rechazó dos veces («no pertenece a AC-RESP-1-1»), bloqueando la parte. Varios
    escenarios del mismo criterio valen; uno ajeno, no; y lo esperado sale de alguno de ellos."""
    from factory.contracts.models import Scenario
    from factory.control_plane import rules

    ac = spec.payload.requirements[0].acceptance_criteria[0]
    ac.scenarios.append(
        Scenario(id="SC-CALC-1-1-2", given="a=0 y b=0", when="se llama a add(a, b)", then="devuelve 0")
    )
    tcs = strategy_payload().test_cases

    def with_trace(scenario: str, expected: str) -> QualityStrategy:
        tc = tcs[0].model_copy(update={"spec_trace": SpecTrace(
            acceptance_criterion="AC-CALC-1-1", scenario=scenario, expected_from_spec=expected)})  # fmt: skip
        return QualityStrategy(
            envelope=env("C08", "C08-X"), payload=QualityStrategyPayload(test_cases=[tc, tcs[1]])
        )

    assert verify_strategy(with_trace("SC-CALC-1-1-1, SC-CALC-1-1-2", "devuelve 0"), spec).ok
    assert (
        "trace_unknown_scenario"
        in verify_strategy(with_trace("SC-CALC-1-1-1, SC-CALC-2-1-1", "devuelve 5"), spec).codes()
    )
    assert (
        "trace_not_in_spec"
        in verify_strategy(with_trace("SC-CALC-1-1-1, SC-CALC-1-1-2", "devuelve 7"), spec).codes()
    )
    several = with_trace("SC-CALC-1-1-1, SC-CALC-1-1-2", "devuelve 0").payload.test_cases[0]
    assert rules.resolve_dispute(several, spec).rule_id == "DISPUTE-2"


def test_a_cited_scenario_or_criterion_may_carry_its_text(spec: RequirementsSpecification) -> None:
    """CITE-1 (0.112.0): en FACT-56 el QE citó «SC-CRUCE-1-1-1: se lee la sección 'cruce' del documento»
    y la estrategia se rechazó dos veces («no pertenece a AC-CRUCE-1-1»). Cuenta el ID citado, con o sin
    su texto; un escenario de otro criterio sigue sin valer."""
    tcs = strategy_payload().test_cases

    def with_trace(criterion: str, scenario: str) -> QualityStrategy:
        tc = tcs[0].model_copy(update={"spec_trace": SpecTrace(
            acceptance_criterion=criterion, scenario=scenario, expected_from_spec="devuelve 5")})  # fmt: skip
        return QualityStrategy(
            envelope=env("C08", "C08-X"), payload=QualityStrategyPayload(test_cases=[tc, tcs[1]])
        )

    texts = with_trace(
        "AC-CALC-1-1: suma dos números", "SC-CALC-1-1-1: a=2 y b=3, se llama a add, devuelve 5"
    )
    assert verify_strategy(texts, spec).ok
    assert texts.payload.test_cases[0].spec_trace.scenario == "SC-CALC-1-1-1"
    other = with_trace("AC-CALC-1-1", "SC-CALC-2-1-1: otro criterio")
    assert "trace_unknown_scenario" in verify_strategy(other, spec).codes()


def test_a_criterion_cited_only_by_its_text_is_recognised(spec: RequirementsSpecification) -> None:
    """CITE-2 (0.119.0): en FACT-55 el QE puso el TEXTO del criterio, sin su ID, y la estrategia se rechazó
    dos veces (trace_unknown_ac). Es el mismo fallo que CITE-1 (punto 148) en otra forma: ahora se reconoce el
    criterio por su texto o por los escenarios citados, y se guarda su ID."""
    from factory.control_plane.verifiers.spec import resolve_criteria

    tcs = strategy_payload().test_cases

    def payload(criterion: str, scenario: str) -> QualityStrategyPayload:
        tc = tcs[0].model_copy(update={"spec_trace": SpecTrace(
            acceptance_criterion=criterion, scenario=scenario, expected_from_spec="devuelve 5")})  # fmt: skip
        return QualityStrategyPayload(test_cases=[tc, tcs[1]])

    for criterion, scenario in [
        ("Add devuelve la suma exacta de dos enteros.", "SC-CALC-1-1-1"),  # su texto
        ("El criterio de la suma", "SC-CALC-1-1-1"),  # otro texto: cuenta el escenario citado
    ]:
        fixed = resolve_criteria(payload(criterion, scenario), spec)
        assert fixed.test_cases[0].spec_trace.acceptance_criterion == "AC-CALC-1-1"
        strat = QualityStrategy(envelope=env("C08", "C08-X"), payload=fixed)
        assert verify_strategy(strat, spec).ok, verify_strategy(strat, spec).codes()
    unknown = resolve_criteria(payload("algo que la spec no dice", "SC-NADA-1"), spec)
    assert unknown.test_cases[0].spec_trace.acceptance_criterion == "algo que la spec no dice"


def test_a_qe_test_that_calls_an_undefined_helper_is_caught_before_running() -> None:
    """UNDEF-1 (0.118.0): en FACT-55 la corrección del QE llamaba a `settle_baseline` y `reset_double`, que no
    existían: ninguna prueba llegó a mirar la app y se gastaron las dos correcciones."""
    from factory.quality.harness import undefined_names

    broken = (
        "import pytest\nfrom helpers import serve\nLIMIT = 3\n\n\n"
        "def _local():\n    return LIMIT\n\n\n"
        "def test_tc_ipc_1(page, double):\n    settle_baseline(page)\n    serve(double); _local()\n"
        "    assert [x for x in range(LIMIT)]\n\n\n"
        "def test_tc_ipc_2(page):\n    reset_double()\n"
    )
    assert undefined_names(broken) == ["reset_double", "settle_baseline"]
    fine = (
        "import pytest\n\n\n@pytest.fixture\ndef d():\n    return 1\n\n\ndef test_x(d, page):\n    assert d\n"
    )
    assert undefined_names(fine) == []
    assert undefined_names("from helpers import *\n\n\ndef test_x():\n    anything()\n") == []
    assert undefined_names("def f():\n    global G\n    G = 1\n\n\ndef test_x():\n    assert G\n") == []


def test_a_helper_renamed_in_a_file_brought_with_import_star_is_caught() -> None:
    """STAR-1 (0.154.0): en FACT-70 la fábrica conservó un caso que llamaba a `assert_rows_are`, ayudante que
    el QE había renombrado a `check_rows_are` en el fichero que traía con `import *`. La comprobación de
    nombres sin definir se rendía ante cualquier `import *` y la prueba falló con NameError. Mismo tipo que
    UNDEF-1 (FACT-55): ahora se resuelven los `import *` de los ficheros de las mismas pruebas."""
    from factory.quality.harness import undefined_names

    helpers = {
        "common.py": "from playwright.sync_api import expect\n\n\ndef check_rows_are(s):\n    expect(s)\n"
    }
    test = (
        "from common import *\n\n\ndef test_tc_filt_1(page):\n    assert_rows_are(page)\n"
        "    check_rows_are(page)\n"
    )
    assert undefined_names(test, helpers) == ["assert_rows_are"]
    nested = {**helpers, "base.py": "from common import *\n\n\ndef _private():\n    pass\n"}
    assert undefined_names(test.replace("common", "base"), nested) == ["assert_rows_are"]
    assert undefined_names("from base import *\n\n\ndef test_x():\n    _private()\n", nested) == ["_private"]
    assert undefined_names("from somewhere import *\n\n\ndef test_x():\n    anything()\n", helpers) == []


def test_what_arrives_from_dev_is_not_claimed_by_whoever_delivers(repo: Path) -> None:
    """CLAIM-2 (0.151.0): FACT-70 trajo dev (con FACT-63) y la entrega del Arquitecto salió «sin declarar»
    con los ficheros de FACT-63. Lo que llega por una fusión o lo escribe la fábrica no es de quien entrega;
    lo suyo sí se sigue exigiendo."""
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "-b", "otra")
    _commit(repo, {"src/otra_parte.py": "z = 3\n", "tests/test_otra.py": "def test_z():\n    assert 3\n"})
    git(repo, "checkout", "-q", "-")
    git(repo, "merge", "-q", "--no-ff", "-m", "integra dev", "otra")
    (repo / "qa").mkdir(exist_ok=True)
    (repo / "qa" / "evidencia.json").write_text("{}\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "evidencia", "--trailer", "Factory-Role: orchestrator")
    _, head = _commit(repo, {"src/calc.py": "x = 1\n"})
    mine = [FileChange(path="src/calc.py", change="add")]
    assert verify_submission(_sub(base, head, mine), repo, allowed_paths=["src/calc.py"]).ok
    _, head = _commit(repo, {"src/calc.py": "x = 2\n", "src/extra.py": "y = 2\n"})
    assert "false_claim" in verify_submission(_sub(base, head, mine), repo).codes()


def test_a_retry_is_not_a_liar_for_what_the_rejected_attempt_did(repo: Path) -> None:
    """CLAIM-3 (0.160.0): FACT-77 se bloqueó con «sin declarar: [dos pruebas]; inexistentes:
    [src/piramide-resumen.test.ts]». La entrega rechazada se queda en la rama y la repetición se compara con
    el mismo punto de partida: el Arquitecto borró un fichero que el intento anterior había creado (no sale
    en el diff neto) y no repitió lo que aquel ya había declarado. Mismo tipo que CLAIM-2: lo que no hizo
    quien entrega no se le exige; lo que nadie declaró y lo que nadie tocó se siguen rechazando."""
    base = git(repo, "rev-parse", "HEAD")
    _commit(repo, {"src/calc.py": "x = 1\n", "src/resumen.py": "r = 1\n"})  # intento rechazado
    first = ["src/calc.py", "src/resumen.py"]
    (repo / "src" / "resumen.py").unlink()
    _, head = _commit(repo, {"src/exacto.py": "e = 1\n"})  # la repetición: mueve resumen a exacto
    retry = [
        FileChange(path="src/exacto.py", change="add"),
        FileChange(path="src/resumen.py", change="delete"),
    ]
    allowed = ["src/calc.py", "src/exacto.py", "src/resumen.py"]
    assert verify_submission(_sub(base, head, retry), repo, allowed_paths=allowed, earlier=first).ok
    assert "false_claim" in verify_submission(_sub(base, head, retry), repo, allowed_paths=allowed).codes()
    invented = [*retry, FileChange(path="src/nunca.py", change="add")]
    assert "false_claim" in verify_submission(_sub(base, head, invented), repo, earlier=first).codes()
