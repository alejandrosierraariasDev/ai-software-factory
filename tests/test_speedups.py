"""0.56.0: la vuelta tarda menos (REL-2, PRE-1, 2 intentos del Developer)."""

from __future__ import annotations

import json
from pathlib import Path

from factory.control_plane import preflight
from factory.control_plane.workflow import SliceConfig
from factory.quality import standalone_evaluator as sa


def _gate(name: str, category: str, direction: str, threshold: float) -> dict[str, object]:
    return {
        "name": name,
        "category": category,
        "direction": direction,
        "threshold": threshold,
        "stage": "dev",
    }


PLAN = {
    "gates": [
        _gate("mutation_score_new_code", "technical", "min", 0.9),
        _gate("load_p95_ms", "technical", "max", 2000),
        _gate("ui_smoke_failures", "business", "max", 0),
    ],
    "ratchets": [{"metric": "load_p95_ms", "direction": "max", "tolerance": 0.05}],
    # 0.65.0: el suelo viaja en gates.json; con el rendimiento quitado, decía «load_p95_ms: falta» (FACT-11)
    "floor": [{"name": "load_p95_ms", "direction": "max", "threshold": 2000, "stage": "dev"}],
}


def test_the_developer_gets_two_attempts_before_the_architect() -> None:
    assert SliceConfig(item="X").max_attempts == 2


def test_performance_is_not_required_in_pre_for_each_subtask(tmp_path: Path) -> None:
    plan, metrics = tmp_path / "gates.json", tmp_path / "m.json"
    plan.write_text(json.dumps(PLAN))
    metrics.write_text(json.dumps({"mutation_score_new_code": 0.95, "ui_smoke_failures": 0}))
    base = ["--plan", str(plan), "--stage", "dev", "--metrics", str(metrics)]
    assert sa.main(base) == sa.EXIT_FAIL  # sin la marca, falta el rendimiento
    assert sa.main([*base, "--perf-at-release"]) == sa.EXIT_OK
    main = ["--plan", str(plan), "--stage", "main", "--metrics", str(metrics), "--perf-at-release"]
    assert sa.main(main) == sa.EXIT_FAIL  # al pasar a pro, sí


def test_preflight_judges_only_what_it_measured() -> None:
    found = preflight.failures(PLAN, {"mutation_score_new_code": 0.7}, {"load_p95_ms": 10})
    assert found == ("mutation_score_new_code: no alcanza el umbral (valor 0.7, umbral 0.9)",)
    assert preflight.failures(PLAN, {"mutation_score_new_code": 0.95}, {}) == ()


def test_preflight_without_a_quality_plan_leaves_it_to_ci(tmp_path: Path) -> None:
    assert preflight.run(tmp_path, "X-1") is None


def test_preflight_tests_the_exact_commit_even_if_the_branch_moved_on(tmp_path: Path) -> None:
    """0.92.0 (PRE-2): la prueba previa corre mientras el QE verifica; se hace sobre el commit entregado."""
    import subprocess

    repo = tmp_path / "repo"
    (repo / "qa" / "phases" / "py").mkdir(parents=True)
    (repo / "qa" / "stack.json").write_text(json.dumps({"stacks": ["py"]}))
    (repo / "qa" / "gates.json").write_text(json.dumps(PLAN))
    write = 'echo "{\\"mutation_score_new_code\\": $(cat score)}" > metrics/m.json\n'
    (repo / "qa" / "phases" / "py" / "F1.sh").write_text("true\n")
    (repo / "qa" / "phases" / "py" / "F2.sh").write_text(write)

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                              check=True).stdout.strip()  # fmt: skip

    git("init", "-q")
    shas = []
    for score in ("0.5", "0.95"):
        (repo / "score").write_text(score)
        git("add", "-A")
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", score)
        shas.append(git("rev-parse", "HEAD"))
    assert preflight.run(repo, "X-1", sha=shas[0]) == (
        "mutation_score_new_code: no alcanza el umbral (valor 0.5, umbral 0.9)",
    )
    assert preflight.run(repo, "X-1", sha=shas[1]) == preflight.run(repo, "X-1") == ()


def test_a_preflight_that_cannot_finish_says_why(tmp_path: Path) -> None:
    """TIME-2 (0.143.0): en FACT-62, 67 y 72 la prueba previa se cortó 14 veces a los 25 min, en silencio, y
    la CI tuvo que cazar lo que ella debía. Ahora el límite es de 45 min y, si no se puede hacer, dice por qué
    (qué fase y si se pasó de tiempo o salió con error)."""
    import subprocess

    assert preflight.TIMEOUT_S >= 30 * 60
    repo = tmp_path / "repo"
    (repo / "qa" / "phases" / "py").mkdir(parents=True)
    (repo / "qa" / "stack.json").write_text(json.dumps({"stacks": ["py"]}))
    (repo / "qa" / "gates.json").write_text(json.dumps(PLAN))
    (repo / "qa" / "phases" / "py" / "F1.sh").write_text("true\n")
    (repo / "qa" / "phases" / "py" / "F2.sh").write_text("sleep 5\n")
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m",
                    "x"], check=True)  # fmt: skip
    assert preflight.run(repo, "X-1", timeout_s=1) is None
    assert "F2 (py) superó" in preflight.LAST_SKIP.pop("X-1")
    # PART-1 (0.145.0): FACT-69 llevó 19 avisos de lint a la CI porque la mutación (F2) se cortó y se tiraba
    # también lo que F1 ya había medido. Ahora lo medido se juzga; si algo falla, se dice.
    (repo / "qa" / "phases" / "py" / "F1.sh").write_text(
        'echo "{\\"mutation_score_new_code\\": 0.5}" > metrics/m.json\n'
    )
    who = ["-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "-C", str(repo), *who, "commit", "-qam", "f1"], check=True)
    assert preflight.run(repo, "X-1", timeout_s=1) == (
        "mutation_score_new_code: no alcanza el umbral (valor 0.5, umbral 0.9)",
    )
    # KEEP-1 (0.146.0): la cobertura se mide en F2 antes de la mutación y la fase la guarda al salir (`trap
    # EXIT`). Matarla de golpe la perdía; pedirle que pare la conserva.
    (repo / "qa" / "phases" / "py" / "F1.sh").write_text("true\n")
    (repo / "qa" / "phases" / "py" / "F2.sh").write_text(
        'trap \'echo "{\\"mutation_score_new_code\\": 0.4}" > metrics/m.json\' EXIT\nsleep 30\n'
    )
    subprocess.run(["git", "-C", str(repo), *who, "commit", "-qam", "trap"], check=True)
    assert preflight.run(repo, "X-1", timeout_s=2) == (
        "mutation_score_new_code: no alcanza el umbral (valor 0.4, umbral 0.9)",
    )
    (repo / "qa" / "phases" / "py" / "F2.sh").write_text("echo se rompe la fase; exit 3\n")
    subprocess.run(["git", "-C", str(repo), *who, "commit", "-qam", "y"], check=True)
    assert preflight.run(repo, "X-1") is None
    assert "F2 (py) salió con 3: se rompe la fase" in preflight.LAST_SKIP.pop("X-1")


def test_preflight_says_exactly_what_to_fix_so_nobody_measures_again(tmp_path: Path) -> None:
    """DETAIL-1 (0.106.0): FACT-43 bloqueada: el Arquitecto solo veía «mutación 0.989 (ref. 1.0)», volvía a
    lanzar Stryker para saber qué mutantes sobrevivían y agotaba los 30 minutos. La prueba previa ya tiene
    los informes: cada gate que falla lleva su lista concreta (fichero, línea y qué falla)."""
    import subprocess

    repo = tmp_path / "repo"
    (repo / "qa" / "phases" / "ts").mkdir(parents=True)
    plan = {
        "gates": [_gate("lint_errors", "technical", "max", 0)],
        "ratchets": [
            {"metric": "mutation_score_global", "direction": "min", "tolerance": 0},
            {"metric": "branch_coverage_global", "direction": "min", "tolerance": 0},
        ],
    }
    (repo / "qa" / "stack.json").write_text(json.dumps({"stacks": ["ts"]}))
    (repo / "qa" / "gates.json").write_text(json.dumps(plan))
    (repo / "qa" / "baseline.json").write_text(
        json.dumps({"mutation_score_global": 1.0, "branch_coverage_global": 1.0})
    )
    metrics = {"lint_errors": 2, "mutation_score_global": 0.98, "branch_coverage_global": 0.99}
    (repo / "qa" / "phases" / "ts" / "F1.sh").write_text("true\n")
    (repo / "qa" / "phases" / "ts" / "F2.sh").write_text(f"echo '{json.dumps(metrics)}' > metrics/m.json\n")
    f1, f2 = repo / "reports" / "ts" / "F1", repo / "reports" / "ts" / "F2"
    (f2 / "stryker").mkdir(parents=True)
    (f2 / "coverage").mkdir()
    f1.mkdir(parents=True)
    src = str(repo / "src" / "ipc.ts")
    (f1 / "eslint.json").write_text(json.dumps([{"filePath": src, "messages": [
        {"ruleId": "no-unused-vars", "line": 7, "message": "'x' is unused"}]}]))  # fmt: skip
    (f1 / "tsc.log").write_text("src/api.ts(3,5): error TS2322: Type 'string' is not assignable\n")
    mutant = {"mutatorName": "ConditionalExpression", "replacement": "true", "status": "Survived",
              "location": {"start": {"line": 12, "column": 1}}}  # fmt: skip
    killed = {**mutant, "status": "Killed", "location": {"start": {"line": 99, "column": 1}}}
    (f2 / "stryker" / "mutation.json").write_text(
        json.dumps({"files": {"src/ipc.ts": {"mutants": [mutant, killed]}}})
    )
    (f2 / "coverage" / "lcov.info").write_text(f"SF:{src}\nBRDA:20,0,0,1\nBRDA:21,0,1,0\nend_of_record\n")

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True)

    git("init", "-q")
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x")
    found = preflight.run(repo, "X-1")
    assert found is not None
    lint = next(f for f in found if f.startswith("lint_errors"))
    assert "src/ipc.ts:7 no-unused-vars: 'x' is unused" in lint
    assert "src/api.ts:3 TS2322" in lint
    mutation = next(f for f in found if "mutation_score_global" in f)
    assert "src/ipc.ts:12 mutante ConditionalExpression «true» sobrevive" in mutation
    assert ":99" not in mutation  # los mutantes muertos no se piden
    coverage = next(f for f in found if "branch_coverage_global" in f)
    assert "src/ipc.ts:21 rama sin probar" in coverage
    assert ":20 " not in coverage


def test_preflight_uses_the_factory_ratchets_not_the_old_copy_in_the_product(tmp_path: Path) -> None:
    """MUT-1 (0.111.0): FACT-54 se bloqueó con mutación 0.994 frente a 1.0, juzgada con la copia de
    gates.json que el producto tenía desde que se creó (tolerancia 0)."""
    import subprocess

    repo = tmp_path / "repo"
    (repo / "qa" / "phases" / "ts").mkdir(parents=True)
    old = {"gates": [], "ratchets": [{"metric": "mutation_score_global", "direction": "min", "tolerance": 0}]}
    (repo / "qa" / "stack.json").write_text(json.dumps({"stacks": ["ts"]}))
    (repo / "qa" / "gates.json").write_text(json.dumps(old))
    (repo / "qa" / "baseline.json").write_text(json.dumps({"mutation_score_global": 1.0}))
    (repo / "qa" / "phases" / "ts" / "F1.sh").write_text("true\n")
    (repo / "qa" / "phases" / "ts" / "F2.sh").write_text(
        "echo '{\"mutation_score_global\": 0.994}' > metrics/m.json\n"
    )
    for args in (
        ["init", "-q"],
        ["add", "-A"],
        ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"],
    ):
        subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True)
    assert preflight.run(repo, "X-1") == ()


def test_preflight_names_the_unit_test_that_fails_or_is_flaky(tmp_path: Path) -> None:
    """UNIT-1 (0.127.0): en FACT-55 la prueba previa dijo solo «flaky_tests 1, unit_test_failures 1» y el
    Developer no supo qué prueba arreglar. Como DETAIL-1 (0.106.0) con lint, mutación y cobertura: cada
    prueba que falla lleva su fichero, su nombre y el mensaje, y se dice si es inestable."""
    reports = tmp_path / "reports" / "typescript" / "F2"
    reports.mkdir(parents=True)
    src = str(tmp_path / "src" / "cache.test.ts")

    def run(i: int, flaky: str, broken: str) -> None:
        tests = [
            {"fullName": "caché caduca a tiempo", "status": flaky, "failureMessages": ["expected 1 to be 2"]},
            {"fullName": "caché guarda la serie", "status": broken, "failureMessages": ["boom"]},
            {"fullName": "caché vacía", "status": "passed", "failureMessages": []},
        ]
        (reports / f"vitest-run{i}.json").write_text(
            json.dumps({"testResults": [{"name": src, "assertionResults": tests}]})
        )

    run(1, "passed", "failed")
    run(2, "failed", "failed")
    found = preflight.annotate(
        ("flaky_tests: no alcanza el umbral (valor 1.0, umbral 0.0)",
         "unit_test_failures: no alcanza el umbral (valor 1.0, umbral 0.0)"),
        preflight.details(tmp_path / "reports", tmp_path),
    )  # fmt: skip
    for failure in found:
        assert "src/cache.test.ts «caché caduca a tiempo» inestable: falla en 1 de 2" in failure
        assert "expected 1 to be 2" in failure
        assert "src/cache.test.ts «caché guarda la serie» falla: boom" in failure
        assert "caché vacía" not in failure


def test_preflight_says_which_tests_stop_the_mutation_run(tmp_path: Path) -> None:
    """DRY-1 (0.129.0): en FACT-55 Stryker no midió porque una prueba fallaba en su ejecución inicial; la
    prueba previa solo cuenta lo medido, dio verde y la CI paró la parte («mutación sin evidencia»)."""
    log = (
        "\x1b[32m21:44:34 (4284) INFO DryRunExecutor\x1b[39m Starting initial test run\n"
        "\x1b[91m21:44:36 (4284) ERROR DryRunExecutor\x1b[39m "
        "One or more tests failed in the initial test run:\n"
        "\tla portada publicada (FACT-55) es la portada de la app\n"
        "\t\texpected '<!doctype html>' to be '<!doctype html>' // Object.is equality\n"
        "\x1b[91m21:44:36 (4284) ERROR Stryker\x1b[39m There were failed tests in the initial test run.\n"
    )
    (found,) = preflight.unmeasured(log, {"unit_test_failures": 0.0})
    assert found.startswith("mutation_score_global: sin medir")
    assert "la portada publicada (FACT-55) es la portada de la app" in found
    assert "Object.is equality" in found and "There were failed tests" not in found
    assert preflight.unmeasured(log, {"mutation_score_global": 1.0}) == ()
    assert preflight.unmeasured("todo bien", {}) == ()


def test_a_preflight_with_a_red_first_phase_does_not_wait_for_the_next(tmp_path: Path) -> None:
    """FAST-1 (0.159.0): en FACT-76 y FACT-69, tres avisos de lint (primera fase, 2 min) tardaron ~28 min en
    llegar al Arquitecto porque la prueba previa esperaba a la mutación (segunda fase). Si una fase ya deja
    algo en rojo, se dice sin lanzar la siguiente."""
    import subprocess

    repo = tmp_path / "repo"
    (repo / "qa" / "phases" / "py").mkdir(parents=True)
    (repo / "qa" / "stack.json").write_text(json.dumps({"stacks": ["py"]}))
    (repo / "qa" / "gates.json").write_text(json.dumps(PLAN))
    (repo / "qa" / "phases" / "py" / "F1.sh").write_text(
        'echo "{\\"mutation_score_new_code\\": 0.5}" > metrics/m.json\n'
    )
    (repo / "qa" / "phases" / "py" / "F2.sh").write_text("touch /tmp/no-existe/f2-ha-corrido; exit 3\n")
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    who = ["-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "-C", str(repo), *who, "commit", "-q", "-m", "x"], check=True)
    # Sin FAST-1, F2 corre, sale con 3 y la prueba previa no dice nada (None).
    assert preflight.run(repo, "X-1") == (
        "mutation_score_new_code: no alcanza el umbral (valor 0.5, umbral 0.9)",
    )


def test_the_local_mutation_reuses_what_it_already_tested(tmp_path: Path) -> None:
    """INCR-1 (0.162.0): en FACT-76 y FACT-77 la mutación (40 min) no cabía en el límite de la prueba previa:
    nunca la medía y la CI lo decía una hora después. Ahora guarda sus resultados por producto y la siguiente
    reutiliza lo ya detectado; los mutantes que sobrevivieron se vuelven a probar siempre."""
    import os
    import subprocess

    repo, cache = tmp_path / "repo", tmp_path / "cache" / "p"
    (repo / "qa" / "phases" / "py").mkdir(parents=True)
    (repo / "qa" / "stack.json").write_text(json.dumps({"stacks": ["py"]}))
    (repo / "qa" / "gates.json").write_text(json.dumps(PLAN))
    (repo / "qa" / "phases" / "py" / "F1.sh").write_text("true\n")
    # La fase apunta lo que recibe (para la prueba) y deja su informe incremental, como Stryker.
    (repo / "qa" / "phases" / "py" / "F2.sh").write_text(
        'cat "$QA_STRYKER_INCREMENTAL_FILE" > "$SEEN" 2>/dev/null || echo nada > "$SEEN"\n'
        "sleep ${SLOW:-0}\n"
        'echo \'{"files": {"a.ts": {"mutants": [{"id": "1", "status": "Killed"}, '
        '{"id": "2", "status": "Survived"}, {"id": "3", "status": "CompileError"}, '
        '{"id": "4", "status": "Timeout"}]}}}\' > "$QA_STRYKER_INCREMENTAL_FILE"\n'
    )
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    who = ["-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "-C", str(repo), *who, "commit", "-q", "-m", "x"], check=True)
    seen = tmp_path / "seen"
    os.environ["SEEN"] = str(seen)
    try:
        assert preflight.run(repo, "X-1", timeout_s=30, cache=cache) == ()
        assert seen.read_text().strip() == "nada"
        os.environ["SLOW"] = "0"
        assert preflight.run(repo, "X-2", timeout_s=30, cache=cache) == ()
        kept = [m["id"] for m in json.loads(seen.read_text())["files"]["a.ts"]["mutants"]]
        assert kept == ["1", "3"]  # los vivos y los cortados se vuelven a probar
        (cache / preflight.INCREMENTAL).write_text("esto no es JSON")  # un guardado roto no rompe nada
        assert preflight.run(repo, "X-3", timeout_s=30, cache=cache) == ()
        assert seen.read_text().strip() == "nada"
    finally:
        os.environ.pop("SEEN", None)
        os.environ.pop("SLOW", None)
    from factory import cloud

    assert cloud.MUTATION_CACHE in cloud.KEEP_DIRS  # viaja con el estado entre vueltas


def test_the_local_mutation_starts_from_what_the_ci_already_tested(tmp_path: Path) -> None:
    """INCR-2 (0.164.0): con 0.162.0 la primera mutación local debía hacerse entera con 75 min de margen; con
    dos tareas a la vez no cabía, nunca guardó nada y cada entrega perdió 75 min (5 veces el 26-12). La CI ya
    hace esa mutación entera en cada entrega: su informe se guarda al bajar la evidencia y, si falta (primera
    vez o estado perdido), se trae de la última CI en verde. Sin nada guardado no se alarga la espera."""
    from factory.integrations.github import GitHubError, GitHubGateway

    assert not hasattr(preflight, "COLD_TIMEOUT_S")
    cache = tmp_path / "cache"
    calls: list[list[str]] = []

    def gh(cmd: list[str]) -> str:
        calls.append(cmd)
        if cmd[:3] == ["gh", "run", "list"]:
            return json.dumps([{"databaseId": 7}, {"databaseId": 8}])
        if cmd[:3] == ["gh", "run", "download"]:
            if cmd[3] == "7":
                raise GitHubError("sin evidencia")
            where = Path(cmd[cmd.index("--dir") + 1]) / "evidencia-dev" / "reports" / "F2" / "stryker"
            where.mkdir(parents=True)
            (where / preflight.INCREMENTAL).write_text('{"files": {}, "de": "ci"}')
            return ""
        raise AssertionError(cmd)

    github = GitHubGateway("o/r", exec=gh, mutation_cache=cache)
    assert github.seed_mutation() is True  # la primera sin evidencia se salta
    assert json.loads((cache / preflight.INCREMENTAL).read_text())["de"] == "ci"
    before = len(calls)
    assert github.seed_mutation() is False and len(calls) == before  # ya hay: no se vuelve a pedir
    (cache / preflight.INCREMENTAL).write_text('{"files": {}, "de": "local"}')
    github.gate_metrics([{"bucket": "pass", "link": "https://github.com/o/r/actions/runs/8/job/1"}])
    assert json.loads((cache / preflight.INCREMENTAL).read_text())["de"] == "ci"  # cada CI bajada lo renueva
    assert GitHubGateway("o/r", exec=gh).seed_mutation() is False  # sin sitio donde guardarlo, nada


def test_the_browser_tests_of_the_app_run_locally_before_the_mutation(tmp_path: Path) -> None:
    """UI-PRE-1 (0.169.0, decisión de la persona del 27-12): en FACT-70, 75, 76, 77 (dos veces) y 78 un fallo
    de las pruebas de navegador de la app se supo tras una hora de CI. La prueba previa las ejecuta (F7) entre
    el análisis y la mutación: si fallan, se dice sin esperar a la mutación; si la fase no se puede hacer
    (entorno), se sigue con el resto en vez de abandonar."""
    import subprocess

    assert preflight.PHASES == ("F1", "F3", "F7", "F2")  # F3 desde INT-1 (0.179.0)
    plan = {**PLAN, "gates": [*PLAN["gates"], _gate("regression_failures", "technical", "max", 0)]}

    def repo_with(name: str, f7: str) -> Path:
        repo = tmp_path / name
        (repo / "qa" / "phases" / "py").mkdir(parents=True)
        (repo / "qa" / "stack.json").write_text(json.dumps({"stacks": ["py"]}))
        (repo / "qa" / "gates.json").write_text(json.dumps(plan))
        (repo / "qa" / "phases" / "py" / "F1.sh").write_text("true\n")
        (repo / "qa" / "phases" / "py" / "F7.sh").write_text(f7)
        (repo / "qa" / "phases" / "py" / "F2.sh").write_text(
            'echo "{\\"mutation_score_new_code\\": 0.5}" > metrics/f2.json\n'
        )
        subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        who = ["-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", "-C", str(repo), *who, "commit", "-q", "-m", "x"], check=True)
        return repo

    red = repo_with("red", 'echo "{\\"regression_failures\\": 2}" > metrics/f7.json\n')
    found = preflight.run(red, "X-1")
    assert found is not None and len(found) == 1 and found[0].startswith("regression_failures")
    broken = repo_with("broken", "echo sin navegador >&2; exit 7\n")
    found = preflight.run(broken, "X-2")  # F7 no se pudo hacer: la mutación se mide igual
    assert found is not None and len(found) == 1 and found[0].startswith("mutation_score_new_code")


def test_every_gate_that_counts_failed_tests_says_which_ones(tmp_path: Path) -> None:
    """INT-1 (0.179.0): en FACT-103 la CI dijo seis veces «integration_test_failures 1»; el Arquitecto no supo
    qué prueba era ni que fallaba el fichero entero (sus pruebas constan como omitidas) y la parte se bloqueó.
    Cuarto caso de DETAIL-1, UNIT-1 y E2E-1: se recorren todas las métricas que cuentan pruebas fallidas del
    preset, para que una nueva no pueda llegar otra vez solo con la cifra."""
    from factory.quality.presets import PRESETS

    others = ("regression_failures", "ui_smoke_failures", "flaky_tests")
    counted = {m for tools in PRESETS.values() for t in tools for m in t.metrics
               if m.endswith("test_failures") or m in others}  # fmt: skip
    explained = {*preflight.UNIT_GATES, *preflight.TEST_GATES}
    assert "integration_test_failures" in counted and counted <= explained, counted - explained

    reports = tmp_path / "reports" / "typescript" / "F3"
    reports.mkdir(parents=True)
    for kind in ("integration", "contract"):
        suites = [
            {"name": str(tmp_path / f"tests/{kind}/ingles.test.ts"), "status": "failed",
             "message": "\x1b[31mexpected null to be truthy\x1b[39m",
             "assertionResults": [{"fullName": "en inglés", "status": "skipped", "failureMessages": []}]},
            {"name": str(tmp_path / f"tests/{kind}/serie.test.ts"), "status": "failed", "message": "",
             "assertionResults": [{"fullName": "caduca", "status": "failed", "failureMessages": ["boom"]}]},
        ]  # fmt: skip
        (reports / f"vitest-{kind}.json").write_text(json.dumps({"testResults": suites}))
        (found,) = preflight.annotate(
            (f"{kind}_test_failures: no alcanza el umbral (valor 2.0, umbral 0.0)",),
            preflight.details(tmp_path / "reports", tmp_path),
        )
        whole = f"tests/{kind}/ingles.test.ts «el fichero entero, antes de ejecutar sus pruebas» falla"
        assert f"{whole}: expected null to be truthy" in found
        assert f"tests/{kind}/serie.test.ts «caduca» falla: boom" in found and "\x1b" not in found
        assert found.count("serie.test.ts") == 1
