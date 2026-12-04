"""Interactive hardware tests: run against a real bot, see conftest.py."""

import datetime
import time
from typing import Callable, Optional, Sequence

import pytest

from switchbotpy import Action, Bot, Scanner, StandardTimer, SwitchbotError, ActionStatus
from switchbotpy.switchbot_timer import BaseTimer

Confirm = Callable[[str], None]
NewBot = Callable[[Optional[str]], Bot]
MAX_TIMERS = 5


def test_scan_finds_bot(mac: str) -> None:
    assert mac in Scanner().scan()


def test_get_settings(bot: Bot) -> None:
    settings = bot.get_settings()
    print(f"\n  settings: {settings}")
    assert 0 <= settings["battery"] <= 100
    assert settings["firmware"] > 0
    assert 0 <= settings["n_timers"] <= 5


def test_press(bot: Bot, confirm: Confirm) -> None:
    bot.set_mode(dual_state=False, inverse=False)
    bot.set_hold_time(0)
    bot.press()
    confirm("Did the arm press and retract right away?")


def test_hold_time(bot: Bot, confirm: Confirm) -> None:
    bot.set_mode(dual_state=False, inverse=False)
    bot.set_hold_time(3)
    assert bot.get_settings()["hold_seconds"] == 3
    bot.press()
    confirm("Did the arm stay down for about 3 seconds before retracting?")
    bot.set_hold_time(0)


def test_inverse_direction(bot: Bot, confirm: Confirm) -> None:
    bot.set_mode(dual_state=True, inverse=True)
    settings = bot.get_settings()
    assert settings["inverse_direction"] and settings["dual_state_mode"]
    bot.switch(False)
    confirm("Inverse: switch OFF. Did the arm extend and stay there?")
    bot.switch(True)
    confirm("Inverse: switch ON. Did the arm retract?")
    bot.set_mode(dual_state=False, inverse=False)


def test_dual_state_switch(bot: Bot, confirm: Confirm) -> None:
    bot.set_mode(dual_state=True, inverse=False)
    settings = bot.get_settings()
    assert settings["dual_state_mode"] and not settings["inverse_direction"]
    bot.switch(True)
    confirm("Did the arm extend (switch on) and stay there?")
    bot.switch(False)
    confirm("Did the arm retract (switch off)?")
    bot.set_mode(dual_state=False, inverse=False)


def _timer(hour: int, enabled: bool = True, weekdays: Sequence[int] = (1, 3, 5),
           action: Action = Action.press) -> StandardTimer:
    return StandardTimer(enabled=enabled, weekdays=list(weekdays), hour=hour, min=hour + 10, action=action)


def _assert_timers(bot: Bot, expected: Sequence[BaseTimer]) -> None:
    """the bot has exactly these timers: count, content and all later slots empty"""
    assert bot.get_settings()["n_timers"] == len(expected)
    assert [t.to_dict() for t in bot.get_timers()] == [t.to_dict() for t in expected]
    # get_timers stops at the first empty slot: a leftover behind it would go unnoticed
    for idx in range(len(expected), MAX_TIMERS):
        assert bot.get_timer(idx)[0] is None, f"slot {idx} should be empty"


def test_timers_roundtrip(bot: Bot) -> None:
    """all 5 slots, enabled and disabled (repeat days stored differently), all actions"""
    timers = [
        _timer(1),
        _timer(2, enabled=False, weekdays=[6, 7]),
        _timer(3, weekdays=[]),  # no repeat
        _timer(4, action=Action.turn_on),
        _timer(5, enabled=False, action=Action.turn_off),
    ]
    bot.set_timers(timers)
    _assert_timers(bot, timers)
    for idx, expected in enumerate(timers):  # reading single slots: each has its own timer id byte
        timer, num_timer = bot.get_timer(idx)
        assert timer is not None and timer.to_dict() == expected.to_dict(), f"slot {idx}"
        assert num_timer == len(timers)


def test_set_timers_replaces_existing(bot: Bot) -> None:
    """fewer timers than before: the remaining slots must be deleted; more: all are written"""
    bot.set_timers([_timer(1), _timer(2), _timer(3), _timer(4)])
    fewer = [_timer(5), _timer(6)]
    bot.set_timers(fewer)
    _assert_timers(bot, fewer)

    more = [_timer(7), _timer(8), _timer(9)]
    bot.set_timers(more)
    _assert_timers(bot, more)


def test_set_timer_keeps_others(bot: Bot) -> None:
    """changing one timer leaves the other existing timers untouched"""
    timers = [_timer(1), _timer(2), _timer(3)]
    bot.set_timers(timers)
    changed = _timer(12, enabled=False, weekdays=[2])
    bot.set_timer(changed, idx=1, num_timer=len(timers))
    _assert_timers(bot, [timers[0], changed, timers[2]])


def test_clear_timers(bot: Bot) -> None:
    bot.set_timers([_timer(1), _timer(2)])
    bot.set_timers([])
    _assert_timers(bot, [])


def test_set_mode_deletes_timers(bot: Bot) -> None:
    bot.set_timers([_timer(1), _timer(2)])
    bot.set_mode(dual_state=False, inverse=False)
    _assert_timers(bot, [])


def test_timer_fires(bot: Bot, confirm: Confirm) -> None:
    """slow (up to 2 minutes): deselect with -k 'not fires'"""
    bot.set_mode(dual_state=False, inverse=False)
    at = (datetime.datetime.now() + datetime.timedelta(minutes=2)).replace(second=0, microsecond=0)
    timer = StandardTimer(enabled=True, weekdays=[at.isoweekday()], hour=at.hour, min=at.minute, action=Action.press)
    bot.set_timers([timer])  # also sets the bot's clock
    print(f"\n  timer set for {at:%H:%M}, watch the bot ...")
    time.sleep(max(0.0, (at - datetime.datetime.now()).total_seconds()) + 15)
    confirm(f"Did the bot press by itself at {at:%H:%M}?")


def test_password_required(bot: Bot, bot_password: Optional[str], new_bot: NewBot) -> None:
    if bot_password is None:
        pytest.skip("the bot has no password in this run")
    with pytest.raises(SwitchbotError) as no_pw:
        new_bot(None).get_settings()
    assert no_pw.value.switchbot_action_status is ActionStatus.device_encrypted

    with pytest.raises(SwitchbotError) as wrong_pw:
        new_bot("wrong").get_settings()
    assert wrong_pw.value.switchbot_action_status is ActionStatus.wrong_password


def test_change_password(bot: Bot, bot_password: Optional[str], new_bot: NewBot, changed_password: str) -> None:
    """setting and removing the password is done by the bot fixture, changing it here"""
    if bot_password is None:
        pytest.skip("the bot has no password in this run")
    bot.set_password(changed_password)
    try:
        with pytest.raises(SwitchbotError) as old_pw:
            new_bot(bot_password).get_settings()
        assert old_pw.value.switchbot_action_status is ActionStatus.wrong_password
        new_bot(changed_password).get_settings()
    finally:
        bot.set_password(bot_password)
    new_bot(bot_password).get_settings()
