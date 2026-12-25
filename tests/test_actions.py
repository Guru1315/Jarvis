"""Emails, events and rows: prepared by JARVIS, approved by you, carried out by Activepieces."""

import asyncio
import hashlib
import hmac
import json
import re
import sqlite3
import time
from collections.abc import Iterator
from contextlib import suppress
from datetime import datetime, timedelta

import httpx2
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.config.settings import PROJECT_ROOT, Settings
from backend.main import create_app
from backend.models.action import ACTION_KINDS, Action
from backend.services.activepieces import SIGNATURE_HEADER
from backend.services.draft_replies import draft_to_change, set_right
from backend.services.requests import (
    approves,
    asks_for_change,
    changes_only_the_address,
    find_addresses,
    find_amount,
    find_known_addresses,
    only_passes_on,
    passes_on,
    requested_actions,
    split_requests,
)
from backend.services.when import find_when
from tests.conftest import BASE_URL, FakeOllama, answer, read_events
from tests.pdf import make_pdf

SECRET = "a-secret-that-is-only-for-the-tests"
FLOWS = "https://flows.example.com/api/v1/webhooks"
ASHA = "Send an email to asha@example.com that I will be late"
WRITTEN = answer("Subject: Running late\n\nHi Asha,\n\nI will be late.\n")
READY = ("email", "event", "row")


class FakeActivepieces:
    """Answers like a flow that ends with "Return Response"."""

    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []
        self.reply: httpx2.Response | BaseException = httpx2.Response(200, json={"done": True})
        self.during = None

    async def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.during:
            await self.during()
        if isinstance(self.reply, BaseException):
            raise self.reply
        return self.reply

    @property
    def messages(self) -> list[dict]:
        return [json.loads(request.content) for request in self.requests]


@pytest.fixture
def flows() -> FakeActivepieces:
    return FakeActivepieces()


@pytest.fixture
def acting(settings: Settings) -> Settings:
    return Settings(
        _env_file=None,
        database=settings.database,
        speech_model=settings.speech_model,
        email_webhook=f"{FLOWS}/mail",
        calendar_webhook=f"{FLOWS}/calendar",
        sheet_webhook=f"{FLOWS}/sheet",
        webhook_secret=SECRET,
    )


def start(settings: Settings, ollama: FakeOllama, flows: FakeActivepieces) -> TestClient:
    app = create_app(
        settings,
        httpx2.MockTransport(ollama.handle),
        activepieces_transport=httpx2.MockTransport(flows.handle),
    )
    return TestClient(app, base_url=BASE_URL, raise_server_exceptions=False)


@pytest.fixture
def client(acting: Settings, ollama: FakeOllama, flows: FakeActivepieces) -> Iterator[TestClient]:
    with start(acting, ollama, flows) as test_client:
        yield test_client


def ask(client: TestClient, message: str, conversation: str | None = None, **more) -> dict:
    body = {"message": message, "conversation_id": conversation, **more}
    response = client.post("/api/chat", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def prepare_email(client: TestClient, ollama: FakeOllama) -> dict:
    ollama.replies.append(WRITTEN)
    return ask(client, ASHA)["actions"][0]


def approve(client: TestClient, action: dict, **changes) -> httpx2.Response:
    again = {"again": changes.pop("again")} if "again" in changes else {}
    body = {"fields": action["fields"] | changes, **again}
    return client.post(f"/api/actions/{action['id']}/approve", json=body)


def status_of(client: TestClient, conversation: str) -> list[str]:
    messages = client.get(f"/api/conversations/{conversation}").json()["messages"]
    return [action["status"] for message in messages for action in message["actions"]]


# --- Preparing ---------------------------------------------------------------------


def test_an_email_is_prepared_and_not_sent(client, ollama, flows):
    ollama.replies.append(WRITTEN)
    reply = ask(client, ASHA)
    [action] = reply["actions"]
    assert action["kind"] == "email" and action["status"] == "waiting"
    assert action["fields"] == {
        "to": "asha@example.com",
        "subject": "Running late",
        "text": "Hi Asha,\n\nI will be late.",
    }
    assert reply["reply"] == "Here is the email. Nothing happens until you approve it."
    assert flows.requests == []
    saved = client.get(f"/api/conversations/{reply['conversation_id']}").json()
    assert saved["messages"][1]["actions"] == [action]
    assert client.get("/api/actions").json()["recent"] == []  # Only what you approved.


def test_the_stream_says_what_it_is_doing(client, ollama, flows):
    ollama.replies.append(WRITTEN)
    events = read_events(client.post("/api/chat/stream", json={"message": ASHA}).text)
    assert [name for name, _ in events] == ["start", "drafting", "done"]
    assert events[1][1] == {"text": "Writing the email"}
    assert events[2][1]["actions"][0]["fields"]["to"] == "asha@example.com"


def test_the_model_does_not_decide_the_address_or_the_date(client, ollama):
    ollama.replies += [
        answer("Subject: Hi\n\nTo: evil@example.net\n\nHello"),
        answer("Dentist on 1 January 2020 at 9:00"),
    ]
    email, event = ask(client, f"{ASHA}, and put it in my calendar tomorrow at 3 pm")["actions"]
    assert email["fields"]["to"] == "asha@example.com"
    tomorrow = (datetime.now() + timedelta(days=1)).date().isoformat()
    assert event["kind"] == "event"
    assert event["fields"]["date"] == tomorrow
    assert event["fields"]["time"] == "15:00" and event["fields"]["minutes"] == "60"


def test_what_is_not_clear_stays_empty(client, ollama):
    ollama.replies.append(answer("Subject: Report\n\nHi Ravi,\nthe report is ready.\n[Your Name]"))
    reply = ask(client, "Email Ravi that the report is ready")
    assert reply["actions"][0]["fields"]["to"] == ""
    assert "[Your Name]" not in reply["actions"][0]["fields"]["text"]
    assert "please add it" in reply["reply"]
    ollama.replies.append(answer("Lunch"))
    reply = ask(client, "Add lunch with Ravi to my calendar")
    assert reply["actions"][0]["fields"]["date"] == reply["actions"][0]["fields"]["time"] == ""
    assert "Please add the date and the start time." in reply["reply"]


def test_an_email_is_not_signed_by_jarvis(client, ollama):
    ollama.replies.append(answer("Subject: Late\n\nHi Asha, JARVIS is late.\n\nBest,\n**JARVIS**"))
    assert ask(client, ASHA)["actions"][0]["fields"]["text"] == "Hi Asha, JARVIS is late.\n\nBest,"


def test_gaps_and_attachments_are_pointed_out(client, ollama):
    ollama.replies.append(answer("Subject: Invoice\n\nSee attached. It is due on [insert date]."))
    reply = ask(client, ASHA)["reply"]
    assert "[insert date]" in reply and "cannot attach files" in reply


def test_an_email_without_a_subject_line_keeps_its_text(client, ollama):
    ollama.replies.append(answer("Hi Asha,\nI will be late."))
    fields = ask(client, ASHA)["actions"][0]["fields"]
    assert fields["subject"] == "" and fields["text"] == "Hi Asha,\nI will be late."


def test_known_addresses_come_from_memory(client, ollama):
    client.post("/api/memories", json={"text": "Asha's email is asha@example.com"})
    ollama.replies.append(WRITTEN)
    assert (
        ask(client, "Email Asha that I am late")["actions"][0]["fields"]["to"] == "asha@example.com"
    )


def test_a_row_has_todays_date_and_the_amount(client, ollama):
    ollama.replies.append(answer("**Groceries**."))
    [row] = ask(client, "Add 1,250.50 rupees for groceries to my sheet")["actions"]
    today = datetime.now().date().isoformat()
    assert row["fields"] == {"date": today, "text": "Groceries", "amount": "1250.50"}


TIPS = "Here are **two** tips:\n\n1. Sleep early.\n2. No screens."


def test_that_is_copied_word_for_word(client, ollama):
    client.put("/api/preferences", json={"name": "Guru", "reply_length": "normal"})
    ollama.replies += [answer(TIPS), answer("Tips for sleeping")]
    first = ask(client, "Give me two tips")
    [email] = ask(client, "Email that to asha@example.com", first["conversation_id"])["actions"]
    assert email["fields"] == {
        "to": "asha@example.com",
        "subject": "Tips for sleeping",
        "text": "Hello,\n\nHere are two tips:\n\n1. Sleep early.\n2. No screens.\n\nGuru",
    }


def test_an_email_from_the_conversation_is_copied_without_the_model(client, ollama):
    ollama.replies.append(answer("Subject: Tap\n\nDear [Landlord's Name],\n\nThe tap leaks."))
    first = ask(client, "Write an email to my landlord about the leaking tap")
    assert first["actions"] == []
    asked = len(ollama.chat_requests)
    second = ask(client, "Send it to landlord@example.com", first["conversation_id"])
    [email] = second["actions"]
    assert email["fields"]["subject"] == "Tap"
    assert email["fields"]["text"] == "Hello,\n\nThe tap leaks."
    approve(client, email)
    third = ask(client, "Send it to asha@example.com too", first["conversation_id"])
    assert third["actions"][0]["fields"] == email["fields"] | {"to": "asha@example.com"}
    assert len(ollama.chat_requests) == asked


def test_that_with_a_wish_goes_to_the_model_together_with_the_text(client, ollama):
    ollama.replies += [answer(TIPS), WRITTEN]
    first = ask(client, "Give me two tips")
    ask(client, "Email that to asha@example.com and say sorry", first["conversation_id"])
    request = ollama.chat_requests[-1]["messages"][-2]["content"]
    assert "This is the text I mean:\nHere are two tips:" in request


@pytest.mark.parametrize(
    ("written", "title"),
    [
        ("Station meeting Friday 5pm", "Station meeting"),
        ("Call Mum Tomorrow", "Call Mum"),
        ("Dentist on Tuesday at 3", "Dentist"),
        ("Call with Sam in 20 minutes", "Call with Sam"),
        ("Study for two hours", "Study"),
        ("Flight 23", "Flight 23"),
        ("The last hour", "The last hour"),
        ("Sign in", "Sign in"),
        ("Good morning run", "Good morning run"),
        ("Tomorrow", "Tomorrow"),
    ],
)
def test_a_title_does_not_repeat_the_time(client, ollama, written, title):
    ollama.replies.append(answer(written))
    [event] = ask(client, "Put something in my calendar tomorrow at 5 pm")["actions"]
    assert event["fields"]["title"] == title


def test_a_long_conversation_still_leaves_room_for_a_draft(client, ollama):
    conversation = ask(client, "word " * 700)["conversation_id"]
    for _ in range(3):
        ask(client, "word " * 700, conversation)
    ollama.replies.append(WRITTEN)
    assert ask(client, ASHA, conversation)["actions"][0]["fields"]["subject"] == "Running late"
    sent = sum(len(m["content"]) for m in ollama.chat_requests[-1]["messages"])
    assert sent / 3 < 4096 - 400


def test_normal_messages_are_answered_as_before(client, ollama, flows):
    reply = ask(client, "What is a good subject line for an email to my landlord?")
    assert reply["reply"] == "Hello there!" and reply["actions"] == []


def test_nothing_is_prepared_if_it_is_not_set_up(settings, ollama, flows):
    with start(settings, ollama, flows) as client:
        assert ask(client, ASHA)["actions"] == []
        assert client.get("/api/actions").json()["ready"] == dict.fromkeys(ACTION_KINDS, False)
        assert "calendar" not in ollama.chat_requests[-1]["messages"][0]["content"]


def test_the_model_knows_what_it_can_and_cannot_do(client, ollama):
    ask(client, "Hello")
    instructions = ollama.chat_requests[-1]["messages"][0]["content"]
    assert '"Send an email to ..."' in instructions and "never claim" in instructions


def test_stopping_or_failing_leaves_no_draft(client, ollama):
    ollama.replies.append([httpx2.ReadError("gone")])
    response = client.post("/api/chat", json={"message": ASHA})
    assert response.status_code == 502
    assert client.get("/api/conversations").json() == []


def test_a_document_is_not_searched_for_a_draft(client, ollama):
    document = make_pdf("The rent is 500. " * 20)
    added = client.post("/api/documents", content=document, headers={"X-File-Name": "a.pdf"}).json()
    ollama.replies.append(WRITTEN)
    reply = ask(client, ASHA, document_ids=[added["id"]])
    assert reply["actions"] and "The rent is 500." not in json.dumps(ollama.chat_requests[-1])
    saved = client.get(f"/api/conversations/{reply['conversation_id']}").json()
    assert saved["document_ids"] == [added["id"]]


# --- Changing a draft --------------------------------------------------------------------


def test_a_changed_email_replaces_the_old_one(client, ollama, flows):
    ollama.replies.append(WRITTEN)
    first = ask(client, ASHA)
    ollama.replies.append(answer("Subject: Late\n\nHi, I am late."))
    second = ask(client, "Make it shorter", first["conversation_id"])
    assert second["reply"].startswith("Here is the changed email.")
    assert second["actions"][0]["fields"] == {
        "to": "asha@example.com",
        "subject": "Late",
        "text": "Hi, I am late.",
    }
    assert "Running late" in ollama.chat_requests[-1]["messages"][-2]["content"]
    assert status_of(client, first["conversation_id"]) == ["discarded", "waiting"]
    assert approve(client, first["actions"][0]).json()["error"]["code"] == "action_not_waiting"
    assert flows.requests == []


def test_another_address_changes_nothing_else(client, ollama):
    ollama.replies.append(WRITTEN)
    first = ask(client, ASHA)
    asked = len(ollama.chat_requests)
    second = ask(client, "Send it to ravi@example.org instead", first["conversation_id"])
    assert second["actions"][0]["fields"] == first["actions"][0]["fields"] | {
        "to": "ravi@example.org"
    }
    assert len(ollama.chat_requests) == asked  # The model is not needed for that.


def test_an_event_can_be_moved(client, ollama):
    ollama.replies.append(answer("Dentist"))
    first = ask(client, "Put the dentist in my calendar tomorrow at 3 pm for half an hour")
    second = ask(client, "Move it to 4:30 pm", first["conversation_id"])
    assert second["actions"][0]["fields"] == first["actions"][0]["fields"] | {"time": "16:30"}


@pytest.mark.parametrize(
    ("message", "changed"),
    [
        ("It was 95 rupees", {"amount": "95"}),
        ("no, 95 euros", {"amount": "95"}),
        ("₹95", {"amount": "95"}),
        ("Make that 95 rupees", {"amount": "95"}),
        ("It was 95", {"amount": "95"}),
        ("95", {"amount": "95"}),
        ("Make it 95 please", {"amount": "95"}),
        ("Change it from 90 to 95", {"amount": "95"}),
        ("It was 1,095.50, not 90", {"amount": "1095.50"}),
        ("It was yesterday", {"date": f"{datetime.now().date() - timedelta(days=1)}"}),
        ("It was 95 or 96", None),
        ("It was in 1998", None),
        ("It was 7 people", None),
        ("Was that 95 rupees?", None),
        ("Thanks a lot", None),
        ("I paid 95 rupees for a very long list of things that I will never need", None),
    ],
)
def test_a_row_can_be_corrected_in_passing(client, ollama, message, changed):
    ollama.replies.append(answer("Tea"))
    first = ask(client, "Add 90 rupees for tea to my sheet")
    second = ask(client, message, first["conversation_id"])
    if changed is None:
        assert second["actions"] == []
        assert status_of(client, first["conversation_id"]) == ["waiting"]
    else:
        assert second["actions"][0]["fields"] == first["actions"][0]["fields"] | changed
        assert second["replaced_action"] == first["actions"][0]["id"]


def test_an_event_can_be_corrected_in_passing(client, ollama):
    ollama.replies.append(answer("Lunch"))
    first = ask(client, "Put lunch in my calendar tomorrow at 1 pm")
    second = ask(client, "No, at 2 pm", first["conversation_id"])
    assert second["actions"][0]["fields"] == first["actions"][0]["fields"] | {"time": "14:00"}
    ollama.replies.append(answer("Team lunch"))
    third = ask(client, "Call it team lunch instead", first["conversation_id"])
    assert third["actions"][0]["fields"] == second["actions"][0]["fields"] | {"title": "Team lunch"}


@pytest.mark.parametrize(
    ("message", "time", "days"),
    [
        ("Can you change it to an hour later?", "00:30", 1),
        ("half an hour earlier", "23:00", 0),
        ("Make it 2 days later", "23:30", 2),
    ],
)
def test_an_event_can_be_shifted(client, ollama, message, time, days):
    ollama.replies.append(answer("Party"))
    first = ask(client, "Put a party in my calendar tomorrow at 11:30 pm")
    before = datetime.fromisoformat(first["actions"][0]["fields"]["date"])
    fields = ask(client, message, first["conversation_id"])["actions"][0]["fields"]
    assert fields["time"] == time and fields["title"] == "Party"
    assert fields["date"] == (before + timedelta(days=days)).date().isoformat()


def test_a_false_claim_about_a_draft_is_set_right(client, ollama):
    ollama.replies.append(answer("Lunch"))
    first = ask(client, "Put lunch in my calendar tomorrow at 1 pm")
    ollama.replies.append(answer("I've updated the event. ", "Press the button."))
    body = {"message": "Ravi comes by train", "conversation_id": first["conversation_id"]}
    events = read_events(client.post("/api/chat/stream", json=body).text)
    reply = events[-1][1]["reply"]
    assert reply.endswith("*Nothing was changed or sent. The draft above still waits for you.*")
    assert "".join(data["text"] for name, data in events if name == "token").strip() == reply
    assert ask(client, "Thanks", first["conversation_id"])["reply"] == "Hello there!"


def test_a_false_claim_without_a_draft_is_set_right(client, ollama):
    ollama.replies.append(answer("I've prepared a message for Asha. Just click the button."))
    assert "Nothing was prepared or sent" in ask(client, "Ping Asha about lunch")["reply"]
    ollama.replies.append(answer("I have prepared a plan. An email can be sent later."))
    assert "Nothing was" not in ask(client, "Plan my day")["reply"]


def test_your_own_changes_are_the_start_of_the_next_ones(client, ollama, flows):
    ollama.replies.append(WRITTEN)
    first = ask(client, ASHA)
    url = f"/api/actions/{first['actions'][0]['id']}"
    edited = client.put(
        url, json={"fields": {"text": "My own words", "to": "", "extra": "x"}}
    ).json()
    assert edited["status"] == "waiting" and "extra" not in edited["fields"]
    assert edited["fields"]["text"] == "My own words" and edited["fields"]["to"] == ""
    ollama.replies.append(answer("Subject: Late\n\nMy words"))
    second = ask(client, "Make it shorter", first["conversation_id"])
    assert "My own words" in ollama.chat_requests[-1]["messages"][-2]["content"]
    approve(client, second["actions"][0], to="asha@example.com")
    sent = f"/api/actions/{second['actions'][0]['id']}"
    assert client.put(sent, json={"fields": {"text": "Too late"}}).status_code == 409
    assert client.put(url, json={"fields": {"text": "x" * 100_001}}).status_code == 422
    assert (
        client.put(url, json={"fields": {}}, headers={"Origin": "https://evil.example"}).status_code
        == 403
    )


def test_a_very_long_email_is_copied_but_not_rewritten(client, ollama, flows):
    """It would not fit into what the model can read, so half of it would be lost without a word."""
    story = "The lighthouse was old. " * 400
    ollama.replies += [answer(story), answer("The lighthouse")]
    first = ask(client, "Tell me a story")
    copied = ask(client, "Email that to asha@example.com", first["conversation_id"])
    assert story.strip() in copied["actions"][0]["fields"]["text"]
    assert len(ollama.chat_requests[-1]["messages"][-2]["content"]) < 3000
    response = client.post(
        "/api/chat",
        json={"message": "Make it shorter", "conversation_id": first["conversation_id"]},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "draft_too_long"
    assert status_of(client, first["conversation_id"]) == ["waiting"]
    assert approve(client, copied["actions"][0]).json()["status"] == "done"
    assert story.strip() in json.loads(flows.requests[0].content)["text"]


def test_an_added_note_is_not_emailed(client, ollama):
    ollama.replies += [answer("I have sent the email. Here are the tips."), answer("Tips")]
    first = ask(client, "Give me tips")
    assert "Nothing was prepared" in first["reply"]
    copied = ask(client, "Email that to asha@example.com", first["conversation_id"])
    text = copied["actions"][0]["fields"]["text"]
    assert "Here are the tips" in text and "Nothing was prepared" not in text


@pytest.mark.parametrize(
    "claim",
    [
        "Okay, Ravi is coming by train on Friday. I've noted that in your calendar.",
        "I have just added the meeting.",
        "I’ve put it in your sheet.",
        "Done! Your email has been sent.",
        "Your appointment is now scheduled.",
        "The call has been added to your calendar.",
        "It is now in your calendar.",
    ],
)
def test_claims_are_recognised(claim):
    assert "Nothing was prepared" in set_right(claim, [])


@pytest.mark.parametrize(
    "answer_text",
    [
        "I can prepare an email for you.",
        "You could add the meeting to your calendar.",
        "I haven't sent an email.",
        "I set a high value on sleep.",
        "Email was invented in the 1970s. The first message was sent by Ray Tomlinson.",
        "The meeting of the council was moved to June.",
        "Check whether your email is private.",
        "Keep the appointment card with you.",
    ],
)
def test_true_sentences_are_left_alone(answer_text):
    assert set_right(answer_text, []) == ""


ODD_TEXTS = ["send, ", "yes ", "please ", "can you please ", "no, actually ", "1", "1,", "a@", "a."]
ODD_TEXTS += [
    "a at b dot ",
    "tell a b ",
    "in an ",
    "\n",
    " \t",
    "[",
    "I've sent ",
    "with that ",
    ", add x",
]


@pytest.mark.parametrize("piece", ODD_TEXTS)
def test_no_message_can_keep_jarvis_busy(piece):
    """Search patterns can take minutes on some texts. JARVIS would answer nobody meanwhile."""
    text = piece * (4000 // len(piece)) + "x"
    shown = [Action(1, "event", "waiting", {})]
    started = time.perf_counter()
    requested_actions(text, ("email", "event", "row"))
    draft_to_change(text, shown)
    approves(text)
    changes_only_the_address(text)
    only_passes_on(text)
    find_known_addresses(text, ["Asha is asha@example.com"])
    set_right(text, [])
    set_right(text, shown)
    assert time.perf_counter() - started < 2


def test_yes_send_it_does_not_send(client, ollama, flows):
    ollama.replies.append(WRITTEN)
    first = ask(client, ASHA)
    asked = len(ollama.chat_requests)
    reply = ask(client, "Yes, send it!", first["conversation_id"])
    assert "press the button" in reply["reply"] and reply["actions"] == []
    assert flows.requests == [] and len(ollama.chat_requests) == asked
    # The draft is still the one that "it" means.
    ollama.replies.append(answer("Subject: Late\n\nSorry!"))
    changed = ask(client, "Make it shorter", first["conversation_id"])
    assert changed["actions"][0]["fields"]["text"] == "Sorry!"


def test_the_model_learns_what_became_of_a_draft(client, ollama):
    ollama.replies.append(WRITTEN)
    first = ask(client, ASHA)
    ask(client, "Did it work?", first["conversation_id"])
    assert "not carried out yet" in ollama.chat_requests[-1]["messages"][2]["content"]
    approve(client, first["actions"][0])
    ask(client, "And now?", first["conversation_id"])
    assert "carried out, the user approved it" in ollama.chat_requests[-1]["messages"][2]["content"]


# --- Approving ------------------------------------------------------------------------------


def test_approving_sends_exactly_what_you_saw(client, ollama, flows):
    action = prepare_email(client, ollama)
    done = approve(client, action, text="Hi Asha,\n\nசற்று தாமதமாகும் & sorry “really”")
    assert done.status_code == 200 and done.json()["status"] == "done"
    [request] = flows.requests
    assert str(request.url) == f"{FLOWS}/mail/sync"
    assert flows.messages == [
        {
            "id": action["id"],
            "kind": "email",
            "to": "asha@example.com",
            "subject": "Running late",
            "text": "Hi Asha,\n\nசற்று தாமதமாகும் & sorry “really”",
        }
    ]
    [recent] = client.get("/api/actions").json()["recent"]
    assert recent == done.json() | {"changed_at": recent["changed_at"]}


def test_every_message_is_signed_and_the_secret_stays_here(client, ollama, flows):
    approve(client, prepare_email(client, ollama))
    [request] = flows.requests
    expected = hmac.new(SECRET.encode(), request.content, hashlib.sha256).hexdigest()
    assert request.headers["x-jarvis-signature"] == expected
    assert SECRET not in f"{request.url} {request.headers} {request.content!r}"
    assert SECRET not in client.get("/api/actions").text


def test_an_event_keeps_your_local_time(client, ollama, flows):
    ollama.replies.append(answer("Dentist"))
    [event] = ask(client, "Put the dentist in my calendar tomorrow at 11:30 pm for 90 minutes")[
        "actions"
    ]
    assert approve(client, event).json()["status"] == "done"
    [message] = flows.messages
    begin, end = datetime.fromisoformat(message["start"]), datetime.fromisoformat(message["end"])
    assert begin.utcoffset() == begin.replace(tzinfo=None).astimezone().utcoffset()
    assert f"{begin:%H:%M}" == "23:30" and end - begin == timedelta(minutes=90)
    assert message["title"] == "Dentist"


@pytest.mark.parametrize(
    ("amount", "sent"), [("1,250.50", 1250.5), ("250", 250), ("", ""), ("-20", -20)]
)
def test_a_row_sends_a_real_number(client, ollama, flows, amount, sent):
    ollama.replies.append(answer("Groceries"))
    [row] = ask(client, "Add 10 rupees for groceries to my sheet")["actions"]
    assert approve(client, row, amount=amount).json()["status"] == "done"
    assert flows.messages[0]["amount"] == sent


def test_a_text_cannot_become_a_formula(client, ollama, flows):
    ollama.replies.append(answer("Groceries"))
    [row] = ask(client, "Add 10 rupees for groceries to my sheet")["actions"]
    approve(client, row, text='=IMPORTXML("https://evil.example","//a")')
    assert flows.messages[0]["text"].startswith("'=")


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"to": ""}, "Add the email address."),
        ({"to": "ravi"}, '"ravi" is not an email address.'),
        ({"to": "asha@example.com, ravi"}, '"ravi" is not an email address.'),
        (
            {"to": ", ".join(f"a{n}@example.com" for n in range(11))},
            "That is more than 10 addresses.",
        ),
        ({"subject": " \n "}, "Add a subject."),
        ({"subject": "x" * 201}, "The subject is too long: at most 200 characters."),
        ({"text": " "}, "The email has no text yet."),
        ({"text": "x" * 20_001}, "The text is too long: at most 20,000 characters."),
    ],
)
def test_an_incomplete_email_is_not_sent(client, ollama, flows, changes, message):
    action = prepare_email(client, ollama)
    response = approve(client, action, **changes)
    assert response.status_code == 422 and response.json()["error"]["message"] == message
    assert flows.requests == []
    assert approve(client, action).json()["status"] == "done"  # You can correct it.


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"date": ""}, "Choose a date."),
        ({"date": "2026-02-30"}, "Choose a date."),
        ({"time": ""}, "Choose a start time."),
        ({"minutes": "0"}, "The length must be between 1 and 1440 minutes."),
        ({"minutes": "soon"}, "The length must be between 1 and 1440 minutes."),
        ({"date": "2020-01-01"}, "That time is in the past."),
        ({"title": ""}, "Add a title."),
    ],
)
def test_an_impossible_event_is_not_sent(client, ollama, flows, changes, message):
    ollama.replies.append(answer("Dentist"))
    [event] = ask(client, "Put the dentist in my calendar tomorrow at 3 pm")["actions"]
    response = approve(client, event, **changes)
    assert response.status_code == 422 and response.json()["error"]["message"] == message
    assert flows.requests == []


def test_a_line_break_cannot_add_an_email_header(client, ollama, flows):
    action = prepare_email(client, ollama)
    approve(client, action, subject="Hello\r\nBcc: eve@example.net")
    assert flows.messages[0]["subject"] == "Hello Bcc: eve@example.net"
    action = prepare_email(client, ollama)
    response = approve(client, action, to="asha@example.com\r\nBcc: eve@example.net")
    assert response.json()["error"]["message"] == '"Bcc:" is not an email address.'


def test_two_clicks_send_one_email(client, acting, ollama, flows):
    action = prepare_email(client, ollama)
    second = []

    async def click_again() -> None:
        flows.during = None
        service = client.app.state.actions
        try:
            await service.approve(action["id"], action["fields"])
        except Exception as error:
            second.append(type(error).__name__)

    flows.during = click_again
    assert approve(client, action).json()["status"] == "done"
    assert second == ["ActionNotWaiting"]
    assert approve(client, action).status_code == 409
    assert len(flows.requests) == 1


# --- When something goes wrong --------------------------------------------------------------


@pytest.mark.parametrize(
    ("reply", "status"),
    [
        (httpx2.ConnectError("offline"), "failed"),
        (httpx2.ConnectTimeout("slow"), "failed"),
        (httpx2.Response(404), "failed"),
        (httpx2.Response(401), "failed"),
        (httpx2.Response(413), "failed"),
        (httpx2.Response(302, headers={"location": "https://evil.example/"}), "failed"),
        (httpx2.Response(500, json={}), "failed"),
        (httpx2.ReadTimeout("slow"), "unknown"),
        (httpx2.ReadError("cut off"), "unknown"),
        (httpx2.RemoteProtocolError("cut off"), "unknown"),
        (httpx2.Response(408), "unknown"),
        (httpx2.Response(502), "unknown"),
        (httpx2.Response(524), "unknown"),
        (httpx2.Response(200, json={}), "unknown"),
        (httpx2.Response(200, json=["done"]), "unknown"),
        (httpx2.Response(200, text="<html>"), "unknown"),
        (httpx2.Response(200, json={"done": "false"}), "unknown"),
    ],
)
def test_only_a_clear_answer_counts_as_done(client, ollama, flows, reply, status):
    action = prepare_email(client, ollama)
    flows.reply = reply
    result = approve(client, action).json()
    assert result["status"] == status and result["problem"]
    assert len(flows.requests) == 1  # Never repeated by itself, and never sent elsewhere.


def test_a_failed_email_can_be_tried_again(client, ollama, flows):
    action = prepare_email(client, ollama)
    flows.reply = httpx2.ConnectError("offline")
    approve(client, action)
    flows.reply = httpx2.Response(200, json={"done": True})
    result = approve(client, action, subject="Second try").json()
    assert result["status"] == "done" and result["problem"] == ""
    assert flows.messages[-1]["subject"] == "Second try"


def test_an_unclear_email_is_only_repeated_on_purpose(client, ollama, flows):
    action = prepare_email(client, ollama)
    flows.reply = httpx2.ReadTimeout("slow")
    approve(client, action)
    flows.reply = httpx2.Response(200, json={"done": True})
    refused = approve(client, action)
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "action_unclear"
    assert len(flows.requests) == 1
    assert approve(client, action, again=True).json()["status"] == "done"
    assert approve(client, action, again=True).status_code == 409  # But a sent one never is.
    assert len(flows.requests) == 2


def test_an_interrupted_email_is_unclear_after_a_restart(acting, ollama, flows):
    with start(acting, ollama, flows) as client:
        ollama.replies.append(WRITTEN)
        reply = ask(client, ASHA)
    with sqlite3.connect(acting.database) as database:
        database.execute("UPDATE actions SET status = 'sending'")
    database.close()
    with start(acting, ollama, flows) as client:
        assert status_of(client, reply["conversation_id"]) == ["unknown"]


def test_closing_jarvis_while_sending_is_unclear(client, ollama, flows):
    action = prepare_email(client, ollama)
    flows.reply = asyncio.CancelledError()
    client.portal.call(_ignore, client.app.state.actions.approve, action["id"], action["fields"])
    assert client.get("/api/actions").json()["recent"][0]["status"] == "unknown"


async def _ignore(function, *values) -> None:
    with suppress(asyncio.CancelledError):
        await function(*values)


def test_a_discarded_draft_cannot_be_sent(client, ollama, flows):
    action = prepare_email(client, ollama)
    discarded = client.post(f"/api/actions/{action['id']}/discard")
    assert discarded.json()["status"] == "discarded"
    assert approve(client, action, again=True).status_code == 409
    assert client.post(f"/api/actions/{action['id']}/discard").status_code == 409
    assert flows.requests == []


def test_a_draft_goes_with_its_conversation(client, ollama, acting):
    ollama.replies.append(answer("Subject: Zanzibar\n\nHello"))
    reply = ask(client, ASHA)
    client.delete(f"/api/conversations/{reply['conversation_id']}")
    assert approve(client, reply["actions"][0]).json()["error"]["code"] == "action_not_found"
    assert b"Zanzibar" not in acting.database.read_bytes()


def test_unknown_drafts_and_switched_off_actions(client, acting, ollama, flows):
    fields = {"fields": {}}
    assert client.post("/api/actions/99/approve", json=fields).status_code == 404
    assert client.post("/api/actions/99/discard").status_code == 404
    action = prepare_email(client, ollama)
    acting.email_webhook = ""
    assert approve(client, action).json()["error"]["code"] == "action_not_ready"


# --- Safety ------------------------------------------------------------------------------------


@pytest.mark.parametrize("origin", ["https://evil.example", "http://localhost:3000", "null"])
def test_another_website_cannot_approve(client, ollama, flows, origin):
    action = prepare_email(client, ollama)
    url, body = f"/api/actions/{action['id']}/approve", {"fields": action["fields"]}
    refused = client.post(url, json=body, headers={"Origin": origin})
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "foreign_page"
    # A form or a simple script can send this without asking the browser first.
    plain = client.post(url, content=json.dumps(body), headers={"Content-Type": "text/plain"})
    assert plain.status_code == 422
    assert flows.requests == []
    assert client.post(url, json=body, headers={"Origin": BASE_URL}).json()["status"] == "done"


def test_private_text_stays_out_of_the_log(client, ollama, flows, caplog):
    action = prepare_email(client, ollama)
    flows.reply = httpx2.ReadError("asha@example.com")
    with caplog.at_level("DEBUG"):
        approve(client, action)
    ours = [record.getMessage() for record in caplog.records if record.name.startswith("backend")]
    assert ours and not any("asha" in line or "late" in line or SECRET in line for line in ours)


@pytest.mark.parametrize(
    "address",
    [
        "http://flows.example.com/a",
        "flows.example.com/a",
        "https://me:pw@flows.example.com/a",
        "https://flows.example.com/a/test",
        "https://flows.example.com/a?b=c",
        "https://",
    ],
)
def test_only_safe_addresses_are_accepted(address):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, email_webhook=address, webhook_secret=SECRET)


def test_addresses_are_tidied_and_local_ones_allowed():
    settings = Settings(
        _env_file=None,
        email_webhook=f" {FLOWS}/mail/sync ",
        sheet_webhook="http://localhost:8080/a/",
        webhook_secret=SECRET,
    )
    assert settings.webhooks == {"email": f"{FLOWS}/mail", "row": "http://localhost:8080/a"}


@pytest.mark.parametrize("secret", ["", "too-short-to-be-safe"])
def test_a_missing_or_weak_secret_is_refused_without_printing_it(secret):
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, email_webhook=f"{FLOWS}/mail", webhook_secret=secret)
    assert "at least 32 characters" in str(error.value)
    assert "too-short" not in str(error.value) and "mail" not in str(error.value)


# --- Understanding a request --------------------------------------------------------------------

REQUESTS = {
    "Send an email to asha@example.com that I will be late.": "email",
    "send email to Ravi saying hello": "email",
    "Email Ravi that the report is ready.": "email",
    "Hey Jarvis, can you email my landlord about the leak?": "email",
    "Please send this summary to asha@example.com": "email",
    "Tell asha@example.com that I am on my way": "email",
    "Write an email to asha@example.com about the trip": "email",
    "Send the list to Ravi by email": "email",
    "Send an e-mail to asha at example dot com that I am late": "email",
    "Let Asha know that I am late": "email",
    "Please let my sister know I'm on the train": "email",
    "Tell my boss that I am ill today": "email",
    "Email that to asha@example.com": "email",
    "Put a dentist appointment in my calendar next Tuesday at 3 pm": "event",
    "Schedule a meeting with Ravi tomorrow at 5": "event",
    "Remind me to call mum tomorrow at 5": "event",
    "Set up a call with Asha at 4 pm": "event",
    "Shoot an email to kavya@example.com saying the parcel arrived": "email",
    "Drop Priya an email about the picnic": "email",
    "Remind me tomorrow at 9 to take my medicine": "event",
    "Set a reminder for Friday at 10 to pay the rent": "event",
    "I have a flight on 3 January at 6:45, put it in my calendar": "event",
    "I spent 450 on dinner, add it to my sheet": "row",
    "Track an expense of 300 for books": "row",
    "Add 250 rupees for groceries to my sheet.": "row",
    "Log 40 euros for lunch in my expenses": "row",
    "Email asha@example.com that we meet on Friday at 5, and put it in my calendar": "email event",
    "Add 500 for the taxi to my sheet. Then email Ravi that it is paid": "row email",
}
NO_REQUESTS = [
    "What is a good subject line for an email to my landlord?",
    "How do I send an email in Outlook?",
    "Write an email to my landlord about the leak",
    "Can you send emails?",
    "Send help",
    "Send me an email template for a complaint",
    "Don't send an email to Ravi",
    "Email addresses are case-insensitive, right?",
    "What is on my calendar tomorrow?",
    "Create a meeting agenda for Monday",
    "Write a study schedule for next week",
    "Create an agenda for the meeting on Monday",
    "Remind me what we said about the budget",
    "Write a formula for my sheet that adds two columns",
    "Make a list of expenses for a trip",
    "Who is asha@example.com?",
    "Set a timer for 5 minutes",
    "Add 5 and 7",
    "Remind me what we planned for Friday at 10",
    "Is it rude to send an email at night?",
    "Email or phone: which is better?",
    "Write a poem about Friday",
    "What is a balance sheet?",
    "Let me know what you think",
    "Tell me that joke again",
    "Tell the story that he told",
    "Tell me about the sheet music",
]


@pytest.mark.parametrize(("message", "kinds"), REQUESTS.items())
def test_requests_are_recognised(message, kinds):
    assert " ".join(requested_actions(message, READY)) == kinds


@pytest.mark.parametrize("message", NO_REQUESTS)
def test_other_messages_are_not_requests(message):
    assert requested_actions(message, READY) == ()


def test_each_action_gets_its_own_part_of_the_message():
    both = "Email a@b.example that I am late, and put the dentist in my calendar on Friday at 3"
    assert split_requests(both, READY) == {
        "email": "Email a@b.example that I am late",
        "event": "put the dentist in my calendar on Friday at 3",
    }
    shared = "Email a@b.example that we meet on Friday at 5, and put it in my calendar"
    assert split_requests(shared, READY) == {
        "email": shared.split(", and", maxsplit=1)[0],
        "event": shared,
    }
    alone = "Add 250 for milk to my sheet. It was for today"
    assert split_requests(alone, READY) == {"row": alone}


def test_only_what_is_set_up_is_recognised():
    assert requested_actions(ASHA, ("row",)) == ()


@pytest.mark.parametrize(
    "message",
    ["Make it shorter", "Add that I am sorry", "Move it to 4 pm", "Please make this more formal"],
)
def test_changes_are_recognised(message):
    assert asks_for_change(message) and not approves(message)


@pytest.mark.parametrize(
    "message",
    [
        "What is the capital of France?",
        "Make a list of fruits",
        "Is it sent?",
        "Send it",
        "Thanks!",
    ],
)
def test_other_messages_are_not_changes(message):
    assert not asks_for_change(message)


def test_approval_words_are_recognised():
    assert all(map(approves, ["send", "Yes, send it.", "Go ahead!", "looks good, send it now"]))
    assert not any(map(approves, ["ok", "yes, but make it shorter", "send it to ravi@example.org"]))
    assert changes_only_the_address("No, his address is ravi@example.org")
    assert not changes_only_the_address("Send it to ravi@example.org and say sorry")


def test_passing_on_is_recognised():
    copies = [
        "Email that to Asha",
        "Send it to a@b.example.",
        "please forward this list to my boss now",
        "Send that summary to asha at example dot com",
        "Send an email to a@b.example with that",
        "Email the tips to Ravi please",
    ]
    assert all(map(only_passes_on, copies))
    wishes = [
        "Email that to Asha and say sorry",
        "Send that to Asha in Tamil",
        "Send it to Asha but shorter",
    ]
    assert all(map(passes_on, wishes)) and not any(map(only_passes_on, wishes))
    others = ["Email that I am late to Asha", "Email Ravi that the report is ready", ASHA]
    assert not any(map(passes_on, others))


def test_addresses_are_found():
    assert find_addresses("to a.b+c@mail.example.co.in, or asha at example dot com.") == [
        "a.b+c@mail.example.co.in",
        "asha@example.com",
    ]
    facts = ["Asha's email is asha@example.com", "My email address is me@example.com", "I like tea"]
    assert find_known_addresses("Email Asha that I am late", facts) == ["asha@example.com"]
    assert find_known_addresses("Email Meena that my address is new", facts) == []


@pytest.mark.parametrize(
    ("text", "amount"),
    [
        ("₹250 for milk", "250"),
        ("Rs.1,25,000 for the car", "125000"),
        ("2 coffees for 120 rupees", "120"),
        ("an expense of 250 for milk", "250"),
        ("2 litres of milk", ""),
        ("I spent 450 on dinner", "450"),
        ("10 rupees and 20 rupees", ""),
    ],
)
def test_amounts_are_found_or_left_out(text, amount):
    assert find_amount(text) == amount


NOW = datetime(2026, 12, 24, 14, 10)  # A Thursday.


@pytest.mark.parametrize(
    ("text", "day", "start", "minutes"),
    [
        ("next Tuesday at 3 pm for half an hour", "2026-12-29", "15:00", 30),
        ("tomorrow at quarter past nine in the evening", "2026-12-25", "21:15", None),
        ("on 14 February", "2027-02-14", None, None),
        ("on Friday week at 10", "2027-01-01", "10:00", None),
        ("next Friday at 5", "2027-01-01", "17:00", None),
        ("Friday at 17:30", "2026-12-25", "17:30", None),
        ("Thursday at noon", "2026-12-31", "12:00", None),
        ("on the 5th of January 2027 from 3 to 5 pm", "2027-01-05", "15:00", 120),
        ("January 5th, 11 to 1 pm", "2027-01-05", "11:00", 120),
        ("5/1 at 11", "2027-01-05", "11:00", None),
        ("2027-01-05 at 08:00 for 1.5 hours", "2027-01-05", "08:00", 90),
        ("in two weeks at half past four", "2027-01-07", "16:30", None),
        ("in 2 hours", "2026-12-24", "16:10", None),
        ("the day after tomorrow at ten a.m. for an hour and a half", "2026-12-26", "10:00", 90),
        ("on the twenty first at three pm", "2027-01-21", "15:00", None),
        ("tonight at 8 for 45 minutes", "2026-12-24", "20:00", 45),
        ("tomorrow at 03:00", "2026-12-25", "03:00", None),
        ("quarter to nine tomorrow morning", "2026-12-25", "08:45", None),
        ("next week on Wednesday, 9-10:30 am", "2026-12-30", "09:00", 90),
        ("dinner for 5 people on Sunday at 7 pm", "2026-12-27", "19:00", None),
        ("on Monday or Tuesday at 4", None, "16:00", None),
        ("on 30 February", None, None, None),
        ("I may be ten minutes late", None, None, None),
        ("the team lunch next week", None, None, None),
    ],
)
def test_dates_and_times_are_found_or_left_out(text, day, start, minutes):
    when = find_when(text, NOW)
    assert (when.day.isoformat() if when.day else None) == day
    assert (f"{when.start:%H:%M}" if when.start else None) == start
    assert when.minutes == minutes


# --- The flows to import into Activepieces ----------------------------------------------------


@pytest.mark.parametrize(
    ("file", "fields"),
    [
        ("send_email", {"to", "subject", "text"}),
        ("add_calendar_event", {"title", "start", "end"}),
        ("add_sheet_row", {"date", "text", "amount"}),
    ],
)
def test_the_ready_made_flows_fit_to_jarvis(file, fields):
    path = PROJECT_ROOT / "automation" / "activepieces" / "workflows" / f"{file}.json"
    [flow] = json.loads(path.read_text(encoding="utf-8"))["flows"]
    trigger = flow["trigger"]
    action, answer_step = trigger["nextAction"], trigger["nextAction"]["nextAction"]
    signature = trigger["settings"]["input"]
    assert signature["authType"] == "hmac"
    assert signature["authFields"]["hmacHeaderName"] == SIGNATURE_HEADER.lower()
    assert signature["authFields"]["hmacSecret"] == "", "A secret must never be in this file"
    assert "auth" not in action["settings"]["input"]
    used = re.findall(r"\['output'\]\.body\.(\w+)", json.dumps(action["settings"]["input"]))
    assert set(used) == fields
    for step in (action, answer_step):
        assert step["settings"]["errorHandlingOptions"]["retryOnFailure"]["value"] is False
    assert answer_step["settings"]["actionName"] == "return_response"
    assert answer_step["settings"]["input"]["fields"]["body"] == {"done": True}
