"""Proyección determinista de flujos de caja por moneda.

Este módulo no ejecuta operaciones ni convierte divisas. Proyecta ingresos y
egresos en la moneda en la que ocurren para identificar faltantes de liquidez.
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
        raise ValueError("El monto debe ser un número finito y no negativo.")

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
    codigo = str(moneda).strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", codigo):
        raise ValueError("La moneda debe ser un código de tres letras, por ejemplo USD o PEN.")
    return codigo


def proyectar_flujos(saldos_iniciales, movimientos, fecha_inicio, dias=30):
    """Proyecta saldos diarios y detecta déficits sin mezclar monedas.

    Args:
        saldos_iniciales: Diccionario con saldos por moneda, por ejemplo
            {"USD": "1000.00", "PEN": "400.00"}.
        movimientos: Lista de diccionarios con fecha, tipo ("ingreso" o
            "egreso"), moneda, monto y concepto opcional.
        fecha_inicio: Fecha inicial como date o texto YYYY-MM-DD.
        dias: Cantidad de días a proyectar, incluyendo la fecha inicial.

    Returns:
        Diccionario con saldos finales, evolución diaria, déficits detectados
        y cantidad de movimientos aplicados.

    Nota:
        Los ingresos esperados se registran en su moneda original. No se
        consideran disponibles en otra moneda hasta que exista una conversión
        explícita, calculada y autorizada por el usuario.
    """
    if not isinstance(saldos_iniciales, dict) or not saldos_iniciales:
        raise ValueError("Debes proporcionar al menos un saldo inicial.")

    if not isinstance(movimientos, list):
        raise ValueError("Los movimientos deben enviarse en una lista.")

    if isinstance(dias, bool) or not isinstance(dias, int) or dias < 1:
        raise ValueError("Los días de proyección deben ser un entero mayor que cero.")

    inicio = _validar_fecha(fecha_inicio, "fecha_inicio")
    fin = inicio + timedelta(days=dias - 1)

    saldos = {}
    for moneda, monto in saldos_iniciales.items():
        codigo = _validar_moneda(moneda)
        saldos[codigo] = validar_monto(monto)

    movimientos_validos = []
    for indice, movimiento in enumerate(movimientos):
        if not isinstance(movimiento, dict):
            raise ValueError(f"El movimiento {indice + 1} debe ser un diccionario.")

        fecha_movimiento = _validar_fecha(
            movimiento.get("fecha"), f"fecha del movimiento {indice + 1}"
        )
        tipo = str(movimiento.get("tipo", "")).strip().lower()
        if tipo not in {"ingreso", "egreso"}:
            raise ValueError("El tipo de movimiento debe ser 'ingreso' o 'egreso'.")

        moneda = _validar_moneda(movimiento.get("moneda", ""))
        monto = validar_monto(movimiento.get("monto"))
        if monto == 0:
            raise ValueError("El monto de cada movimiento debe ser mayor que cero.")
