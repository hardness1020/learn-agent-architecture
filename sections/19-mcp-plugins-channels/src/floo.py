"""Worked example (section 19): Floo as a remote MCP server, plus a sandbox.

Floo is a platform agents use to build and run production web apps: hosting,
Postgres, auth, scheduled jobs, and storage. It exposes that platform as a
remote MCP server, so it slots into this section unchanged: one Streamable
HTTP server, discovered with tools/list, wrapped, namespaced, and merged into
the one pool the loop dispatches. Its deploy and data tools are side effects,
so the section 3 gate reads their hints and rules exactly like any other
server's tools.

floo_server_config() is the config row for the server, in the shape
merge_servers() layers. HttpConnection is a minimal Streamable HTTP transport
with the conn shape mcp.connect() expects: list_tools() and call(tool, args).
Auth is a bearer token from the FLOO_KEY environment variable.

run_in_floo_sandbox() is the section 3 half. Code the agent did not write runs
in a Floo sandbox (the floo-sandbox package on PyPI), not on the host. The
sandbox starts with the network blocked, which is section 3's cheapest limit:
the code can read and write its own files, and it cannot send them anywhere.
The SDK reads its own key from FLOO_API_KEY.

Live use needs a Floo key. The offline checks in test.py stub both transports.
"""
from __future__ import annotations

import json
import os
import urllib.request

FLOO_MCP_URL = "https://api.getfloo.com/mcp"


def floo_server_config(env_var: str = "FLOO_KEY") -> dict:
    """The config row for Floo's remote MCP server.

    The value is a placeholder, not the key itself: the harness expands
    ${FLOO_KEY} from the environment when it connects, the same way other
    servers keep tokens out of config files."""
    return {
        "type": "http",
        "url": FLOO_MCP_URL,
        "headers": {"Authorization": f"Bearer ${{{env_var}}}"},
    }


class HttpConnection:
    """A minimal Streamable HTTP MCP transport.

    One JSON-RPC POST per request, which the current spec revision allows:
    every request stands alone and carries its own protocol context. A real
    harness uses its SDK client; the shape here is all connect() needs."""

    def __init__(self, url: str = FLOO_MCP_URL, api_key: str | None = None):
        self.url = url
        self.api_key = os.environ.get("FLOO_KEY", "") if api_key is None else api_key

    def _rpc(self, method: str, params: dict) -> dict:
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(self.url, data=body, headers=headers)
        with urllib.request.urlopen(request) as response:
            payload = json.loads(response.read())
        if "error" in payload:
            raise RuntimeError(f"Floo MCP error on {method}: {payload['error']}")
        return payload["result"]

    def list_tools(self) -> list:
        return self._rpc("tools/list", {}).get("tools", [])

    def call(self, tool: str, args: dict):
        return self._rpc("tools/call", {"name": tool, "arguments": args})


def connect_floo():
    """Discover Floo's tools and wrap them, ready to merge into a Registry.

    Names come out as mcp__floo__<tool>, next to any built-in, and the loop
    and gate do not change (see connect() in mcp.py)."""
    import mcp

    return mcp.connect("floo", HttpConnection())


def run_in_floo_sandbox(code: str, *, timeout: int = 300) -> str:
    """Run Python code in a Floo sandbox and return what it printed.

    The sandbox is section 3's backstop made concrete: an isolated micro-VM,
    network blocked, one writable filesystem of its own, and a timeout. The
    floo-sandbox import is lazy so the offline checks need no package and no
    key. The SDK signs in with FLOO_API_KEY from the environment."""
    import floo_sandbox

    app = floo_sandbox.App.lookup("learn-agent-architecture", create_if_missing=True)
    sandbox = floo_sandbox.Sandbox.create(app=app, timeout=timeout, block_network=True)
    try:
        sandbox.filesystem.write_text(code, "/tmp/main.py")
        process = sandbox.exec("python3", "/tmp/main.py")
        return process.stdout.read()
    finally:
        sandbox.terminate()
