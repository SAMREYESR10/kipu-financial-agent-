
"""Registro persistente y gestión del ciclo de vida de operaciones Kipu."""

import json
import os
import sqlite3
import uuid

from datetime import datetime, timezone
from pathlib import Path


DB_PATH = Path(
    os.getenv("KIPU_DB_PATH", "data/kipu.db")
)


def obtener_conexion():
    """Crea una conexión a la base de datos SQLite."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    conexion = sqlite3.connect(DB_PATH, timeout=10)
    conexion.row_factory = sqlite3.Row
    return conexion


def inicializar_base_datos():
    """Crea la tabla de operaciones si todavía no existe."""
    with obtener_conexion() as conexion:
        conexion.execute("""
            CREATE TABLE IF NOT EXISTS operaciones (
                id TEXT PRIMARY KEY,
                datos TEXT NOT NULL,
                estado TEXT NOT NULL,
                autorizada_por TEXT,
                fecha_creacion TEXT NOT NULL,
                fecha_autorizacion TEXT,
                fecha_ejecucion TEXT,
                resultado_ejecucion TEXT
            )
        """)


def registrar_operacion(datos):
    """Registra una operación que superó las reglas financieras."""

    if not datos.get("aprobada"):
        raise ValueError(
            "No se pueden registrar operaciones rechazadas por reglas."
        )

    if not datos.get("requiere_autorizacion"):
        raise ValueError(
            "La operación no requiere autorización."
        )

    operacion_id = str(uuid.uuid4())
    fecha = datetime.now(timezone.utc).isoformat()

    with obtener_conexion() as conexion:
        conexion.execute(
            """
            INSERT INTO operaciones (
                id, datos, estado, fecha_creacion
            )
            VALUES (?, ?, ?, ?)
            """,
            (
                operacion_id,
                json.dumps(datos, default=str),
                "pendiente_autorizacion",
                fecha
            )
        )

    return obtener_operacion(operacion_id)


def obtener_operacion(operacion_id):
    """Consulta una operación por su identificador."""

    with obtener_conexion() as conexion:
        fila = conexion.execute(
            "SELECT * FROM operaciones WHERE id = ?",
            (operacion_id,)
        ).fetchone()

    if fila is None:
        return None

    return dict(fila)


def listar_operaciones():
    """Devuelve las operaciones registradas."""

    with obtener_conexion() as conexion:
        filas = conexion.execute(
            """
            SELECT * FROM operaciones
            ORDER BY fecha_creacion DESC
            """
        ).fetchall()

    return [dict(fila) for fila in filas]



def autorizar_operacion(operacion_id, usuario):
    """Registra la autorización explícita del usuario."""

    if not usuario or not usuario.strip():
        raise ValueError("Debe identificarse al usuario autorizante.")

    with obtener_conexion() as conexion:
        conexion.execute("BEGIN IMMEDIATE")

        fila = conexion.execute(
            "SELECT * FROM operaciones WHERE id = ?",
            (operacion_id,)
        ).fetchone()

        if fila is None:
            raise ValueError("Operación no encontrada.")

        if fila["estado"] != "pendiente_autorizacion":
            raise ValueError(
                "La operación no existe o ya no está pendiente de autorización."
            )

        datos = json.loads(fila["datos"])
        datos["autorizada_por_usuario"] = True
        datos["estado"] = "autorizada"

        conexion.execute(
            """
            UPDATE operaciones
            SET datos = ?,
                estado = 'autorizada',
                autorizada_por = ?,
                fecha_autorizacion = ?
            WHERE id = ?
              AND estado = 'pendiente_autorizacion'
            """,
            (
                json.dumps(datos),
                usuario.strip(),
                datetime.now(timezone.utc).isoformat(),
                operacion_id
            )
        )

    return obtener_operacion(operacion_id)


def rechazar_operacion(operacion_id):
    """Registra el rechazo de una operación pendiente."""

    with obtener_conexion() as conexion:
        cursor = conexion.execute(
            """
            UPDATE operaciones
            SET estado = 'rechazada'
            WHERE id = ?
              AND estado = 'pendiente_autorizacion'
            """,
            (operacion_id,)
        )

        if cursor.rowcount == 0:
            raise ValueError(
                "La operación no existe o ya no está pendiente."
            )

    return obtener_operacion(operacion_id)



def ejecutar_operacion_simulada(operacion_id):
    """Simula la ejecución de una operación previamente autorizada.

    No realiza transferencias ni modifica cuentas bancarias reales.
    """

    fecha = datetime.now(timezone.utc).isoformat()

    with obtener_conexion() as conexion:
        conexion.execute("BEGIN IMMEDIATE")

        fila = conexion.execute(
            "SELECT * FROM operaciones WHERE id = ?",
            (operacion_id,)
        ).fetchone()

        if fila is None:
            raise ValueError("Operación no encontrada.")

        if fila["estado"] != "autorizada":
            raise ValueError(
                "Solo se pueden ejecutar operaciones autorizadas."
            )

        datos = json.loads(fila["datos"])
        datos["ejecutada"] = True
        datos["estado"] = "ejecutada_simulada"

        resultado = {
            "modo": "simulacion",
            "mensaje": "Ejecución simulada correctamente.",
            "operacion_id": operacion_id,
            "fecha": fecha
        }

        conexion.execute(
            """
            UPDATE operaciones
            SET datos = ?,
                estado = 'ejecutada_simulada',
                fecha_ejecucion = ?,
                resultado_ejecucion = ?
            WHERE id = ?
              AND estado = 'autorizada'
            """,
            (
                json.dumps(datos),
                fecha,
                json.dumps(resultado),
                operacion_id
            )
        )

    return obtener_operacion(operacion_id)



inicializar_base_datos()
