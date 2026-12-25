"""The heart of JARVIS: turns a message into a reply and remembers both."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from typing import Literal

from backend.config.prompts import with_passages
from backend.config.settings import Settings
from backend.database.conversation_store import ConversationStore
from backend.errors import ConversationBusy, MessageTooLong, OllamaFailed
from backend.models.action import Action, ActionKind, Draft
from backend.models.conversation import Conversation
from backend.models.document import Document, Passage, Prompt
from backend.models.memory import Memory
from backend.models.schemas import ActionOut, ChatRequest, ChatResponse, ReplyStats, Source
from backend.services.background import BackgroundWork
from backend.services.computer import Computer, Step, power_draft
from backend.services.context import ContextBuilder
from backend.services.document_search import DocumentSearch
from backend.services.documents import DocumentService
from backend.services.draft_replies import (
    LABELS,
    PRESS_THE_BUTTON,
    draft_to_change,
    introduce,
    introduce_power,
    set_right,
    set_right_about_the_computer,
)
from backend.services.drafter import Drafter
from backend.services.evidence import find_evidence
from backend.services.memory import MemoryService, fact_to_remember
from backend.services.ollama_client import ChatChunk, ThinkingSupport
from backend.services.overview import Overview, asks_for_overview
from backend.services.requests import (
    approves,
    changes_only_the_address,
    requested_actions,
    split_requests,
)
from backend.services.writer import Writer

logger = logging.getLogger(__name__)

_SAVING_SECONDS = 3
# Room for at least one or two passages next to a long question.
_MIN_PASSAGE_TOKENS = 200
# The instructions for writing a draft.
_DRAFT_TOKENS = 200


@dataclass(frozen=True)
class Turn:
    """A checked request that is ready to be answered."""

    conversation_id: str
    question: str
    think: bool
    support: ThinkingSupport
    # The documents to answer from. Usually none.
    documents: tuple[Document, ...] = ()
    # A fact that this message asked JARVIS to remember, if it was new.
    saved_memory: Memory | None = None
    # What this message asked JARVIS to prepare, and the draft it wants to change. Usually nothing.
    actions: tuple[ActionKind, ...] = ()
    changes: Action | None = None
    # What this message wants from this computer, such as "Open YouTube". Usually nothing.
    commands: tuple[Step, ...] = ()
    # "Yes, send it" gets a fixed answer: only the button can do that.
    points_to_button: bool = False


@dataclass(frozen=True)
class ReplyPart:
    """A piece of the reply as it is written, or the finished result."""

    kind: Literal["memory", "progress", "drafting", "thinking", "token", "done"]
    text: str = ""
    memory: Memory | None = None
    response: ChatResponse | None = None


class ChatService:
    def __init__(
        self,
        settings: Settings,
        store: ConversationStore,
        memory: MemoryService,
        context: ContextBuilder,
        writer: Writer,
        documents: DocumentService,
        search: DocumentSearch,
        overview: Overview,
        drafter: Drafter,
        computer: Computer,
        background: BackgroundWork,
    ) -> None:
        self._settings = settings
        self._store = store
        self._memory = memory
        self._context = context
        self._writer = writer
        self._documents = documents
        self._search = search
        self._overview = overview
        self._drafter = drafter
        self._computer = computer
        self._background = background
        # The conversations in which a reply is being written right now.
        self._answering: set[str] = set()

    async def prepare(self, request: ChatRequest) -> Turn:
        """Check everything that can go wrong before the reply starts.

        A streamed reply has already sent "200 OK" by the time the first word appears.
        Finding problems here means the caller still gets a proper HTTP error.
        """
        settings = self._settings
        if len(request.message) > settings.max_message_chars:
            raise MessageTooLong(
                f"The message has {len(request.message)} characters. "
                f"The limit is {settings.max_message_chars}.",
                "Shorten it, or send it in parts.",
            )
        conversation = self._store.get(request.conversation_id) if request.conversation_id else None
        document_ids = request.document_ids
        if document_ids is None:
            document_ids = conversation.document_ids if conversation else []
        documents = tuple(self._documents.get(document_ids))
        fact = fact_to_remember(request.message)
        commands = () if fact else await self._computer.understand(request.message, bool(documents))
        shown = _drafts_shown(conversation) if conversation else ()
        fixed = fact or commands
        actions, changes = ((), None) if fixed else self._wanted_actions(request.message, shown)
        notes = conversation.notes if conversation else ""
        # The words around the passages need room as well.
        searches = bool(documents) and not actions
        prompt = with_passages(request.message, ()) if searches else request.message
        room = self._context.room_for_history(notes, prompt, request.think)
        if room < (_MIN_PASSAGE_TOKENS if searches else _DRAFT_TOKENS if actions else 0):
            raise MessageTooLong(
                "The message does not fit in the model's context window.",
                "Shorten it, send it in parts, or raise JARVIS_CONTEXT_TOKENS.",
            )
        if conversation:
            self._refuse_if_answering(conversation.id)
        if fact:
            self._memory.check(fact)
        # A command for this computer needs no model, so it also works while Ollama is off.
        support = (
            ThinkingSupport(False, False) if commands else await self._writer.thinking_support()
        )

        # Nothing is saved until every check has passed.
        saved, is_new = self._memory.remember(fact) if fact else (None, False)
        return Turn(
            conversation_id=(conversation or self._store.create()).id,
            question=request.message,
            think=request.think and support.can_enable,
            support=support,
            documents=documents,
            saved_memory=saved if is_new else None,
            actions=actions,
            changes=changes,
            commands=commands,
            points_to_button=bool(shown) and approves(request.message),
        )

    def _wanted_actions(
        self, message: str, shown: Sequence[Action]
    ) -> tuple[tuple[ActionKind, ...], Action | None]:
        """What to prepare, and the draft to change if the message is about one that waits."""
        changes = draft_to_change(message, shown)
        new = requested_actions(message, self._settings.webhooks)
        # "Send it to ravi@example.org instead" sounds like a new email, but it is not.
        if changes and (not new or changes_only_the_address(message)):
            return (changes.kind,), changes
        return new, None

    async def reply(self, turn: Turn) -> AsyncIterator[ReplyPart]:
        """Yield the reply as it is written, then save the turn.

        If the caller leaves part-way, which is how the Stop button works, the words written
        so far are saved. "Make that shorter" then still makes sense. If Ollama fails, nothing
        is saved and the same message can be sent again.
        """
        self._refuse_if_answering(turn.conversation_id)
        self._answering.add(turn.conversation_id)
        try:
            # The computer can only do one heavy thing at a time, so everything else waits.
            if turn.commands:
                writing = self._control_computer(turn)
            elif turn.actions or turn.points_to_button:
                writing = self._prepare_drafts(turn)
            else:
                writing = self._write_reply(turn)
            async with self._background.on_hold(), aclosing(writing) as parts:
                async for part in parts:
                    yield part
        finally:
            self._answering.discard(turn.conversation_id)

    async def _control_computer(self, turn: Turn) -> AsyncIterator[ReplyPart]:
        """Do what you said, at once. What would switch JARVIS off waits for your button."""
        started = time.perf_counter()
        conversation = self._store.get(turn.conversation_id)
        conversation.document_ids = [document.id for document in turn.documents]
        answer = await self._computer.run(turn.commands)
        draft = power_draft(turn.commands)
        if draft:
            answer = f"{answer} {introduce_power(draft.fields['command'])}".lstrip()
        yield ReplyPart("token", answer)
        yield self._save_fixed_reply(turn, conversation, answer, [draft] if draft else [], started)

    async def _prepare_drafts(self, turn: Turn) -> AsyncIterator[ReplyPart]:
        """Prepare what you asked for and show it. Only ActionService can carry it out."""
        started = time.perf_counter()
        conversation = self._store.get(turn.conversation_id)
        conversation.document_ids = [document.id for document in turn.documents]
        drafts: list[Draft] = []
        parts = split_requests(turn.question, turn.actions) if not turn.changes else {}
        for kind in turn.actions:
            yield ReplyPart("drafting", LABELS[kind])
            drafts.append(
                await self._drafter.draft(
                    kind, parts.get(kind, turn.question), conversation, turn.support, turn.changes
                )
            )
        answer = introduce(drafts, changed=bool(turn.changes)) if drafts else PRESS_THE_BUTTON
        done = self._save_fixed_reply(turn, conversation, answer, drafts, started)
        logger.info("Prepared %d drafts in %.1fs", len(drafts), done.response.stats.seconds)
        yield done

    def _save_fixed_reply(
        self,
        turn: Turn,
        conversation: Conversation,
        answer: str,
        drafts: Sequence[Draft],
        started: float,
    ) -> ReplyPart:
        """For a reply that JARVIS itself wrote, and not the model."""
        history_messages = len(conversation.messages) - conversation.context_start
        actions = self._store.add_turn(
            conversation, turn.question, answer, drafts=drafts, replaces=turn.changes
        )
        self._background.start(conversation.id)
        seconds = round(time.perf_counter() - started, 2)
        return ReplyPart(
            "done",
            response=ChatResponse(
                conversation_id=conversation.id,
                reply=answer,
                thinking="",
                truncated=False,
                saved_memory=None,
                sources=[],
                actions=[ActionOut.model_validate(item, from_attributes=True) for item in actions],
                replaced_action=turn.changes.id if turn.changes else None,
                stats=ReplyStats(
                    seconds=seconds,
                    first_token_seconds=seconds,
                    reply_tokens=sum(draft.tokens for draft in drafts),
                    history_messages=history_messages,
                ),
            ),
        )

    async def _write_reply(self, turn: Turn) -> AsyncIterator[ReplyPart]:
        started = time.perf_counter()
        first_token_at: float | None = None
        answer = thinking = ""
        passages: tuple[Passage, ...] = ()
        reply_tokens = history_messages = 0
        last = ChatChunk()
        try:
            if turn.saved_memory:
                yield ReplyPart("memory", memory=turn.saved_memory)
            # Read it now and not earlier: another reply may have just been added.
            conversation = self._store.get(turn.conversation_id)
            conversation.document_ids = [document.id for document in turn.documents]
            async with aclosing(self._prompts(turn, conversation)) as prompts:
                async for prompt in prompts:
                    if isinstance(prompt, str):
                        yield ReplyPart("progress", prompt)
                        continue
                    passages += prompt.passages
                    messages = self._context.fit(conversation, prompt.text, turn.think)
                    history_messages = len(messages) - 2  # Without instructions and question.
                    start = f"### {prompt.heading}\n\n" if prompt.heading else ""
                    if answer:
                        start = f"\n\n{start}"
                    writing = self._writer.write(
                        messages, turn.support, turn.think, self._settings.max_reply_tokens
                    )
                    async with aclosing(writing) as chunks:
                        async for chunk in chunks:
                            if chunk.thinking:
                                thinking += chunk.thinking
                                yield ReplyPart("thinking", chunk.thinking)
                            # Models often start with blank lines. Skip them.
                            text = start + chunk.content.lstrip() if start else chunk.content
                            if not answer:
                                text = text.lstrip()
                            if chunk.content.strip() or (text and not start):
                                start = ""
                                first_token_at = first_token_at or time.perf_counter()
                                answer += text
                                yield ReplyPart("token", text)
                            if chunk.done:
                                reply_tokens += chunk.reply_tokens
                                last = chunk
                    if start or not answer.strip():
                        raise OllamaFailed("The model returned an empty reply.", "Try rephrasing.")

            sources = find_evidence(answer, passages)
            correction = ""
            if self._settings.webhooks:
                correction = set_right(answer, _drafts_shown(conversation))
            if not correction and self._computer.ready:
                correction = set_right_about_the_computer(answer)
            if correction:
                correction = f"\n\n{correction}"
                answer = answer.rstrip() + correction
                yield ReplyPart("token", correction)
            self._store.add_turn(conversation, turn.question, answer.strip(), sources=sources)
            self._background.start(conversation.id)  # It may need notes by now.
        except (asyncio.CancelledError, GeneratorExit):
            if answer.strip():
                sources = find_evidence(answer, passages)
                self._store.add_turn(
                    conversation, turn.question, answer.strip(), stopped=True, sources=sources
                )
            logger.info("The caller left after %.1fs", time.perf_counter() - started)
            raise
        except Exception as error:
            # The question itself is private: never log it.
            logger.warning(
                "Reply stopped after %.1fs: %s", time.perf_counter() - started, type(error).__name__
            )
            raise

        stats = ReplyStats(
            seconds=round(time.perf_counter() - started, 2),
            first_token_seconds=round((first_token_at or started) - started, 2),
            reply_tokens=reply_tokens,
            history_messages=history_messages,
        )
        logger.info(
            "Reply done in %.1fs, first word after %.1fs, prompt %d tokens, reply %d tokens",
            stats.seconds, stats.first_token_seconds, last.prompt_tokens, reply_tokens,
        )  # fmt: skip
        yield ReplyPart(
            "done",
            response=ChatResponse(
                conversation_id=conversation.id,
                reply=answer.strip(),
                thinking=thinking.strip(),
                truncated=last.done_reason == "length",
                saved_memory=turn.saved_memory,
                sources=[Source.model_validate(item, from_attributes=True) for item in sources],
                stats=stats,
            ),
        )

    async def _prompts(self, turn: Turn, conversation: Conversation) -> AsyncIterator[str | Prompt]:
        """Yield what JARVIS is doing, and then what to ask the model. Often just your question."""
        if not turn.documents:
            yield Prompt(turn.question)
        elif asks_for_overview(turn.question, [document.name for document in turn.documents]):
            steps = self._overview.prompts(turn.question, turn.documents, turn.support)
            async with aclosing(steps):
                async for step in steps:
                    yield step
        else:
            asked = [message.content for message in conversation.messages if message.role == "user"]
            prompt = with_passages(turn.question, ())
            room = self._context.room_for_history(conversation.notes, prompt, turn.think)
            passages = await self._search.find(
                turn.question,
                asked[-1] if asked else "",
                conversation.document_ids,
                min(room, self._settings.passage_tokens),
            )
            yield Prompt(with_passages(turn.question, passages), tuple(passages))

    async def reply_in_full(self, turn: Turn) -> ChatResponse:
        async with aclosing(self.reply(turn)) as parts:
            async for part in parts:
                if part.response:
                    return part.response
        raise OllamaFailed("The model returned no reply.")

    async def finish(self) -> None:
        """Give replies that were just cancelled the time to save what was written."""
        give_up_at = time.monotonic() + _SAVING_SECONDS
        while self._answering and time.monotonic() < give_up_at:
            await asyncio.sleep(0.01)

    def _refuse_if_answering(self, conversation_id: str) -> None:
        if conversation_id in self._answering:
            raise ConversationBusy(
                "JARVIS is still answering in this conversation.",
                "Wait for the reply to finish, then send the next message.",
            )


def _drafts_shown(conversation: Conversation) -> tuple[Action, ...]:
    """The drafts that wait for approval in the last two replies, so that "it" can mean them."""
    for message in reversed(conversation.messages[-4:]):
        if waiting := tuple(action for action in message.actions if action.status == "waiting"):
            return waiting
    return ()
