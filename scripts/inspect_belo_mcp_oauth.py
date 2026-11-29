"""Interactive OAuth diagnostic for the official Belo hackathon MCP.

Run from Codespaces. It performs OAuth authorization-code + PKCE, persists
client registration/tokens locally, and lists the tools granted to this user.
It does not execute any financial tool.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import webbrowser

import httpx2
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider, TokenStorage
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import (\n    AuthorizationCodeResult,\n    OAuthClientInformationFull,\n    OAuthClientMetadata,\n    OAuthToken,\n)

BELO_MCP_URL = os.getenv("BELO_MCP_URL", "https://b2b.belo.app/mcp")
PORT = int(os.getenv("BELO_OAUTH_CALLBACK_PORT", "3030"))
CODESPACE = os.getenv("CODESPACE_NAME")
FORWARD_DOMAIN = os.getenv("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "app.github.dev")
if CODESPACE:
    REDIRECT_URI = f"https://{CODESPACE}-{PORT}.{FORWARD_DOMAIN}/callback"
else:
    REDIRECT_URI = f"http://127.0.0.1:{PORT}/callback"

STORE = Path(os.getenv("BELO_OAUTH_STORE", ".secrets/belo_oauth.json"))


class JsonTokenStorage(TokenStorage):
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            data = {}
        self.tokens = OAuthToken.model_validate(data["tokens"]) if data.get("tokens") else None
        self.client_info = OAuthClientInformationFull.model_validate(data["client_info"]) if data.get("client_info") else None

    def _save(self) -> None:
        payload = {
            "tokens": self.tokens.model_dump(mode="json", exclude_none=True) if self.tokens else None,
            "client_info": self.client_info.model_dump(mode="json", exclude_none=True) if self.client_info else None,
        }
        self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens
        self._save()

    async def get_client_info(self):
        return self.client_info

    async def set_client_info(self, client_info):
        self.client_info = client_info
        self._save()


async def wait_for_callback() -> AuthorizationCodeResult:
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            request = await asyncio.wait_for(reader.readline(), timeout=120)
            target = request.decode("latin-1").split(" ")[1]
            while await reader.readline() not in (b"\r\n", b"\n", b""):
                pass
            params = parse_qs(urlparse(target).query)
            if "error" in params:
                raise RuntimeError(params["error"][0])
            result = AuthorizationCodeResult(
                code=params["code"][0],
                state=params["state"][0],
                iss=params.get("iss", [None])[0],
            )
            if not future.done():
                future.set_result(result)
            body = b"Autenticacion de Belo completada. Puedes volver a Codespaces."
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-8\r\n"
                + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                + body
            )
            await writer.drain()
        except Exception as exc:
            if not future.done():
                future.set_exception(exc)
            body = b"No se pudo completar el callback OAuth."
            writer.write(b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n" + body)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(handle, "0.0.0.0", PORT)
    print(f"Callback OAuth escuchando en el puerto {PORT}.")
    async with server:
        return await future


async def open_authorization_url(url: str) -> None:
    print("\nAbre esta URL para autorizar Kipu con tu cuenta Belo:\n")
    print(url)
    print("\nUsa el correo asociado a tu cuenta Belo. No compartas códigos ni tokens.\n")
    webbrowser.open(url)


async def main() -> None:
    metadata = OAuthClientMetadata(
        client_name="Kipu Financial Agent",
        redirect_uris=[REDIRECT_URI],
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        token_endpoint_auth_method="none",
    )
    oauth = OAuthClientProvider(
        server_url=BELO_MCP_URL,
        client_metadata=metadata,
        storage=JsonTokenStorage(STORE),
        redirect_handler=open_authorization_url,
        callback_handler=wait_for_callback,
    )

    timeout = httpx2.Timeout(30.0, read=300.0)
    async with httpx2.AsyncClient(auth=oauth, timeout=timeout) as http_client:
        async with streamable_http_client(BELO_MCP_URL, http_client=http_client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.list_tools()
                print(f"\nConexion OAuth completada. Herramientas autorizadas: {len(result.tools)}\n")
                for tool in result.tools:
                    print(f"- {tool.name}: {tool.description or '(sin descripcion)'}")
                output = Path("data")
                output.mkdir(exist_ok=True)
                inventory = [
                    {"name": t.name, "description": t.description, "inputSchema": t.inputSchema}
                    for t in result.tools
                ]
                (output / "belo_mcp_tools.json").write_text(
                    json.dumps(inventory, indent=2, ensure_ascii=False), encoding="utf-8"
                )
                print("\nInventario guardado en data/belo_mcp_tools.json")
                print(f"Credenciales OAuth guardadas localmente en {STORE}; no las subas a Git.")


if __name__ == "__main__":
    asyncio.run(main())
