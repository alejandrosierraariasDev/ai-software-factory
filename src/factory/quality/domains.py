"""DOMAIN-1 (0.136.0, decisión de la persona del 23-12): la calidad se adapta al dominio de negocio.

La persona elige el dominio del producto al darlo de alta, de esta lista cerrada (`domain` en
products.json). Lo que cambia con el dominio son los **tipos de prueba obligatorios**:
- cada dominio añade pruebas propias que el QE debe cubrir con al menos un caso (`covers` en C08);
- solo «herramienta interna o prototipo» puede bajar del estándar, hasta un suelo más bajo (`skips`).
Sin dominio, nada cambia. Las pruebas concretas de cada dominio las propuso Claude y aprueba la persona.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Domain:
    name: str
    required: dict[str, str] = field(default_factory=dict)  # tipo de prueba → qué debe comprobar
    skips: frozenset[str] = frozenset()  # tipos del estándar que no se exigen (solo herramienta interna)


DOMAINS: dict[str, Domain] = {
    "pagos": Domain(
        "Dinero y pagos",
        {
            "money_precision": "los importes no pierden céntimos: decimales exactos, redondeo y moneda",
            "idempotency": "repetir la misma operación (doble clic, reintento) no cobra ni apunta dos veces",
            "audit_trail": "cada movimiento de dinero deja rastro: quién, cuándo, cuánto y desde qué estado",
            "authorization_money": "nadie mueve ni ve el dinero de otro (por la interfaz y por la API)",
        },
    ),
    "salud": Domain(
        "Salud o datos personales",
        {
            "pii_exposure": "ningún dato personal sale en registros, errores, URL ni respuestas de otros",
            "consent": "sin consentimiento no se guarda ni se usa el dato; retirarlo lo deja de usar",
            "data_erasure": "borrar a una persona borra sus datos de verdad (derecho de supresión)",
            "authorization_records": "cada persona solo ve sus registros (por la interfaz y por la API)",
        },
    ),
    "datos_publicos": Domain(
        "Datos públicos y estadística",
        {
            "source_fidelity": "cada cifra mostrada coincide con la de la fuente oficial, con sus decimales",
            "provenance": "cada dato dice de qué fuente y de qué fecha o periodo viene",
            "missing_data": "un dato que falta o es provisional se muestra así, nunca como cero",
            "units_and_periods": "unidades, escalas y periodos se muestran y se comparan sin mezclarlos",
        },
    ),
    "interna": Domain(
        "Herramienta interna o prototipo",
        # suelo más bajo: lo de pasar a pro que solo protege de usuarios externos o de mucha carga
        skips=frozenset({"performance_exhaustive", "performance_regression", "dast_full", "idor_full"}),
    ),
}


def get(domain: str | None) -> Domain | None:
    return DOMAINS.get(domain) if domain else None


def skips(domain: str | None) -> frozenset[str]:
    d = get(domain)
    return d.skips if d else frozenset()


def required(domain: str | None) -> dict[str, str]:
    d = get(domain)
    return dict(d.required) if d else {}


def uncovered(domain: str | None, covered: set[str]) -> dict[str, str]:
    """Pruebas obligatorias del dominio que ningún caso del QE declara cubrir."""
    return {k: v for k, v in required(domain).items() if k not in covered}
