
"""API principal del agente financiero Kipu."""

import os
import json
from decimal import Decimal
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from motor_financiero.calculo_desbalances import detectar_desbalances
from motor_financiero.proyeccion import proyectar_flujos
from motor_financiero.reglas import validar_operacion

from motor_financiero.operaciones import (
    registrar_operacion,
    obtener_operacion,
    listar_operaciones,
    autorizar_operacion,
    rechazar_operacion,
    ejecutar_operacion_simulada,
)

from api.transferencias import router as transferencias_router
from api.belo_router import router as belo_router

app = FastAPI(
    title="Kipu Financial Agent API",
    description="API de tesorería personal multidivisa.",
    version="1.0.0"
)

app.include_router(transferencias_router)
app.include_router(belo_router)

origins = os.getenv("KIPU_CORS_ORIGINS", "*").split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in origins],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


def responder(datos):
    """Preserva precisión decimal en las respuestas JSON."""
    return jsonable_encoder(
        datos,
        custom_encoder={Decimal: lambda x: str(x)}
    )


def preparar_operacion(registro):
    """Convierte los campos JSON almacenados en SQLite."""

    if registro is None:
        return None

    registro = dict(registro)

    for campo in ("datos", "resultado_ejecucion"):
        if registro.get(campo):
            registro[campo] = json.loads(registro[campo])

    return registro


class DesbalancesRequest(BaseModel):
    saldos_iniciales: dict[str, Decimal]
    movimientos: list[dict[str, Any]] = Field(default_factory=list)
    fecha_inicio: str | None = None
    fecha_fin: str | None = None
    reservas_minimas: dict[str, Decimal] = Field(default_factory=dict)


class ProyeccionRequest(BaseModel):
    saldos_iniciales: dict[str, Decimal]
    movimientos: list[dict[str, Any]] = Field(default_factory=list)
    fecha_inicio: str
    dias: int = Field(default=30, ge=1, le=365)
    reservas_minimas: dict[str, Decimal] = Field(default_factory=dict)


class OperacionRequest(BaseModel):
    operacion: dict[str, Any]
    reglas: dict[str, Any] = Field(default_factory=dict)
    saldos_disponibles: dict[str, Decimal]
    gastos_mes_acumulados: dict[str, Decimal] = Field(default_factory=dict)


class AutorizacionRequest(BaseModel):
    usuario: str = Field(min_length=1, max_length=100)


@app.get("/")
def inicio():
    return {
        "app": "Kipu Financial Agent",
        "estado": "activo",
        "documentacion": "/docs"
    }


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/desbalances")
def consultar_desbalances(request: DesbalancesRequest):
    try:
        resultado = detectar_desbalances(
            saldos_iniciales=request.saldos_iniciales,
            movimientos=request.movimientos,
            fecha_inicio=request.fecha_inicio,
            fecha_fin=request.fecha_fin,
            reservas_minimas=request.reservas_minimas
        )
        return responder(resultado)

    except ValueError as error:
        raise HTTPException(400, detail=str(error)) from error


@app.post("/api/proyeccion")
def consultar_proyeccion(request: ProyeccionRequest):
    try:
        resultado = proyectar_flujos(
            saldos_iniciales=request.saldos_iniciales,
            movimientos=request.movimientos,
            fecha_inicio=request.fecha_inicio,
            dias=request.dias,
            reservas_minimas=request.reservas_minimas
        )
        return responder(resultado)

    except ValueError as error:
        raise HTTPException(400, detail=str(error)) from error


@app.post("/api/operaciones/validar")
def evaluar_operacion(request: OperacionRequest):
    try:
        resultado = validar_operacion(
            operacion=request.operacion,
            reglas=request.reglas,
            saldos_disponibles=request.saldos_disponibles,
            gastos_mes_acumulados=request.gastos_mes_acumulados
        )
        return responder(resultado)

    except ValueError as error:
        raise HTTPException(400, detail=str(error)) from error


@app.post("/api/operaciones")
def crear_operacion(request: OperacionRequest):
    """Valida y registra una operación pendiente de autorización."""

    try:
        resultado = validar_operacion(
            operacion=request.operacion,
            reglas=request.reglas,
            saldos_disponibles=request.saldos_disponibles,
            gastos_mes_acumulados=request.gastos_mes_acumulados
        )

        if not resultado["aprobada"]:
            return responder({
                "registrada": False,
                "validacion": resultado
            })

        registro = registrar_operacion(resultado)

        return responder({
            "registrada": True,
            "operacion": preparar_operacion(registro)
        })

    except ValueError as error:
        raise HTTPException(400, detail=str(error)) from error


@app.get("/api/operaciones")
def consultar_operaciones():
    return responder([
        preparar_operacion(item)
        for item in listar_operaciones()
    ])


@app.get("/api/operaciones/{operacion_id}")
def consultar_operacion(operacion_id: str):
    registro = obtener_operacion(operacion_id)

    if registro is None:
        raise HTTPException(404, detail="Operación no encontrada.")

    return responder(preparar_operacion(registro))


@app.post("/api/operaciones/{operacion_id}/autorizar")
def autorizar_operacion_api(
    operacion_id: str,
    request: AutorizacionRequest
):
    try:
        registro = autorizar_operacion(
            operacion_id,
            request.usuario
        )
        return responder(preparar_operacion(registro))

    except ValueError as error:
        raise HTTPException(400, detail=str(error)) from error


@app.post("/api/operaciones/{operacion_id}/rechazar")
def rechazar_operacion_api(operacion_id: str):
    try:
        registro = rechazar_operacion(operacion_id)
        return responder(preparar_operacion(registro))

    except ValueError as error:
        raise HTTPException(400, detail=str(error)) from error


@app.post("/api/operaciones/{operacion_id}/ejecutar")
def ejecutar_operacion_api(operacion_id: str):
    try:
        registro = ejecutar_operacion_simulada(operacion_id)
        return responder(preparar_operacion(registro))

    except ValueError as error:
        raise HTTPException(400, detail=str(error)) from error

