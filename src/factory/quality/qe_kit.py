"""Ayudantes de prueba de la fábrica para la caja negra con Playwright (KIT-1, 0.174.0).

La fábrica copia este fichero junto a las pruebas del QE como `fabrica_qe.py`. No importa nada de la fábrica.
Cada ayudante existe porque una prueba escrita a mano falló por eso con la app correcta:

- `wait_settled`: esperar a que un cambio llegue y termine (FACT-79: la espera leía el reposo antes que la
  condición y medía la animación a medias).
- `changes_during`: lo que cambia, fotograma a fotograma, mientras dura una acción (animaciones).
- `table_rows`: una tabla, celda a celda (FACT-79: `text_content()` juntaba las celdas).
- `text_of`: el texto de un elemento, sea HTML o SVG (FACT-70: `inner_text()` falla en un `<text>` de SVG).
- `secure_browser`: un navegador donde la app tiene service worker y caché sin conexión (FACT-96 y FACT-106:
  en `http://qe-app` el navegador los desactiva, y la app correcta parecía rota).

`ready` y `signature` son expresiones de JavaScript que se evalúan en la página: `ready` dice si el cambio ya
llegó (p. ej. `document.querySelector('[data-testid=frase]').textContent.includes('2005')`) y `signature`
devuelve un texto con lo que tiene que quedarse quieto (p. ej. los anchos de las barras).
"""

from typing import Any
from urllib.parse import urlsplit

FILE = "fabrica_qe.py"

_POLL = "() => [performance.now(), !!({ready}), String({signature})]"
_WATCH = """() => {{
  if (window.__fq) return;
  window.__fq = [];
  let last = null;
  const loop = () => {{
    try {{
      const s = String({signature});
      if (s !== last) {{ window.__fq.push([performance.now(), s]); last = s; }}
    }} catch (e) {{}}
    requestAnimationFrame(loop);
  }};
  requestAnimationFrame(loop);
}}"""
_ROWS = """(t) => Array.from(t.rows).map((r) => Array.from(r.cells).map(
  (c) => (c.textContent || '').replace(/\\s+/g, ' ').trim()))"""
_TEXT = "(e) => (e.textContent || '').replace(/\\s+/g, ' ').trim()"


def wait_settled(
    page: Any, ready: str, signature: str = "''", quiet_ms: int = 500, timeout_ms: int = 15000
) -> str:
    """Espera a que `ready` sea cierto y, desde entonces, `signature` lleve `quiet_ms` sin cambiar.
    El reposo se cuenta desde que se ve cumplida la condición, nunca desde antes. Devuelve la firma final."""
    poll = _POLL.format(ready=ready, signature=signature)
    start = ready_since = still_since = last = None
    while True:
        now, ok, sig = page.evaluate(poll)
        start = now if start is None else start
        if sig != last:
            last, still_since = sig, now
        ready_since = (now if ready_since is None else ready_since) if ok else None
        if ready_since is not None and now - max(ready_since, still_since) >= quiet_ms:
            return str(sig)
        if now - start > timeout_ms:
            why = "la condición no llegó a cumplirse" if ready_since is None else "no dejó de cambiar"
            raise AssertionError(
                f"La página no se asentó en {timeout_ms} ms: {why}. Condición: {ready}. "
                f"Último valor: {sig[:300]}"
            )
        page.wait_for_timeout(50)


def changes_during(
    page: Any, signature: str, action: Any, ready: str, quiet_ms: int = 500, timeout_ms: int = 15000
) -> list[tuple[float, str]]:
    """Ejecuta `action()` y devuelve [(ms desde la acción, firma)] con cada cambio de `signature`, fotograma
    a fotograma, hasta que el cambio llegó (`ready`) y la página se asentó. Para medir una animación:
    cuántos pasos intermedios hay y cuánto duran. Una lista con un solo cambio es un salto, sin animación."""
    page.evaluate(_WATCH.format(signature=signature))
    t0 = page.evaluate("() => performance.now()")
    action()
    wait_settled(page, ready, signature, quiet_ms, timeout_ms)
    return [(round(t - t0, 1), s) for t, s in page.evaluate("() => window.__fq") if t >= t0]


def table_rows(table: Any) -> list[list[str]]:
    """Filas de una tabla HTML (un localizador de `<table>`): una lista de celdas por fila, ya recortadas."""
    rows: list[list[str]] = table.evaluate(_ROWS)
    return rows


def text_of(element: Any) -> str:
    """Texto de un elemento con un único texto, sea HTML o SVG, con los espacios normalizados."""
    return str(element.evaluate(_TEXT))


def secure_browser(browser_type: Any, app_url: str, **launch: Any) -> tuple[Any, str]:
    """Abre un navegador donde la app cuenta como página segura y devuelve `(navegador, dirección)`: usa esa
    dirección para todo lo que abra ese navegador y ciérralo al acabar. Sin página segura no existen
    `navigator.serviceWorker` ni `caches`. Solo `https` y `localhost` lo son: aquí `localhost` lleva al
    servidor de la app. La opción `--unsafely-treat-insecure-origin-as-secure` no tiene efecto en este
    navegador."""
    url = urlsplit(app_url)
    host = url.hostname or "localhost"
    if url.scheme == "https" or host == "localhost":
        return browser_type.launch(**launch), app_url.rstrip("/")
    args = [*(launch.pop("args", None) or []), f"--host-resolver-rules=MAP localhost {host}"]
    port = f":{url.port}" if url.port else ""
    return browser_type.launch(args=args, **launch), f"{url.scheme}://localhost{port}"
