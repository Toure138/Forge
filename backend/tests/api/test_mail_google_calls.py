"""The complete workflow calls only Gmail's two read operations (T020)."""

from tests.api.analyst import data_of, events_of
from tests.api.test_mail_runs import approve, waiting
from tests.fakes.gmail import GMAIL_HOST, MESSAGES_PATH


def test_only_read_operations(drive_world, fake_google):
    world = drive_world
    _, carole, shown, _ = waiting(world, fake_google)
    account = world.google_account(world.carole)
    before = dict(fake_google.gmail.mailboxes[account.sub])
    kept = shown["approval"]["emails"][:1]
    result = data_of(events_of(approve(carole, shown, kept)), "final")
    assert result["email_sources"]
    requests = fake_google.gmail.requests
    searches = [request for request in requests if request.url.path == MESSAGES_PATH]
    assert len(searches) == 1
    assert searches[0].url.params["maxResults"] == "12"
    assert (
        searches[0].url.params["q"]
        == f'after:{int(world.now.timestamp()) - 7 * 86400} -in:draft "contrat" "acme"'
    )
    for request in requests:
        assert request.method == "GET" and request.url.host == GMAIL_HOST
        if request.url.path != MESSAGES_PATH:
            assert request.url.path.startswith(MESSAGES_PATH + "/")
            assert "/" not in request.url.path.removeprefix(MESSAGES_PATH + "/")
            assert request.url.params["format"] in ("metadata", "full")
    assert fake_google.gmail.mailboxes[account.sub] == before
