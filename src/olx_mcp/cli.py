"""Command-line entry point for the OLX MCP server and OAuth helper."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from collections.abc import Sequence

from olx_mcp.config import Settings
from olx_mcp.errors import OlxError
from olx_mcp.oauth import OAuthClient, build_authorize_url, extract_code_from_callback
from olx_mcp.server import create_server
from olx_mcp.tokens import TokenStore

logger = logging.getLogger(__name__)


def main(argv: Sequence[str] | None = None) -> None:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    try:
        if args.command == "auth":
            asyncio.run(_run_auth(args))
            return
        _run_server(args)
    except OlxError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    except KeyboardInterrupt:
        raise SystemExit(130) from None


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="olx-mcp",
        description="MCP server for the OLX Partner API v2.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Log level. Logs go to stderr so stdio MCP traffic stays clean.",
    )
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="Run the MCP server.")
    _add_serve_flags(serve)

    auth = sub.add_parser(
        "auth",
        help="Generate an OLX consent URL and exchange the callback code.",
    )
    auth.add_argument("--print-url", action="store_true", help="Print the consent URL and exit.")
    auth.add_argument("--code", help="Authorization code or full callback URL.")
    auth.add_argument("--redirect-uri", help="Override OLX_REDIRECT_URI for this exchange.")
    auth.add_argument("--state", help="Expected OAuth state when exchanging a callback URL.")

    _add_serve_flags(parser)
    parser.set_defaults(command="serve")
    return parser


def _add_serve_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        help="MCP transport. Defaults to OLX_MCP_TRANSPORT or stdio.",
    )
    parser.add_argument("--host", help="Bind host for streamable-http. Default 127.0.0.1.")
    parser.add_argument("--port", type=int, help="Bind port for streamable-http. Default 8000.")


def _run_server(args: argparse.Namespace) -> None:
    settings = Settings.from_env()
    transport = args.transport or settings.mcp_transport
    host = args.host or settings.mcp_host
    port = args.port or settings.mcp_port
    mcp = create_server()
    if transport == "streamable-http":
        logger.info("Starting OLX MCP server on http://%s:%s/mcp", host, port)
        mcp.run(transport="streamable-http", host=host, port=port)
        return
    if transport != "stdio":
        raise OlxError(f"Unsupported MCP transport: {transport}")
    mcp.run(transport="stdio")


async def _run_auth(args: argparse.Namespace) -> None:
    settings = Settings.from_env()
    redirect_uri = args.redirect_uri or settings.redirect_uri
    url, state = build_authorize_url(settings, redirect_uri=redirect_uri)
    if args.print_url and not args.code:
        print(url)
        print(f"state={state}", file=sys.stderr)
        return

    code_input = args.code
    expected_state = args.state
    if not code_input:
        print("Open this URL, authorize the app, then paste the callback URL or code:\n")
        print(url)
        print(f"\nstate={state}")
        print(
            "\nOLX requires a publicly reachable HTTPS redirect URI; localhost is rejected "
            "when registering the app. After OLX redirects, copy the full callback URL."
        )
        code_input = (await asyncio.to_thread(input, "\nCallback URL or code: ")).strip()
        expected_state = expected_state or state

    code = extract_code_from_callback(code_input, expected_state=expected_state)
    import httpx

    async with httpx.AsyncClient(timeout=settings.timeout_seconds) as http:
        oauth = OAuthClient(settings, http)
        tokens = await oauth.exchange_code(code, redirect_uri=redirect_uri)
    store = TokenStore(settings.token_file)
    store.save_user_tokens(tokens)
    print(f"Saved tokens to {settings.token_file} with 0600 permissions.")
    print("Access token acquired. You can start the MCP server with `olx-mcp`.")


if __name__ == "__main__":
    main()
