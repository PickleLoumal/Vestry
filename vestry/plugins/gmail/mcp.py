"""Actual MCP tools/list + tools/call, over the SDK's in-process memory transport.

The server is bound to an authenticated invocation, not a model-supplied actor.
No public listening port or reusable provider credential is exposed to the agent.
"""

from mcp.server.lowlevel import Server
from mcp.shared.memory import create_connected_server_and_client_session
from mcp.types import CallToolResult, TextContent, Tool, ToolAnnotations
from pydantic import ValidationError

from vestry.infrastructure.credentials import CredentialError

from .contracts import CATALOG, Result
from .errors import GmailError
from .service import GmailService


def create_server(service: GmailService) -> Server:
    server = Server("vestry-gmail")

    @server.list_tools()
    async def list_tools():
        return [
            Tool(
                name=item.name,
                description=item.description,
                inputSchema=item.input.model_json_schema(),
                outputSchema=Result.model_json_schema(),
                annotations=ToolAnnotations(
                    readOnlyHint=not item.write,
                    destructiveHint=item.destructive,
                    idempotentHint=not item.write,
                    openWorldHint=item.open_world,
                ),
            )
            for item in CATALOG
        ]

    @server.call_tool(validate_input=False)
    async def call_tool(name: str, arguments: dict):
        try:
            return await service.execute(name, arguments)
        except (GmailError, CredentialError) as exc:
            return CallToolResult(
                isError=True, content=[TextContent(type="text", text=exc.code)]
            )
        except (ValidationError, ValueError, TypeError):
            return CallToolResult(
                isError=True,
                content=[TextContent(type="text", text="invalid_gmail_arguments")],
            )

    return server


async def call(service: GmailService, name: str, arguments: dict) -> dict:
    async with create_connected_server_and_client_session(
        create_server(service)
    ) as session:
        result = await session.call_tool(name, arguments)
    if result.isError:
        code = next(
            (item.text for item in result.content if item.type == "text"),
            "gmail_tool_failed",
        )
        raise GmailError(code)
    # The MCP client already validates structuredContent against outputSchema.
    return result.structuredContent
