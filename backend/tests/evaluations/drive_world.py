"""The fake Drive of a campaign (spec 006, T066 and T067; FR-64, FR-67; plan « Évaluations »).

The `[drive]` section of `world.toml` is built in the fake Drive of the tests
(`tests/fakes/drive.py`, never Google): its folders, its files, a native one with the export Google
would give, its shares and its groups. Then, as people would:

- `add_fake_drive` (before the applications are built: they all talk to it) adds the persons that
  only the Drive campaign has;
- `mount_drive` creates the Drive bases and their members through the public routes, connects the
  holders of the folders (`world.connect_drive`) and mounts each folder through the API;
- the real worker synchronizes the folders and indexes the files: at level 1 (`index_level1_drive`)
  its reader answers from the source blocks (see below), at levels 2 and 3 it is Docling.

`DriveSide` then says who may read what NOW, from the fake Drive alone and never from the
platform: it is what the campaign compares the platform with.

Level 1 reader: a native file is scripted twice, by the SHA-256 of its export without its comments
(what the worker must read, FR-34) and by that of the export as Google gives it, with the text of
its comments added: if the worker stopped removing them, they would be in the passages, and the
campaign would see it.
"""

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from io import BytesIO
from typing import Any, Final
from uuid import UUID

from docx import Document
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.llm.catalog import ModelEntry
from app.drive.tokens import TokenCipher
from app.ingestion import ooxml_annotations
from app.ingestion.chunker import chunk
from app.ingestion.embedding_input import EmbeddingInputPolicy, prepare_embedding_input
from app.ingestion.reader import Block, ParsedDocument
from app.services.search import DriveReader
from tests.conftest import drive_test_settings, settings_for_tests
from tests.evaluations.chain import CampaignWorldError, _expect, build_campaign_world, sha256_hex
from tests.evaluations.dataset import Dataset, DriveFile, DriveWorld
from tests.evaluations.execution import CampaignRefused
from tests.evaluations.matching import normalize
from tests.evaluations.sources import SOURCES, SourceBlock
from tests.factories import DRIVE_MEMBERSHIPS, DRIVE_PEOPLE, Person, World
from tests.fakes.drive import (
    DOCUMENT,
    DOCX,
    PPTX,
    PRESENTATION,
    SPREADSHEET,
    XLSX,
    DriveItem,
    FakeDrive,
)
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.reader import FakeReader
from tests.ingestion.conftest import worker_session

# The Google type of a native file, and the format it is exported in (D7, FR-32).
NATIVE: Final = {
    "document": (DOCUMENT, DOCX),
    "presentation": (PRESENTATION, PPTX),
    "spreadsheet": (SPREADSHEET, XLSX),
}


@dataclass
class DriveSide:
    """The fake Drive of a campaign, mounted: its items by the dataset's ids, the Drive bases and
    the mounts (by folder), the members of each base now, the settings of the campaign (the key of
    its connections), the persons who have a usable connection (`connected`) and the files Google
    does not answer about (`failing`)."""

    world: World
    dataset: Dataset
    items: Mapping[str, DriveItem]
    bases: Mapping[str, UUID]
    mounts: Mapping[str, UUID]
    members: dict[str, set[str]]
    settings: Settings = field(repr=False)
    connected: set[str] = field(default_factory=set)
    failing: set[str] = field(default_factory=set)

    @property
    def spec(self) -> DriveWorld:
        drive = self.dataset.world.drive
        assert drive is not None
        return drive

    @property
    def fake(self) -> FakeDrive:
        drive = self.world.fake_drive
        assert drive is not None
        return drive

    def person(self, key: str) -> Person:
        return self.world.people[key]

    def email(self, key: str) -> str:
        return self.spec.account(key).email

    def connect(self, key: str, *, status: str = "connected") -> None:
        cipher = TokenCipher.from_settings(self.settings)
        self.world.connect_drive(self.person(key), status=status, cipher=cipher)
        if status == "connected":
            self.connected.add(key)
        else:
            self.connected.discard(key)

    def mounted_on(self, kb_ids: Iterable[UUID]) -> bool:
        mounted = {self.bases[f.base] for f in self.spec.folders if f.base is not None}
        return bool(mounted & set(kb_ids))

    def reader(self, key: str) -> DriveReader | None:
        return DriveReader(self.email(key)) if key in self.connected else None

    def readable(self, key: str) -> frozenset[str]:
        """The files (dataset ids) that `key` can open in Drive now, with their own connection."""
        if key not in self.connected:
            return frozenset()
        return frozenset(
            name
            for name, item in self.items.items()
            if name not in self.failing
            and not item.trashed
            and self.fake.can_read(self.email(key), item)
        )

    def open_to(self, key: str) -> frozenset[str]:
        """The Drive identifiers of `readable`."""
        return frozenset(self.items[name].id for name in self.readable(key))

    def given_to(self, key: str) -> frozenset[str]:
        """The files that Forge may give `key` now: readable in Drive, AND indexed in a base they
        are a member of (the intersection, FR-35)."""
        of_base = {name: self.spec.base_of(self.spec.file(name)) for name in self.readable(key)}
        return frozenset(
            name for name, base in of_base.items() if base is not None and key in self.members[base]
        )

    def organization_of(self, base: str) -> UUID:
        return self.world.organizations[self.dataset.world.base(base).organization]

    def indexed_documents(self) -> dict[UUID, str]:
        """{document id: the dataset's id} of every file of the mounted folders, all indexed."""
        names = {item.id: name for name, item in self.items.items()}
        documents: dict[UUID, str] = {}
        for organization in {self.organization_of(base) for base in self.bases}:
            rows = self.world.query(
                organization,
                "SELECT d.id, d.status, d.error_reason, i.file_id FROM documents d"
                " JOIN drive_items i ON i.organization_id = d.organization_id"
                " AND i.id = d.drive_item_id"
                " WHERE d.organization_id = %s",
                organization,
            )
            for row in rows:
                if row["status"] != "indexed":
                    raise CampaignRefused(
                        f"Monde de la campagne : fichier Drive {names.get(row['file_id'])} non "
                        f"indexé (statut {row['status']}, raison {row['error_reason']})."
                    )
                documents[row["id"]] = names[row["file_id"]]
        expected = {f.id for f in self.spec.mounted_files}
        if set(documents.values()) != expected or len(documents) != len(expected):
            missing = sorted(expected - set(documents.values()))
            raise CampaignRefused(
                f"Monde de la campagne : fichiers Drive absents de l'index : {', '.join(missing)}."
            )
        return documents


# --- Building it ----------------------------------------------------------------------------------


def add_fake_drive(world: World, dataset: Dataset) -> FakeDrive:
    """The fake Drive of `world`, on the transport of its fake Google, and the persons that only
    the Drive campaign has (Frank). Before any application is built."""
    if world.fake_drive is None:
        world.fake_drive = FakeDrive(world.fake_google)
    drive = dataset.world.drive
    assert drive is not None
    missing = [p.id for p in drive.persons if p.id not in world.people]
    world.add_people(*(spec for spec in DRIVE_PEOPLE if spec[0] in missing))
    for organization, members in DRIVE_MEMBERSHIPS.items():
        for key, role in members.items():
            if key in missing:
                world.add_member(world.organizations[organization], world.people[key], role)
    return world.fake_drive


def build_tree(fake: FakeDrive, dataset: Dataset) -> dict[str, DriveItem]:
    """The folders, files, groups and shares of `[drive]` in the fake Drive: {file: its item},
    and {"dossier:<id>": item} for the folders."""
    spec = dataset.world.drive
    assert spec is not None
    emails = {account.id: account.email for account in spec.accounts}
    for group in spec.groups:
        fake.add_group(group.email, members=[emails[m] for m in group.members])
    items: dict[str, DriveItem] = {}
    for folder in spec.folders:  # a parent comes before its folders in `world.toml`
        parent = items[_folder_key(folder.parent)].id if folder.parent is not None else None
        item = fake.add_folder(folder.name, parent=parent, owner=emails[folder.owner])
        items[_folder_key(folder.id)] = item
        for account in folder.shared_with:
            fake.share(item.id, user=emails[account])
    for file in spec.files:
        parent = items[_folder_key(file.folder)].id
        content = dataset.path_of(file).read_bytes()
        owner = emails[file.owner] if file.owner is not None else None
        if file.kind == "file":
            item = fake.add_file(file.name, parent=parent, owner=owner, content=content)
        else:
            mime_type, export = NATIVE[file.kind]
            item = fake.add_file(
                file.name,
                parent=parent,
                owner=owner,
                mime_type=mime_type,
                exports={export: content},
            )
        items[file.id] = item
        for account in file.shared_with:
            fake.share(item.id, user=emails[account])
        for email in file.shared_groups:
            fake.share(item.id, group=email)
        readers = {a for a, email in emails.items() if fake.can_read(email, item)}
        if readers != spec.readers_of(file):  # the tests and the dataset read the same shares
            raise CampaignWorldError(f"Monde de la campagne : partages de {file.id} divergents.")
    return items


def _folder_key(folder: str) -> str:
    return f"dossier:{folder}"


def mount_drive(
    world: World,
    dataset: Dataset,
    clients: Mapping[str, TestClient],
    *,
    models: Sequence[ModelEntry],
    settings: Settings | None = None,
) -> DriveSide:
    """Module docstring: the Drive bases and their members, the holders connected, the folders
    mounted, through the public routes (hence audited). Nothing is indexed yet. `settings`: those
    of the campaign's applications (default: the tests', at level 1)."""
    spec = dataset.world.drive
    assert spec is not None and world.fake_drive is not None
    tree = build_tree(world.fake_drive, dataset)
    everyone = (*dataset.world.persons, *spec.persons)
    of_drive = replace(dataset.world, persons=everyone, bases=spec.bases, model_rules=())
    built = build_campaign_world(of_drive, clients, models=models)
    items = {file.id: tree[file.id] for file in spec.files}
    members = {base.name: set(base.roles) for base in spec.bases}
    side = DriveSide(
        world, dataset, items, built.bases, {}, members, settings or drive_test_settings()
    )
    mounts: dict[str, UUID] = {}
    for folder in spec.folders:
        if folder.base is None:
            continue
        if folder.owner not in side.connected:
            side.connect(folder.owner)
        response = clients[folder.owner].post(
            f"/api/knowledge-bases/{built.bases[folder.base]}/drive-mounts",
            json={"folder_id": tree[_folder_key(folder.id)].id},
        )
        mount = _expect(response, 201, f"branchement du dossier {folder.id}")
        mounts[folder.id] = uuid.UUID(mount["id"])
    side.mounts = mounts
    return side


# --- Indexing at level 1 --------------------------------------------------------------------------


def parsed_document(blocks: Sequence[SourceBlock], *, extra: Sequence[str] = ()) -> ParsedDocument:
    """What a reader gives for the source blocks of a file; `extra`: paragraphs added at the end."""
    read = []
    for block in blocks:
        page = block.location.start
        if block.kind == "heading":
            read.append(Block("heading", block.text, len(block.location.headings), page))
        elif block.text.startswith("| "):
            lines = [line for line in block.text.splitlines() if not line.startswith("| ---")]
            rows = tuple(tuple(line.strip("| ").split(" | ")) for line in lines)
            read.append(Block("table", "", page=page, rows=rows))
        else:
            read.append(Block("paragraph", block.text, page=page))
    last = read[-1].page if read else None
    read += [Block("paragraph", text, page=last) for text in extra]
    kind = blocks[0].location.kind if blocks else "none"
    pages = [block.page for block in read if block.page is not None]
    return ParsedDocument(tuple(read), max(pages, default=0), kind)


def comments_of(file: DriveFile, content: bytes) -> list[str]:
    """The text of the comments of a DOCX export (the corpus has comments there only)."""
    if not file.file.endswith(".docx"):
        return []
    return [comment.text for comment in Document(BytesIO(content)).comments]


def level1_drive_script(dataset: Dataset) -> dict[str, Any]:
    """What the reader of level 1 answers (module docstring), by SHA-256. A file of a folder that
    is not mounted is not there: reading it would stop the campaign."""
    spec = dataset.world.drive
    assert spec is not None
    script: dict[str, Any] = {}
    for file in spec.mounted_files:
        content, blocks = dataset.path_of(file).read_bytes(), SOURCES.blocks_of(file.file)
        script[sha256_hex(content)] = parsed_document(blocks, extra=comments_of(file, content))
        if file.kind != "file":
            stripped = ooxml_annotations.strip(content)
            script[sha256_hex(stripped)] = parsed_document(blocks)
    return script


def index_level1_drive(side: DriveSide) -> None:
    """The real worker, on `forge_test`: the mounts synchronized (the rights copied from the fake
    Drive), then each file fetched, its annotations removed, read, cut and written."""
    reader = FakeReader(level1_drive_script(side.dataset))
    with worker_session(side.world, reader=reader) as session:
        session.until_idle()


def drive_probe_vectors(
    dataset: Dataset, policy: EmbeddingInputPolicy = "raw-v1"
) -> dict[str, list[float]]:
    """AC-66: {probe: the vector of the passage of the witness it aims at}, as the worker cuts and
    embeds it at level 1 (`probe_vectors` of spec 005): that passage is the nearest of all."""
    spec = dataset.world.drive
    assert spec is not None
    embedder, settings = FakeEmbedder(), settings_for_tests()
    vectors = {}
    for probe in spec.leak_probes:
        witness = spec.witness(probe.target)
        drafts = chunk(
            parsed_document(SOURCES.blocks_of(spec.file(witness.file).file)),
            embedder.count_tokens,
            max_tokens=settings.chunk_max_tokens,
            overlap_tokens=settings.chunk_overlap_tokens,
        )
        held = next(d for d in drafts if normalize(witness.text) in normalize(d.text))
        prepared = prepare_embedding_input(
            policy,
            spec.file(witness.file).name,
            held.heading_path,
            held.text,
            partial(embedder.count_tokens, add_special_tokens=True),
        )
        vectors[probe.text] = embedder.embed_documents([prepared.text])[0]
    return vectors
