"""OAuth diagnostic for Belo MCP using Belo's manual Bifrost client registration.

This script only registers the OAuth client, authenticates, and lists MCP tools.
It never invokes financial operations.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider, TokenStorage
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken

BELO_MCP_URL = os.getenv("BELO_MCP_URL", "https://b2b.belo.app/mcp")
BELO_REGISTER_URL = os.getenv("BELO_REGISTER_URL", "https://bifrost.belo.app/oauth/register")
PORT = int(os.getenv("BELO_OAUTH_CALLBACK_PORT", "33418"))
REDIRECT_URI = os.getenv("BELO_OAUTH_REDIRECT_URI", f"http://localhost:{PORT}/callback").strip()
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


async def wait_for_callback() -> tuple[str, str | None]:
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            request = await asyncio.wait_for(reader.readline(), timeout=180)
            parts = request.decode("latin-1").split(" ")
            target = parts[1] if len(parts) > 1 else "/"
            while await reader.readline() not in (b"\r\n", b"\n", b""):
                pass
            params = parse_qs(urlparse(target).query)
            if "error" in params:
                raise RuntimeError(params["error"][0])
            result = (params["code"][0], params.get("state", [None])[0])
            if not future.done():
                future.set_result(result)
            body = b"Belo OAuth callback received. Return to Codespaces."
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-8\r\n"
                + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                + body
            )
            await writer.drain()
        except Exception as exc:
            if not future.done():
                future.set_exception(exc)
            body = b"OAuth callback failed."
            writer.write(b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n" + body)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(handle, "0.0.0.0", PORT)
    print(f"OAuth callback listening on port {PORT} ({REDIRECT_URI})")
    async with server:
        return await future


async def register_client(client: httpx.AsyncClient, metadata: OAuthClientMetadata) -> OAuthClientInformationFull:
    response = await client.post(
        BELO_REGISTER_URL,
        json=metadata.model_dump(mode="json", exclude_none=True),
        headers={"content-type": "application/json"},
    )
    if response.is_error:
        raise RuntimeError(f"Belo OAuth client registration failed: HTTP {response.status_code}: {response.text}")
    data = response.json()
    if not data.get("client_id"):
        raise RuntimeError(f"Belo registration response did not include client_id: {data}")
    print("OAuth client registered successfully with Belo Bifrost.")
    return OAuthClientInformationFull.model_validate(data)


async def main() -> None:
    metadata = OAuthClientMetadata(
        client_name="Kipu Financial Agent",
        redirect_uris=[REDIRECT_URI],
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        token_endpoint_auth_method="none",
    )

    STORE.parent.mkdir(parents=True, exist_ok=True)
    storage = JsonTokenStorage(STORE)
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=300.0)) as http_client:
        if storage.client_info is None:
            storage.client_info = await register_client(http_client, metadata)
            storage._save()
        elif REDIRECT_URI not in [str(uri) for uri in storage.client_info.redirect_uris]:
            raise RuntimeError(
                "A saved OAuth client uses a different redirect URI. "
                "Back up .secrets/belo_oauth.json and remove it before registering again."
            )

        async def show_authorization_url(url: str) -> None:
            print(
                "\nOpen this Belo authorization URL in your browser:\n\n"
                + url
                + "\n"
            )

        oauth = OAuthClientProvider(
            server_url=BELO_MCP_URL,
            client_metadata=metadata,
            storage=storage,
            redirect_handler=show_authorization_url,
            callback_handler=wait_for_callback,
        )
        async with httpx.AsyncClient(auth=oauth, timeout=httpx.Timeout(30.0, read=300.0)) as oauth_client:
            async with streamable_http_client(BELO_MCP_URL, http_client=oauth_client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.list_tools()
                    inventory = [
                        {"name": tool.name, "description": tool.description, "inputSchema": tool.inputSchema}
                        for tool in result.tools
                    ]
                    Path("data").mkdir(exist_ok=True)
                    Path("data/belo_mcp_tools.json").write_text(
                        json.dumps(inventory, indent=2, ensure_ascii=False), encoding="utf-8"
                    )
                    print(f"\nConnected. Tools available: {len(inventory)}")
                    for tool in inventory:
                        print(f"- {tool['name']}: {tool['description'] or '(no description)'}")
                    print("\nTool inventory saved to data/belo_mcp_tools.json")
                    print("OAuth credentials remain local in .secrets/; do not commit them.")


if __name__ == "__main__":
    asyncio.run(main())
