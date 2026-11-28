
"""Detección de desbalances de liquidez por moneda y fecha."""

from datetime import date
from decimal import Decimal, InvalidOperation
import re


def validar_decimal(valor, campo):
    """Valida que un valor sea un número decimal finito y no negativo."""
    try:
        numero = Decimal(str(valor))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(
            f"{campo} debe ser un número válido."
        ) from None

    if not numero.is_finite() or numero < 0:
        raise ValueError(
            f"{campo} debe ser finito y no negativo."
        )

    return numero


def validar_fecha(valor, campo):
    """Valida fechas en formato YYYY-MM-DD."""
    try:
        if isinstance(valor, date):
            return valor

        return date.fromisoformat(str(valor))

    except (TypeError, ValueError):
        raise ValueError(
            f"{campo} debe tener formato YYYY-MM-DD."
        ) from None


def validar_moneda(valor):
    """Normaliza y valida códigos ISO de moneda de tres letras."""
    codigo = str(valor).strip().upper()

    if not re.fullmatch(r"[A-Z]{3}", codigo):
        raise ValueError(
            "La moneda debe tener tres letras, por ejemplo USD o PEN."
        )

    return codigo


def detectar_desbalances(
    saldos_iniciales,
    movimientos,
    fecha_inicio=None,
    fecha_fin=None,
    reservas_minimas=None,
):
    """
    Identifica faltantes de liquidez por moneda y fecha.

    Los saldos de distintas monedas se mantienen separados.
    Los ingresos se aplican antes que los egresos del mismo día.

    No ejecuta transferencias ni conversiones de divisas.
    """

    if not isinstance(saldos_iniciales, dict) or not saldos_iniciales:
        raise ValueError(
            "Debes proporcionar al menos un saldo inicial."
        )

    if not isinstance(movimientos, list):
        raise ValueError(
            "Los movimientos deben enviarse en una lista."
        )

    if reservas_minimas is None:
        reservas_minimas = {}

    if not isinstance(reservas_minimas, dict):
        raise ValueError(
            "Las reservas mínimas deben ser un diccionario."
        )

    # 1. Validar y normalizar saldos iniciales.
    saldos = {}
    saldos_iniciales_normalizados = {}

    for moneda, monto in saldos_iniciales.items():
        codigo = validar_moneda(moneda)

        if codigo in saldos:
            raise ValueError(
                f"Moneda duplicada: {codigo}."
            )

        saldo_validado = validar_decimal(
            monto,
            f"Saldo inicial {codigo}"
        )

        saldos[codigo] = saldo_validado
        saldos_iniciales_normalizados[codigo] = saldo_validado

    # 2. Validar y normalizar reservas mínimas.
    reservas = {}

    for moneda, monto in reservas_minimas.items():
        codigo = validar_moneda(moneda)

        if codigo in reservas:
            raise ValueError(
                f"Moneda duplicada en reservas mínimas: {codigo}."
            )

        reservas[codigo] = validar_decimal(
            monto,
            "Reserva mínima"
        )

    # Incorporar monedas que solamente tengan reservas.
    for moneda in reservas:
        saldos.setdefault(moneda, Decimal("0"))

    # 3. Validar movimientos.
    movimientos_validos = []

    for indice, movimiento in enumerate(movimientos, start=1):

        if not isinstance(movimiento, dict):
            raise ValueError(
                f"El movimiento {indice} debe ser un diccionario."
            )

        fecha_movimiento = validar_fecha(
            movimiento.get("fecha"),
            f"Fecha del movimiento {indice}"
        )

        tipo = str(
            movimiento.get("tipo", "")
        ).strip().lower()

        if tipo not in {"ingreso", "egreso"}:
            raise ValueError(
                "El tipo debe ser ingreso o egreso."
            )

        moneda = validar_moneda(
            movimiento.get("moneda", "")
        )

        monto = validar_decimal(
            movimiento.get("monto"),
            f"Monto del movimiento {indice}"
        )

        if monto <= 0:
            raise ValueError(
                "El monto debe ser mayor que cero."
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

    # 4. Determinar período de análisis.
    if not movimientos_validos and fecha_inicio is None:
        raise ValueError(
            "Indica fecha_inicio cuando no hay movimientos."
        )

    inicio = (
        validar_fecha(fecha_inicio, "fecha_inicio")
        if fecha_inicio is not None
        else min(m["fecha"] for m in movimientos_validos)
    )

    fin = (
        validar_fecha(fecha_fin, "fecha_fin")
        if fecha_fin is not None
        else max(m["fecha"] for m in movimientos_validos)
        if movimientos_validos
        else inicio
    )

    if fin < inicio:
        raise ValueError(
            "fecha_fin no puede ser anterior a fecha_inicio."
        )

    # 5. Filtrar movimientos del período.
    movimientos_periodo = [
        m for m in movimientos_validos
        if inicio <= m["fecha"] <= fin
    ]

    cantidad_fuera_periodo = (
        len(movimientos_validos) - len(movimientos_periodo)
    )

    # Los ingresos se aplican antes que los egresos del mismo día.
    movimientos_periodo.sort(
        key=lambda m: (
            m["fecha"],
            0 if m["tipo"] == "ingreso" else 1,
        )
    )

    # 6. Inicializar totales por moneda.
    totales = {
        moneda: {
            "ingresos": Decimal("0"),
            "egresos": Decimal("0"),
        }
        for moneda in saldos
    }

    desbalances = []

    # 7. Procesar movimientos y detectar faltantes.
    for movimiento in movimientos_periodo:

        moneda = movimiento["moneda"]
        monto = movimiento["monto"]

        if movimiento["tipo"] == "ingreso":
            saldos[moneda] += monto
            totales[moneda]["ingresos"] += monto
            continue

        saldo_anterior = saldos[moneda]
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

        if faltante > 0:
            desbalances.append({
                "fecha": movimiento["fecha"].isoformat(),
                "moneda": moneda,
                "concepto": movimiento["concepto"],
                "saldo_disponible_antes": saldo_anterior,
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

    # 8. Construir resumen por moneda.
    resumen = {}

    for moneda, saldo_final in saldos.items():

        faltantes = [
            evento["faltante"]
            for evento in desbalances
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
                faltantes,
                default=Decimal("0")
            ),
            "requiere_atencion": bool(faltantes),
        }

    # 9. Retornar resultados.
    return {
        "fecha_inicio": inicio.isoformat(),
        "fecha_fin": fin.isoformat(),
        "desbalances": desbalances,
        "resumen_por_moneda": resumen,
        "cantidad_movimientos_analizados": len(
            movimientos_periodo
        ),
        "cantidad_movimientos_fuera_periodo": (
            cantidad_fuera_periodo
        ),
        "monedas_mantenidas_separadas": True,
    }


def escenario_demo():
    """Escenario demostrativo de tesorería de Kipu."""

    return detectar_desbalances(
        saldos_iniciales={
            "USD": "1000.00",
            "PEN": "400.00",
        },
        movimientos=[
            {
                "fecha": "2026-12-02",
                "tipo": "egreso",
                "moneda": "USD",
                "monto": "1500.00",
                "concepto": "Pago a proveedor internacional",
            },
            {
                "fecha": "2026-12-03",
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
        ],
        fecha_inicio="2026-11-28",
        fecha_fin="2026-12-27",
    )


if __name__ == "__main__":
    from pprint import pprint

    pprint(escenario_demo())
