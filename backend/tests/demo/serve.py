"""The real application with fake services, for the demonstration (spec 054, FR-15).

    uv run python -m tests.demo.serve <port> <origin> <world file>    (from backend/)

Its database is made here, `forge_tmp_demo_<port>`, and dropped at the end: never `forge`, nor
`forge_test`. The models, Google, data.gouv.fr, the MCP registry and the MCP servers are those of
the tests: nothing leaves this computer. The world file gives the browser the sessions of made-up
people. The end of the standard input stops it. `scripts/demo.ps1` starts it."""

import asyncio
import json
import os
import re
import sys
import tempfile
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final
from urllib.parse import parse_qsl

import httpx
import uvicorn
from alembic import command
from cryptography.fernet import Fernet
from langchain_core.messages import BaseMessage, ToolMessage

from app.agents.mission.prompts import WRITE_PROMPT
from app.core.aio import selector_loop_factory
from app.core.llm import PLATFORM_CATALOG
from app.registry.sync import run_if_due
from app.services.storage import OriginalStore
from app.tool_servers.oauth import LoginClient
from tests import conftest
from tests.agents.missions import called
from tests.factories import World
from tests.fakes.clock import FakeClock
from tests.fakes.google import FakeGoogle
from tests.fakes.mcp_server import FakeMcpServer
from tests.fakes.models import FakeModels, Reply
from tests.fakes.oauth_provider import FakePublisher
from tests.fakes.registry import FakeRegistry, entry
from tests.fakes.resolver import FakeResolver
from tests.missions.campaign import free_reply, free_usage
from tests.run_parts import _create, _drop, _environment

HOST: Final = "tools.example.com"
NOTION: Final = "mcp.notion.com"  # its address; a fake server answers
LINEAR: Final = "mcp.linear.app"
FIRST: Final = "Qu'est-ce que j'ai vendu cette semaine ?"
SEARCH: Final = {
    "name": "search",
    "description": "Cherche dans les pages.",
    "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}},
    "annotations": {"readOnlyHint": True},
}
RENT: Final = "Page « Bail du bureau » : le loyer est de 900 euros."
QUESTIONS: Final = {
    1: ("Où notez-vous vos ventes ?", ["Dans un cahier", "Dans un tableau Excel"]),
    2: ("Montrez-moi une page de votre cahier.", []),
}

WRITING_SECONDS = 6


class NowClock(FakeClock):
    def now(self) -> datetime:
        return datetime.now(UTC)


def reply(messages: list[BaseMessage]) -> Reply:
    """What the fake model says: it recognises the prompts of the three journeys. The totals are
    those that Forge calculated, never written here."""
    last = messages[-1].text
    if isinstance(messages[-1], ToolMessage) and messages[-1].name == "ext_search":
        return "Votre loyer est de **900 euros**, d'après la page « Bail du bureau »."
    if "dans mon Notion" in last:
        return called("ext_search", query="loyer")
    if "ProposeAssistant, once" in last:
        if (asked := last.count("<asked>")) in QUESTIONS:
            question, choices = QUESTIONS[asked]
            photo = {} if choices else {"gives": "photo"}
            return called("AskOne", question=question, choices=choices, **photo)
        return called(
            "ProposeAssistant",
            name="Mes ventes",
            description="Il additionne vos ventes de la semaine et montre les lignes comptées.",
            instructions="Additionne les ventes payées de la période. Laisse les annulées.",
            source="file",
            suggested_questions=[FIRST, "Qui ne m'a pas encore payé ?"],
        )
    if messages[0].text == WRITE_PROMPT:  # of a Mission, whose sources are passages here
        time.sleep(WRITING_SECONDS)  # long enough to leave its page, and to come back
        return free_reply(messages)
    if "RecordTable" in messages[0].text:
        rows = [["Awa", "12500", "Payé"], ["Koffi", "7500", "Payé"], ["Moussa", "4000", "Annulé"]]
        return called("RecordTable", columns=["Client", "Montant", "Etat"], rows=rows, doubtful=[])
    if "call to Recipe" in last:
        return _recipe(last)
    if "<calculations>" in last:
        shown = last[last.find("<calculations>") : last.find("</calculations>")]
        cells = re.findall(r"\|\s*(\d[\d \u202f\xa0]*(?:FCFA)?)\s*\|", shown)
        return f"Le total est de **{cells[-1].strip() if cells else '?'}** [C1]."
    return free_reply(messages)


def _recipe(prompt: str) -> Reply:
    group = {"op": "group", "by": []}
    if "places" in prompt.rpartition("<question>")[2].lower():
        total = {"measure": "sum", "column": "Places", "name": "Total"}
        operation = group | {"table": "T1", "measures": [total]}
        return called("Recipe", title="Total des places", operations=[operation])
    # The columns of the example of Forge are not those of the notebook.
    state = next((one for one in ("Statut", "Etat") if one in prompt), "etat")
    amount = next((one for one in ("Montant (FCFA)", "Montant") if one in prompt), "montant")
    paid = {"column": state, "test": "equal", "values": ["Payé"]}
    week = (datetime.now() - timedelta(days=6)).date().isoformat()
    recent = {"column": "Date", "test": "at_least", "values": [week]}
    return called(
        "Recipe",
        title="Ventes payées de la semaine",
        operations=[
            {"op": "filter", "table": "T1", "conditions": [paid, recent]},
            group
            | {
                "table": "R1",
                "measures": [{"measure": "sum", "column": amount, "name": "Total"}],
            },
        ],
    )


def registry() -> FakeRegistry:
    return FakeRegistry(
        [
            entry("com.example/tickets", f"https://{HOST}/mcp", title="Tickets"),
            entry("com.example/orders", f"https://{HOST}/orders", title="Commandes"),
            entry("org.weather/forecast", "https://weather.example.com/mcp", title="Météo"),
            entry("io.maps/places", "https://maps.example.com/mcp", title="Lieux"),
            entry("com.local/files", None),
        ],
        page_size=100,
    )


async def _copies(clock: FakeClock, fake: FakeRegistry) -> None:
    """What the worker does: the copy of the registry, when an administrator asks."""
    engine = conftest.create_test_worker_engine()
    client = fake.client(resolver=FakeResolver({"registry.modelcontextprotocol.io": ["8.8.8.8"]}))
    try:
        while True:
            await run_if_due(engine, client, clock)
            await asyncio.sleep(1)
    finally:
        await engine.dispose()


class Publisher(FakePublisher):
    """The page where a person agrees is that of the journey: its code says what was asked."""

    def _token(self, form: dict[str, str]) -> httpx.Response:
        if "code" in form:
            self.codes[form["code"]] = dict(parse_qsl(form["code"]))
        return super()._token(form)


class Server(uvicorn.Server):
    async def startup(self, sockets: Any = None) -> None:
        """The service of the MCP servers is made when the application starts."""
        await super().startup(sockets)
        service = self.config.app.state.tool_servers  # type: ignore[union-attr]
        service.resolver = FakeResolver(
            {HOST: ["8.8.8.8"], NOTION: ["8.8.4.4"], LINEAR: ["8.8.4.4"]}
        )
        shared = FakeMcpServer(
            resources=[["Tickets ouverts"]],
            pages=[[SEARCH]],
            tool_result={"content": [{"type": "text", "text": RENT}]},
        )
        linear = Publisher(url=f"https://{LINEAR}/mcp/readonly", login_host=LINEAR)

        async def answer(request: httpx.Request) -> httpx.Response:
            return await (linear if request.headers["Host"] == LINEAR else shared).handle(request)

        def transport() -> httpx.MockTransport:
            return httpx.MockTransport(answer)

        service.transport_factory = transport
        service.connections.client = LoginClient(service.resolver, transport)


async def _serve(server: Server, clock: FakeClock) -> None:
    def stop() -> None:
        sys.stdin.read()
        server.should_exit = True

    threading.Thread(target=stop, daemon=True).start()
    copies = asyncio.create_task(_copies(clock, registry()))
    try:
        await server.serve()
    finally:
        copies.cancel()
        await asyncio.gather(copies, return_exceptions=True)


def _application(world: World, clock: FakeClock, origin: str) -> Any:
    return conftest.create_test_app(
        clock,
        world.fake_google,
        models=FakeModels(default=reply, usage=free_usage),
        catalog=PLATFORM_CATALOG,
        store=world.store,
        embedder=world.embedder,
        forge_home=True,
        missions_enabled=True,
        cookie_secure=False,
        app_base_url=origin,
        cors_origins=[origin],
        mcp_discovery_enabled=False,  # it is asked live: nothing leaves this computer
        mcp_allowed_hosts=[HOST, NOTION, LINEAR],
        drive_token_encryption_key=Fernet.generate_key().decode(),
    )


def main(port: int, origin: str, world_file: Path) -> None:
    clock = NowClock(datetime.now(UTC))
    with tempfile.TemporaryDirectory(prefix="forge-demo-", ignore_cleanup_errors=True) as name:
        folder = Path(name)
        store = OriginalStore(folder / "originals", folder / "staging")
        command.upgrade(conftest.alembic_config(), "head")
        with conftest.connect_test_database("TEST_DATABASE_URL") as conn:
            world = World(clock, FakeGoogle(clock), conn, store=store).populate()
            world.populate_knowledge_bases()
            conn.commit()
            lease = ["Le préavis est de trois mois"]
            world.indexed_document(world.contrats, lease, name="Bail.pdf")
            conn.commit()
            app = _application(world, clock, origin)
            sessions = {"admin": world.alice.session_token, "member": world.carole.session_token}
            told = {"organization": str(world.acme), "sessions": sessions}
            world_file.write_text(json.dumps(told), encoding="utf-8")
            config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
            with asyncio.Runner(loop_factory=selector_loop_factory) as runner:
                runner.run(_serve(Server(config), clock))


if __name__ == "__main__":
    database = f"forge_tmp_demo_{int(sys.argv[1])}"  # two demonstrations may run together
    _create(database)
    os.environ.update(_environment(database))
    try:
        main(int(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))
    finally:
        _drop(database)
