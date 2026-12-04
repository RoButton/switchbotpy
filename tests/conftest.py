"""Interactive hardware tests against a real switchbot bot.

Skipped unless a bot is given:

    uv run pytest -s -v --mac AA:BB:CC:DD:EE:FF [--password current]

-s is required: the tests ask you to confirm what the bot did (y/n).
All tests run twice: with the bot without a password, then with the test password set
(-v shows which: test_press[no-password], test_press[password]).
The bot's mode, hold time, timers and password are saved before and restored after the run.
"""

from typing import Any, Callable, Dict, Iterator, List, Optional

import pytest

from switchbotpy import ActionStatus, Bot, SwitchbotError
from switchbotpy.switchbot_timer import BaseTimer

# the password the bot gets for the test run with password, and one the tests change it to
TEST_PASSWORD = "test"
CHANGED_PASSWORD = "test-changed"


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("switchbot hardware tests")
    group.addoption("--mac", help="mac address of the bot to test (enables the hardware tests)")
    group.addoption("--password", help="current password of the bot, if it has one")


def pytest_configure(config: pytest.Config) -> None:
    if config.getoption("--mac") and config.getoption("capture") != "no":
        raise pytest.UsageError("hardware tests ask for confirmations: run pytest with -s")


@pytest.fixture(scope="session")
def mac(pytestconfig: pytest.Config) -> str:
    """every hardware test needs this (directly or via bot / new_bot): skips them without --mac"""
    value: Optional[str] = pytestconfig.getoption("--mac")
    if not value:
        pytest.skip("hardware test: pass --mac <bot mac> (and -s) to run")
    return value.upper()


@pytest.fixture(scope="session")
def original_password(pytestconfig: pytest.Config) -> Optional[str]:
    """the password the bot has before the tests (--password), restored afterwards"""
    value: Optional[str] = pytestconfig.getoption("--password")
    return value


@pytest.fixture(scope="session", params=[None, TEST_PASSWORD], ids=["no-password", "password"])
def bot_password(request: pytest.FixtureRequest) -> Optional[str]:
    """the password the bot has during the tests: all tests run once without and once with one"""
    value: Optional[str] = request.param
    return value


def make_bot(mac: str, password: Optional[str]) -> Bot:
    bot = Bot(bot_id=0, mac=mac, name="test bot")
    if password:
        bot.encrypted(password)
    return bot


@pytest.fixture(scope="session")
def bot(mac: str, original_password: Optional[str], bot_password: Optional[str]) -> Iterator[Bot]:
    """the bot under test, with bot_password set; settings, timers and password are restored afterwards"""
    original = make_bot(mac, original_password)
    settings: Dict[str, Any] = original.get_settings()
    timers: List[BaseTimer] = original.get_timers(n_timers=settings["n_timers"])
    print(f"\nbot {mac} before the tests: {settings}, timers: {[t.to_dict() for t in timers]}")
    if bot_password != original_password:
        original.set_password(bot_password)  # set, change or remove

    yield make_bot(mac, bot_password)

    # a failed test may have left the bot with another of the passwords
    current = _current_password(mac, [bot_password, original_password, TEST_PASSWORD, CHANGED_PASSWORD, None])
    print(f"\nrestoring bot {mac}: {settings}, timers: {[t.to_dict() for t in timers]}")
    bot = make_bot(mac, current)
    bot.set_mode(dual_state=settings["dual_state_mode"], inverse=settings["inverse_direction"])  # deletes timers
    bot.set_hold_time(settings["hold_seconds"])
    bot.set_timers(timers)
    if current != original_password:
        bot.set_password(original_password)


def _current_password(mac: str, candidates: List[Optional[str]]) -> Optional[str]:
    """the first of the candidates the bot accepts"""
    for password in dict.fromkeys(candidates):  # in order, without duplicates
        try:
            make_bot(mac, password).get_settings()
            return password
        except SwitchbotError as e:
            if e.switchbot_action_status not in (ActionStatus.wrong_password, ActionStatus.device_encrypted):
                raise
    raise RuntimeError(f"bot {mac} accepts none of the test passwords: reset it with its reset button")


@pytest.fixture
def changed_password() -> str:
    """a password the tests may change the bot's password to (restored afterwards)"""
    return CHANGED_PASSWORD


@pytest.fixture
def new_bot(mac: str) -> Callable[[Optional[str]], Bot]:
    """a fresh bot instance for the bot under test, with the given password (or none)"""
    return lambda password: make_bot(mac, password)


@pytest.fixture
def confirm() -> Callable[[str], None]:
    """ask the person running the tests whether the bot did what was expected"""
    def ask(question: str) -> None:
        answer = ""
        while answer not in ("y", "n"):
            answer = input(f"\n  >>> {question} [y/n] ").strip().lower()
        if answer == "n":
            pytest.fail(f"not confirmed: {question}", pytrace=False)
    return ask
