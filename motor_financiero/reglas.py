
"""Validación de reglas y límites financieros definidos por el usuario.

Este módulo evalúa operaciones propuestas por Kipu, pero no las ejecuta.
"""

from decimal import Decimal, InvalidOperation
import re


def _validar_decimal(valor, campo):
    """Convierte un valor a Decimal y verifica que sea finito y no negativo."""
    try:
        resultado = Decimal(str(valor))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"{campo} debe ser un número válido.") from None

    if not resultado.is_finite() or resultado < 0:
        raise ValueError(f"{campo} debe ser finito y no negativo.")

    return resultado


def _validar_moneda(moneda):
    """Valida códigos de moneda de tres letras."""
    codigo = str(moneda).strip().upper()

    if not re.fullmatch(r"[A-Z]{3}", codigo):
        raise ValueError("La moneda debe tener un código de tres letras.")

    return codigo


def validar_reglas(reglas):
    """Comprueba la estructura y los valores de las reglas del usuario."""
    if not isinstance(reglas, dict):
        raise ValueError("Las reglas deben proporcionarse en un diccionario.")

    monedas = reglas.get("monedas_permitidas", [])

    if not isinstance(monedas, list):
        raise ValueError("Las monedas permitidas deben estar en una lista.")

    monedas = [_validar_moneda(m) for m in monedas]

    if len(monedas) != len(set(monedas)):
        raise ValueError("No se permiten monedas duplicadas.")

    campos = [
        "reservas_minimas",
        "limites_por_operacion",
        "presupuestos_mensuales",
    ]

    resultado = {"monedas_permitidas": monedas}

    for campo in campos:
        valores = reglas.get(campo, {})

        if not isinstance(valores, dict):
            raise ValueError(f"{campo} debe ser un diccionario.")

        resultado[campo] = {
            _validar_moneda(moneda): _validar_decimal(monto, campo)
            for moneda, monto in valores.items()
        }

    return resultado


def validar_operacion(
    operacion,
    reglas,
    saldos_disponibles,
    gastos_mes_acumulados=None,
):
    """Evalúa una operación frente a las restricciones financieras.

    Parámetros:
        operacion: diccionario con tipo, moneda y monto.
        reglas: condiciones financieras definidas por el usuario.
        saldos_disponibles: saldos actuales por moneda.
        gastos_mes_acumulados: egresos acumulados del mes por moneda.

    Retorna:
        Diccionario con aprobación, motivos y saldo proyectado.
        No ejecuta ninguna operación.
    """
    if not isinstance(operacion, dict):
        raise ValueError("La operación debe ser un diccionario.")

    if not isinstance(saldos_disponibles, dict):
        raise ValueError("Los saldos deben proporcionarse en un diccionario.")

    if gastos_mes_acumulados is None:
        gastos_mes_acumulados = {}

    if not isinstance(gastos_mes_acumulados, dict):
        raise ValueError("Los gastos acumulados deben ser un diccionario.")

    reglas = validar_reglas(reglas)

    tipo = str(operacion.get("tipo", "")).strip().lower()

    if tipo not in {"ingreso", "egreso"}:
        raise ValueError("El tipo debe ser ingreso o egreso.")

    moneda = _validar_moneda(operacion.get("moneda", ""))
    monto = _validar_decimal(operacion.get("monto"), "El monto")

    if monto == 0:
        raise ValueError("El monto debe ser mayor que cero.")

    motivos = []

    monedas_permitidas = reglas["monedas_permitidas"]

    if monedas_permitidas and moneda not in monedas_permitidas:
        motivos.append(f"La moneda {moneda} no está autorizada.")

    saldo = _validar_decimal(
        saldos_disponibles.get(moneda, "0"),
        "El saldo disponible",
    )

    # CORRECCIÓN: actualizar el saldo según el tipo de operación.
    if tipo == "ingreso":
        saldo_proyectado = saldo + monto
    else:
        saldo_proyectado = saldo - monto

    # Límite máximo por operación.
    limite = reglas["limites_por_operacion"].get(moneda)

    if limite is not None and monto > limite:
        motivos.append(
            f"Supera el límite por operación de {moneda} {limite}."
        )

    if tipo == "egreso":
        # Protección de la reserva mínima.
        reserva = reglas["reservas_minimas"].get(
            moneda, Decimal("0")
        )

        if saldo_proyectado < reserva:
            motivos.append(
                f"La operación compromete la reserva mínima de "
                f"{moneda} {reserva}."
            )

        # Control del presupuesto mensual.
        presupuesto = reglas["presupuestos_mensuales"].get(moneda)

        if presupuesto is not None:
            gasto_acumulado = _validar_decimal(
                gastos_mes_acumulados.get(moneda, "0"),
                "Los gastos acumulados",
            )

            if gasto_acumulado + monto > presupuesto:
                motivos.append(
                    f"Se excedería el presupuesto mensual de "
                    f"{moneda} {presupuesto}."
                )

    return {
        "aprobada": len(motivos) == 0,
        "tipo": tipo,
        "moneda": moneda,
        "monto": monto,
        "saldo_actual": saldo,
        "saldo_proyectado": saldo_proyectado,
        "motivos": motivos,
        "requiere_autorizacion": len(motivos) == 0,
        "ejecutada": False,
    }
