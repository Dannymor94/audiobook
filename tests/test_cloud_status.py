from urllib.error import HTTPError, URLError
import pytest
from audiobook.cloud_status import parse_status, observe, next_action, require_stop_ack


@pytest.mark.parametrize("raw", [{},None,[],{"status":None},{"status":0},{"status":False},
                                {"status":"UNKNOWN"},{"status":"future"},{"status":""}])
def test_ambiguous_never_inferred_queued(raw):
    assert parse_status(raw)=="unknown"


@pytest.mark.parametrize("wire,expected", [("QUEUED","queued"),("running","running"),
    ("COMPLETE","complete"),("ERROR","error"),("CANCEL_ACKNOWLEDGED","cancelacknowledged"),
    ("CANCEL_REQUESTED","cancelrequested")])
def test_explicit_wire_state(wire,expected):
    assert parse_status({"status":wire})==expected


@pytest.mark.parametrize("exc",[HTTPError("https://example.invalid",403,"",{},None),
    URLError("temporary"),TimeoutError(),ValueError(),RuntimeError()])
def test_transport_errors_ambiguous(exc):
    def fetch():
        raise exc
    assert observe(fetch)==("unknown",{})


def test_unknown_does_not_cancel_immediately_or_reset_deadline():
    assert next_action("unknown",0)=="poll"
    assert next_action("unknown",89)=="poll"
    assert next_action("unknown",90)=="stop"


def test_running_then_unknown_does_not_reset_runtime():
    assert next_action("running",20,first_running_at=20)=="poll"
    assert next_action("unknown",79,first_running_at=20)=="poll"
    assert next_action("unknown",80,first_running_at=20)=="stop"


def test_terminal_wins_and_absolute_cap():
    assert next_action("complete",180,first_running_at=90)=="terminal"
    assert next_action("unknown",150,first_running_at=149)=="stop"
    assert next_action("cancelrequested",90)=="stop"


def test_empty_to_running_to_complete():
    states=[observe(lambda raw=raw:raw)[0] for raw in [{},{"status":"RUNNING"},{"status":"COMPLETE"}]]
    assert states==["unknown","running","complete"]
    assert [next_action(state,t,first_running_at=3 if t>=3 else None)
            for state,t in zip(states,[0,3,6])]==["poll","poll","terminal"]


@pytest.mark.parametrize("raw",[{},{"errorMessage":""},{"error_message":None}])
def test_stop_ack_is_not_terminal(raw):
    assert require_stop_ack(raw)=="accepted_unverified"


@pytest.mark.parametrize("raw",[None,[],{"errorMessage":"denied"},{"error_message":"denied"},
    {"error":"failed"},{"code":403},{"code":"200"},{"errorMessage":False}])
def test_stop_ack_rejects_logical_errors(raw):
    with pytest.raises(RuntimeError,match="STOP_"):
        require_stop_ack(raw)
