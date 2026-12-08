.PHONY: install check test lint type demo doctor agent-image

install:        ## Instala dependencias (uv)
	uv sync

lint:           ## Estilo y defectos
	uv run ruff check src tests
	uv run ruff format --check src tests

type:           ## Tipos estrictos
	uv run mypy src

test:           ## Tests
	uv run pytest -q

check: lint type test   ## Todo lo que ejecuta la CI

demo:           ## Flujo completo con agentes simulados
	uv run factory demo

doctor:         ## Comprueba herramientas y configuración
	uv run factory doctor

agent-image:    ## Construye la imagen Docker de los agentes
	docker build -f docker/agent.Dockerfile -t factory-agent:latest .
