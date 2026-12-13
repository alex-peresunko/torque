"""Client for the online leaderboard (see ``server/``), plus a non-blocking wrapper for scenes.

Results are uploaded as ``TQC1`` challenge codes, so anyone can download a result and replay
it to check it, or race it as a ghost.
"""

from __future__ import annotations

import json
import queue
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from torque.domain.sharing import Challenge, SharingError, decode_challenge, encode_challenge

TIMEOUT_S = 5.0
MAX_RESPONSE_BYTES = 512 * 1024


class LeaderboardError(RuntimeError):
    """The leaderboard could not be reached, or refused the request (message is for players)."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True, slots=True)
class BoardEntry:
    rank: int
    nickname: str
    distance_m: float
    time_s: float
    game_version: str


@dataclass(frozen=True, slots=True)
class SubmitReceipt:
    stored: bool
    """False when the player already had a better run on this track."""
    best_m: float
    rank: int


class LeaderboardClient:
    """Blocking HTTP client. Use :class:`Leaderboard` from the game loop."""

    def __init__(
        self, base_url: str, *, timeout: float = TIMEOUT_S, user_agent: str = "torque"
    ) -> None:
        if urllib.parse.urlsplit(base_url).scheme not in {"http", "https"}:
            raise ValueError(f"leaderboard URL must be http(s): {base_url!r}")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.user_agent = user_agent

    def submit(self, token: str, challenge: Challenge) -> SubmitReceipt:
        data = self._request("POST", "/v1/results", {"code": encode_challenge(challenge)}, token)
        with _reading_reply():
            return SubmitReceipt(
                stored=bool(data["stored"]), best_m=float(data["best_m"]), rank=int(data["rank"])
            )

    def board(self, seed: int, limit: int = 20) -> list[BoardEntry]:
        query = urllib.parse.urlencode({"seed": seed, "limit": limit})
        data = self._request("GET", f"/v1/leaderboard?{query}")
        with _reading_reply():
            return [
                BoardEntry(
                    rank=int(e["rank"]),
                    nickname=str(e["nickname"]),
                    distance_m=float(e["distance_m"]),
                    time_s=float(e["time_s"]),
                    game_version=str(e.get("game_version", "")),
                )
                for e in data["entries"]
            ]

    def challenge(self, seed: int, nickname: str) -> Challenge:
        name = urllib.parse.quote(nickname, safe="")
        data = self._request("GET", f"/v1/results/{seed}/{name}")
        try:
            return decode_challenge(str(data.get("code", "")))
        except SharingError as exc:
            raise LeaderboardError(f"their run could not be read: {exc}") from exc

    def _request(
        self, method: str, path: str, body: dict[str, Any] | None = None, token: str | None = None
    ) -> dict[str, Any]:
        headers = {"Accept": "application/json", "User-Agent": self.user_agent}
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(
            self.base_url + path, data=payload, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            raise LeaderboardError(_server_message(exc), exc.code) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise LeaderboardError("the online leaderboard is unreachable") from exc
        if len(raw) > MAX_RESPONSE_BYTES:
            raise LeaderboardError("the leaderboard sent too much data")
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise LeaderboardError("the leaderboard sent a garbled reply") from exc
        if not isinstance(data, dict):
            raise LeaderboardError("the leaderboard sent a garbled reply")
        return data


@contextmanager
def _reading_reply() -> Iterator[None]:
    """Turn a reply of the wrong shape into a :class:`LeaderboardError`."""
    try:
        yield
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise LeaderboardError(
            "the leaderboard sent a reply this game does not understand"
        ) from exc


def _server_message(exc: urllib.error.HTTPError) -> str:
    try:
        message = json.loads(exc.read(4096)).get("error")
    except ValueError, AttributeError, OSError:
        message = None
    return str(message) if message else f"the leaderboard said no (HTTP {exc.code})"


# ---- non-blocking wrapper ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Submitted:
    seed: int
    receipt: SubmitReceipt | None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class BoardLoaded:
    seed: int
    entries: list[BoardEntry] | None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class ChallengeLoaded:
    seed: int
    nickname: str
    challenge: Challenge | None
    error: str | None = None


Reply = Submitted | BoardLoaded | ChallengeLoaded


class Leaderboard:
    """Runs leaderboard calls on a background thread; the game polls :meth:`replies` each frame.

    Disabled (every call ignored) when no server is configured."""

    def __init__(self, client: LeaderboardClient | None) -> None:
        self.client = client
        self._replies: queue.SimpleQueue[Reply] = queue.SimpleQueue()
        self._pool: ThreadPoolExecutor | None = None

    @property
    def enabled(self) -> bool:
        return self.client is not None

    def submit(self, token: str, challenge: Challenge) -> None:
        if (client := self.client) is None:
            return
        seed = challenge.seed

        def call() -> Reply:
            try:
                return Submitted(seed, client.submit(token, challenge))
            except LeaderboardError as exc:
                return Submitted(seed, None, str(exc))

        self._run(call)

    def fetch_board(self, seed: int, limit: int = 20) -> None:
        if (client := self.client) is None:
            return

        def call() -> Reply:
            try:
                return BoardLoaded(seed, client.board(seed, limit))
            except LeaderboardError as exc:
                return BoardLoaded(seed, None, str(exc))

        self._run(call)

    def fetch_challenge(self, seed: int, nickname: str) -> None:
        if (client := self.client) is None:
            return

        def call() -> Reply:
            try:
                return ChallengeLoaded(seed, nickname, client.challenge(seed, nickname))
            except LeaderboardError as exc:
                return ChallengeLoaded(seed, nickname, None, str(exc))

        self._run(call)

    def replies(self) -> list[Reply]:
        """Everything that finished since the last call."""
        out: list[Reply] = []
        while True:
            try:
                out.append(self._replies.get_nowait())
            except queue.Empty:
                return out

    def close(self) -> None:
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None

    def _run(self, call: Any) -> None:
        if self._pool is None:
            self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="leaderboard")
        future: Future[Reply] = self._pool.submit(call)
        future.add_done_callback(lambda f: self._replies.put(f.result()))
