"""Compatibilite entre les versions du SDK MCP.

Le SDK a renomme son serveur ergonomique en version 2.0 : `FastMCP` du module
`mcp.server.fastmcp` est devenu `MCPServer` dans `mcp.server.mcpserver`. Les deux
classes ont la meme forme pour ce dont ce projet a besoin -- constructeur
`(name, instructions=...)`, decorateur `.tool()`, `.run(transport="stdio")`,
`.list_tools()`, `.call_tool()` -- et toutes deux levent `ToolError` quand le
corps d'un outil echoue.

Isoler la difference ici evite de la disperser dans le reste du code et permet
au paquet de fonctionner avec l'une ou l'autre version installee.
"""

from __future__ import annotations

try:  # SDK MCP >= 2.0
    from mcp.server.mcpserver import MCPServer as McpServer
    from mcp.server.mcpserver.exceptions import ToolError

    SDK_FLAVOUR = "mcpserver"
except ImportError:  # pragma: no cover - SDK MCP 1.x
    try:
        from mcp.server.fastmcp import FastMCP as McpServer  # type: ignore[assignment]
        from mcp.server.fastmcp.exceptions import ToolError  # type: ignore[assignment]

        SDK_FLAVOUR = "fastmcp"
    except ImportError as exc:  # pragma: no cover
        raise ImportError(
            "Aucun serveur MCP ergonomique trouve dans le paquet `mcp`. "
            "Installe une version compatible : pip install 'mcp>=1.9'"
        ) from exc

__all__ = ["McpServer", "ToolError", "SDK_FLAVOUR"]
