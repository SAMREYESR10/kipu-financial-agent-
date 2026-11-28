
"""Proyección determinista de flujos de caja por moneda.

Proyecta ingresos y egresos, identifica déficits de liquidez,
controla reservas mínimas y mantiene separadas las monedas.

No ejecuta operaciones ni convierte divisas.
"""

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
import re


def validar_monto(monto, campo="El monto"):
    """Convierte un importe a Decimal y valida que sea finito y no negativo."""
    try:
        valor = Decimal(str(monto))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(
            f"{campo} debe ser un número válido."
        ) from None

    if not valor.is_finite() or valor < 0:
        raise ValueError(
            f"{campo} debe ser finito y no negativo."
        )

    return valor


def _validar_fecha(valor, campo="fecha"):
    """Acepta objetos date o fechas ISO (YYYY-MM-DD)."""
    if isinstance(valor, date):
        return valor

    try:
        return date.fromisoformat(str(valor))
    except (TypeError, ValueError):
        raise ValueError(
            f"{campo} debe tener formato YYYY-MM-DD."
        ) from None


def _validar_moneda(moneda):
    """Normaliza códigos de moneda de tres letras."""
    codigo = str(moneda).strip().upper()

    if not re.fullmatch(r"[A-Z]{3}", codigo):
        raise ValueError(
            "La moneda debe ser un código de tres letras, por ejemplo USD o PEN."
        )

    return codigo


def proyectar_flujos(
    saldos_iniciales,
    movimientos,
    fecha_inicio,
    dias=30,
    reservas_minimas=None,
):
    """Proyecta saldos diarios y detecta déficits de liquidez.

    Args:
        saldos_iniciales: Diccionario con saldos por moneda.
        movimientos: Lista de movimientos con fecha, tipo, moneda,
            monto y concepto opcional.
        fecha_inicio: Fecha inicial YYYY-MM-DD.
        dias: Cantidad de días a proyectar, incluyendo fecha inicial.
        reservas_minimas: Reserva mínima por moneda. Opcional.

    Returns:
        Diccionario con saldos iniciales, saldos proyectados,
        evolución diaria, déficits, resumen por moneda y movimientos.

    Notes:
        - Los cálculos utilizan Decimal.
        - Las monedas nunca se suman entre sí.
        - Los ingresos se aplican antes que los egresos del mismo día.
        - Los déficits consideran tanto saldos negativos como reservas mínimas.
        - No se ejecutan operaciones ni conversiones.
    """

    # 1. Validaciones generales.
    if not isinstance(saldos_iniciales, dict) or not saldos_iniciales:
        raise ValueError(
            "Debes proporcionar al menos un saldo inicial."
        )

    if not isinstance(movimientos, list):
        raise ValueError(
            "Los movimientos deben enviarse en una lista."
        )

    if isinstance(dias, bool) or not isinstance(dias, int) or dias < 1:
        raise ValueError(
            "Los días de proyección deben ser un entero mayor que cero."
        )

    if reservas_minimas is None:
        reservas_minimas = {}

    if not isinstance(reservas_minimas, dict):
        raise ValueError(
            "Las reservas mínimas deben ser un diccionario."
        )

    inicio = _validar_fecha(fecha_inicio, "fecha_inicio")
    fin = inicio + timedelta(days=dias - 1)

    # 2. Normalización de saldos iniciales.
    saldos = {}
    saldos_iniciales_normalizados = {}

    for moneda, monto in saldos_iniciales.items():
        codigo = _validar_moneda(moneda)

        if codigo in saldos:
            raise ValueError(
                f"Moneda duplicada: {codigo}."
            )

        saldo = validar_monto(
            monto,
            f"Saldo inicial {codigo}"
        )

        saldos[codigo] = saldo
        saldos_iniciales_normalizados[codigo] = saldo

    # 3. Validación de reservas mínimas.
    reservas = {}

    for moneda, monto in reservas_minimas.items():
        codigo = _validar_moneda(moneda)

        if codigo in reservas:
            raise ValueError(
                f"Moneda duplicada en reservas mínimas: {codigo}."
            )

        reservas[codigo] = validar_monto(
            monto,
            f"Reserva mínima {codigo}"
        )

        saldos.setdefault(codigo, Decimal("0"))

    # 4. Validación de movimientos.
    movimientos_validos = []

    for indice, movimiento in enumerate(movimientos, start=1):

        if not isinstance(movimiento, dict):
            raise ValueError(
                f"El movimiento {indice} debe ser un diccionario."
            )

        fecha_movimiento = _validar_fecha(
            movimiento.get("fecha"),
            f"Fecha del movimiento {indice}"
        )

        tipo = str(
            movimiento.get("tipo", "")
        ).strip().lower()

        if tipo not in {"ingreso", "egreso"}:
            raise ValueError(
                "El tipo debe ser 'ingreso' o 'egreso'."
            )

        moneda = _validar_moneda(
            movimiento.get("moneda", "")
        )

        monto = validar_monto(
            movimiento.get("monto"),
            f"Monto del movimiento {indice}"
        )

        if monto <= 0:
            raise ValueError(
                f"El monto del movimiento {indice} debe ser mayor que cero."
            )

        movimientos_validos.append({
            "fecha": fecha_movimiento,
            "tipo": tipo,
            "moneda": moneda,
            "monto": monto,
            "concepto": str(
                movimiento.get("concepto") or "Sin concepto"
            ),
        })

        saldos.setdefault(moneda, Decimal("0"))

    # 5. Filtrar movimientos dentro del horizonte.
    movimientos_periodo = [
        movimiento
        for movimiento in movimientos_validos
        if inicio <= movimiento["fecha"] <= fin
    ]

    movimientos_fuera_periodo = (
        len(movimientos_validos) - len(movimientos_periodo)
    )

    # Orden cronológico. Los ingresos se aplican antes
    # que los egresos cuando ocurren el mismo día.
    movimientos_periodo.sort(
        key=lambda movimiento: (
            movimiento["fecha"],
            0 if movimiento["tipo"] == "ingreso" else 1,
        )
    )

    # 6. Agrupar movimientos por fecha.
    movimientos_por_fecha = {}

    for movimiento in movimientos_periodo:
        fecha_movimiento = movimiento["fecha"]

        movimientos_por_fecha.setdefault(
            fecha_movimiento, []
        ).append(movimiento)

    # 7. Inicializar indicadores por moneda.
    totales = {
        moneda: {
            "ingresos": Decimal("0"),
            "egresos": Decimal("0"),
        }
        for moneda in saldos
    }

    evolucion = []
    deficits = []

    # 8. Proyección diaria.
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
                totales[moneda]["ingresos"] += monto

                continue

            # Procesamiento de egresos.
            saldo_posterior = saldo_anterior - monto

            totales[moneda]["egresos"] += monto

            reserva = reservas.get(
                moneda,
                Decimal("0")
            )

            faltante = max(
                Decimal("0"),
                reserva - saldo_posterior
            )

            # Registrar déficit o incumplimiento de reserva.
            if faltante > 0:

                deficits.append({
                    "fecha": fecha_actual.isoformat(),
                    "moneda": moneda,
                    "concepto": movimiento["concepto"],
                    "saldo_disponible": saldo_anterior,
                    "monto_requerido": monto,
                    "saldo_proyectado_despues": saldo_posterior,
                    "reserva_minima": reserva,
                    "faltante": faltante,
                    "nivel": (
                        "critico"
                        if saldo_posterior < 0
                        else "advertencia"
                    ),
                })

            saldos[moneda] = saldo_posterior

        # Registrar situación al cierre del día.
        evolucion.append({
            "fecha": fecha_actual.isoformat(),
            "saldos_proyectados": dict(saldos),
        })

    # 9. Construir resumen por moneda.
    resumen = {}

    for moneda, saldo_final in saldos.items():

        deficits_moneda = [
            evento["faltante"]
            for evento in deficits
            if evento["moneda"] == moneda
        ]

        resumen[moneda] = {
            "saldo_inicial": saldos_iniciales_normalizados.get(
                moneda,
                Decimal("0")
            ),
            "ingresos_periodo": totales[moneda]["ingresos"],
            "egresos_periodo": totales[moneda]["egresos"],
            "saldo_final_proyectado": saldo_final,
            "reserva_minima": reservas.get(
                moneda,
                Decimal("0")
            ),
            "faltante_maximo": max(
                deficits_moneda,
                default=Decimal("0")
            ),
            "requiere_atencion": bool(deficits_moneda),
        }

    # 10. Resultado.
    return {
        "fecha_inicio": inicio.isoformat(),
        "fecha_fin": fin.isoformat(),
        "saldos_iniciales": saldos_iniciales_normalizados,
        "saldos_proyectados_finales": dict(saldos),
        "evolucion": evolucion,
        "deficits": deficits,
        "resumen_por_moneda": resumen,
        "cantidad_movimientos": len(movimientos_periodo),
        "cantidad_movimientos_fuera_periodo": movimientos_fuera_periodo,
        "monedas_mantenidas_separadas": True,
    }


def proyectar_escenario_demo(retraso_dias=0):
    """Ejecuta el escenario demostrativo de tesorería de Kipu."""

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


if __name__ == "__main__":
    from pprint import pprint

    pprint(proyectar_escenario_demo())
