"""The Drive intersection under the hybrid search (spec 007, T013; plan P10 amended, « Indépendance
du classement », points 5 and 6; FR-12 to FR-14; AC-6, AC-13, AC-14, AC-15; decision 6).

Before the final ranking, the Drive files among the 50 first of EITHER ranking (the candidates)
are checked live with the reader's own token (bounds of spec 006: 20 files, 3 s); the final
fusion is then computed on the uploaded documents and the confirmed files only. So a Drive file
the reader may not open never moves anybody's rank, whether it lies in the page or beyond it, and
the first passages do not depend on the limit asked: comparing them reveals nothing (FR-14).

The world (`drive_world`): « Contrats partagés » of Carole is mounted on « Contrats »; a file of
`nobody_file` passes the filter of the SQL for everybody (shared with an empty group) and Google
says no to Eve. Vectors are forced (`near(rank)`: the rank-th nearest to the question).
"""

import uuid
from collections.abc import Sequence
from typing import Any

import httpx
import pytest

from app.agents.rag.citations import short_id
from app.db.context import request_transaction
from app.ingestion.drive_mirror import copied_shares
from app.services import search
from tests.api.test_drive_intersection import (
    _shape,
    checks_of,
    index_drive,
    nobody_file,
    rag,
    received,
)
from tests.api.test_rag_agent import CLAUDE
from tests.conftest import create_test_engine
from tests.factories import Mount, SeededFile, World
from tests.fakes.drive import DriveItem, FakeDrive
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.models import FakeModels
from tests.services.test_search import unit

SEARCH = "/api/knowledge-bases/search"
MODEL = "fake-embedder@1"


def near(rank: int) -> list[float]:
    """The vector of the `rank`-th nearest passage to the question (`near(0)`: the question)."""
    return unit((0, 1.0), (1, rank / 100))


def direct(world: World, question: str, limit: int = 20, **settings: Any) -> httpx.Response:
    client = world.client_as(world.eve, world.acme, settings=settings or None)
    body = {"query": question, "knowledge_base_ids": [str(world.contrats.id)], "limit": limit}
    response = client.post(SEARCH, json=body)
    assert response.status_code == 200, response.text
    return response


def hits(response: httpx.Response) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = response.json()["hits"]
    return found


def texts(response: httpx.Response) -> list[str]:
    return [hit["text"] for hit in hits(response)]


def seed_drive(world: World, mount: Mount, item: DriveItem, blocks: Sequence[str]) -> uuid.UUID:
    """`item` indexed in « Contrats » with `blocks`, its rights copied as the worker copies them."""
    assert world.fake_drive is not None
    (seeded,) = world.seed_drive_documents(
        mount, SeededFile(item.name, blocks=tuple(blocks), file=item)
    )
    permissions = [p.resource() for p in world.fake_drive.effective_permissions(item.id)]
    shares = copied_shares(permissions)
    world.worker_execute(
        world.acme,
        "UPDATE drive_items SET acl_emails = %s, acl_uncertain = %s WHERE id = %s",
        list(shares.emails),
        shares.uncertain,
        seeded.item_id,
    )
    world.execute(
        world.acme, "UPDATE drive_mounts SET sync_requested_at = NULL, reconcile_generation = 1"
    )
    assert seeded.document_id is not None
    return seeded.document_id


# --- A world where one unreadable file beyond the 8 first would swap P and Q -----------------

TERMS = [f"zq{i}" for i in range(1, 10)]
LIMIT_QUESTION = " ".join(TERMS) + " ?"
PAD = "neutre"


def words(count: int, label: str) -> str:
    """`count` terms of the question, padded to the same length for every passage."""
    return " ".join([*TERMS[:count], *[PAD] * (12 - count), label])


P = words(9, "P")  # 1st by the words; 10th by the sense (11th with X)
Q = words(1, "Q")  # 9th by the words; 2nd by the sense
WORDS_ONLY = [words(10 - j, f"W{j}") for j in range(2, 9)]  # 2nd to 8th by the words, far
X_TEXT = "Note interne de direction."


class LimitWorld:
    """S1, Q, S3 to S9 nearest by the sense, then X (Drive, refused to Eve: 10th), then P, then 50
    fillers; W2 to W8 beyond the 50 first by the sense. With X, Q comes before P (1/62 + 1/69 >
    1/71 + 1/61); without X, P comes before Q (1/70 + 1/61); X itself is 19th in the fusion,
    beyond a page of 8: only a check of the candidates, not of the page, leaves it out of
    Eve's results at every limit."""

    def __init__(self, world: World, fake_drive: FakeDrive) -> None:
        self.world, self.fake_drive = world, fake_drive
        world.connect_drive(world.eve)
        self.mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
        ranked = {
            "S1": 1, Q: 2, **{f"S{i}": i for i in range(3, 10)}, P: 11,
            **{f"F{i}": i for i in range(12, 62)},
            **{text: 61 + j for j, text in enumerate(WORDS_ONLY, start=1)},
        }  # fmt: skip
        self.texts = [text if " " in text else f"Remplissage {text}." for text in ranked]
        overrides = {LIMIT_QUESTION: near(0), X_TEXT: near(10)}
        overrides |= {
            (text if " " in text else f"Remplissage {text}."): near(rank)
            for text, rank in ranked.items()
        }
        world.embedder = FakeEmbedder(overrides=overrides)
        world.indexed_document(world.contrats, self.texts, name="Lot.pdf")

    def add_unreadable(self, passages: int = 1) -> DriveItem:
        item = nobody_file(self.world, self.fake_drive, "Direction.pdf")
        seed_drive(self.world, self.mount, item, [X_TEXT] * passages)
        return item


async def admitted_order(world: World) -> list[str]:
    """The search of Eve with every Drive file that passes the filter of the SQL admitted (no live
    check): the order the unreadable file would give."""
    engine = create_test_engine()
    try:
        async with request_transaction(engine) as db:
            await db.set_user(world.eve.id, world.eve.email)
            await db.set_organization(world.acme)
            found = await search.search(
                db,
                world.eve.id,
                [world.contrats.id],
                near(0),
                MODEL,
                8,
                query_text=LIMIT_QUESTION,
                drive=search.DriveReader(world.eve.email),
            )
    finally:
        await engine.dispose()
    return [p.text for p in found]


def before(order: Sequence[str], first: str, second: str) -> bool:
    return order.index(first) < order.index(second)


@pytest.mark.parametrize("case", ["recherche_8_20", "rag_et_recherche"])
async def test_result_does_not_depend_on_the_limit(
    drive_world: World, fake_drive: FakeDrive, case: str
) -> None:
    """AC-15, FR-13, FR-14: the passage of a Drive file Eve may not open is beyond the 8 first;
    the direct search at limit 8 and at limit 20, then the agent (k = 8) and the direct search,
    give the same 8 first passages, in the same order, with the same scores."""
    world = drive_world
    limits = LimitWorld(world, fake_drive)
    unreadable = limits.add_unreadable()
    assert before(await admitted_order(world), Q, P)  # with the file admitted: Q, then P
    fake_drive.clear_requests()

    wide = direct(world, LIMIT_QUESTION, 20)
    first = [(hit["text"], hit["score"]) for hit in hits(wide)[:8]]
    assert before(texts(wide), P, Q)
    assert X_TEXT not in texts(wide)
    assert (world.eve.email, unreadable.id) in checks_of(fake_drive)
    if case == "recherche_8_20":
        narrow = direct(world, LIMIT_QUESTION, 8)
        assert [(hit["text"], hit["score"]) for hit in hits(narrow)] == first
    else:
        models = FakeModels(by_model={CLAUDE: ["[NOT_FOUND]"]})
        client = world.client_as(world.eve, world.acme, models=models)
        response = rag(client, LIMIT_QUESTION, kb_id=world.contrats.id)
        assert response.status_code == 200, response.text
        given = received(models)
        order = sorted((given.index(text), text) for text, _ in first if text in given)
        assert [text for _, text in order] == [text for text, _ in first]
        assert X_TEXT not in given


async def test_ranking_ignores_unreadable_drive_file_beyond_the_page(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """AC-13 (Drive side), FR-13: 1 000 passages of a Drive file that passes the filter of the SQL
    but that Google refuses to Eve, all beyond the page; at limit 8 and at limit 20, Eve's results
    (order, scores, number, everything she sees) are those of the world without this file."""
    world = drive_world
    limits = LimitWorld(world, fake_drive)
    baseline = {limit: direct(world, LIMIT_QUESTION, limit).json() for limit in (8, 20)}
    unreadable = limits.add_unreadable(1000)
    fake_drive.clear_requests()

    after = {limit: direct(world, LIMIT_QUESTION, limit).json() for limit in (8, 20)}

    assert after == baseline
    assert len(after[8]["hits"]) == 8 and len(after[20]["hits"]) == 20
    # A candidate, checked once: its « no » is cached for the second question.
    assert checks_of(fake_drive) == [(world.eve.email, unreadable.id)]


# --- AC-15: one Drive document more, refused or not checked: nothing changes -----------------

ZORGLUB = "Quel est le montant ZORGLUB ?"


@pytest.mark.parametrize("path", ["recherche", "rag"])
def test_excluded_drive_passage_leaves_results_identical(
    drive_world: World, fake_drive: FakeDrive, path: str
) -> None:
    """AC-15, FR-13, FR-14: the same base, before and after two Drive documents Eve may not open
    are added, both passing the filter of the SQL: one whose passage is 1st by the words (checked,
    refused), one nearest by the sense (not checked: the bound of checks is 1 here). What Eve
    receives is identical: passages and their order, scores of the direct search, steps and
    their numbers, notices, answer, citations."""
    world = drive_world
    world.connect_drive(world.eve)
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    uploaded = [f"Clause {i} du contrat cadre, montant prévu." for i in range(1, 7)]
    words_first, nearest = "ZORGLUB.", "Rapport de direction."
    world.embedder = FakeEmbedder(
        overrides={ZORGLUB: near(0), words_first: near(40), nearest: near(1)}
        | {text: near(i + 1) for i, text in enumerate(uploaded, start=1)}
    )
    document = world.indexed_document(world.contrats, uploaded, name="Cadre.pdf")
    reply = f"Le montant [{short_id(document.chunks[0])}]."
    bound = {"drive_max_checks_per_question": 1}

    def seen() -> Any:
        if path == "recherche":
            return direct(world, ZORGLUB, 8, **bound).json()
        models = FakeModels(by_model={CLAUDE: [reply]})
        client = world.client_as(world.eve, world.acme, models=models, settings=bound)
        response = rag(client, ZORGLUB, mode="stream", kb_id=world.contrats.id)
        assert response.status_code == 200, response.text
        return _shape(response, {}), received(models)

    first = seen()
    refused = nobody_file(world, fake_drive, "Note.pdf")
    seed_drive(world, mount, refused, [words_first])
    unchecked = nobody_file(world, fake_drive, "Rapport.pdf")
    seed_drive(world, mount, unchecked, [nearest])
    fake_drive.clear_requests()
    second = seen()

    assert second == first
    assert [file for _, file in checks_of(fake_drive)] == [refused.id]
    assert words_first not in repr(second) and nearest not in repr(second)


# --- AC-14, AC-6: the filter of the SQL, each reader's token, the bounds ----------------------


@pytest.mark.parametrize("path", ["recherche", "rag"])
def test_prefiltered_drive_file_is_never_checked(
    drive_world: World, fake_drive: FakeDrive, path: str
) -> None:
    """AC-14, FR-11: « Avenant confidentiel » (Carole only) holds « AVN-SECRET-9 », far by the
    sense; Eve asks for it: none of its passages comes out, and Google is asked nothing about it
    (left out by the filter of the SQL, before any ranking)."""
    world = drive_world
    world.connect_drive(world.eve)
    d = world.drive
    secret = "Avenant AVN-SECRET-9 : montant révisé."
    index_drive(
        world,
        [(d.framework_contract, "Contrat-cadre, montant initial."), (d.amendment, secret)],
        others={"AVN-SECRET-9": 0},
    )
    fake_drive.clear_requests()

    if path == "recherche":
        response = direct(world, "AVN-SECRET-9")
        assert secret not in texts(response)
    else:
        models = FakeModels(by_model={CLAUDE: ["[NOT_FOUND]"]})
        client = world.client_as(world.eve, world.acme, models=models)
        response = rag(client, "AVN-SECRET-9", kb_id=world.contrats.id)
        assert response.status_code == 200, response.text
        assert secret not in received(models)
    assert d.amendment.id not in {file for _, file in checks_of(fake_drive)}
    assert secret not in response.text and d.amendment.name not in response.text


def test_live_check_with_each_readers_token(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-14, FR-12: « Procédure badges » (shared with the legal group, Eve in it) holds the
    reference asked; Eve then Bob (Reader added, not in the group) search it: each check is made
    with the token of the person who reads; yes for Eve, no for Bob, who gets no trace of it."""
    world = drive_world
    world.add_kb_member(world.contrats, world.bob, "reader")
    for person in (world.eve, world.bob):
        world.connect_drive(person)
    badges = world.drive.badges
    passage = "Procédure BDG-REF-42 : remise des badges."
    index_drive(world, [(badges, passage)], others={"BDG-REF-42": 0})
    fake_drive.clear_requests()

    eve = direct(world, "BDG-REF-42")
    bob_client = world.client_as(world.bob, world.acme)
    bob = bob_client.post(
        SEARCH, json={"query": "BDG-REF-42", "knowledge_base_ids": [str(world.contrats.id)]}
    )

    assert passage in texts(eve)
    assert bob.status_code == 200, bob.text
    assert passage not in bob.text and badges.name not in bob.text
    assert bob.json()["drive_notice"] is None
    assert checks_of(fake_drive) == [(world.eve.email, badges.id), (world.bob.email, badges.id)]


def test_bounds_apply_to_fusion_candidates(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-14, FR-12, bounds of spec 006: 25 Drive candidates; at most 20 are asked to Google, in
    the order of the fusion; the 5 others are left out by default, even those Eve may open, and
    nothing tells her (no notice)."""
    world = drive_world
    world.connect_drive(world.eve)
    items = [nobody_file(world, fake_drive, f"{i:02}.pdf") for i in range(25)]
    for item in items[20:]:
        fake_drive.share(item.id, user=world.eve.email)
    uploaded = "Montant ZORGLUB déposé"
    index_drive(
        world, [(item, f"Montant ZORGLUB {item.name}") for item in items], others={uploaded: 90}
    )
    world.indexed_document(world.contrats, [uploaded], name="déposé.pdf")
    fake_drive.clear_requests()

    response = direct(world, ZORGLUB)

    assert sorted(file for _, file in checks_of(fake_drive)) == sorted(i.id for i in items[:20])
    assert texts(response) == [uploaded]
    assert response.json()["drive_notice"] is None


def test_unshared_drive_name_finds_nothing(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-6, FR-5, FR-13: a Drive document whose NAME holds « AVN-SECRET-9 » (its text does not),
    not shared with Eve but passing the filter of the SQL: its name makes it a candidate, Google
    refuses it, and the search by Eve gives none of its passages."""
    world = drive_world
    world.connect_drive(world.eve)
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    item = nobody_file(world, fake_drive, "Avenant AVN-SECRET-9.pdf")
    body = "Révision des conditions tarifaires."
    world.embedder = FakeEmbedder(overrides={"AVN-SECRET-9": near(0), body: near(30)})
    world.indexed_document(world.contrats, ["Contrat-cadre en vigueur."], name="Cadre.pdf")
    seed_drive(world, mount, item, [body])
    fake_drive.clear_requests()

    response = direct(world, "AVN-SECRET-9")

    assert body not in texts(response)
    assert texts(response) == ["Contrat-cadre en vigueur."]
    assert checks_of(fake_drive) == [(world.eve.email, item.id)]
    assert "AVN-SECRET-9" not in response.text
