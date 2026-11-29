"""Cliente de descubrimiento para Belo Agentic Banking MCP.

No ejecuta operaciones financieras. Solo comprueba conectividad y enumera
las herramientas que Belo habilita para el agente autenticado.
"""
import os
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client


class BeloAgenticError(RuntimeError):
    """Error de configuración o comunicación con Belo Agentic Banking."""


BELO_AGENTIC_MCP_URL = os.getenv("BELO_AGENTIC_MCP_URL", "").strip()


@asynccontextmanager
async def belo_agentic_session() -> AsyncIterator[ClientSession]:
    token = os.getenv("BELO_AGENTIC_ACCESS_TOKEN", "").strip()
    if not BELO_AGENTIC_MCP_URL:
        raise BeloAgenticError("Falta configurar BELO_AGENTIC_MCP_URL.")
    if not token:
        raise BeloAgenticError("Falta configurar BELO_AGENTIC_ACCESS_TOKEN.")

    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with create_mcp_http_client(headers=headers) as http_client:
            async with streamable_http_client(
                BELO_AGENTIC_MCP_URL,
                http_client=http_client,
            ) as (read_stream, write_stream, _):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    yield session
    except BeloAgenticError:
        raise
    except Exception as exc:
        raise BeloAgenticError(f"No se pudo conectar con Belo Agentic Banking: {exc}") from exc


async def listar_herramientas_belo() -> list[dict[str, Any]]:
    """Devuelve únicamente el catálogo habilitado por permisos del agente."""
    async with belo_agentic_session() as session:
        result = await session.list_tools()
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.inputSchema,
            }
            for tool in result.tools
        ]
