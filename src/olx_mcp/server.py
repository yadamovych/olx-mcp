"""MCP server exposing OLX Partner API v2 tools."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from olx_mcp.client import OlxClient
from olx_mcp.errors import OlxApiError, OlxAuthError, OlxConfigError, OlxError
from olx_mcp.models import AdvertWrite

logger = logging.getLogger(__name__)

READ = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=True,
)
WRITE = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=False,
    open_world_hint=True,
)
IDEMPOTENT_WRITE = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=True,
)
DESTRUCTIVE = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=True,
    idempotent_hint=True,
    open_world_hint=True,
)

INSTRUCTIONS = """
This server manages the authenticated OLX account through the Partner API v2.
Use category, attribute, and location tools before creating or updating an advert.
Adverts must be deactivated before they can be deleted.
Prefer thread UUIDs over numeric thread IDs.
User-scoped tools require `olx-mcp auth`. Reference data can use client credentials.
""".strip()


@dataclass
class AppContext:
    client: OlxClient
    owns_client: bool = True


def create_server(client: OlxClient | None = None) -> MCPServer:
    """Build the MCP server. Pass `client` in tests to inject a mock transport."""

    owns_client = client is None

    @asynccontextmanager
    async def lifespan(_server: MCPServer) -> AsyncIterator[AppContext]:
        resolved = client or OlxClient.from_env()
        try:
            yield AppContext(client=resolved, owns_client=owns_client)
        finally:
            if owns_client:
                await resolved.aclose()

    mcp = MCPServer(
        "olx-mcp",
        title="OLX Partner API",
        instructions=INSTRUCTIONS,
        lifespan=lifespan,
    )
    _register_tools(mcp)
    return mcp


def _client(ctx: Context[AppContext]) -> OlxClient:
    return ctx.request_context.lifespan_context.client


async def _run(coro: Any) -> Any:
    try:
        result = await coro
    except OlxApiError as exc:
        raise ToolError(exc.for_llm()) from exc
    except (OlxAuthError, OlxConfigError, OlxError) as exc:
        raise ToolError(str(exc)) from exc
    # MCP structured output expects an object; wrap bare OLX arrays.
    if isinstance(result, list):
        return {"data": result}
    return result


def _register_tools(mcp: MCPServer) -> None:
    @mcp.tool(title="List adverts", annotations=READ)
    async def list_adverts(
        ctx: Context[AppContext],
        status: Annotated[
            str | None,
            Field(
                description=(
                    "Optional advert status filter applied locally after listing. "
                    "OLX GET /adverts does not accept a status query parameter. "
                    "Known statuses include new, active, limited, removed_by_user, outdated."
                )
            ),
        ] = None,
        category_id: Annotated[
            int | None,
            Field(description="Filter by a single category ID. Sent as category_ids."),
        ] = None,
        category_ids: Annotated[
            str | None,
            Field(description="Comma-separated category IDs, matching the OLX query parameter."),
        ] = None,
        external_id: Annotated[str | None, Field(description="Filter by external_id.")] = None,
        limit: Annotated[int | None, Field(ge=1, description="Page size.")] = None,
        offset: Annotated[int | None, Field(ge=0, description="Page offset.")] = None,
    ) -> Any:
        """List the authenticated user's adverts.

        Optional filters: category, limit, and offset.
        """

        ids = category_ids
        if category_id is not None and not ids:
            ids = str(category_id)
        result = await _run(
            _client(ctx).list_adverts(
                offset=offset,
                limit=limit,
                category_ids=ids,
                external_id=external_id,
            )
        )
        if not status:
            return result
        adverts = result.get("data", result) if isinstance(result, dict) else result
        if not isinstance(adverts, list):
            return result
        filtered = [
            item for item in adverts if isinstance(item, dict) and item.get("status") == status
        ]
        return {
            "data": filtered,
            "status_filter": status,
            "note": (
                "OLX Partner API GET /adverts has no status query parameter; "
                "this filter was applied to the returned page only."
            ),
        }

    @mcp.tool(title="Get advert", annotations=READ)
    async def get_advert(
        ctx: Context[AppContext],
        advert_id: Annotated[int, Field(description="OLX advert ID.")],
    ) -> Any:
        """Get full details for one advert owned by the authenticated user."""

        return await _run(_client(ctx).get_advert(advert_id))

    @mcp.tool(title="Get advert statistics", annotations=READ)
    async def get_advert_statistics(
        ctx: Context[AppContext],
        advert_id: Annotated[int, Field(description="OLX advert ID.")],
    ) -> Any:
        """Get views, phone views, and observers for an advert."""

        return await _run(_client(ctx).get_advert_statistics(advert_id))

    @mcp.tool(title="Create advert", annotations=WRITE)
    async def create_advert(ctx: Context[AppContext], advert: AdvertWrite) -> Any:
        """Create an advert for the authenticated user. Fetch category attributes first."""

        return await _run(_client(ctx).create_advert(advert.to_payload()))

    @mcp.tool(title="Update advert", annotations=IDEMPOTENT_WRITE)
    async def update_advert(
        ctx: Context[AppContext],
        advert_id: Annotated[int, Field(description="OLX advert ID.")],
        advert: AdvertWrite,
    ) -> Any:
        """Replace an advert.

        OLX PUT requires the full advert body, including required attributes.
        """

        return await _run(_client(ctx).update_advert(advert_id, advert.to_payload()))

    @mcp.tool(title="Activate advert", annotations=IDEMPOTENT_WRITE)
    async def activate_advert(
        ctx: Context[AppContext],
        advert_id: Annotated[int, Field(description="OLX advert ID.")],
    ) -> Any:
        """Activate an inactive advert via POST /adverts/{id}/commands with command=activate."""

        return await _run(_client(ctx).advert_command(advert_id, "activate"))

    @mcp.tool(title="Deactivate advert", annotations=DESTRUCTIVE)
    async def deactivate_advert(
        ctx: Context[AppContext],
        advert_id: Annotated[int, Field(description="OLX advert ID.")],
        is_success: Annotated[
            bool,
            Field(
                description=(
                    "Required by OLX for deactivate. "
                    "True if the item was sold or the transaction succeeded."
                )
            ),
        ],
    ) -> Any:
        """Deactivate an active advert. `is_success` is required by the OLX API."""

        return await _run(
            _client(ctx).advert_command(advert_id, "deactivate", is_success=is_success)
        )

    @mcp.tool(title="Delete advert", annotations=DESTRUCTIVE)
    async def delete_advert(
        ctx: Context[AppContext],
        advert_id: Annotated[int, Field(description="OLX advert ID.")],
    ) -> Any:
        """Permanently delete an advert. The advert must not be active; deactivate it first."""

        return await _run(_client(ctx).delete_advert(advert_id))

    @mcp.tool(title="List categories", annotations=READ)
    async def list_categories(
        ctx: Context[AppContext],
        parent_id: Annotated[
            int | None,
            Field(description=("Parent category ID. Pass a parent to list children.")),
        ] = None,
    ) -> Any:
        """List OLX categories, optionally filtered by parent_id."""

        return await _run(_client(ctx).list_categories(parent_id))

    @mcp.tool(title="Get category", annotations=READ)
    async def get_category(
        ctx: Context[AppContext],
        category_id: Annotated[int, Field(description="Category ID.")],
    ) -> Any:
        """Get category details, including is_leaf and photos_limit."""

        return await _run(_client(ctx).get_category(category_id))

    @mcp.tool(title="Suggest categories", annotations=READ)
    async def suggest_categories(
        ctx: Context[AppContext],
        title: Annotated[
            str, Field(min_length=3, description="Advert title, at least 3 characters.")
        ],
    ) -> Any:
        """Suggest leaf categories for an advert title."""

        return await _run(_client(ctx).suggest_categories(title))

    @mcp.tool(title="Get category attributes", annotations=READ)
    async def get_category_attributes(
        ctx: Context[AppContext],
        category_id: Annotated[int, Field(description="Leaf category ID.")],
    ) -> Any:
        """Get category attributes, including required fields and allowed values."""

        return await _run(_client(ctx).get_category_attributes(category_id))

    @mcp.tool(title="List regions", annotations=READ)
    async def list_regions(ctx: Context[AppContext]) -> Any:
        """List country regions."""

        return await _run(_client(ctx).list_regions())

    @mcp.tool(title="List cities", annotations=READ)
    async def list_cities(
        ctx: Context[AppContext],
        offset: Annotated[int | None, Field(ge=0)] = None,
        limit: Annotated[
            int | None, Field(ge=1, description="Default OLX page size is 1000.")
        ] = None,
    ) -> Any:
        """List cities. Page through results with offset and limit."""

        return await _run(_client(ctx).list_cities(offset=offset, limit=limit))

    @mcp.tool(title="List districts", annotations=READ)
    async def list_districts(
        ctx: Context[AppContext],
        city_id: Annotated[
            int | None,
            Field(
                description="If set, list districts for this city. Otherwise list all districts."
            ),
        ] = None,
    ) -> Any:
        """List districts, optionally scoped to a city.

        district_id is required when a city has districts.
        """

        if city_id is None:
            return await _run(_client(ctx).list_districts())
        return await _run(_client(ctx).list_city_districts(city_id))

    @mcp.tool(title="Lookup location", annotations=READ)
    async def lookup_location(
        ctx: Context[AppContext],
        latitude: Annotated[float, Field(description="Latitude.")],
        longitude: Annotated[float, Field(description="Longitude.")],
    ) -> Any:
        """Look up OLX city/district matches for coordinates."""

        return await _run(_client(ctx).lookup_location(latitude, longitude))

    @mcp.tool(title="List currencies", annotations=READ)
    async def list_currencies(ctx: Context[AppContext]) -> Any:
        """List currencies available on the configured OLX site."""

        return await _run(_client(ctx).list_currencies())

    @mcp.tool(title="List languages", annotations=READ)
    async def list_languages(ctx: Context[AppContext]) -> Any:
        """List languages available on the configured OLX site."""

        return await _run(_client(ctx).list_languages())

    @mcp.tool(title="List threads", annotations=READ)
    async def list_threads(
        ctx: Context[AppContext],
        advert_id: Annotated[int | None, Field(description="Optional advert ID filter.")] = None,
        interlocutor_id: Annotated[
            int | None, Field(description="Optional interlocutor user ID.")
        ] = None,
        offset: Annotated[int | None, Field(ge=0)] = None,
        limit: Annotated[int | None, Field(ge=1)] = None,
    ) -> Any:
        """List message threads for the authenticated user.

        Prefer thread UUIDs from the response.
        """

        return await _run(
            _client(ctx).list_threads(
                advert_id=advert_id,
                interlocutor_id=interlocutor_id,
                offset=offset,
                limit=limit,
            )
        )

    @mcp.tool(title="Get thread", annotations=READ)
    async def get_thread(
        ctx: Context[AppContext],
        thread_id: Annotated[
            str, Field(description="Thread UUID (preferred) or legacy numeric ID.")
        ],
    ) -> Any:
        """Get one message thread."""

        return await _run(_client(ctx).get_thread(thread_id))

    @mcp.tool(title="List thread messages", annotations=READ)
    async def list_thread_messages(
        ctx: Context[AppContext],
        thread_id: Annotated[
            str, Field(description="Thread UUID (preferred) or legacy numeric ID.")
        ],
    ) -> Any:
        """List messages in a thread."""

        return await _run(_client(ctx).list_messages(thread_id))

    @mcp.tool(title="Send thread message", annotations=WRITE)
    async def send_thread_message(
        ctx: Context[AppContext],
        thread_id: Annotated[
            str, Field(description="Thread UUID (preferred) or legacy numeric ID.")
        ],
        text: Annotated[str, Field(min_length=1, description="Reply text.")],
        attachments: Annotated[
            list[dict[str, str]] | None,
            Field(description="Optional attachments as objects with a public url field."),
        ] = None,
        phone: Annotated[
            str | None,
            Field(description="Optional phone number. Used by some categories, currently Jobs."),
        ] = None,
    ) -> Any:
        """Send a reply in an existing OLX message thread."""

        return await _run(
            _client(ctx).send_message(thread_id, text, attachments=attachments, phone=phone)
        )

    @mcp.tool(title="Mark thread as read", annotations=IDEMPOTENT_WRITE)
    async def mark_thread_read(
        ctx: Context[AppContext],
        thread_id: Annotated[
            str, Field(description="Thread UUID (preferred) or legacy numeric ID.")
        ],
    ) -> Any:
        """Mark a thread as read via POST /threads/{id}/commands with command=mark-as-read."""

        return await _run(_client(ctx).mark_thread_read(thread_id))

    @mcp.tool(title="Get current user", annotations=READ)
    async def get_current_user(ctx: Context[AppContext]) -> Any:
        """Get the authenticated OLX user profile from GET /users/me."""

        return await _run(_client(ctx).get_me())

    @mcp.tool(title="Get business user", annotations=READ)
    async def get_business_user(ctx: Context[AppContext]) -> Any:
        """Get business profile data.

        Returns a clear message if the account is not a business user.
        """

        try:
            return await _client(ctx).get_business_me()
        except OlxApiError as exc:
            if exc.status_code in {400, 403, 404}:
                raise ToolError(
                    "Business user data is not available for this account. "
                    f"OLX response: {exc.for_llm()}"
                ) from exc
            raise ToolError(exc.for_llm()) from exc
        except (OlxAuthError, OlxConfigError, OlxError) as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(title="List packets", annotations=READ)
    async def list_packets(
        ctx: Context[AppContext],
        category_id: Annotated[int, Field(description="Category ID. Required by GET /packets.")],
        payment_method: Annotated[
            Literal["account", "postpaid"],
            Field(description="Payment method required by OLX: account or postpaid."),
        ],
        packet_type: Annotated[
            Literal["base", "mega", "all"] | None,
            Field(description="Packet type. OLX defaults to base; use all to fetch both."),
        ] = None,
        with_features: Annotated[
            Literal[0, 1] | None,
            Field(description="Set to 1 to include packet features in the response."),
        ] = None,
        zone_id: Annotated[
            str | None,
            Field(
                description="Location zone ID. Required for UA categories with regional pricing."
            ),
        ] = None,
    ) -> Any:
        """List available paid packets for a category."""

        return await _run(
            _client(ctx).list_packets(
                category_id=category_id,
                payment_method=payment_method,
                packet_type=packet_type,
                with_features=with_features,
                zone_id=zone_id,
            )
        )

    @mcp.tool(title="List paid features", annotations=READ)
    async def list_paid_features(ctx: Context[AppContext]) -> Any:
        """List paid features available for purchase on the configured OLX site."""

        return await _run(_client(ctx).list_paid_features())

    @mcp.tool(title="Get advert paid features", annotations=READ)
    async def get_advert_paid_features(
        ctx: Context[AppContext],
        advert_id: Annotated[int, Field(description="OLX advert ID.")],
    ) -> Any:
        """List paid features currently active on an advert."""

        return await _run(_client(ctx).get_advert_paid_features(advert_id))


mcp = create_server()
