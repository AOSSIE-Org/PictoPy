from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Iterator, List, Optional

import pytest

from app.receive import registry
from app.receive.registry import (
    ReceiveSession,
    ReceiveState,
    receive_registry_answer,
    receive_registry_create,
    receive_registry_current,
    receive_registry_end,
    receive_registry_for_phone,
    receive_registry_pair,
    receive_registry_request,
    receive_registry_touch,
)

KEY = "a" * 64
OTHER_KEY = "b" * 64


@pytest.fixture(autouse=True)
def no_session(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(registry, "_session", None)
    yield


def _create() -> ReceiveSession:
    session = receive_registry_create()
    assert session is not None
    return session


def _wrong_codes(session: ReceiveSession, count: int) -> List[str]:
    return [f"{(int(session.code) + n) % 10_000:04d}" for n in range(1, count + 1)]


def _pair(session: ReceiveSession, key: str = KEY) -> Optional[ReceiveSession]:
    return receive_registry_pair(session.token, session.code, key, "iPhone")


def _state() -> ReceiveState:
    session = receive_registry_current()
    assert session is not None
    return session.state


def _awaiting_accept() -> ReceiveSession:
    session = _create()
    _pair(session)
    receive_registry_request(session.token, KEY, 24, 180_000_000)
    return session


def _pass_time(monkeypatch: pytest.MonkeyPatch, minutes: float) -> None:
    later = registry._now() + timedelta(minutes=minutes)
    monkeypatch.setattr(registry, "_now", lambda: later)


class TestPause:
    def _is_paused(self) -> bool:
        session = receive_registry_current()
        assert session is not None
        return session.is_paused

    def test_a_silent_phone_pauses_the_transfer_until_it_is_back(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session = _awaiting_accept()
        receive_registry_answer(session.id, accept=True)
        _pass_time(monkeypatch, 9 / 60)
        assert not self._is_paused()
        _pass_time(monkeypatch, 2 / 60)
        assert self._is_paused()
        assert _state() is ReceiveState.RECEIVING

        receive_registry_for_phone(session.token, KEY)
        assert not self._is_paused()

    def test_it_ends_ten_minutes_after_the_last_sign_of_life(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session = _awaiting_accept()
        receive_registry_answer(session.id, accept=True)
        _pass_time(monkeypatch, 9)
        receive_registry_for_phone(session.token, KEY)
        _pass_time(monkeypatch, 9.9)
        assert self._is_paused()
        _pass_time(monkeypatch, 0.2)
        assert not self._is_paused()
        assert _state() is ReceiveState.EXPIRED

    def test_a_stranger_cannot_keep_it_going(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session = _awaiting_accept()
        receive_registry_answer(session.id, accept=True)
        _pass_time(monkeypatch, 1)
        receive_registry_for_phone(session.token, "f" * 64)
        receive_registry_for_phone("wrong", KEY)
        assert self._is_paused()

    def test_only_a_transfer_can_be_paused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session = _create()
        _pass_time(monkeypatch, 1)
        assert not self._is_paused()
        _pair(session)
        receive_registry_request(session.token, KEY, 1, 1)
        _pass_time(monkeypatch, 1)
        assert not self._is_paused()


class TestCreate:
    def test_every_session_has_its_own_secrets(self) -> None:
        first, second = _create(), _create()
        assert first.id != second.id
        assert first.token != second.token

    def test_the_code_is_always_four_digits(self) -> None:
        codes = [ReceiveSession().code for _ in range(500)]
        assert all(len(code) == 4 and code.isdigit() for code in codes)
        assert len(set(codes)) > 400

    def test_a_waiting_session_is_replaced_and_its_qr_code_stops_working(self) -> None:
        old, new = _create(), _create()
        assert _pair(old) is None
        assert _pair(new) is not None

    def test_a_connected_phone_is_never_cut_off(self) -> None:
        session = _create()
        _pair(session)
        assert receive_registry_create() is None
        assert receive_registry_for_phone(session.token, KEY) is not None

    def test_a_new_session_can_follow_one_that_ended(self) -> None:
        old = _create()
        _pair(old)
        receive_registry_end(old.id, ReceiveState.STOPPED)

        new = _create()
        assert new.state is ReceiveState.WAITING_FOR_PHONE
        assert receive_registry_for_phone(old.token, KEY) is None


class TestPairing:
    def test_the_right_code_lets_the_phone_in(self) -> None:
        paired = _pair(_create())
        assert paired is not None
        assert paired.state is ReceiveState.PHONE_CONNECTED
        assert paired.device_name == "iPhone"

    def test_a_wrong_code_uses_up_a_try(self) -> None:
        session = _create()
        wrong = _wrong_codes(session, 1)[0]
        # A browser may send a request twice on its own.
        for _ in range(10):
            answer = receive_registry_pair(session.token, wrong, KEY, "iPhone")
            assert answer is not None
            assert answer.device_key is None
            assert answer.tries_left == 4
        paired = _pair(session)
        assert paired is not None and paired.device_key == KEY

    def test_five_wrong_codes_end_the_session(self) -> None:
        session = _create()
        for wrong in _wrong_codes(session, 5):
            receive_registry_pair(session.token, wrong, KEY, "iPhone")
        assert _state() is ReceiveState.WRONG_CODE
        # Too late for the right one, and the phone hears why.
        answer = _pair(session)
        assert answer is not None
        assert (answer.device_key, answer.tries_left) == (None, 0)
        assert _state() is ReceiveState.WRONG_CODE

    def test_guessing_all_at_once_does_not_give_more_tries(self) -> None:
        session = _create()

        def guess(code: str) -> int:
            answer = receive_registry_pair(session.token, code, KEY, "iPhone")
            assert answer is not None and answer.device_key is None
            return answer.tries_left

        # The right one comes last.
        codes = [*_wrong_codes(session, 63), session.code]
        with ThreadPoolExecutor(max_workers=16) as pool:
            tries_left = list(pool.map(guess, codes))
        assert sorted(tries_left) == [0] * 60 + [1, 2, 3, 4]

    def test_a_wrong_link_does_not_use_up_a_try(self) -> None:
        """Otherwise anyone on the network could end the session."""
        session = _create()
        for _ in range(20):
            assert receive_registry_pair("wrong", session.code, KEY, "x") is None
        current = receive_registry_current()
        assert current is not None and current.tries_left == 5

    def test_a_second_phone_is_refused_and_the_first_is_not_affected(self) -> None:
        session = _create()
        _pair(session)
        assert _pair(session, OTHER_KEY) is None
        assert receive_registry_for_phone(session.token, OTHER_KEY) is None
        first = receive_registry_for_phone(session.token, KEY)
        assert first is not None and first.state is ReceiveState.PHONE_CONNECTED

    def test_only_one_of_two_phones_joining_together_gets_in(self) -> None:
        session = _create()
        with ThreadPoolExecutor(max_workers=16) as pool:
            answers = list(
                pool.map(lambda n: _pair(session, f"{n:064x}"), range(1, 33))
            )
        assert sum(answer is not None for answer in answers) == 1

    def test_the_same_phone_can_ask_again_after_a_lost_reply(self) -> None:
        session = _create()
        first = _pair(session)
        assert first is not None
        assert _pair(session) == first


class TestRequest:
    def test_the_desktop_learns_what_the_phone_wants_to_send(self) -> None:
        _awaiting_accept()
        session = receive_registry_current()
        assert session is not None
        assert session.state is ReceiveState.AWAITING_ACCEPT
        assert (session.file_count, session.total_bytes) == (24, 180_000_000)

    def test_the_numbers_cannot_change_once_shown(self) -> None:
        session = _awaiting_accept()
        again = receive_registry_request(session.token, KEY, 9_999, 1)
        assert again is not None and again.file_count == 24

    def test_another_phone_cannot_ask(self) -> None:
        session = _create()
        _pair(session)
        assert receive_registry_request(session.token, OTHER_KEY, 1, 1) is None
        assert _state() is ReceiveState.PHONE_CONNECTED


class TestAnswer:
    @pytest.mark.parametrize(
        ("accept", "state"),
        [(True, ReceiveState.RECEIVING), (False, ReceiveState.DECLINED)],
    )
    def test_the_phone_hears_the_answer(
        self, accept: bool, state: ReceiveState
    ) -> None:
        session = _awaiting_accept()
        receive_registry_answer(session.id, accept)
        heard = receive_registry_for_phone(session.token, KEY)
        assert heard is not None and heard.state is state

    def test_nothing_is_accepted_before_the_phone_asks(self) -> None:
        session = _create()
        _pair(session)
        answer = receive_registry_answer(session.id, accept=True)
        assert answer is not None and answer.state is ReceiveState.PHONE_CONNECTED

    def test_an_answer_meant_for_an_old_session_changes_nothing(self) -> None:
        old = _create()
        _awaiting_accept()
        assert receive_registry_answer(old.id, accept=True) is None
        assert _state() is ReceiveState.AWAITING_ACCEPT


class TestEnding:
    def test_only_the_first_reason_counts(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session = _awaiting_accept()
        receive_registry_answer(session.id, accept=False)
        stopped = receive_registry_end(session.id, ReceiveState.STOPPED)
        assert stopped is not None and stopped.state is ReceiveState.DECLINED
        _pass_time(monkeypatch, 11)
        assert _state() is ReceiveState.DECLINED

    def test_an_old_session_does_not_touch_the_new_one(self) -> None:
        old = _create()
        session = _awaiting_accept()
        receive_registry_answer(session.id, accept=True)
        assert receive_registry_touch(old.id) is False
        assert receive_registry_end(old.id, ReceiveState.STOPPED) is None
        assert _state() is ReceiveState.RECEIVING

    def test_there_may_never_have_been_a_session(self) -> None:
        assert receive_registry_current() is None
        assert receive_registry_pair("token", "0000", KEY, "iPhone") is None
        assert receive_registry_request("token", KEY, 1, 1) is None
        assert receive_registry_answer("id", accept=True) is None
        assert receive_registry_touch("id") is False
        assert receive_registry_end("id", ReceiveState.STOPPED) is None

    def test_a_qr_code_expires_after_ten_minutes(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session = _create()
        _pass_time(monkeypatch, 9.9)
        assert _state() is ReceiveState.WAITING_FOR_PHONE
        _pass_time(monkeypatch, 0.2)
        assert _pair(session) is None
        assert _state() is ReceiveState.EXPIRED

    def test_an_unanswered_request_expires_and_the_phone_is_told(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session = _awaiting_accept()
        _pass_time(monkeypatch, 10.1)
        late = receive_registry_answer(session.id, accept=True)
        assert late is not None and late.state is ReceiveState.EXPIRED
        heard = receive_registry_for_phone(session.token, KEY)
        assert heard is not None and heard.state is ReceiveState.EXPIRED

    def test_a_transfer_lasts_as_long_as_files_keep_coming(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session = _awaiting_accept()
        assert receive_registry_touch(session.id) is False
        receive_registry_answer(session.id, accept=True)
        for _ in range(20):
            _pass_time(monkeypatch, 9)
            assert receive_registry_touch(session.id) is True
        _pass_time(monkeypatch, 10.1)
        assert receive_registry_touch(session.id) is False
        assert _state() is ReceiveState.EXPIRED

    def test_a_waiting_phone_does_not_extend_an_unanswered_request(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session = _awaiting_accept()
        for _ in range(3):
            _pass_time(monkeypatch, 4)
            receive_registry_for_phone(session.token, KEY)
        assert _state() is ReceiveState.EXPIRED

    def test_every_step_restarts_the_ten_minutes(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session = _create()
        _pass_time(monkeypatch, 9)
        _pair(session)
        _pass_time(monkeypatch, 9)
        receive_registry_request(session.token, KEY, 1, 1)
        _pass_time(monkeypatch, 9)
        receive_registry_answer(session.id, accept=True)
        _pass_time(monkeypatch, 9)
        assert _state() is ReceiveState.RECEIVING
