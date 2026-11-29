"""API de transferencias simuladas para Kipu. No mueve dinero real."""

import json
import re
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from motor_financiero.operaciones import obtener_conexion

router = APIRouter(prefix="/api", tags=["Transferencias"])


def _now():
    return datetime.now(timezone.utc).isoformat()


def _money(value, field="monto", positive=False):
    if isinstance(value, bool):
        raise ValueError(f"{field} debe ser un importe válido.")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} debe ser un importe válido.") from None
    if not number.is_finite() or number < 0 or (positive and number == 0):
        raise ValueError(f"{field} debe ser un importe {'positivo' if positive else 'no negativo'}.")
    return number


def _currency(value):
    code = str(value or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", code):
        raise ValueError("La moneda debe ser un código de tres letras, por ejemplo USD o PEN.")
    return code


def _init_tables():
    with obtener_conexion() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS kipu_cuentas (
            id TEXT PRIMARY KEY, alias TEXT NOT NULL, moneda TEXT NOT NULL,
            saldo TEXT NOT NULL, reserva_minima TEXT NOT NULL DEFAULT '0',
            limite_operacion TEXT, activa INTEGER NOT NULL DEFAULT 1,
            fecha_creacion TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS kipu_beneficiarios (
            id TEXT PRIMARY KEY, nombre TEXT NOT NULL, banco TEXT NOT NULL,
            cuenta_enmascarada TEXT NOT NULL, moneda TEXT NOT NULL,
            activo INTEGER NOT NULL DEFAULT 1, fecha_creacion TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS kipu_transferencias (
            id TEXT PRIMARY KEY, modalidad TEXT NOT NULL, cuenta_origen_id TEXT NOT NULL,
            cuenta_destino_id TEXT, beneficiario_id TEXT, moneda TEXT NOT NULL,
            monto TEXT NOT NULL, concepto TEXT NOT NULL, reglas TEXT NOT NULL,
            estado TEXT NOT NULL, fecha_creacion TEXT NOT NULL,
            autorizada_por TEXT, fecha_autorizacion TEXT, fecha_ejecucion TEXT,
            resultado TEXT
        );
        CREATE TABLE IF NOT EXISTS kipu_movimientos (
            id TEXT PRIMARY KEY, transferencia_id TEXT NOT NULL,
            cuenta_id TEXT NOT NULL, tipo TEXT NOT NULL, moneda TEXT NOT NULL,
            monto TEXT NOT NULL, concepto TEXT NOT NULL, fecha TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_kipu_transferencias_origen
            ON kipu_transferencias(cuenta_origen_id, fecha_creacion);
        CREATE INDEX IF NOT EXISTS idx_kipu_movimientos_cuenta
            ON kipu_movimientos(cuenta_id, fecha);
        """)


_init_tables()


class CuentaIn(BaseModel):
    alias: str = Field(min_length=1, max_length=80)
    moneda: str
    saldo_inicial: Decimal = Field(default=Decimal("0"), ge=0)
    reserva_minima: Decimal = Field(default=Decimal("0"), ge=0)
    limite_por_operacion: Decimal | None = Field(default=None, gt=0)


class BeneficiarioIn(BaseModel):
    nombre: str = Field(min_length=1, max_length=100)
    banco: str = Field(min_length=1, max_length=100)
    cuenta_enmascarada: str = Field(min_length=3, max_length=50)
    moneda: str = "PEN"


class TransferenciaIn(BaseModel):
    modalidad: str  # "propia" o "terceros"
    cuenta_origen_id: str
    monto: Decimal = Field(gt=0)
    cuenta_destino_id: str | None = None
    beneficiario_id: str | None = None
    concepto: str = Field(default="Transferencia", max_length=160)
    reglas: dict = Field(default_factory=dict)


class AutorizarIn(BaseModel):
    usuario: str = Field(min_length=1, max_length=100)


def _get_one(db, table, item_id):
    return db.execute(f"SELECT * FROM {table} WHERE id = ?", (item_id,)).fetchone()


def _serialize_transfer(row):
    if row is None:
        return None
    item = dict(row)
    item["reglas"] = json.loads(item["reglas"])
    item["resultado"] = json.loads(item["resultado"]) if item["resultado"] else None
    return item


@router.post("/demo/inicializar")
def inicializar_demo_transferencias():
    """Carga datos ficticios coherentes con el escenario de conversión de Kipu."""
    now = _now()
    with obtener_conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""INSERT OR IGNORE INTO kipu_cuentas
            (id, alias, moneda, saldo, reserva_minima, limite_operacion, activa, fecha_creacion)
            VALUES ('demo-usd', 'Saldo principal USD', 'USD', '611.11', '300.00', '2000.00', 1, ?)""", (now,))
        db.execute("""INSERT OR IGNORE INTO kipu_cuentas
            (id, alias, moneda, saldo, reserva_minima, limite_operacion, activa, fecha_creacion)
            VALUES ('demo-pen', 'Saldo principal PEN', 'PEN', '1800.00', '100.00', '5000.00', 1, ?)""", (now,))
        db.execute("""INSERT OR IGNORE INTO kipu_cuentas
            (id, alias, moneda, saldo, reserva_minima, limite_operacion, activa, fecha_creacion)
            VALUES ('demo-ahorros-pen', 'Ahorros PEN', 'PEN', '300.00', '50.00', '3000.00', 1, ?)""", (now,))
        db.execute("""INSERT OR IGNORE INTO kipu_beneficiarios
            (id, nombre, banco, cuenta_enmascarada, moneda, activo, fecha_creacion)
            VALUES ('demo-arrendador', 'Arrendador demo', 'Banco demo', '**** 1234', 'PEN', 1, ?)""", (now,))
        db.execute("""INSERT OR IGNORE INTO kipu_beneficiarios
            (id, nombre, banco, cuenta_enmascarada, moneda, activo, fecha_creacion)
            VALUES ('demo-proveedor', 'Proveedor demo', 'Banco demo', '**** 5678', 'USD', 1, ?)""", (now,))
        accounts = [dict(row) for row in db.execute("SELECT * FROM kipu_cuentas ORDER BY fecha_creacion").fetchall()]
        beneficiaries = [dict(row) for row in db.execute("SELECT * FROM kipu_beneficiarios WHERE activo = 1 ORDER BY nombre").fetchall()]
    return {"modo": "datos_ficticios", "mensaje": "Datos de demostración listos. No representan cuentas reales.",
            "cuentas": accounts, "beneficiarios": beneficiaries}


@router.post("/cuentas")
def crear_cuenta(data: CuentaIn):
    try:
        alias = data.alias.strip()
        if not alias:
            raise ValueError("El alias es obligatorio.")
        currency = _currency(data.moneda)
        balance = _money(data.saldo_inicial, "saldo_inicial")
        reserve = _money(data.reserva_minima, "reserva_minima")
        if reserve > balance:
            raise ValueError("La reserva mínima no puede superar el saldo inicial.")
        account_id = str(uuid.uuid4())
        with obtener_conexion() as db:
            db.execute("""INSERT INTO kipu_cuentas
                (id, alias, moneda, saldo, reserva_minima, limite_operacion, activa, fecha_creacion)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?)""",
                (account_id, alias, currency, str(balance), str(reserve),
                 str(data.limite_por_operacion) if data.limite_por_operacion is not None else None, _now()))
            row = _get_one(db, "kipu_cuentas", account_id)
        return dict(row)
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@router.get("/cuentas")
def listar_cuentas():
    with obtener_conexion() as db:
        rows = db.execute("SELECT * FROM kipu_cuentas ORDER BY fecha_creacion").fetchall()
    return [dict(row) for row in rows]


@router.post("/beneficiarios")
def crear_beneficiario(data: BeneficiarioIn):
    try:
        beneficiary_id = str(uuid.uuid4())
        values = (beneficiary_id, data.nombre.strip(), data.banco.strip(),
                  data.cuenta_enmascarada.strip(), _currency(data.moneda), _now())
        if not all(values[1:4]):
            raise ValueError("Nombre, banco y cuenta son obligatorios.")
        with obtener_conexion() as db:
            db.execute("""INSERT INTO kipu_beneficiarios
                (id, nombre, banco, cuenta_enmascarada, moneda, activo, fecha_creacion)
                VALUES (?, ?, ?, ?, ?, 1, ?)""", values)
            row = _get_one(db, "kipu_beneficiarios", beneficiary_id)
        return dict(row)
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@router.get("/beneficiarios")
def listar_beneficiarios():
    with obtener_conexion() as db:
        rows = db.execute("SELECT * FROM kipu_beneficiarios WHERE activo = 1 ORDER BY nombre").fetchall()
    return [dict(row) for row in rows]


@router.post("/transferencias")
def crear_transferencia(data: TransferenciaIn):
    try:
        mode = data.modalidad.strip().lower()
        if mode not in {"propia", "terceros"}:
            raise ValueError("La modalidad debe ser 'propia' o 'terceros'.")
        amount = _money(data.monto, positive=True)
        rules = data.reglas or {}
        if not isinstance(rules, dict):
            raise ValueError("Las reglas deben enviarse como objeto.")
        transfer_id, now = str(uuid.uuid4()), _now()
        with obtener_conexion() as db:
            db.execute("BEGIN IMMEDIATE")
            source = _get_one(db, "kipu_cuentas", data.cuenta_origen_id)
            if source is None or not source["activa"]:
                raise ValueError("La cuenta de origen no existe o está inactiva.")
            currency = source["moneda"]
            destination = beneficiary = None
            if mode == "propia":
                if not data.cuenta_destino_id or data.beneficiario_id:
                    raise ValueError("Selecciona una cuenta propia de destino.")
                if data.cuenta_destino_id == data.cuenta_origen_id:
                    raise ValueError("Las cuentas de origen y destino deben ser distintas.")
                destination = _get_one(db, "kipu_cuentas", data.cuenta_destino_id)
                if destination is None or not destination["activa"]:
                    raise ValueError("La cuenta de destino no existe o está inactiva.")
                if destination["moneda"] != currency:
                    raise ValueError("Las cuentas deben tener la misma moneda. Usa una conversión para cambiar divisas.")
            else:
                if not data.beneficiario_id or data.cuenta_destino_id:
                    raise ValueError("Selecciona un beneficiario registrado.")
                beneficiary = _get_one(db, "kipu_beneficiarios", data.beneficiario_id)
                if beneficiary is None or not beneficiary["activo"]:
                    raise ValueError("El beneficiario no existe o está inactivo.")
                if beneficiary["moneda"] != currency:
                    raise ValueError("La moneda de la cuenta debe coincidir con la del beneficiario.")

            balance = Decimal(source["saldo"])
            reserve = _money(rules.get("reservas_minimas", {}).get(currency, source["reserva_minima"]), "reserva mínima")
            limit_value = rules.get("limites_por_operacion", {}).get(currency, source["limite_operacion"])
            limit = _money(limit_value, "límite por operación", positive=True) if limit_value not in (None, "") else None
            budget_value = rules.get("presupuestos_mensuales", {}).get(currency)
            budget = _money(budget_value, "presupuesto mensual", positive=True) if budget_value not in (None, "") else None
            if amount > balance:
                raise ValueError(f"Fondos insuficientes. Saldo disponible: {currency} {balance}.")
            if balance - amount < reserve:
                raise ValueError(f"La transferencia compromete tu reserva mínima de {currency} {reserve}.")
            if limit is not None and amount > limit:
                raise ValueError(f"Supera el límite por operación de {currency} {limit}.")
            spent_rows = db.execute("""SELECT monto FROM kipu_transferencias
                WHERE cuenta_origen_id = ? AND moneda = ?
                AND estado = 'ejecutada_simulada' AND substr(fecha_ejecucion, 1, 7) = ?""",
                (data.cuenta_origen_id, currency, now[:7])).fetchall()
            spent = sum((Decimal(row["monto"]) for row in spent_rows), Decimal("0"))
            if budget is not None and spent + amount > budget:
                raise ValueError(f"Supera el presupuesto mensual de {currency} {budget}.")
            details = {"reserva_minima_aplicada": str(reserve), "limite_aplicado": str(limit) if limit is not None else None,
                       "presupuesto_mensual_aplicado": str(budget) if budget is not None else None,
                       "gasto_mes_previo": str(spent)}
            db.execute("""INSERT INTO kipu_transferencias
                (id, modalidad, cuenta_origen_id, cuenta_destino_id, beneficiario_id,
                 moneda, monto, concepto, reglas, estado, fecha_creacion)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pendiente_autorizacion', ?)""",
                (transfer_id, mode, data.cuenta_origen_id, data.cuenta_destino_id,
                 data.beneficiario_id, currency, str(amount), data.concepto,
                 json.dumps(details), now))
            row = _get_one(db, "kipu_transferencias", transfer_id)
        return _serialize_transfer(row)
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@router.get("/transferencias")
def listar_transferencias():
    with obtener_conexion() as db:
        rows = db.execute("SELECT * FROM kipu_transferencias ORDER BY fecha_creacion DESC").fetchall()
    return [_serialize_transfer(row) for row in rows]


@router.get("/transferencias/{transferencia_id}")
def consultar_transferencia(transferencia_id: str):
    with obtener_conexion() as db:
        row = _get_one(db, "kipu_transferencias", transferencia_id)
    if row is None:
        raise HTTPException(404, detail="Transferencia no encontrada.")
    return _serialize_transfer(row)


@router.post("/transferencias/{transferencia_id}/autorizar")
def autorizar_transferencia(transferencia_id: str, data: AutorizarIn):
    now = _now()
    with obtener_conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        cursor = db.execute("""UPDATE kipu_transferencias
            SET estado = 'autorizada', autorizada_por = ?, fecha_autorizacion = ?
            WHERE id = ? AND estado = 'pendiente_autorizacion'""",
            (data.usuario.strip(), now, transferencia_id))
        if cursor.rowcount != 1:
            raise HTTPException(400, detail="La transferencia no existe o ya no está pendiente de autorización.")
        row = _get_one(db, "kipu_transferencias", transferencia_id)
    return _serialize_transfer(row)


@router.post("/transferencias/{transferencia_id}/rechazar")
def rechazar_transferencia(transferencia_id: str):
    with obtener_conexion() as db:
        cursor = db.execute("""UPDATE kipu_transferencias SET estado = 'rechazada'
            WHERE id = ? AND estado = 'pendiente_autorizacion'""", (transferencia_id,))
        if cursor.rowcount != 1:
            raise HTTPException(400, detail="La transferencia no existe o ya no está pendiente.")
        row = _get_one(db, "kipu_transferencias", transferencia_id)
    return _serialize_transfer(row)


@router.post("/transferencias/{transferencia_id}/ejecutar")
def ejecutar_transferencia(transferencia_id: str):
    now = _now()
    with obtener_conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        transfer = _get_one(db, "kipu_transferencias", transferencia_id)
        if transfer is None:
            raise HTTPException(404, detail="Transferencia no encontrada.")
        if transfer["estado"] != "autorizada":
            raise HTTPException(400, detail="Solo se pueden ejecutar transferencias autorizadas.")
        source = _get_one(db, "kipu_cuentas", transfer["cuenta_origen_id"])
        if source is None or not source["activa"]:
            raise HTTPException(400, detail="La cuenta de origen ya no está disponible.")
        amount, balance = Decimal(transfer["monto"]), Decimal(source["saldo"])
        transfer_rules = json.loads(transfer["reglas"])
        reserve = Decimal(transfer_rules["reserva_minima_aplicada"])
        if balance < amount or balance - amount < reserve:
            raise HTTPException(400, detail="El saldo cambió y ya no cumple las condiciones. Crea una nueva propuesta.")
        budget = transfer_rules.get("presupuesto_mensual_aplicado")
        if budget is not None:
            spent_rows = db.execute("""SELECT monto FROM kipu_transferencias
                WHERE cuenta_origen_id = ? AND moneda = ?
                AND estado = 'ejecutada_simulada' AND substr(fecha_ejecucion, 1, 7) = ?""",
                (transfer["cuenta_origen_id"], transfer["moneda"], now[:7])).fetchall()
            spent = sum((Decimal(row["monto"]) for row in spent_rows), Decimal("0"))
            if spent + amount > Decimal(budget):
                raise HTTPException(400, detail="El presupuesto mensual disponible cambió. Crea una nueva propuesta.")
        destination = beneficiary = None
        if transfer["modalidad"] == "propia":
            destination = _get_one(db, "kipu_cuentas", transfer["cuenta_destino_id"])
            if destination is None or not destination["activa"] or destination["moneda"] != transfer["moneda"]:
                raise HTTPException(400, detail="La cuenta de destino ya no está disponible o no coincide en moneda.")
            destination_balance = Decimal(destination["saldo"]) + amount
            db.execute("UPDATE kipu_cuentas SET saldo = ? WHERE id = ?", (str(destination_balance), destination["id"]))
        else:
            beneficiary = _get_one(db, "kipu_beneficiarios", transfer["beneficiario_id"])
            if beneficiary is None or not beneficiary["activo"]:
                raise HTTPException(400, detail="El beneficiario ya no está disponible.")
            destination_balance = None
        source_balance = balance - amount
        db.execute("UPDATE kipu_cuentas SET saldo = ? WHERE id = ?", (str(source_balance), source["id"]))
        db.execute("""INSERT INTO kipu_movimientos
            (id, transferencia_id, cuenta_id, tipo, moneda, monto, concepto, fecha)
            VALUES (?, ?, ?, 'egreso', ?, ?, ?, ?)""",
            (str(uuid.uuid4()), transferencia_id, source["id"], transfer["moneda"], str(amount), transfer["concepto"], now))
        if destination is not None:
            db.execute("""INSERT INTO kipu_movimientos
                (id, transferencia_id, cuenta_id, tipo, moneda, monto, concepto, fecha)
                VALUES (?, ?, ?, 'ingreso', ?, ?, ?, ?)""",
                (str(uuid.uuid4()), transferencia_id, destination["id"], transfer["moneda"], str(amount), transfer["concepto"], now))
        result = {"modo": "simulacion", "mensaje": "Transferencia simulada ejecutada correctamente.",
                  "transferencia_id": transferencia_id, "modalidad": transfer["modalidad"],
                  "moneda": transfer["moneda"], "monto": str(amount),
                  "cuenta_origen": source["alias"], "saldo_origen_despues": str(source_balance),
                  "cuenta_destino": destination["alias"] if destination else None,
                  "saldo_destino_despues": str(destination_balance) if destination_balance is not None else None,
                  "beneficiario": beneficiary["nombre"] if beneficiary else None, "fecha": now}
        db.execute("""UPDATE kipu_transferencias SET estado = 'ejecutada_simulada',
            fecha_ejecucion = ?, resultado = ? WHERE id = ? AND estado = 'autorizada'""",
            (now, json.dumps(result), transferencia_id))
        row = _get_one(db, "kipu_transferencias", transferencia_id)
    return _serialize_transfer(row)


@router.get("/cuentas/{cuenta_id}/movimientos")
def movimientos_cuenta(cuenta_id: str):
    with obtener_conexion() as db:
        if _get_one(db, "kipu_cuentas", cuenta_id) is None:
            raise HTTPException(404, detail="Cuenta no encontrada.")
        rows = db.execute("SELECT * FROM kipu_movimientos WHERE cuenta_id = ? ORDER BY fecha DESC", (cuenta_id,)).fetchall()
    return [dict(row) for row in rows]
