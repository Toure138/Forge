"""The paid steps of a workflow, « Lire » and « Rédiger »: the parts of `agents/blocks/`, always
given the messages of the workflows (spec 018, plan « Les blocs »; FR-4, FR-20, FR-26, FR-28).

The parts would otherwise write those of the Analyst: `tests/agents/test_blocks_alone.py` checks
that no call of this package forgets it.
"""

from collections.abc import Sequence

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage

from app.agents.blocks import read as reading
from app.agents.blocks import search as searching
from app.agents.blocks import write as writing
from app.agents.blocks.access import SourceAccess
from app.agents.blocks.limits import Meter
from app.agents.blocks.read import DocumentNotes
from app.agents.blocks.write import PASSAGES_BYTES, Draft, WrittenText, read_again
from app.agents.rag.citations import VerifiedAnswer, verify_citations
from app.agents.workflow import prompts
from app.agents.workflow.context import Found, StepRequest
from app.services.document_access import PlannedReading
from app.services.search import Passage

# What a writing starts from: the notes of « Lire », what « Chercher » found, or a text.
Material = Sequence[DocumentNotes] | Found | WrittenText


async def read_step(
    model: BaseChatModel,
    access: SourceAccess,
    meter: Meter,
    request: StepRequest,
    document: PlannedReading,
    *,
    near: Sequence[float] | None,
    notes_bytes: int,
) -> DocumentNotes:
    """« Lire », one document (`read_document`)."""

    def messages(
        _: str, name: str, passages: Sequence[Passage], /, *, characters: int
    ) -> list[BaseMessage]:
        return prompts.read_messages(request, name, passages, characters=characters)

    return await reading.read_document(
        model,
        access,
        meter,
        document,
        understanding=request.instructions,
        near=near,
        notes_bytes=notes_bytes,
        messages_of=messages,
    )


async def write_step(
    model: BaseChatModel,
    access: SourceAccess,
    meter: Meter,
    request: StepRequest,
    material: Material,
) -> Draft:
    """« Rédiger », from what the previous step gave. To verify (`write.verify`) before it is shown
    or handed on (`write.to_keep`)."""
    if isinstance(material, WrittenText):
        return await writing.rewrite(
            model,
            access,
            meter,
            previous=material,
            messages_of=lambda text: prompts.rewrite_messages(request, text),
        )
    if isinstance(material, Found):
        return await writing.write_from_passages(
            model,
            access,
            meter,
            documents=await passages_of(access, material),
            messages_of=lambda documents: prompts.passages_messages(request, documents),
        )

    def messages(
        _: str, __: str, notes: Sequence[tuple[str, Sequence[str]]], /
    ) -> list[BaseMessage]:
        return prompts.notes_messages(request, notes)

    return await writing.write(
        model,
        access,
        meter,
        request=request.instructions,
        understanding="",
        documents=material,
        messages_of=messages,
    )


async def show_again(access: SourceAccess, text: WrittenText) -> VerifiedAnswer:
    """A finished text, to show it with the rights of the moment. `AccessLost`: a single document
    that it relies on is out of reach, or in doubt, and nothing of it is shown (FR-28)."""
    sources = await read_again(access, text)
    return verify_citations(text.text, sources, {passage.chunk_id for passage in sources})


async def passages_of(access: SourceAccess, found: Found) -> list[DocumentNotes]:
    return await searching.passages_of(access, found, max_characters=PASSAGES_BYTES)
