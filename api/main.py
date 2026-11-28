
"""API principal del agente financiero Kipu."""

import os
from decimal import Decimal
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from motor_financiero.calculo_desbalances import detectar_desbalances
from motor_financiero.proyeccion import proyectar_flujos
from motor_financiero.reglas import validar_operacion


app = FastAPI(
    title="Kipu Financial Agent API",
    description="API de tesorería personal multidivisa.",
    version="1.0.0"
)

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
    contenido = jsonable_encoder(
        datos,
        custom_encoder={Decimal: lambda x: str(x)}
    )
    return contenido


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
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error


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
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error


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
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error
