from __future__ import annotations

from olx_mcp.cli import _build_parser


def test_default_command_is_serve() -> None:
    parser = _build_parser()
    args = parser.parse_args([])
    assert args.command == "serve"
    assert args.transport is None


def test_auth_and_http_flags() -> None:
    parser = _build_parser()
    auth = parser.parse_args(["auth", "--print-url"])
    assert auth.command == "auth"
    assert auth.print_url is True
    serve = parser.parse_args(["serve", "--transport", "streamable-http", "--port", "9000"])
    assert serve.transport == "streamable-http"
    assert serve.port == 9000
