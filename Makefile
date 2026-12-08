.PHONY: install check test lint type demo doctor agent-image qe-image images

install:        ## Instala dependencias y la orden `factory` para usarla desde cualquier carpeta
	uv sync
	uv tool install --editable --force .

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

qe-image:       ## Construye la imagen del kit del QE (tests ocultos de caja negra)
	docker build -f docker/qe-kit.Dockerfile -t factory-qe-kit:latest docker

images: agent-image qe-image  ## Construye las dos imágenes
