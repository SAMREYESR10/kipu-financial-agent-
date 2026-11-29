"""Endpoints de diagnóstico de Belo Agentic Banking; no mueven fondos."""
from fastapi import APIRouter, HTTPException

from api.belo_agentic_mcp import (
    BELO_AGENTIC_MCP_URL,
    BeloAgenticError,
    listar_herramientas_belo,
)

router = APIRouter(prefix="/api/belo", tags=["Belo Agentic Banking"])


@router.get("/status")
async def estado_belo():
    configured = bool(BELO_AGENTIC_MCP_URL)
    return {
        "configured": configured,
        "connected": False,
        "message": (
            "Configuración detectada; falta verificar la sesión MCP."
            if configured else
            "Falta configurar BELO_AGENTIC_MCP_URL y BELO_AGENTIC_ACCESS_TOKEN."
        ),
        "financial_actions_enabled": False,
    }


@router.get("/tools")
async def herramientas_belo():
    try:
        tools = await listar_herramientas_belo()
        return {
            "connected": True,
            "count": len(tools),
            "tools": tools,
            "financial_actions_enabled": False,
        }
    except BeloAgenticError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
