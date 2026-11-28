
"""Proyección determinista de flujos de caja por moneda.

Este módulo proyecta ingresos y egresos, identifica déficits de liquidez
y mantiene separados los saldos de cada moneda.

No ejecuta operaciones ni convierte divisas.
"""

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
import re


def validar_monto(monto):
    """Convierte un importe a Decimal y valida que sea finito y no negativo."""
    try:
        valor = Decimal(str(monto))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("El monto debe ser un número válido.") from None

    if not valor.is_finite() or valor < 0:
        raise ValueError("El monto debe ser finito y no negativo.")

    return valor


def _validar_fecha(valor, campo="fecha"):
    """Acepta objetos date o fechas ISO (YYYY-MM-DD)."""
    if isinstance(valor, date):
        return valor

    try:
        return date.fromisoformat(str(valor))
    except (TypeError, ValueError):
        raise ValueError(f"{campo} debe tener formato YYYY-MM-DD.") from None


def _validar_moneda(moneda):
    """Valida códigos de moneda de tres letras."""
    codigo = str(moneda).strip().upper()

    if not re.fullmatch(r"[A-Z]{3}", codigo):
        raise ValueError(
            "La moneda debe ser un código de tres letras, por ejemplo USD o PEN."
        )

    return codigo


def proyectar_flujos(saldos_iniciales, movimientos, fecha_inicio, dias=30):
    """Proyecta saldos diarios y detecta déficits sin mezclar monedas.

    Args:
        saldos_iniciales: Diccionario con saldos por moneda.
        movimientos: Lista de diccionarios con fecha, tipo, moneda,
            monto y concepto opcional.
        fecha_inicio: Fecha inicial YYYY-MM-DD.
        dias: Cantidad de días a proyectar, incluyendo la fecha inicial.

    Returns:
        Diccionario con saldos iniciales, saldos proyectados,
        evolución diaria, déficits y movimientos aplicados.

    Nota:
        Los ingresos esperados se registran en su moneda original.
        No se consideran disponibles en otra moneda hasta que exista
        una conversión explícita y autorizada.
    """

    if not isinstance(saldos_iniciales, dict) or not saldos_iniciales:
        raise ValueError("Debes proporcionar al menos un saldo inicial.")

    if not isinstance(movimientos, list):
        raise ValueError("Los movimientos deben enviarse en una lista.")

    if isinstance(dias, bool) or not isinstance(dias, int) or dias < 1:
        raise ValueError(
            "Los días de proyección deben ser un entero mayor que cero."
        )

    inicio = _validar_fecha(fecha_inicio, "fecha_inicio")
    fin = inicio + timedelta(days=dias - 1)

    # Validación de saldos iniciales.
    saldos = {}

    for moneda, monto in saldos_iniciales.items():
        codigo = _validar_moneda(moneda)

        if codigo in saldos:
            raise ValueError(f"Moneda duplicada: {codigo}.")

        saldos[codigo] = validar_monto(monto)

    # Validación de movimientos.
    movimientos_validos = []

    for indice, movimiento in enumerate(movimientos):
        if not isinstance(movimiento, dict):
            raise ValueError(
                f"El movimiento {indice + 1} debe ser un diccionario."
            )

        fecha_movimiento = _validar_fecha(
            movimiento.get("fecha"),
            f"fecha del movimiento {indice + 1}"
        )

        tipo = str(movimiento.get("tipo", "")).strip().lower()

        if tipo not in {"ingreso", "egreso"}:
            raise ValueError(
                "El tipo de movimiento debe ser 'ingreso' o 'egreso'."
            )

        moneda = _validar_moneda(movimiento.get("moneda", ""))
        monto = validar_monto(movimiento.get("monto"))

        if monto == 0:
            raise ValueError(
                "El monto de cada movimiento debe ser mayor que cero."
            )

        movimientos_validos.append({
            "fecha": fecha_movimiento,
            "tipo": tipo,
            "moneda": moneda,
            "monto": monto,
            "concepto": str(
                movimiento.get("concepto", "Sin concepto")
            ),
        })

        saldos.setdefault(moneda, Decimal("0"))

    # Orden cronológico. Los ingresos se aplican antes que los egresos
    # cuando ambos ocurren el mismo día.
    movimientos_validos.sort(
        key=lambda item: (
            item["fecha"],
            0 if item["tipo"] == "ingreso" else 1
        )
    )

    # Agrupar movimientos por fecha.
    movimientos_por_fecha = {}

    movimientos_periodo = [
        item for item in movimientos_validos
        if inicio <= item["fecha"] <= fin
    ]

    for movimiento in movimientos_periodo:
        fecha_movimiento = movimiento["fecha"]

        movimientos_por_fecha.setdefault(
            fecha_movimiento, []
        ).append(movimiento)

    # Proyección diaria.
    evolucion = []
    deficits = []

    for numero_dia in range(dias):
        fecha_actual = inicio + timedelta(days=numero_dia)

        movimientos_dia = movimientos_por_fecha.get(
            fecha_actual, []
        )

        for movimiento in movimientos_dia:
            moneda = movimiento["moneda"]
            monto = movimiento["monto"]

            saldo_anterior = saldos[moneda]

            if movimiento["tipo"] == "ingreso":
                saldos[moneda] += monto

            else:
                saldo_posterior = saldo_anterior - monto

                # Registrar déficit de cobertura.
                if saldo_posterior < 0:
                    deficits.append({
                        "fecha": fecha_actual.isoformat(),
                        "moneda": moneda,
                        "concepto": movimiento["concepto"],
                        "saldo_disponible": saldo_anterior,
                        "monto_requerido": monto,
                        "faltante": abs(saldo_posterior),
                    })

                saldos[moneda] = saldo_posterior

        evolucion.append({
            "fecha": fecha_actual.isoformat(),
            "saldos_proyectados": dict(saldos),
        })

    return {
        "fecha_inicio": inicio.isoformat(),
        "fecha_fin": fin.isoformat(),
        "saldos_iniciales": {
            moneda: validar_monto(monto)
            for moneda, monto in saldos_iniciales.items()
        },
        "saldos_proyectados_finales": dict(saldos),
        "evolucion": evolucion,
        "deficits": deficits,
        "cantidad_movimientos": len(movimientos_periodo),
    }


def proyectar_escenario_demo(retraso_dias=0):
    """Ejecuta el escenario de demostración de Kipu."""

    if (
        isinstance(retraso_dias, bool)
        or not isinstance(retraso_dias, int)
        or retraso_dias < 0
    ):
        raise ValueError(
            "El retraso debe ser un entero no negativo."
        )

    fecha_ingreso = date(2026, 12, 3) + timedelta(
        days=retraso_dias
    )

    movimientos = [
        {
            "fecha": fecha_ingreso.isoformat(),
            "tipo": "ingreso",
            "moneda": "USD",
            "monto": "1200.00",
            "concepto": "Pago de cliente internacional",
        },
        {
            "fecha": "2026-12-05",
            "tipo": "egreso",
            "moneda": "PEN",
            "monto": "1800.00",
            "concepto": "Alquiler",
        },
    ]

    return proyectar_flujos(
        saldos_iniciales={
            "USD": "1000.00",
            "PEN": "400.00",
        },
        movimientos=movimientos,
        fecha_inicio="2026-11-28",
        dias=30,
    )
