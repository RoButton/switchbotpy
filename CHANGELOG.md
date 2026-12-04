# Changelog

## 0.2.0 (2026-12-04)

### Breaking changes
- BLE goes through bluetoothd (D-Bus) via [bleak](https://github.com/hbldh/bleak) instead of pygatt / gatttool:
  requires Linux with BlueZ >= 5.55, no root privileges needed anymore.
- Requires Python >= 3.10.
- `Scanner.scan()` recognises bots by their advertisement instead of connecting to every device:
  it returns all bots in range, the `known_dict` argument is ignored (kept for compatibility).
- `Bot.set_timer()` / `Bot.set_timers()` also set the bot's clock by default (`sync_time=True`),
  since the timers fire by that clock.
- The library no longer calls `logging.basicConfig()`; its logger is now `switchbotpy.switchbot`
  (was `switchbot`).
- `Bot.encrypted()` rejects an empty password.

### Added
- `Bot.set_password()`: set, change or remove (`None`) the password on the bot.
- Connecting retries transient failures (via [bleak-retry-connector](https://github.com/Bluetooth-Devices/bleak-retry-connector)).
- Type hints for the whole package (`py.typed`).
- Examples: switching on / off (`press_example.py --switch`), setting the password (`password_example.py`).
- Interactive hardware tests against a real bot (`tests/`, see `tests/conftest.py`).

### Fixed
- Reading an interval timer and writing it back crashed.
- `ActionStatus.unable_connect.msg()` raised an error instead of returning its message.
- Examples: `settings_example.py --inverse false` turned inverse on, `--hold 0` was ignored,
  `timers_example.py --clear` required a value.

## 0.1.x

Earlier releases, see the git history.
