# olx-mcp

Production-ready [MCP](https://modelcontextprotocol.io/) server for the **OLX Partner API v2**. It lets Cursor, Claude Desktop, and other MCP clients manage adverts, categories, locations, messages, and account data on [OLX.ua](https://www.olx.ua) or another OLX Group country site.

The HTTP client is async (`httpx` + Pydantic v2). The MCP server uses the official Python SDK (`mcp` v2). In that SDK the high-level server class is `MCPServer`, which is the renamed FastMCP from v1.

## What it covers

- **Adverts:** list, get, statistics, create, update, activate, deactivate (`is_success`), delete
- **Categories & attributes:** list by `parent_id`, details (`is_leaf`, `photos_limit`), title suggestions, attribute definitions
- **Locations & reference:** regions, cities, districts, coordinate lookup, currencies, languages
- **Threads & messages:** list/filter by `advert_id`, thread details, messages, replies, mark as read
- **Account & paid features:** `users/me`, business profile, packets, paid features

OAuth 2.0:

- `client_credentials` for shared reference data when no user token is stored
- `authorization_code` + `refresh_token` for user-scoped endpoints
- Rotated refresh tokens are written to a `0600` JSON file
- Concurrent refreshes are serialized with an async lock

## Register an OLX app

1. Open the developer portal for the country you need. For Ukraine that is [https://developer.olx.ua/](https://developer.olx.ua/). Credentials work on **one** country site only.
2. Sign in with an OLX account from that country and complete partner details.
3. Add an app. Set a **Redirect URI** that uses HTTPS and is publicly reachable. OLX rejects `localhost`.
4. Wait for approval. Copy `client_id`. Generate `client_secret` and store it immediately; OLX shows it once.

Official docs:

- [Get access to the API](https://developer.olx.ua/docs/getting-access-to-api)
- [Authorization](https://developer.olx.ua/docs/authorization-in-api)
- [OpenAPI spec](https://developer.olx.ua/swagger/v2/partner_api.yaml)

There is no OLX sandbox. Use a dedicated OLX account for testing.

## Install

Python 3.11+ is required. [uv](https://docs.astral.sh/uv/) is the recommended runner.

```bash
git clone https://github.com/yadamovych/olx-mcp.git
cd olx-mcp
uv sync --extra dev
```

Run without a global install:

```bash
uv run olx-mcp --help
uvx --from /path/to/olx-mcp olx-mcp --help
```

## Environment variables

| Variable | Required | Description |
| --- | --- | --- |
| `OLX_CLIENT_ID` | yes | App client ID from the developer portal |
| `OLX_CLIENT_SECRET` | yes | App client secret |
| `OLX_REDIRECT_URI` | for `olx-mcp auth` | Must match a registered HTTPS redirect URI |
| `OLX_BASE_URL` | no | Defaults to `https://www.olx.ua`. Set another OLX Group origin to target that country |
| `OLX_TOKEN_FILE` | no | Token JSON path. Default: `~/.config/olx-mcp/tokens.json` |
| `OLX_ACCESS_TOKEN` | no | Fallback user access token if the token file is missing |
| `OLX_REFRESH_TOKEN` | no | Fallback user refresh token if the token file is missing |
| `OLX_ACCEPT_LANGUAGE` | no | `Accept-Language` value, for example `uk` or `ru` on olx.ua |
| `OLX_SCOPE` | no | Defaults to `v2 read write` |
| `OLX_MCP_TRANSPORT` | no | `stdio` (default) or `streamable-http` |
| `OLX_MCP_HOST` | no | Streamable HTTP bind host. Default `127.0.0.1` |
| `OLX_MCP_PORT` | no | Streamable HTTP bind port. Default `8000` |

Copy `.env.example` and export the values in the environment that launches the server. MCP hosts do not load your shell profile automatically; put secrets in the host `env` block.

## Authorize a user

User-scoped tools (adverts, messages, profile, packets) need the `authorization_code` flow.

```bash
export OLX_CLIENT_ID=...
export OLX_CLIENT_SECRET=...
export OLX_REDIRECT_URI=https://example.com/olx/callback

uv run olx-mcp auth
```

The helper prints the OLX consent URL:

```text
https://www.olx.ua/oauth/authorize/?client_id=...&response_type=code&state=...&scope=v2+read+write&redirect_uri=...
```

After you approve access, OLX redirects to your callback with `?code=...&state=...`. Paste the full callback URL (or just the code) back into the helper. Tokens are saved to `OLX_TOKEN_FILE` with mode `0600`.

Non-interactive use:

```bash
uv run olx-mcp auth --print-url
uv run olx-mcp auth --code 'https://example.com/olx/callback?code=...&state=...' --state '...'
```

Refresh tokens last 30 days and **rotate**. This server stores the newest refresh token after every refresh. If a refresh token expires or is lost, run `olx-mcp auth` again.

## Run the MCP server

Stdio is the default, which is what Cursor and Claude Desktop expect:

```bash
uv run olx-mcp
# equivalent:
uv run olx-mcp serve --transport stdio
```

Remote / Streamable HTTP:

```bash
uv run olx-mcp serve --transport streamable-http --host 127.0.0.1 --port 8000
```

Clients then connect to `http://127.0.0.1:8000/mcp`. Bind to localhost unless you put the process behind your own authentication; this server does not add a second auth layer on top of OLX OAuth.

## Configure Cursor

Create `.cursor/mcp.json` (project) or add the server in Cursor MCP settings:

```json
{
  "mcpServers": {
    "olx": {
      "command": "uv",
      "args": ["run", "--directory", "/absolute/path/to/olx-mcp", "olx-mcp"],
      "env": {
        "OLX_CLIENT_ID": "your-client-id",
        "OLX_CLIENT_SECRET": "your-client-secret",
        "OLX_REDIRECT_URI": "https://example.com/olx/callback",
        "OLX_TOKEN_FILE": "/absolute/path/to/olx-tokens.json"
      }
    }
  }
}
```

Use absolute paths. GUI apps often start with a minimal `PATH`; if `uv` is not found, set `command` to the output of `which uv`.

## Configure Claude Desktop

Edit `claude_desktop_config.json`:

- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`

```json
{
  "mcpServers": {
    "olx": {
      "command": "uv",
      "args": ["run", "--directory", "/absolute/path/to/olx-mcp", "olx-mcp"],
      "env": {
        "OLX_CLIENT_ID": "your-client-id",
        "OLX_CLIENT_SECRET": "your-client-secret",
        "OLX_TOKEN_FILE": "/absolute/path/to/olx-tokens.json"
      }
    }
  }
}
```

Fully quit and reopen Claude Desktop after saving.

## Other MCP clients

Any stdio MCP client can launch:

```text
command: uv
args: ["run", "--directory", "/absolute/path/to/olx-mcp", "olx-mcp"]
```

For a remote client, start Streamable HTTP and point the client at `http://host:port/mcp`.

## API assumptions

These points were checked against the official OLX.ua OpenAPI document (`https://developer.olx.ua/swagger/v2/partner_api.yaml`) and developer guides:

- Partner endpoints live under `{OLX_BASE_URL}/api/partner`. Every request sends `Authorization: Bearer …` and `Version: 2.0`.
- Token requests go to `{OLX_BASE_URL}/api/open/oauth/token`. The consent URL is `{OLX_BASE_URL}/oauth/authorize/`.
- `GET /adverts` accepts `offset`, `limit`, `external_id`, and `category_ids`. It does **not** document a `status` query parameter. The `list_adverts` tool accepts `status` and filters the returned page locally.
- Advert activate/deactivate use `POST /adverts/{advertId}/commands`. Deactivate requires `is_success`.
- An advert must be deactivated before `DELETE /adverts/{advertId}`.
- Thread tools accept a UUID (preferred) or a legacy numeric ID.
- `GET /packets` requires `category_id` and `payment_method` (`account` or `postpaid`).
- `GET` requests must not send `Content-Type: application/json`; OLX returns 400 if they do.
- Access-token lifetime comes only from `expires_in`. There is no guaranteed fixed TTL.
- OLX rate-limits at 4500 requests per IP per 5 minutes. A CloudFront 403 HTML block is rewritten into a clear error.
- Country credentials are not interchangeable. Point `OLX_BASE_URL` at the matching site and use that portal's app keys.

The OpenAPI `servers` entry is `https://www.olx.ua/api/partner`. This package treats `OLX_BASE_URL` as the site origin and appends `/api/partner`.

## Development

```bash
uv sync --extra dev
uv run ruff check
uv run pytest
```

Tests mock OLX HTTP with `respx`. They cover token refresh and rotation persistence, concurrent refresh locking, API error mapping, and core MCP tools through the SDK in-memory client.

Logs go to stderr and never include access tokens, refresh tokens, or client secrets.

## License

MIT
