
"""Pruebas automatizadas del motor financiero de Kipu."""

from decimal import Decimal
import pytest

from motor_financiero.calculo_desbalances import detectar_desbalances, escenario_demo
from motor_financiero.proyeccion import proyectar_flujos, proyectar_escenario_demo
from motor_financiero.reglas import validar_reglas, validar_operacion


# ==========================================
# 1. DETECCIÓN DE DESBALANCES
# ==========================================

def test_monedas_se_mantienen_separadas():
    resultado = detectar_desbalances(
        {"USD": "1000", "PEN": "400"},
        [
            {"fecha": "2026-12-02", "tipo": "egreso",
             "moneda": "USD", "monto": "150"},
            {"fecha": "2026-12-02", "tipo": "egreso",
             "moneda": "PEN", "monto": "100"},
        ],
        fecha_inicio="2026-12-02"
    )

    assert resultado["monedas_mantenidas_separadas"] is True
    assert resultado["resumen_por_moneda"]["USD"]["saldo_final_proyectado"] == Decimal("850")
    assert resultado["resumen_por_moneda"]["PEN"]["saldo_final_proyectado"] == Decimal("300")


def test_detecta_incumplimiento_de_reserva():
    resultado = detectar_desbalances(
        {"USD": "500"},
        [{"fecha": "2026-12-02", "tipo": "egreso",
          "moneda": "USD", "monto": "250"}],
        fecha_inicio="2026-12-02",
        reservas_minimas={"USD": "300"}
    )

    assert resultado["desbalances"][0]["faltante"] == Decimal("50")


def test_ingresos_se_aplican_antes_que_egresos():
    resultado = detectar_desbalances(
        {"USD": "100"},
        [
            {"fecha": "2026-12-02", "tipo": "egreso",
             "moneda": "USD", "monto": "150"},
            {"fecha": "2026-12-02", "tipo": "ingreso",
             "moneda": "USD", "monto": "100"},
        ],
        fecha_inicio="2026-12-02"
    )

    assert resultado["resumen_por_moneda"]["USD"]["saldo_final_proyectado"] == Decimal("50")
    assert resultado["desbalances"] == []


def test_rechaza_saldo_negativo():
    with pytest.raises(ValueError):
        detectar_desbalances(
            {"USD": "-100"}, [],
            fecha_inicio="2026-12-02"
        )


def test_escenario_demo():
    resultado = escenario_demo()

    assert "USD" in resultado["resumen_por_moneda"]
    assert "PEN" in resultado["resumen_por_moneda"]


# ==========================================
# 2. PROYECCIÓN DE FLUJOS
# ==========================================

def test_proyecta_saldos_finales():
    resultado = proyectar_flujos(
        {"USD": "1000", "PEN": "400"},
        [
            {"fecha": "2026-12-02", "tipo": "ingreso",
             "moneda": "USD", "monto": "200"},
            {"fecha": "2026-12-03", "tipo": "egreso",
             "moneda": "PEN", "monto": "100"},
        ],
        fecha_inicio="2026-12-02",
        dias=3
    )

    assert resultado["saldos_proyectados_finales"]["USD"] == Decimal("1200")
    assert resultado["saldos_proyectados_finales"]["PEN"] == Decimal("300")
    assert len(resultado["evolucion"]) == 3


def test_detecta_deficit_por_reserva():
    resultado = proyectar_flujos(
        {"USD": "500"},
        [{"fecha": "2026-12-02", "tipo": "egreso",
          "moneda": "USD", "monto": "250"}],
        fecha_inicio="2026-12-02",
        dias=1,
        reservas_minimas={"USD": "300"}
    )

    assert resultado["deficits"][0]["faltante"] == Decimal("50")


@pytest.mark.parametrize("dias", [0, -1, True, 1.5])
def test_rechaza_horizonte_invalido(dias):
    with pytest.raises(ValueError):
        proyectar_flujos(
            {"USD": "100"}, [],
            fecha_inicio="2026-12-02",
            dias=dias
        )


def test_cuenta_movimientos_fuera_del_periodo():
    resultado = proyectar_flujos(
        {"USD": "100"},
        [{"fecha": "2026-12-10", "tipo": "ingreso",
          "moneda": "USD", "monto": "50"}],
        fecha_inicio="2026-12-02",
        dias=2
    )

    assert resultado["cantidad_movimientos"] == 0
    assert resultado["cantidad_movimientos_fuera_periodo"] == 1


def test_proyeccion_demo():
    resultado = proyectar_escenario_demo()

    assert set(resultado["resumen_por_moneda"]) == {"USD", "PEN"}
    assert len(resultado["evolucion"]) == 30


# ==========================================
# 3. REGLAS FINANCIERAS
# ==========================================

def test_normaliza_reglas():
    resultado = validar_reglas({
        "monedas_permitidas": ["usd", "PEN"],
        "reservas_minimas": {"usd": "200"},
    })

    assert resultado["monedas_permitidas"] == ["USD", "PEN"]
    assert resultado["reservas_minimas"]["USD"] == Decimal("200")


def test_rechaza_moneda_no_permitida_en_reglas():
    with pytest.raises(ValueError):
        validar_reglas({
            "monedas_permitidas": ["USD"],
            "reservas_minimas": {"PEN": "100"}
        })


def test_operacion_valida_requiere_autorizacion():
    resultado = validar_operacion(
        {"tipo": "egreso", "moneda": "USD", "monto": "100"},
        {
            "monedas_permitidas": ["USD"],
            "reservas_minimas": {"USD": "200"},
            "limites_por_operacion": {"USD": "500"},
            "presupuestos_mensuales": {"USD": "800"},
        },
        {"USD": "1000"},
        {"USD": "100"}
    )

    assert resultado["aprobada"] is True
    assert resultado["requiere_autorizacion"] is True
    assert resultado["autorizada_por_usuario"] is False
    assert resultado["ejecutada"] is False
    assert resultado["estado"] == "pendiente_autorizacion"


def test_rechaza_fondos_insuficientes():
    resultado = validar_operacion(
        {"tipo": "egreso", "moneda": "USD", "monto": "150"},
        {"monedas_permitidas": ["USD"]},
        {"USD": "100"}
    )

    assert resultado["aprobada"] is False
    assert any("Fondos insuficientes" in m for m in resultado["motivos"])


def test_rechaza_incumplimiento_de_reserva():
    resultado = validar_operacion(
        {"tipo": "egreso", "moneda": "USD", "monto": "850"},
        {
            "monedas_permitidas": ["USD"],
            "reservas_minimas": {"USD": "200"}
        },
        {"USD": "1000"}
    )

    assert resultado["aprobada"] is False


def test_rechaza_exceso_de_presupuesto():
    resultado = validar_operacion(
        {"tipo": "egreso", "moneda": "USD", "monto": "200"},
        {
            "monedas_permitidas": ["USD"],
            "presupuestos_mensuales": {"USD": "500"}
        },
        {"USD": "1000"},
        {"USD": "400"}
    )

    assert resultado["aprobada"] is False


def test_rechaza_moneda_no_autorizada():
    resultado = validar_operacion(
        {"tipo": "ingreso", "moneda": "EUR", "monto": "100"},
        {"monedas_permitidas": ["USD", "PEN"]},
        {"USD": "1000"}
    )

    assert resultado["aprobada"] is False


@pytest.mark.parametrize("monto", [0, -1, True, "invalido"])
def test_rechaza_importes_invalidos(monto):
    with pytest.raises(ValueError):
        validar_operacion(
            {"tipo": "egreso", "moneda": "USD", "monto": monto},
            {"monedas_permitidas": ["USD"]},
            {"USD": "1000"}
        )

