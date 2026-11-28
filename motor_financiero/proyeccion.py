from datetime import date, timedelta
from decimal import Decimal, InvalidOperation


def validar_monto(monto):
    """Valida que un importe sea positivo y numérico."""
    try:
        valor = Decimal(str(monto))
    except (InvalidOperation, ValueError):
        raise ValueError("El monto debe ser un número válido.")

    if not valor.is_finite() or valor < 0:
        raise ValueError("El monto debe ser positivo.")

    return valor
