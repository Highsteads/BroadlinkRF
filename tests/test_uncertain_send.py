#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_uncertain_send.py
# Description: v1.6.3 -- a send that fails after the hub was handed the code is
#              "Uncertain", the expected state is recorded before the send, a
#              Toggle in that wait goes by the meter, an unanswered command is
#              warned about once, and an unfinished learn or scan is cancelled.
# Author:      CliveS & Claude Sonnet 5.5
# Date:        10-12-2026
# Version:     1.0

import types

import pytest

HUB_ID, PLUG_ID, RELAY_ID = 1, 50, 60


class Radio:
    """A hub: counts transmissions and fails where told to."""

    def __init__(self, fail_on=None, connect_fails=False, during_send=None):
        self.sent = 0
        self.fail_on = fail_on
        self.connect_fails = connect_fails
        self.during_send = during_send

    def hello(self, *a, **k):
        if self.connect_fails:
            raise OSError("no route to the hub")
        return self

    def auth(self):
        return True

    def send_data(self, packet):
        self.sent += 1
        if self.during_send:
            self.during_send()
        if self.sent == self.fail_on:
            raise TimeoutError("reply lost")


@pytest.fixture
def rig(plugin, devices, make_device):
    clock = types.SimpleNamespace(now=1000.0)
    plugin._monotonic = lambda: clock.now
    plugin.sleep = lambda seconds: None
    plugin._load_codes = lambda *a, **k: {"fire_on": {"packet": "b2" * 24},
                                          "fire_off": {"packet": "c3" * 24}}
    hub = devices.add(make_device(HUB_ID, "Hub", props={"host": "192.168.1.9", "repeat": "3"}))
    plug = devices.add(make_device(PLUG_ID, "Plug", device_type_id="shellyRelay",
                                   states={"powerWatts": 0.5}, plugin_id="x"))

    def relay(meter=True):
        props = {"hubDevice": str(HUB_ID), "onCodeName": "fire_on", "offCodeName": "fire_off"}
        if meter:
            props.update(feedbackDevice=str(PLUG_ID), feedbackStateName="powerWatts")
        dev = devices.add(make_device(RELAY_ID, "Fire", device_type_id="rfRelay", props=props,
                                      states={"onOffState": False}))
        plugin.deviceStartComm(dev)
        return dev

    def radio(**kw):
        r = Radio(**kw)
        plugin._broadlink = r
        return r

    def press(dev, name):
        kind = getattr(plugin.indigo.kDeviceAction, name)
        plugin.actionControlDevice(types.SimpleNamespace(deviceAction=kind), dev)

    return types.SimpleNamespace(clock=clock, hub=hub, plug=plug, relay=relay, radio=radio,
                                 press=press)


def _warnings(plugin):
    return plugin.logger.lines["warning"]


@pytest.mark.parametrize("fail_on", [1, 3])
def test_a_failure_after_transmission_is_uncertain_and_not_retried(plugin, rig, fail_on):
    dev = rig.relay()
    radio = rig.radio(fail_on=fail_on)
    rig.press(dev, "TurnOn")
    assert radio.sent == fail_on
    assert dev.states["lastResult"] == "Uncertain"
    assert rig.hub.states["lastResult"] == "Uncertain"
    assert dev.states["measuredState"] == "unknown"
    assert dev.states["onOffState"] is False
    assert dev.states["feedbackStatus"] == "Waiting for on"
    assert plugin._pending[RELAY_ID]["on"] is True
    assert any("may have been sent" in line for line in plugin.logger.lines["error"])


def test_the_meter_settles_an_uncertain_send(plugin, rig):
    dev = rig.relay()
    rig.radio(fail_on=1)
    rig.press(dev, "TurnOn")
    rig.plug.states["powerWatts"] = 37.0
    plugin.deviceUpdated(rig.plug, rig.plug)
    assert dev.states["onOffState"] is True
    assert dev.states["measuredState"] == "on"
    assert not any("again" in line for line in plugin.logger.lines["info"])
    assert _warnings(plugin) == []


def test_a_meter_lost_after_an_uncertain_send_is_still_warned_once(plugin, rig):
    dev = rig.relay()
    rig.radio(fail_on=1)
    rig.press(dev, "TurnOn")
    rig.plug.enabled = False
    plugin._feedback_pass()
    plugin._feedback_pass()
    assert len(_warnings(plugin)) == 1


def test_uncertain_without_a_meter_claims_no_state(plugin, rig):
    dev = rig.relay(meter=False)
    rig.radio(fail_on=1)
    rig.press(dev, "TurnOn")
    assert dev.states["onOffState"] is False
    assert dev.states["measuredState"] == "unknown"
    assert dev.states["lastResult"] == "Uncertain"


def test_a_failure_before_transmission_is_plain_failed(plugin, rig):
    dev = rig.relay()
    rig.radio(connect_fails=True)
    rig.press(dev, "TurnOn")
    assert dev.states["lastResult"] == "Failed"
    assert dev.states["measuredState"] == "off"
    assert plugin._pending == {}


def test_a_stop_between_repeats_is_recorded_and_still_stops(plugin, rig):
    dev = rig.relay()
    radio = rig.radio()

    def stop(seconds):
        raise plugin.StopThread()

    plugin.sleep = stop
    with pytest.raises(plugin.StopThread):
        rig.press(dev, "TurnOn")
    assert radio.sent == 1
    assert dev.states["lastResult"] == "Uncertain"
    assert dev.states["measuredState"] == "unknown"
    assert plugin._pending[RELAY_ID]["sending"] is False


def test_a_meter_check_during_the_send_cannot_flip_or_drop(plugin, rig):
    dev = rig.relay()
    seen = []

    def check():
        rig.clock.now += 500
        plugin._feedback_pass()
        seen.append((dev.states["feedbackStatus"], RELAY_ID in plugin._pending))

    rig.radio(during_send=check)
    rig.press(dev, "TurnOn")
    assert seen == [("Waiting for on", True)] * 3
    assert dev.states["onOffState"] is True
    assert dev.states["feedbackStatus"] == "Waiting for on"
    assert _warnings(plugin) == []


def test_nothing_transmitted_restores_the_earlier_command(plugin, rig):
    dev = rig.relay()
    rig.radio()
    rig.press(dev, "TurnOn")
    earlier = plugin._pending[RELAY_ID]
    rig.radio(connect_fails=True)
    rig.press(dev, "TurnOff")
    assert plugin._pending[RELAY_ID] is earlier
    assert dev.states["feedbackStatus"] == "Waiting for on"


def test_toggle_while_waiting_goes_by_the_meter(plugin, rig):
    dev = rig.relay()
    rig.radio()
    rig.press(dev, "TurnOn")                     # meter still reads off
    rig.press(dev, "Toggle")
    assert dev.states["lastCommand"] == "fire_on"


def test_toggle_while_waiting_with_no_reading_is_refused(plugin, rig):
    dev = rig.relay()
    radio = rig.radio()
    rig.press(dev, "TurnOn")
    rig.plug.enabled = False
    sent = radio.sent
    rig.press(dev, "Toggle")
    assert radio.sent == sent
    assert any("was not toggled" in line for line in _warnings(plugin))


def test_two_checks_at_once_warn_once(plugin, rig):
    dev = rig.relay()
    rig.radio()
    rig.press(dev, "TurnOn")
    rig.clock.now += 91
    real = plugin._read_meter
    nested = []

    def read(cfg):
        # The second check runs after the first has looked at the command.
        if not nested:
            nested.append(True)
            original = plugin._fmt_watts

            def fmt(value):
                plugin._fmt_watts = original
                plugin._apply_reading(dev)
                return original(value)

            plugin._fmt_watts = fmt
        return real(cfg)

    plugin._read_meter = read
    plugin._apply_reading(dev)
    assert len(_warnings(plugin)) == 1


class Listener:
    def __init__(self, found=False, cancel_fails=False):
        self.found, self.cancel_fails, self.cancelled = found, cancel_fails, 0

    def sweep_frequency(self):
        pass

    def check_frequency(self):
        return self.found, 433.92

    def find_rf_packet(self, frequency):
        pass

    def check_data(self):
        return None

    def cancel_sweep_frequency(self):
        self.cancelled += 1
        if self.cancel_fails:
            raise OSError("gone")


@pytest.fixture
def listen(plugin, rig):
    def make(**kw):
        listener = Listener(**kw)
        plugin._connect = lambda hub: listener
        plugin.sleep = lambda s: setattr(rig.clock, "now", rig.clock.now + 40)
        return listener
    return make


@pytest.mark.parametrize("frequency", [0.0, 433.92])
def test_a_learn_that_times_out_is_cancelled(plugin, rig, listen, frequency):
    listener = listen()
    plugin._learn_worker(rig.hub, "x", frequency, None)
    assert listener.cancelled == 1


def test_a_scan_that_times_out_is_cancelled_even_if_cancel_fails(plugin, rig, listen):
    listener = listen(cancel_fails=True)
    plugin._scan_worker(rig.hub)
    assert listener.cancelled == 1
    assert rig.hub.states["lastResult"] == "Frequency scan timed out"
    assert plugin.logger.lines["exception"] == []


def test_a_scan_that_finds_a_frequency_is_not_cancelled(plugin, rig, listen):
    listener = listen(found=True)
    plugin._scan_worker(rig.hub)
    assert listener.cancelled == 0


def test_a_meter_lost_during_the_send_does_not_drop_the_command(plugin, rig):
    dev = rig.relay()
    seen = []

    def check():
        rig.plug.enabled = False
        rig.clock.now += 500
        plugin._feedback_pass()
        seen.append(RELAY_ID in plugin._pending)

    rig.radio(during_send=check)
    rig.press(dev, "TurnOn")
    assert seen == [True] * 3
