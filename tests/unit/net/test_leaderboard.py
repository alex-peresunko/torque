"""The leaderboard client against a tiny in-process HTTP stub of the server."""

import json
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar

import pytest

from tests.factories import make_buggy
from torque.domain.sharing import Challenge, encode_challenge
from torque.net.leaderboard import (
    BoardLoaded,
    ChallengeLoaded,
    Leaderboard,
    LeaderboardClient,
    LeaderboardError,
    Reply,
    Submitted,
)


def _challenge(distance: float = 120.0) -> Challenge:
    return Challenge(
        design=make_buggy(),
        seed=77,
        nickname="alice",
        distance_m=distance,
        time_s=30,
        created_at=datetime(2026, 12, 13, tzinfo=UTC),
    )


class _Stub(BaseHTTPRequestHandler):
    seen: ClassVar[list[tuple[str, str, dict[str, Any] | None, str | None]]] = []
    delay_s: ClassVar[float] = 0.0

    def log_message(self, *_args: object) -> None:
        pass

    def _reply(self, status: int, body: object) -> None:
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        time.sleep(self.delay_s)
        self.seen.append(("GET", self.path, None, self.headers.get("Authorization")))
        if self.path.startswith("/v1/leaderboard?"):
            entries = [
                {"rank": 1, "nickname": "bob", "distance_m": 300.0, "time_s": 50.0},
                {"rank": 2, "nickname": "alice", "distance_m": 120.0, "time_s": 30.0},
            ]
            self._reply(200, {"seed": 77, "entries": entries})
        elif self.path == "/v1/results/77/alice%20b":
            self._reply(200, {"code": encode_challenge(_challenge())})
        elif self.path == "/v1/results/77/junk":
            self._reply(200, {"code": "TQC1:nope"})
        elif self.path == "/v1/garbled":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"<html>")
        else:
            self._reply(404, {"error": "no such result"})

    def do_POST(self) -> None:
        length = int(self.headers["Content-Length"])
        body = json.loads(self.rfile.read(length))
        self.seen.append(("POST", self.path, body, self.headers.get("Authorization")))
        if self.headers.get("Authorization") == "Bearer taken":
            self._reply(403, {"error": 'the nickname "alice" is taken'})
        else:
            self._reply(200, {"stored": True, "best_m": 120.0, "rank": 2})


@pytest.fixture
def server() -> Iterator[str]:
    _Stub.seen = []
    _Stub.delay_s = 0.0
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Stub)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def test_submit_sends_the_challenge_code_with_the_token(server: str) -> None:
    receipt = LeaderboardClient(server).submit("secret-token", _challenge())
    assert receipt.stored
    assert receipt.rank == 2
    method, path, body, auth = _Stub.seen[-1]
    assert (method, path, auth) == ("POST", "/v1/results", "Bearer secret-token")
    assert body is not None
    assert body["code"] == encode_challenge(_challenge())


def test_board_and_challenge_downloads(server: str) -> None:
    client = LeaderboardClient(server)
    entries = client.board(77)
    assert [(e.rank, e.nickname, e.distance_m) for e in entries] == [
        (1, "bob", 300.0),
        (2, "alice", 120.0),
    ]
    assert client.challenge(77, "alice b") == _challenge()


def test_errors_carry_the_server_reason(server: str) -> None:
    client = LeaderboardClient(server)
    with pytest.raises(LeaderboardError, match="is taken") as info:
        client.submit("taken", _challenge())
    assert info.value.status == 403
    with pytest.raises(LeaderboardError, match="no such result"):
        client.challenge(77, "nobody")
    with pytest.raises(LeaderboardError, match="could not be read"):
        client.challenge(77, "junk")
    with pytest.raises(LeaderboardError, match="garbled"):
        client._request("GET", "/v1/garbled")


def test_unreachable_and_slow_servers_fail_cleanly(server: str) -> None:
    with pytest.raises(LeaderboardError, match="unreachable"):
        LeaderboardClient("http://127.0.0.1:9", timeout=1.0).board(1)
    _Stub.delay_s = 0.5
    with pytest.raises(LeaderboardError, match="unreachable"):
        LeaderboardClient(server, timeout=0.1).board(1)


def test_only_http_urls_are_accepted() -> None:
    with pytest.raises(ValueError, match="http"):
        LeaderboardClient("file:///etc/passwd")


def _wait_for(board: Leaderboard, count: int) -> list[Reply]:
    got: list[Reply] = []
    deadline = time.monotonic() + 5.0
    while len(got) < count and time.monotonic() < deadline:
        got += board.replies()
        time.sleep(0.01)
    return got


def test_background_calls_report_through_replies(server: str) -> None:
    board = Leaderboard(LeaderboardClient(server))
    assert board.enabled
    board.submit("tok", _challenge())
    board.fetch_board(77)
    board.fetch_challenge(77, "nobody")
    replies = _wait_for(board, 3)
    board.close()
    submitted, loaded, missing = replies
    assert isinstance(submitted, Submitted)
    assert submitted.receipt is not None
    assert isinstance(loaded, BoardLoaded)
    assert loaded.entries is not None
    assert len(loaded.entries) == 2
    assert isinstance(missing, ChallengeLoaded)
    assert missing.challenge is None
    assert missing.error == "no such result"


def test_disabled_leaderboard_ignores_calls() -> None:
    board = Leaderboard(None)
    assert not board.enabled
    board.fetch_board(1)
    board.submit("tok", _challenge())
    assert board.replies() == []


def test_replies_of_the_wrong_shape_are_errors(
    server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = LeaderboardClient(server)
    monkeypatch.setattr(client, "_request", lambda *_a, **_k: {"entries": [{"rank": "x"}]})
    with pytest.raises(LeaderboardError, match="does not understand"):
        client.board(1)
    with pytest.raises(LeaderboardError, match="does not understand"):
        client.submit("tok", _challenge())
