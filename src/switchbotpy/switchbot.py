"""
Scan and control Switchbots via BLE:
- control actions (press, switch on, switch off)
- control settings (set hold time, set mode,
  get battery, get firmware, get hold seconds, get mode, get number of timers)
- control timers (get and set timers + sync timestamps)

All operations support password protected bots (password set via the official Switchbot App or Bot.set_password())
"""

import asyncio
import logging
import re
import time
import zlib
from binascii import hexlify
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple, TypeVar

from bleak import BleakScanner
from bleak.backends.scanner import AdvertisementData
from bleak.exc import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from switchbotpy.switchbot_timer import BaseTimer, delete_timer_cmd, parse_timer_cmd
from switchbotpy.switchbot_util import ActionStatus, SwitchbotError


LOG = logging.getLogger(__name__)

SCAN_TIMEOUT_S = 10.0
# how long to look for the bot's advertisement before connecting (returns as soon as it is seen)
FIND_TIMEOUT_S = 10.0
NOTIFICATION_TIMEOUT_S = 5.0

# UUIDs and advertisement format used when scanning for BLE devices to know which are switchbot bots:
# Source: https://github.com/OpenWonderLabs/SwitchBotAPI-BLE
# (uuid 0x0d00 before bot firmware 6.4, 0xfd3d from 6.4 on)
SWITCHBOT_SERVICE_DATA_UUIDS = ("00000d00-0000-1000-8000-00805f9b34fb", "0000fd3d-0000-1000-8000-00805f9b34fb")
SWITCHBOT_MODEL_BOT = ord("H")

# commands are written to this characteristic (handle 0x16), the bot answers each with a notification
COMMAND_UUID = "cba20002-224d-11e6-9fb8-0002a5d5c51b"
NOTIFY_UUID = "cba20003-224d-11e6-9fb8-0002a5d5c51b"

T = TypeVar("T")
# send(cmd) writes one command and returns the bot's answer (status already checked)
Send = Callable[[bytes], Awaitable[bytes]]


class Scanner(object):
    """Switchbot Scanner class to find switchbot bots in BLE range.

    Scans through bluetoothd (D-Bus, via bleak) and recognises bots by their advertisement,
    without connecting to any device and without root privileges.
    """

    def scan(self, known_dict: Optional[Dict[str, Any]] = None, timeout: float = SCAN_TIMEOUT_S) -> List[str]:
        """Scan for available switchbot bots and return their mac addresses.

        known_dict: no longer used (checking a device is now cheap, every device is checked),
        kept for compatibility.
        """
        LOG.info("scanning for bots (%.0fs)", timeout)
        devices = asyncio.run(BleakScanner.discover(timeout=timeout, return_adv=True))

        switchbots = [address.upper() for address, (_, adv) in devices.items() if _is_bot_advertisement(adv)]

        LOG.info("found %d bots among %d BLE devices: %s", len(switchbots), len(devices), switchbots)
        return switchbots


def _is_bot_advertisement(adv: AdvertisementData) -> bool:
    """Whether an advertisement comes from a switchbot bot (and not another switchbot device)."""
    for uuid in SWITCHBOT_SERVICE_DATA_UUIDS:
        data = adv.service_data.get(uuid)
        if data:
            # first byte: device type in bits 6..0 (bit 7 is not part of it), 'H' = bot
            return data[0] & 0x7F == SWITCHBOT_MODEL_BOT
    return False


class Bot(object):
    """Switchbot class to control the bot."""

    def __init__(self, bot_id: int, mac: str, name: str):

        if not re.match(r"[0-9A-F]{2}(?:[-:][0-9A-F]{2}){5}$", mac):
            raise ValueError("Illegal Mac Address: ", mac)

        self.bot_id = bot_id
        self.mac = mac
        self.name = name

        self.password: Optional[bytes] = None

        LOG.info("create bot: id=%d mac=%s name=%s", self.bot_id, self.mac, self.name)

    def press(self) -> None:
        """Press the Switchbot in the standard mode (non dual state mode):
            1. Extend arm
            2. Hold for configured number of seconds [see set_hold_time()]
            3. Retract arm
        """
        LOG.info("press bot")
        self._send(self._cmd(b'\x11', b'\x01'))

    def switch(self, switch_on: bool) -> None:
        """Switch the state of the Switchbot in the dual state mode:
            (Extend arm or Retract arm)
        """
        LOG.info("switch bot on=%s", str(switch_on))
        self._send(self._cmd(b'\x11', b'\x01') + (b'\x01' if switch_on else b'\x02'))

    def set_hold_time(self, sec: int) -> None:
        """Set the hold time for the Switchbot in the standard mode (up to one minute)"""

        LOG.info("set hold time: %d sec", sec)
        if sec < 0 or sec > 60:
            raise ValueError("hold time must be between [0, 60] seconds")

        self._send(self._cmd(b'\x1f', b'\x0f') + b'\x08' + sec.to_bytes(1, byteorder='big'))

    def get_timer(self, idx: int) -> Tuple[Optional[BaseTimer], int]:
        """Get all the configured timers of the Switchbot."""

        LOG.info("get timer: %d", idx)
        timer_id = (idx * 16 + 3).to_bytes(1, byteorder='big')
        value = self._send(self._cmd(b'\x18', b'\x08') + timer_id)
        return parse_timer_cmd(value)

    def set_timer(self, timer: BaseTimer, idx: int, num_timer: int, sync_time: bool = True) -> None:
        """Configure Switchbot timer.

        sync_time: also set the bot's clock (in the same connection), timers fire by that clock.
        """

        LOG.info("set timer: %d", idx)
        if idx < 0 or idx > 4 or num_timer <= idx or num_timer < 1 or num_timer > 5:
            raise ValueError("Illegal Timer Idx or Number of Timers")

        cmds = []
        if sync_time:
            cmds.append(self._timestamp_cmd())
        cmds.append(self._cmd(b'\x19', b'\x09') + timer.to_cmd(idx=idx, num_timer=num_timer))
        self._send_all(cmds)

    def set_timers(self, timers: Sequence[BaseTimer], sync_time: bool = True) -> None:
        """Configure multiple Switchbot timers (replaces all timers on the bot).

        sync_time: also set the bot's clock (in the same connection), timers fire by that clock.
        """

        LOG.info("set timers")
        cmd_base = self._cmd(b'\x19', b'\x09')
        num_timer = len(timers)
        cmds = []
        if sync_time:
            cmds.append(self._timestamp_cmd())
        cmds += [cmd_base + timer.to_cmd(idx=i, num_timer=num_timer) for i, timer in enumerate(timers)]
        # the bot has 5 timer slots: delete the ones not used anymore
        max_timers = 5
        cmds += [cmd_base + delete_timer_cmd(idx=i, num_timer=num_timer) for i in range(num_timer, max_timers)]
        self._send_all(cmds)

    def set_current_timestamp(self) -> None:
        """Sync the bot's clock with this computer's local time (the timers fire by the bot's clock)."""

        LOG.info("setting current timestamp")
        self._send(self._timestamp_cmd())

    def _timestamp_cmd(self) -> bytes:
        """command to set the bot's clock: local time as seconds since the epoch, 8 bytes"""
        time_sec_utc = time.time()
        offset = time.localtime(time_sec_utc).tm_gmtoff
        timestamp = int(time_sec_utc + offset)
        return self._cmd(b'\x19', b'\x09') + b'\x01' + timestamp.to_bytes(8, byteorder='big')

    def set_mode(self, dual_state: bool, inverse: bool) -> None:
        """Change the switchbot mode:
            Standard Mode:  press() -> Extend / Hold / Retract arm
            Dual State Mode: 1. Extend arm with switch(switch_on=True) 2. Retract arm with switch(switch_on=False)
            Inverse: swaps on / off in dual state mode (switch_on=True retracts, False extends the arm),
                no effect on press()
        (all timers of the bot are deleted)
        """
        LOG.info("setting mode: dual_state=%s  inverse=%s", str(dual_state), str(inverse))
        LOG.info("  resetting all timers")

        # delete all timers
        # -> because if dual_state changes, then also action of timer needs to change
        self.set_timers(timers=[], sync_time=False)

        config = 0
        if dual_state:
            config += 16
        if inverse:
            config += 1

        self._send(self._cmd(b'\x13', b'\x03') + b'\x64' + config.to_bytes(1, byteorder='big'))

    def get_settings(self) -> Dict[str, Any]:
        """
        Get the Switchbot settings (battery, firmware, number of timers,
        mode (standard / dual state), inverse mode, hold seconds)"""

        LOG.info("get settings")
        value = self._send(self._cmd(b'\x12', b'\x02'))

        settings: Dict[str, Any] = {}
        settings["battery"] = value[1]
        settings["firmware"] = value[2] / 10.0
        settings["n_timers"] = value[8]
        settings["dual_state_mode"] = bool(value[9] & 16)
        settings["inverse_direction"] = bool(value[9] & 1)
        settings["hold_seconds"] = value[10]
        return settings

    def get_timers(self, n_timers: int = 5) -> List[BaseTimer]:
        """Get the configured Switchbot timers"""

        LOG.info("get timers")
        base_cmd = self._cmd(b'\x18', b'\x08')

        async def run(send: Send) -> List[BaseTimer]:
            timers = []
            for i in range(0, n_timers):
                timer_id = (i * 16 + 3).to_bytes(1, byteorder='big')
                timer, _ = parse_timer_cmd(await send(base_cmd + timer_id))
                if timer is None:
                    # timer not set => all later also not set
                    break
                timers.append(timer)
            return timers

        return self._session(run)

    def encrypted(self, password: str) -> None:
        """The Switchbot is configured with this password."""

        if not password:
            raise ValueError("password must not be empty")
        LOG.info("use encrypted communication")
        self.password = _password_crc(password)

    def set_password(self, new_password: Optional[str]) -> None:
        """Set, change or remove (new_password=None) the password on the bot.

        To change or remove an existing password, call encrypted() with the current password first.
        On success, this bot instance uses the new password for all further commands.

        Not in the official SwitchBot BLE docs: the command (0x07, payload 01 04 <crc32 new>, with
        the current password prepended if set) comes from the reverse engineered python-switchbot-ble
        library (https://python-switchbot-ble.readthedocs.io), the meaning of 01 04 is unknown.
        Tested on a bot with firmware 4.9 (set, then wrong / no password rejected).
        """
        if new_password is None:
            if not self.password:
                raise ValueError("no password set: call encrypted() with the current password first")
            LOG.info("remove password")
            # with a password set, the header byte is 0x17 either way; without a new crc it clears
            self._send(self._cmd(b'\x17', b'\x07'))
            self.password = None
            return

        if not new_password:
            raise ValueError("password must not be empty (use None to remove it)")

        LOG.info("%s password", "change" if self.password else "set")
        new_crc = _password_crc(new_password)
        self._send(self._cmd(b'\x17', b'\x07') + b'\x01\x04' + new_crc)
        self.password = new_crc

    def _cmd(self, encrypted_cmd: bytes, plain_cmd: bytes) -> bytes:
        """command prefix, with the password (crc32) if the bot is encrypted"""
        if self.password:
            return b'\x57' + encrypted_cmd + self.password
        return b'\x57' + plain_cmd

    def _send_all(self, cmds: List[bytes]) -> None:
        """connect once and send all commands in order"""
        async def run(send: Send) -> None:
            for cmd in cmds:
                await send(cmd)
        self._session(run)

    def _send(self, cmd: bytes) -> bytes:
        """connect, send a single command, return the bot's answer"""
        async def run(send: Send) -> bytes:
            return await send(cmd)
        return self._session(run)

    def _session(self, run: Callable[[Send], Awaitable[T]]) -> T:
        """run(send) within one BLE connection to the bot"""
        return asyncio.run(self._run_connected(run))

    async def _run_connected(self, run: Callable[[Send], Awaitable[T]]) -> T:
        # bluez only connects to devices it has seen advertising: look for the bot first
        device = await BleakScanner.find_device_by_address(self.mac, timeout=FIND_TIMEOUT_S)
        if device is None:
            raise SwitchbotError(message="switchbot not found (out of range or turned off)",
                                 switchbot_action_status=ActionStatus.unable_connect)

        notifications: asyncio.Queue[bytes] = asyncio.Queue()

        try:
            # retries transient connect failures (with backoff), common with bluez
            client = await establish_connection(BleakClientWithServiceCache, device, self.name)
            try:
                await client.start_notify(NOTIFY_UUID, lambda _, data: notifications.put_nowait(bytes(data)))

                async def send(cmd: bytes) -> bytes:
                    LOG.debug("cmd: %s", hexlify(cmd))
                    await client.write_gatt_char(COMMAND_UUID, cmd, response=True)
                    try:
                        value = await asyncio.wait_for(notifications.get(), NOTIFICATION_TIMEOUT_S)
                    except asyncio.TimeoutError:
                        raise SwitchbotError(message=ActionStatus.unable_resp.msg(),
                                             switchbot_action_status=ActionStatus.unable_resp)
                    LOG.debug("cmd: %s notification: %s", hexlify(cmd), hexlify(value))
                    _check_status(value)
                    return value

                return await run(send)
            finally:
                await client.disconnect()

        except (BleakError, asyncio.TimeoutError) as e:
            LOG.exception("bleak: communication with %s failed", self.mac)
            raise SwitchbotError(message="communication with ble device failed",
                                 switchbot_action_status=ActionStatus.unable_connect) from e


def _password_crc(password: str) -> bytes:
    """the bot is given the crc32 of the password (4 bytes), not the password itself"""
    return zlib.crc32(password.encode()).to_bytes(4, 'big')


def _check_status(value: bytes) -> None:
    """raises an exception if the bot's answer does not report a completed action"""
    action_status = ActionStatus(value[0])
    if action_status is not ActionStatus.complete:
        raise SwitchbotError(message=action_status.msg(), switchbot_action_status=action_status)
