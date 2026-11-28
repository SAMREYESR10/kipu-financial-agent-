
"""Validación de reglas y límites financieros de Kipu.

Este módulo evalúa operaciones propuestas, pero nunca las ejecuta.
La validación financiera es independiente de la autorización humana.
"""

from decimal import Decimal, InvalidOperation
import re


def _validar_decimal(valor, campo):
    """Convierte un valor a Decimal y verifica que sea finito y no negativo."""

    if isinstance(valor, bool):
        raise ValueError(f"{campo} debe ser un número válido.")

    try:
        resultado = Decimal(str(valor))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(
            f"{campo} debe ser un número válido."
        ) from None

    if not resultado.is_finite() or resultado < 0:
        raise ValueError(
            f"{campo} debe ser finito y no negativo."
        )

    return resultado


def _validar_moneda(moneda):
    """Normaliza y valida códigos de moneda de tres letras."""

    codigo = str(moneda).strip().upper()

    if not re.fullmatch(r"[A-Z]{3}", codigo):
        raise ValueError(
            "La moneda debe tener un código de tres letras, por ejemplo USD o PEN."
        )

    return codigo


def _normalizar_diccionario_monetario(valores, campo):
    """Normaliza las monedas y detecta claves duplicadas."""

    if not isinstance(valores, dict):
        raise ValueError(f"{campo} debe ser un diccionario.")

    resultado = {}

    for moneda, monto in valores.items():
        codigo = _validar_moneda(moneda)

        if codigo in resultado:
            raise ValueError(
                f"Moneda duplicada en {campo}: {codigo}."
            )

        resultado[codigo] = _validar_decimal(
            monto,
            f"{campo} - {codigo}"
        )

    return resultado


def validar_reglas(reglas):
    """Comprueba la estructura y los valores de las reglas del usuario."""

    if not isinstance(reglas, dict):
        raise ValueError(
            "Las reglas deben proporcionarse en un diccionario."
        )

    monedas = reglas.get("monedas_permitidas", [])

    if not isinstance(monedas, list):
        raise ValueError(
            "Las monedas permitidas deben estar en una lista."
        )

    monedas_normalizadas = [
        _validar_moneda(moneda)
        for moneda in monedas
    ]

    if len(monedas_normalizadas) != len(set(monedas_normalizadas)):
        raise ValueError(
            "No se permiten monedas duplicadas."
        )

    resultado = {
        "monedas_permitidas": monedas_normalizadas,
        "reservas_minimas": _normalizar_diccionario_monetario(
            reglas.get("reservas_minimas", {}),
            "reservas_minimas"
        ),
        "limites_por_operacion": _normalizar_diccionario_monetario(
            reglas.get("limites_por_operacion", {}),
            "limites_por_operacion"
        ),
        "presupuestos_mensuales": _normalizar_diccionario_monetario(
            reglas.get("presupuestos_mensuales", {}),
            "presupuestos_mensuales"
        ),
    }

    # Las reglas monetarias deben referirse a monedas permitidas
    # cuando el usuario haya definido una lista restrictiva.
    if monedas_normalizadas:
        for campo in (
            "reservas_minimas",
            "limites_por_operacion",
            "presupuestos_mensuales",
        ):
            monedas_no_permitidas = (
                set(resultado[campo]) - set(monedas_normalizadas)
            )

            if monedas_no_permitidas:
                raise ValueError(
                    f"{campo} contiene monedas no autorizadas: "
                    f"{sorted(monedas_no_permitidas)}."
                )

    return resultado


def validar_operacion(
    operacion,
    reglas,
    saldos_disponibles,
    gastos_mes_acumulados=None,
):
    """Evalúa una operación frente a las restricciones financieras.

    Parámetros:
        operacion:
            Diccionario con tipo, moneda y monto.

        reglas:
            Condiciones financieras definidas por el usuario.

        saldos_disponibles:
            Saldos actuales por moneda.

        gastos_mes_acumulados:
            Egresos acumulados del mes por moneda.

    Retorna:
        Diccionario con resultado de validación, motivos,
        saldo proyectado y estado de autorización.

    Importante:
        Esta función NO ejecuta operaciones ni autoriza
        transferencias o conversiones.
    """

    if not isinstance(operacion, dict):
        raise ValueError(
            "La operación debe ser un diccionario."
        )

    reglas = validar_reglas(reglas)

    saldos = _normalizar_diccionario_monetario(
        saldos_disponibles,
        "saldos_disponibles"
    )

    if gastos_mes_acumulados is None:
        gastos_mes_acumulados = {}

    gastos = _normalizar_diccionario_monetario(
        gastos_mes_acumulados,
        "gastos_mes_acumulados"
    )

    # 1. Validar tipo de operación.
    tipo = str(
        operacion.get("tipo", "")
    ).strip().lower()

    if tipo not in {"ingreso", "egreso"}:
        raise ValueError(
            "El tipo debe ser 'ingreso' o 'egreso'."
        )

    # 2. Validar moneda e importe.
    moneda = _validar_moneda(
        operacion.get("moneda", "")
    )

    monto = _validar_decimal(
        operacion.get("monto"),
        "El monto"
    )

    if monto <= 0:
        raise ValueError(
            "El monto debe ser mayor que cero."
        )

    motivos = []

    # 3. Validar moneda permitida.
    monedas_permitidas = reglas["monedas_permitidas"]

    if (
        monedas_permitidas
        and moneda not in monedas_permitidas
    ):
        motivos.append(
            f"La moneda {moneda} no está autorizada."
        )

    # 4. Obtener saldo actual.
    saldo = saldos.get(
        moneda,
        Decimal("0")
    )

    # 5. Calcular saldo proyectado.
    if tipo == "ingreso":
        saldo_proyectado = saldo + monto

    else:
        saldo_proyectado = saldo - monto

    # 6. Validar límite por operación.
    limite = reglas["limites_por_operacion"].get(moneda)

    if limite is not None and monto > limite:
        motivos.append(
            f"Supera el límite por operación de "
            f"{moneda} {limite}."
        )

    # 7. Validaciones adicionales para egresos.
    if tipo == "egreso":

        # Validar disponibilidad de fondos.
        if monto > saldo:
            motivos.append(
                f"Fondos insuficientes. Saldo disponible: "
                f"{moneda} {saldo}."
            )

        # Validar reserva mínima.
        reserva = reglas["reservas_minimas"].get(
            moneda,
            Decimal("0")
        )

        if saldo_proyectado < reserva:
            motivos.append(
                f"La operación compromete la reserva mínima de "
                f"{moneda} {reserva}."
            )

        # Validar presupuesto mensual.
        presupuesto = reglas["presupuestos_mensuales"].get(moneda)

        if presupuesto is not None:

            gasto_acumulado = gastos.get(
                moneda,
                Decimal("0")
            )

            gasto_proyectado = gasto_acumulado + monto

            if gasto_proyectado > presupuesto:
                motivos.append(
                    f"Se excedería el presupuesto mensual de "
                    f"{moneda} {presupuesto}. "
                    f"Gasto proyectado: {gasto_proyectado}."
                )

    # 8. Resultado de la evaluación.
    validacion_aprobada = len(motivos) == 0

    return {
        "aprobada": validacion_aprobada,
        "tipo": tipo,
        "moneda": moneda,
        "monto": monto,
        "saldo_actual": saldo,
        "saldo_proyectado": saldo_proyectado,
        "motivos": motivos,
        "requiere_autorizacion": validacion_aprobada,
        "autorizada_por_usuario": False,
        "ejecutada": False,
        "estado": (
            "pendiente_autorizacion"
            if validacion_aprobada
            else "rechazada_por_reglas"
        ),
    }


if __name__ == "__main__":

    reglas_demo = {
        "monedas_permitidas": ["USD", "PEN"],
        "reservas_minimas": {
            "USD": "200.00",
            "PEN": "100.00",
        },
        "limites_por_operacion": {
            "USD": "2000.00",
            "PEN": "5000.00",
        },
        "presupuestos_mensuales": {
            "USD": "3000.00",
            "PEN": "8000.00",
        },
    }

    saldos_demo = {
        "USD": "1000.00",
        "PEN": "4000.00",
    }

    operacion_demo = {
        "tipo": "egreso",
        "moneda": "USD",
        "monto": "500.00",
    }

    resultado = validar_operacion(
        operacion=operacion_demo,
        reglas=reglas_demo,
        saldos_disponibles=saldos_demo,
        gastos_mes_acumulados={
            "USD": "1000.00",
            "PEN": "2000.00",
        },
    )

    from pprint import pprint
    pprint(resultado)
