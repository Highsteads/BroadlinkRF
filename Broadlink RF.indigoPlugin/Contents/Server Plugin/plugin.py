####################
# Broadlink RF for Indigo
# Local-LAN RF control for Broadlink RM4 Pro devices.
# Version: 1.6.3
####################
#
# v1.6.3 (10-12-2026, CliveS & Claude Sonnet 5.5): a send that failed after the
# hub was handed the code (lost reply, a later repeat failing, a stop between
# repeats) is now "Uncertain", not "Failed": the appliance may well have had
# it. A relay keeps its on/off state, shows measuredState unknown and lets the
# power meter settle it. Nothing is sent again. The expected state is recorded
# before the send, so a meter check cannot flip a fresh state; a Toggle during
# that wait goes by the meter, or is refused with no reading; an unanswered
# command is warned about once; and a learn or scan that does not finish takes
# the hub out of listening mode.
#
# v1.6.2 (07-10-2026, CliveS & Claude Opus 5.5): the hub dialog's three
# recovery settings (Cut power after, Hold the power off for, Try at most) and
# their note were bound to Power-cycle using with visibleBindingValue="!0".
# Indigo has no negation: a bound field shows when that string CONTAINS the
# menu's current value, so "!0" showed them only while the menu was "0"
# (None), when they do nothing, and hid them once a plug was picked. The
# bindings are gone, so the fields always show, and the Power-cycle note says
# they apply only when a plug is chosen. No field id or default changed.
# tests/test_dialog_xml.py fails on any binding value starting with "!".
#
# v1.6.1 (04-10-2026, CliveS & Claude Opus 5.5): unticking Debug in Configure
# now takes effect on Save (closedPrefsConfigUi). It was read only at startup,
# so debug lines kept reaching the event log until the plugin restarted.
#
# v1.6.0 (27-09-2026, CliveS & Claude Opus 5.5): the watchdog's "unreachable"
# error now stands until the hub answers. Every state write cleared it by
# default, so the next pass (lastCheckedAt) or a failed send wiped it within
# minutes. _update_states passes clearErrorState=False; the error clears only
# on recovery, or when the watchdog is switched off. A Command device is no
# longer written lastCommand, which it does not declare.
#
# v1.5.0 (27-09-2026, CliveS & Claude Opus 5.5): three faults found while
# writing the guide. A blank Default RF frequency is accepted and means "scan",
# as both learn dialogs promise (it was refused, and would have read as
# 433.92). Reload RF Code Store on a Command or Relay device reloads its hub's
# store, not the plugin-wide one. Learn RF Command no longer sets a Command
# device's Selected RF Code to a code the device does not send, and on a hub
# it learns with that hub.
#
# v1.4.0 (21-09-2026): POWER-METER FEEDBACK. An RF relay can now be pointed at
# a power meter on the appliance it switches -- a smart plug's watts, say -- and
# its on/off state then follows the reading instead of the last code sent.
#
# RF has no return path. Until now "Fire On/Off" said only what had been
# transmitted, so a press on the fire's own handset was invisible, and a code
# the fire missed looked exactly like one it obeyed. The fire's plug reads
# 0.5 W in standby and 36-38 W with the flame running, and on 21-09-2026 it
# followed both RF commands within 30 seconds, so the reading is a better
# answer to "is it on" than anything the plugin can remember.
#
# After a send the plugin waits for the meter to agree. If it has not within
# the confirmation time (90 seconds by default, as a Shelly reports about every
# 35), it says the appliance did not respond and shows what the meter reads.
# A change nobody sent from Indigo is logged as one. An optional heavy-load
# line sets a heavyLoad state -- above 500 W, the fire's heater is running.
# With no reading (meter missing, disabled, in error or silent), the state falls
# back to the last code sent, and measuredState says "unknown" so nothing
# downstream mistakes a belief for a measurement.
#
# v1.3.0 (19-09-2026): WATCHDOG. The hub is now checked on a timer, and can be
# brought back by cutting its power.
#
# An RM4 Pro that falls off the network says nothing. It stops answering, and
# because this plugin only ever spoke to it on demand, the first symptom was a
# command that did not arrive. On 19-09-2026 the living room access point
# rebooted; every other device in the room re-associated within minutes and the
# RM4 Pro never did. It sat silent for two hours and forty-two minutes and came
# back ten minutes after its power was pulled by hand.
#
# Nothing could have noticed. Indigo refreshes lastSuccessfulComm on ANY state
# write, and this plugin writes lastError and lastResult on every FAILED send —
# so the more reliably it failed, the more recently it appeared to have
# communicated, and no check based on comm age could ever fire.
#
# The hub device now carries a Watchdog section: how often to check, and
# optionally which switch or smart plug the hub is plugged into. It reports the
# hub missing once (as an error, and on the device's own error state, so it
# shows red and a health monitor can see it), says how long it was away when it
# returns, and with a switch configured it cuts the power after a set delay.
# It allows fifteen minutes between attempts, because one of these takes about
# ten minutes to rejoin a network, and it stops after the configured number of
# attempts rather than cycling a dead unit all night.
#
# v1.2.2 (11-09-2026): GITHUBINFO. The bundle now carries the standard GitHub record
# (GithubInfo: GithubUser/GithubRepo), as the Indigo Domotics and community plugins do.
# No behaviour change.
#
# v1.2.1 (11-09-2026): removed an unused `import logging`, found the day the repo
# gained its ruff gate, CI workflow and version guard. No behaviour change.
#
# v1.2.0 (28-08-2026): ships a requirements.txt so Indigo installs the broadlink
# package itself. Until now the plugin imported it bare and only worked on a
# machine that already happened to have it, so a fresh install logged "the
# broadlink Python package is unavailable" and did nothing else. Also points
# CFBundleURLTypes at this plugin's own repository rather than upstream's.
#
# v1.1.0 (28-08-2026): actionControlDevice handles kDeviceAction.Toggle.
# Indigo does NOT resolve a toggle into TurnOn/TurnOff — it passes Toggle
# straight through, and a plugin without that branch does nothing at all: no
# RF, no state change, no error line. Every dashboard and control-page tile
# sends a toggle, so pressing the fire tile had been a silent no-op since the
# plugin shipped. An `else` now warns on any other action, because "called and
# did nothing" and "never called" look identical in an empty log.

try:
    import indigo
except ImportError:
    indigo = None

import ipaddress
import json
import os
import threading
from datetime import datetime, timedelta


DEFAULT_CODE_STORE = "/Library/Application Support/Perceptive Automation/Python Scripts/broadlink_codes.json"


class Plugin(indigo.PluginBase):
    """Indigo plugin for Broadlink RM4 Pro fixed-code RF commands."""

    def __init__(self, plugin_id, plugin_display_name, plugin_version, plugin_prefs, **kwargs):
        super().__init__(plugin_id, plugin_display_name, plugin_version, plugin_prefs)
        self.debug = self._as_bool(plugin_prefs.get("debugLogging", False))
        self._code_lock = threading.RLock()
        self._learn_lock = threading.Lock()
        self._codes_cache = {}
        self._code_mtimes = {}
        self._stopping = False
        self._broadlink = None
        self._last_probe = {}
        # Whether Indigo accepts clearErrorState on a BATCH state write. None
        # until the first write finds out; see _update_states.
        self._batch_keeps_error = None
        # Power-meter feedback. _meter_map maps a meter's device id to the RF
        # relays that read it; _pending holds a sent command still waiting for
        # the meter to agree. Both are touched from Indigo's callback thread and
        # from runConcurrentThread, hence the lock.
        self._feedback_lock = threading.RLock()
        self._meter_map = {}
        self._pending = {}
        self._subscribed = False

    # ------------------------------------------------------------------
    # Indigo lifecycle and configuration
    # ------------------------------------------------------------------

    def startup(self):
        self._stopping = False
        self.debug = self._as_bool(self.pluginPrefs.get("debugLogging", False))
        try:
            import broadlink
            self._broadlink = broadlink
        except ImportError as exc:
            self._broadlink = None
            self.logger.error("The broadlink Python package is unavailable: %s", exc)
            return

        count = len(self._load_codes())
        self.logger.info("Broadlink RF started; %d stored RF code(s) available", count)

    def shutdown(self):
        self._stopping = True
        self.logger.info("Broadlink RF stopped")

    def validatePrefsConfigUi(self, values_dict):
        errors = indigo.Dict()
        host = str(values_dict.get("defaultHost", "")).strip()
        if not host:
            errors["defaultHost"] = "Enter the RM4 Pro IP address or hostname."
        else:
            try:
                ipaddress.ip_address(host)
            except ValueError:
                if any(ch.isspace() for ch in host):
                    errors["defaultHost"] = "Enter a valid IP address or hostname."

        self._validate_number(values_dict, "defaultPort", 1, 65535, errors, integer=True)
        # Blank is allowed: both learn dialogs say "blank or 0 to scan" and are
        # pre-filled from this setting, so refusing it here broke that promise.
        self._validate_frequency(values_dict.get("defaultFrequency", ""), "defaultFrequency", errors,
                                 allow_blank=True)
        self._validate_repeat(values_dict.get("defaultRepeat", ""), "defaultRepeat", errors)
        if not str(values_dict.get("codeStorePath", "")).strip():
            errors["codeStorePath"] = "Enter a path for the RF code store."

        if errors:
            errors["showAlertText"] = "Please correct the highlighted Broadlink RF settings."
            return False, values_dict, errors
        return True, values_dict

    def closedPrefsConfigUi(self, values_dict, user_cancelled):
        # 1.6.1: the Debug box took effect only at startup, so unticking it and
        # pressing Save left debug lines in the event log until a restart.
        if user_cancelled:
            return
        debug = self._as_bool(values_dict.get("debugLogging", False))
        if debug != self.debug:
            self.debug = debug
            self.logger.info("Debug logging %s", "on" if debug else "off")

    def validateDeviceConfigUi(self, values_dict, type_id, dev_id):
        errors = indigo.Dict()
        if type_id == "rm4Pro":
            host = str(values_dict.get("host", "")).strip()
            if not host:
                errors["host"] = "Enter the RM4 Pro IP address or hostname."
            self._validate_number(values_dict, "port", 1, 65535, errors, integer=True)
            self._validate_frequency(values_dict.get("frequency", ""), "frequency", errors)
            self._validate_repeat(values_dict.get("repeat", ""), "repeat", errors)
            if not str(values_dict.get("codeStorePath", "")).strip():
                errors["codeStorePath"] = "Enter a path for the RF code store."
        elif type_id in ("rfCommand", "rfRelay"):
            if not str(values_dict.get("hubDevice", "")).strip():
                errors["hubDevice"] = "Select a Broadlink RM4 Pro device."
            path = self._code_store_path_from_values(values_dict)
            if type_id == "rfCommand":
                self._validate_code_name(values_dict.get("codeName", ""), "codeName", path, errors)
            else:
                self._validate_code_name(values_dict.get("onCodeName", ""), "onCodeName", path, errors)
                self._validate_code_name(values_dict.get("offCodeName", ""), "offCodeName", path, errors)
                self._validate_feedback(values_dict, errors)

        if errors:
            errors["showAlertText"] = "Please correct the highlighted Broadlink RF settings."
            return False, values_dict, errors
        return True, values_dict

    def validateActionConfigUi(self, values_dict, type_id, dev_id):
        errors = indigo.Dict()
        if type_id in ("learnRfCommand", "learnRfFromMenu"):
            name = str(values_dict.get("codeName", "")).strip()
            if not name or any(ch in name for ch in ",;\n"):
                errors["codeName"] = "Use a non-empty code name without commas or semicolons."
            self._validate_frequency(values_dict.get("frequency", ""), "frequency", errors, allow_blank=True)
        elif type_id == "sendHubCode" and not str(values_dict.get("codeName", "")).strip():
            errors["codeName"] = "Select an RF command."
        if errors:
            errors["showAlertText"] = "Please correct the highlighted action settings."
            return False, values_dict, errors
        return True, values_dict

    # ------------------------------------------------------------------
    # Device lifecycle and Indigo device actions
    # ------------------------------------------------------------------

    def deviceStartComm(self, dev):
        if dev.deviceTypeId == "rm4Pro":
            # A device created before these states existed does not have them,
            # and Indigo REFUSES the write with "state key <id> not defined
            # (ignoring update request)" -- an error per key, per pass, and no
            # watchdog state ever recorded. Adding them to Devices.xml is not
            # enough; the device has to be told its state list has changed, and
            # then re-fetched, because the object in hand still has the old one.
            dev = self._adopt_new_states(dev, self.WATCHDOG_STATES)
            # Seed the watchdog states with what they already hold rather than a
            # blank. A state only appears in Indigo once it has been written, but
            # unreachableSince is the latch that stops the plugin shouting about
            # the same outage twice -- clearing it on every restart would turn
            # "say it once" into "say it once per restart".
            was_missing = str(dev.states.get("unreachableSince") or "").strip()
            self._update_states(
                dev,
                connectionState="Unreachable" if was_missing else "Configured",
                configuredFrequency=self._hub_frequency(dev),
                codeCount=len(self._load_codes(dev)),
                lastCheckedAt=str(dev.states.get("lastCheckedAt") or ""),
                unreachableSince=was_missing,
                recoveryAttempts=self._state_int(dev, "recoveryAttempts"),
                lastRecoveryAt=str(dev.states.get("lastRecoveryAt") or ""),
            )
            if was_missing:
                self._set_error_state(dev, "unreachable")
        elif dev.deviceTypeId == "rfCommand":
            name = str(dev.pluginProps.get("codeName", ""))
            entry = self._load_codes(self._hub_for_command(dev)).get(name, {})
            self._update_states(
                dev,
                selectedCode=name,
                selectedFrequency=self._as_float(entry.get("frequency", 0.0), 0.0),
                lastResult="Ready",
            )
        elif dev.deviceTypeId == "rfRelay":
            dev = self._adopt_new_states(dev, self.FEEDBACK_STATES)
            self._update_states(dev, lastResult="Ready")
            self._register_feedback(dev)
            if self._feedback_config(dev) is None:
                self._update_states(dev, measuredState="unknown", feedbackStatus="Not configured",
                                    heavyLoad=False)
            else:
                self._apply_reading(dev, startup=True)

    def deviceStopComm(self, dev):
        if dev.deviceTypeId == "rm4Pro":
            self._update_states(dev, connectionState="Stopped")
        elif dev.deviceTypeId in ("rfCommand", "rfRelay"):
            self._update_states(dev, lastResult="Stopped")
            if dev.deviceTypeId == "rfRelay":
                self._unregister_feedback(dev.id)

    def deviceUpdated(self, orig_dev, new_dev):
        super().deviceUpdated(orig_dev, new_dev)
        # Our own writes must never feed back into this, or a relay update
        # would re-enter the handler that made it.
        if new_dev.pluginId == self.pluginId:
            return
        with self._feedback_lock:
            relay_ids = list(self._meter_map.get(new_dev.id, ()))
        for relay_id in relay_ids:
            relay = self._device_from_id(relay_id)
            if relay is not None and relay.enabled:
                self._apply_reading(relay)

    # ------------------------------------------------------------------
    # Hub watchdog
    # ------------------------------------------------------------------
    #
    # An RM4 Pro that falls off the network says nothing whatsoever. It stops
    # answering, and the plugin only finds out when something asks it to
    # transmit -- so the first symptom is a command that does not arrive, and
    # on 19-09-2026 that hid a three-hour outage. The hub's access point had
    # rebooted; every other device in the room re-associated within minutes and
    # the RM4 Pro never did. It came back ten minutes after its power was cut
    # by hand.
    #
    # Worse, the device looked healthy throughout. Indigo refreshes
    # lastSuccessfulComm on ANY state write, and this plugin writes lastError
    # and lastResult on every FAILED send -- so the more consistently it failed,
    # the more recently it appeared to have communicated. Nothing watching comm
    # age could ever have noticed.
    #
    # So the watchdog asks the hub directly on a timer, records the answer where
    # a human and a health monitor can both see it, and -- given a switch to do
    # it with -- cuts the power, which is the only thing known to bring one of
    # these back.

    WATCHDOG_TICK_SECONDS = 30      # loop granularity; each hub keeps its own interval
    PROBE_TIMEOUT_SECONDS = 4
    PROBE_ATTEMPTS = 2              # one missed probe is not evidence of absence
    RECOVERY_GRACE_MINUTES = 15     # measured: an RM4 Pro takes ~10 min to rejoin

    def runConcurrentThread(self):
        try:
            while True:
                # The whole body is guarded. One bad pass must log and carry on,
                # never take the watchdog down and leave the hub unwatched.
                try:
                    self._watchdog_pass()
                except Exception:
                    self.logger.exception("Broadlink RF watchdog pass failed")
                # Separately guarded: a hub fault must not stop a confirmation
                # timing out, and the other way round.
                try:
                    self._feedback_pass()
                except Exception:
                    self.logger.exception("Broadlink RF feedback pass failed")
                # StopThread is raised out of self.sleep() and nowhere else, so
                # every wait in this loop has to go through it.
                self.sleep(self.WATCHDOG_TICK_SECONDS)
        except self.StopThread:
            pass

    def _watchdog_pass(self):
        if self._stopping or self._broadlink is None:
            return
        # A learn holds the hub in a listening mode of its own. Probing it
        # mid-learn would both disturb the capture and overwrite the
        # connectionState the learn is using to report progress.
        if self._learn_lock.locked():
            return
        now = self._monotonic()
        for dev in indigo.devices.iter("self"):
            if dev.deviceTypeId != "rm4Pro" or not dev.enabled:
                continue
            interval = self._as_int(dev.pluginProps.get("heartbeatMinutes", 5), 5)
            if interval <= 0:
                # Nothing is watching this hub, so nothing will ever see it come
                # back. Let go of an outage it was carrying rather than leave
                # the error standing for good.
                self._release_latch(dev)
                continue
            last = self._last_probe.get(dev.id, 0.0)
            if last and (now - last) < interval * 60:
                continue
            self._last_probe[dev.id] = now
            self._check_hub(dev)

    def _check_hub(self, hub_id_or_dev):
        # Always work from a freshly fetched device. The copy handed out by
        # devices.iter() is a snapshot, and the watchdog reads states it has
        # written on a previous pass.
        dev = self._refetch(hub_id_or_dev)
        if dev is None:
            return
        stamp = datetime.now()
        if self._hub_answers(dev):
            self._hub_answered(dev, stamp)
        else:
            self._hub_went_quiet(dev, stamp)

    def _hub_answers(self, dev):
        host = self._hub_host(dev)
        if not host:
            return False
        port = self._as_int(dev.pluginProps.get("port", self.pluginPrefs.get("defaultPort", 80)), 80)
        for attempt in range(max(1, self.PROBE_ATTEMPTS)):
            try:
                self._broadlink.hello(host, port=port, timeout=self.PROBE_TIMEOUT_SECONDS)
                return True
            except Exception as exc:
                self.logger.debug("Probe %d of %d for '%s' failed: %s",
                                  attempt + 1, self.PROBE_ATTEMPTS, dev.name, exc)
        return False

    def _hub_answered(self, dev, stamp):
        checked = stamp.strftime("%Y-%m-%d %H:%M:%S")
        since = str(dev.states.get("unreachableSince") or "").strip()
        if not since:
            self._update_states(dev, connectionState="Connected", lastCheckedAt=checked)
            if str(getattr(dev, "errorState", "") or "").strip():
                self._set_error_state(dev, "")        # it answers, so no fault stands
            return
        # It was missing and has come back. Say so with the outage length --
        # that is the number worth having, and nothing else records it.
        self._update_states(
            dev,
            connectionState="Connected",
            lastCheckedAt=checked,
            unreachableSince="",
            recoveryAttempts=0,
            lastError="",
        )
        self._set_error_state(dev, "")
        self.logger.info("'%s' is answering again after %s away.",
                         dev.name, self._describe_gap(since, stamp))

    def _hub_went_quiet(self, dev, stamp):
        checked = stamp.strftime("%Y-%m-%d %H:%M:%S")
        since = str(dev.states.get("unreachableSince") or "").strip()
        if not since:
            # First miss. Latch it in a DEVICE STATE rather than memory, so the
            # "say it once" survives a plugin restart instead of resetting and
            # shouting again.
            self._update_states(
                dev,
                connectionState="Unreachable",
                lastCheckedAt=checked,
                unreachableSince=checked,
                recoveryAttempts=0,
            )
            self._set_error_state(dev, "unreachable")
            self.logger.error(
                "'%s' has stopped answering at %s. Nothing can be sent over RF until it returns.",
                dev.name, self._hub_host(dev) or "its configured address")
            return

        self._update_states(dev, connectionState="Unreachable", lastCheckedAt=checked)
        self._attempt_recovery(dev, since, stamp)

    def _attempt_recovery(self, dev, since, stamp):
        plug_id = self._as_int(dev.pluginProps.get("recoveryPlug", 0), 0)
        if plug_id <= 0:
            return                                    # nothing to switch; reporting only
        max_attempts = self._as_int(dev.pluginProps.get("recoveryMaxAttempts", 2), 2)
        attempts = self._state_int(dev, "recoveryAttempts")
        if attempts >= max_attempts:
            return                                    # already given up, and already said so

        after = self._as_int(dev.pluginProps.get("recoveryAfterMinutes", 10), 10)
        down_minutes = self._minutes_between(since, stamp)
        if down_minutes is None or down_minutes < after:
            return

        # Leave a gap between attempts. One of these takes about ten minutes to
        # rejoin a network after losing power, so cycling again too soon would
        # interrupt the very recovery it is waiting for.
        last_recovery = str(dev.states.get("lastRecoveryAt") or "").strip()
        if last_recovery:
            gap = self._minutes_between(last_recovery, stamp)
            if gap is not None and gap < self.RECOVERY_GRACE_MINUTES:
                return

        plug = self._device_from_id(plug_id)
        if plug is None:
            self.logger.error(
                "'%s' cannot be power-cycled: the switch chosen for it (id %s) no longer exists.",
                dev.name, plug_id)
            return

        off_seconds = self._as_int(dev.pluginProps.get("recoveryOffSeconds", 10), 10)
        off_seconds = max(1, min(off_seconds, 60))
        try:
            # duration= schedules the switch-on with the SERVER, so the hub
            # cannot be left powered off if this plugin restarts mid-cycle.
            indigo.device.turnOff(plug.id, duration=off_seconds)
        except Exception as exc:
            self.logger.error("Could not power-cycle '%s' for '%s': %s", plug.name, dev.name, exc)
            return

        attempts += 1
        self._update_states(
            dev,
            recoveryAttempts=attempts,
            lastRecoveryAt=stamp.strftime("%Y-%m-%d %H:%M:%S"),
        )
        self.logger.info(
            "'%s' has been missing for %s, so '%s' goes off for %d seconds to restart it "
            "(attempt %d of %d).",
            dev.name, self._describe_gap(since, stamp), plug.name, off_seconds,
            attempts, max_attempts)
        if attempts >= max_attempts:
            # Terminate, and say so once. A dead unit must not be cycled all night.
            self.logger.error(
                "'%s' has now been power-cycled %d time(s) without coming back. "
                "Leaving it alone -- it needs looking at.",
                dev.name, attempts)

    def _release_latch(self, dev):
        """The watchdog was turned off during an outage: stop claiming one."""
        dev = self._refetch(dev) or dev
        if not str(dev.states.get("unreachableSince") or "").strip():
            return
        self._update_states(dev, connectionState="Configured", unreachableSince="",
                            recoveryAttempts=0)
        self._set_error_state(dev, "")
        self.logger.info("'%s' is no longer checked, so it is no longer shown as unreachable.",
                         dev.name)

    def switchable_devices(self, filter_str="", values_dict=None, type_id="", target_id=0):
        """Relay devices the watchdog could cut power with, for the hub's config dialog."""
        options = [("0", "None -- report only")]
        for dev in indigo.devices.iter("indigo.relay"):
            if dev.pluginId == self.pluginId:
                continue          # our own RF relays are one-way; they cannot cut mains
            options.append((str(dev.id), dev.name))
        return options

    # -- watchdog helpers ----------------------------------------------

    WATCHDOG_STATES = ("lastCheckedAt", "unreachableSince", "recoveryAttempts", "lastRecoveryAt")

    def _adopt_new_states(self, dev, keys):
        """Make sure a device carries `keys`, re-reading it if its list changed."""
        if all(key in dev.states for key in keys):
            return dev
        try:
            dev.stateListOrDisplayStateIdChanged()
        except Exception as exc:
            self.logger.debug("Could not refresh the state list for '%s': %s", dev.name, exc)
            return dev
        return self._refetch(dev) or dev

    def _refetch(self, dev_or_id):
        dev_id = getattr(dev_or_id, "id", dev_or_id)
        return self._device_from_id(dev_id)

    def _set_error_state(self, dev, message):
        """Show the fault on the device itself, so Indigo and any health monitor see it."""
        try:
            dev.setErrorStateOnServer(message)
        except Exception as exc:
            self.logger.debug("Could not set the error state on '%s': %s", dev.name, exc)

    @staticmethod
    def _minutes_between(stamp_text, now):
        try:
            then = datetime.strptime(str(stamp_text).strip(), "%Y-%m-%d %H:%M:%S")
        except (TypeError, ValueError):
            return None
        return max(0.0, (now.timestamp() - then.timestamp()) / 60.0)

    @classmethod
    def _describe_gap(cls, stamp_text, now):
        """A gap in the words a person uses, never a bare number of minutes."""
        minutes = cls._minutes_between(stamp_text, now)
        if minutes is None:
            return "an unknown time"
        minutes = int(round(minutes))
        if minutes < 1:
            return "less than a minute"
        if minutes == 1:
            return "1 minute"
        if minutes < 60:
            return "%d minutes" % minutes
        hours, rest = divmod(minutes, 60)
        hour_text = "1 hour" if hours == 1 else "%d hours" % hours
        if rest == 0:
            return hour_text
        return "%s and %s" % (hour_text, "1 minute" if rest == 1 else "%d minutes" % rest)

    def actionControlDevice(self, action, dev):
        """Provide normal Indigo On/Off actions for Broadlink RF Relay devices."""
        if dev.deviceTypeId != "rfRelay":
            return

        if action.deviceAction == indigo.kDeviceAction.TurnOn:
            self._switch(dev, True)
        elif action.deviceAction == indigo.kDeviceAction.TurnOff:
            self._switch(dev, False)
        elif action.deviceAction == indigo.kDeviceAction.Toggle:
            # Indigo does NOT resolve a toggle into TurnOn/TurnOff — it passes
            # kDeviceAction.Toggle straight through, and a plugin that does not
            # implement it simply does nothing. No RF, no state change, no error
            # line: the press is silently swallowed. That is what every dashboard
            # and control-page tile on this device was doing, because those send
            # a toggle rather than an explicit on/off.
            #
            # WHAT WE FLIP FROM DEPENDS ON THE POWER METER. With one configured,
            # onOffState follows the reading, so a fire lit from its own handset
            # reads on and a toggle turns it off. Without one, onOffState is only
            # what was last transmitted -- a belief, not a reading -- and a
            # toggle after a handset press goes the wrong way. Use the explicit
            # Turn On / Turn Off actions when you need to ASSERT a state.
            turning_on = self._toggle_target(dev)
            if turning_on is not None:
                self._switch(dev, turning_on)
        elif action.deviceAction == indigo.kUniversalAction.RequestStatus:
            if self._feedback_config(dev) is None:
                self._update_states(dev, lastResult="RF devices do not report state; last command retained")
            else:
                self._apply_reading(dev)
                dev = self._refetch(dev) or dev
                self.logger.info("'%s': %s (%s).", dev.name,
                                 dev.states.get("feedbackStatus", ""),
                                 self._fmt_watts(dev.states.get("measuredWatts")))
        else:
            # Anything else is a command this device cannot honour. Say so:
            # without this, "called and did nothing" and "never called at all"
            # look identical in an empty log, and they have different causes.
            self.logger.warning(
                f'"{dev.name}" received {action.deviceAction!r}, which an RF relay '
                f'cannot perform — ignored')


    # ------------------------------------------------------------------
    # Power-meter feedback for RF relays
    # ------------------------------------------------------------------
    #
    # RF is one-way, so an RF relay's onOffState has only ever been the last
    # code sent. A power meter on the appliance -- a smart plug's watts -- turns
    # that into a reading: above the "on" line it is on, below it is off.
    #
    # After a send, readings that still disagree are ignored until the
    # confirmation time runs out, because the meter reports on its own schedule
    # and the first reading after a send often predates the appliance acting on
    # it. When time runs out the reading wins and the plugin says the appliance
    # did not respond.
    #
    # With no usable reading the relay falls back to open loop and says so in
    # measuredState ("unknown"), so nothing downstream mistakes the last code
    # sent for a measurement.

    FEEDBACK_STATES = ("measuredWatts", "measuredState", "feedbackStatus", "heavyLoad")
    FEEDBACK_DEFAULT_ON_WATTS = 10.0
    FEEDBACK_DEFAULT_TIMEOUT = 90       # a Shelly plug reports roughly every 35 s
    FEEDBACK_STALE_MINUTES = 15         # no comm from the meter for this long = no reading
    POWER_STATE_PREFERENCE = ("powerWatts", "curEnergyLevel", "power", "watts")

    def _feedback_config(self, dev):
        """The relay's meter settings, or None when it has no meter."""
        props = dev.pluginProps
        meter_id = self._as_int(props.get("feedbackDevice", 0), 0)
        if meter_id <= 0:
            return None
        on_watts = self._as_float(props.get("feedbackOnWatts", ""), self.FEEDBACK_DEFAULT_ON_WATTS)
        if on_watts <= 0:
            on_watts = self.FEEDBACK_DEFAULT_ON_WATTS
        timeout = self._as_int(props.get("feedbackTimeoutSeconds", ""), self.FEEDBACK_DEFAULT_TIMEOUT)
        return {
            "meter_id": meter_id,
            "state": str(props.get("feedbackStateName", "") or "").strip(),
            "on_watts": on_watts,
            "timeout": max(20, min(timeout, 600)),
            "heavy": max(0.0, self._as_float(props.get("feedbackHeavyWatts", ""), 0.0)),
        }

    def _register_feedback(self, dev):
        cfg = self._feedback_config(dev)
        with self._feedback_lock:
            for relays in self._meter_map.values():
                relays.discard(dev.id)
            if cfg is not None:
                self._meter_map.setdefault(cfg["meter_id"], set()).add(dev.id)
        if cfg is not None and not self._subscribed:
            # Only a plugin with a meter to watch pays for every device change
            # in the house being sent to it.
            try:
                indigo.devices.subscribeToChanges()
                self._subscribed = True
            except Exception as exc:
                self.logger.error("Could not watch device changes; power readings will "
                                  "only be checked every %d seconds: %s",
                                  self.WATCHDOG_TICK_SECONDS, exc)

    def _unregister_feedback(self, relay_id):
        with self._feedback_lock:
            for relays in self._meter_map.values():
                relays.discard(relay_id)
            self._pending.pop(relay_id, None)

    def _toggle_target(self, dev):
        """Which way a Toggle should go, or None to refuse it."""
        cfg = self._feedback_config(dev)
        with self._feedback_lock:
            waiting = dev.id in self._pending
        if cfg is None or not waiting:
            return not dev.onState
        # A command is still unanswered, so onOffState may only be what was
        # asked for. Go by the meter, or not at all.
        watts, _meter, why = self._read_meter(cfg)
        if watts is None:
            self.logger.warning(
                "'%s' was not toggled: the last command is still waiting to be confirmed "
                "and %s. Use Turn On or Turn Off.", dev.name, why)
            return None
        return watts < cfg["on_watts"]

    def _switch(self, dev, turning_on):
        """Send the On or Off code and record what can honestly be said afterwards."""
        code_name = str(dev.pluginProps.get("onCodeName" if turning_on else "offCodeName", ""))
        # Recorded BEFORE the send, so a meter check running while the code is
        # going out cannot flip the state.
        pending, older = self._expect(dev, turning_on)
        try:
            result = self._send_from_device(dev, code_name)
        finally:
            if pending is not None:
                pending["sending"] = False

        if result is False:                    # nothing was transmitted
            if pending is not None:
                with self._feedback_lock:
                    if self._pending.get(dev.id) is pending:
                        self._pending.pop(dev.id)
                        if older is not None:
                            self._pending[dev.id] = older
                fresh = self._refetch(dev) or dev
                if str(fresh.states.get("feedbackStatus", "")).startswith("Waiting"):
                    self._apply_reading(fresh)
            return

        if result:
            dev.updateStateOnServer("onOffState", turning_on)
        if pending is None:
            return
        cfg = self._feedback_config(dev)
        pending["sent"] = self._monotonic()
        pending["deadline"] = pending["sent"] + cfg["timeout"]
        if result:
            self._apply_reading(self._refetch(dev) or dev)
        else:
            # May have been sent. Leave measuredState unknown until the meter
            # next speaks, rather than answering with an old reading.
            self._update_states(dev, feedbackStatus="Waiting for %s" % ("on" if turning_on else "off"))

    def _expect(self, dev, expected_on):
        """Record a command about to be sent, so the meter can confirm or refute it.

        Returns (the new record, the one it replaced); both None with no meter.
        """
        cfg = self._feedback_config(dev)
        if cfg is None:
            return None, None
        now = self._monotonic()
        pending = {
            "on": bool(expected_on),
            "sent": now,
            "deadline": now + cfg["timeout"],
            "sending": True,
            # measuredState before the send: an uncertain send writes "unknown"
            # there, which must not read as the meter having been lost.
            "was": str(dev.states.get("measuredState", "") or ""),
        }
        with self._feedback_lock:
            older = self._pending.get(dev.id)
            self._pending[dev.id] = pending
        return pending, older

    def _feedback_pass(self):
        """Time out unanswered commands, and notice a meter that has gone quiet."""
        for dev in indigo.devices.iter("self"):
            if dev.deviceTypeId == "rfRelay" and dev.enabled and self._feedback_config(dev):
                self._apply_reading(dev)

    def _power_state_key(self, meter, wanted=""):
        if wanted:
            return wanted
        for key in self.POWER_STATE_PREFERENCE:
            if key in meter.states:
                return key
        return ""

    def _read_meter(self, cfg):
        """(watts, meter, None) for a usable reading, else (None, meter, why)."""
        meter = self._device_from_id(cfg["meter_id"])
        if meter is None:
            return None, None, "the power meter no longer exists"
        if not getattr(meter, "enabled", True):
            return None, meter, f"'{meter.name}' is disabled"
        if str(getattr(meter, "errorState", "") or "").strip():
            return None, meter, f"'{meter.name}' is in error"
        key = self._power_state_key(meter, cfg["state"])
        value = meter.states.get(key) if key else None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            value = self._as_float(value, None) if isinstance(value, str) else None
        if value is None:
            return None, meter, f"'{meter.name}' has no numeric {key or 'power'} reading"
        last_comm = getattr(meter, "lastSuccessfulComm", None)
        if isinstance(last_comm, datetime):
            silent = (datetime.now() - last_comm).total_seconds() / 60.0
            if silent > self.FEEDBACK_STALE_MINUTES:
                return None, meter, (f"'{meter.name}' has not reported for "
                                     f"{self._describe_minutes(silent)}")
        return float(value), meter, None

    def _apply_reading(self, relay, startup=False):
        """Bring one relay's state into line with its meter. Writes only what changed."""
        cfg = self._feedback_config(relay)
        if cfg is None:
            return
        watts, meter, why = self._read_meter(cfg)
        previous = str(relay.states.get("measuredState", "") or "")
        with self._feedback_lock:
            pending = self._pending.get(relay.id)
            if pending is not None and previous == "unknown" and pending.get("was") in ("on", "off"):
                previous = pending.pop("was")
        sending = pending is not None and pending.get("sending", False)

        if watts is None:
            updates = {"measuredState": "unknown", "feedbackStatus": "No reading"}
            if previous in ("on", "off"):
                # Once per loss: measuredState is the latch, and it is a device
                # state, so a restart does not make the plugin say it again.
                self.logger.warning(
                    "'%s' can no longer read its power meter: %s. Until it can, its state "
                    "is only the last code sent.", relay.name, why)
            if pending and not sending and self._monotonic() >= pending["deadline"]:
                self._claim_pending(relay.id, pending)
            self._write_changed(relay, updates)
            return

        is_on = watts >= cfg["on_watts"]
        heavy = cfg["heavy"] > 0 and watts >= cfg["heavy"]
        word = "on" if is_on else "off"
        updates = {
            "measuredWatts": round(watts, 1),
            "measuredState": word,
            "heavyLoad": heavy,
        }
        reading = f"'{meter.name}' reads {self._fmt_watts(watts)}"

        if previous == "unknown" and not startup:
            self.logger.info("'%s' can read its power meter again: %s.", relay.name, reading)

        if pending is not None:
            wanted = "on" if pending["on"] else "off"
            if sending:
                updates["feedbackStatus"] = f"Waiting for {wanted}"
            elif is_on == pending["on"]:
                if not self._claim_pending(relay.id, pending):
                    return
                updates["feedbackStatus"] = f"{word.capitalize()} (measured)"
                updates["onOffState"] = is_on
                self.logger.debug("'%s' confirmed %s after %d seconds: %s.", relay.name, word,
                                  int(self._monotonic() - pending["sent"]), reading)
            elif self._monotonic() >= pending["deadline"]:
                if not self._claim_pending(relay.id, pending):
                    return
                updates["feedbackStatus"] = f"Did not turn {wanted}"
                updates["onOffState"] = is_on
                self.logger.warning(
                    "'%s' was sent %s %d seconds ago but %s, so it has not responded. "
                    "It is shown as %s.", relay.name, wanted.upper(),
                    int(self._monotonic() - pending["sent"]), reading, word)
            else:
                updates["feedbackStatus"] = f"Waiting for {wanted}"
        else:
            if str(relay.states.get("feedbackStatus", "")).startswith("Did not turn") \
                    and bool(relay.onState) == is_on:
                pass                  # keep the failure visible until the reading changes
            else:
                updates["feedbackStatus"] = f"{word.capitalize()} (measured)"
            if bool(relay.onState) != is_on:
                updates["onOffState"] = is_on
                updates["feedbackStatus"] = f"{word.capitalize()} (measured)"
                if startup:
                    self.logger.info("'%s' is %s: %s.", relay.name, word, reading)
                else:
                    self.logger.info("'%s' is now %s: %s. It was switched by something "
                                     "other than this plugin.", relay.name, word, reading)

        if cfg["heavy"] > 0 and bool(relay.states.get("heavyLoad", False)) != heavy \
                and "heavyLoad" in relay.states and not startup:
            if heavy:
                self.logger.info("'%s' is drawing %s, above its %s heavy-load line.",
                                 relay.name, self._fmt_watts(watts), self._fmt_watts(cfg["heavy"]))
            else:
                self.logger.info("'%s' has dropped to %s, below its %s heavy-load line.",
                                 relay.name, self._fmt_watts(watts), self._fmt_watts(cfg["heavy"]))
        self._write_changed(relay, updates)

    def _claim_pending(self, relay_id, pending):
        """Remove this command if it is still the one waiting. True for one caller only."""
        with self._feedback_lock:
            if self._pending.get(relay_id) is not pending:
                return False
            del self._pending[relay_id]
            return True

    def _write_changed(self, dev, updates):
        """Write only the states whose value differs, so a meter reporting every
        few seconds does not rewrite the relay every few seconds."""
        changed = {k: v for k, v in updates.items() if dev.states.get(k) != v}
        if "onOffState" in changed:
            try:
                dev.updateStateOnServer("onOffState", changed.pop("onOffState"))
            except Exception as exc:
                self.logger.debug("Could not update '%s' onOffState: %s", dev.name, exc)
        if changed:
            self._update_states(dev, **changed)

    @staticmethod
    def _fmt_watts(value):
        try:
            watts = float(value)
        except (TypeError, ValueError):
            return "no reading"
        if abs(watts) < 10:
            return "%.1f W" % watts
        return "{:,} W".format(int(round(watts)))

    @classmethod
    def _describe_minutes(cls, minutes):
        return cls._describe_gap("2000-01-01 00:00:00",
                                 datetime(2000, 1, 1) + timedelta(minutes=minutes))

    def _validate_feedback(self, values_dict, errors):
        meter_id = self._as_int(values_dict.get("feedbackDevice", 0), 0)
        if meter_id <= 0:
            return
        meter = self._device_from_id(meter_id)
        if meter is None:
            errors["feedbackDevice"] = "That device no longer exists."
            return
        key = str(values_dict.get("feedbackStateName", "") or "").strip()
        if not key:
            key = self._power_state_key(meter)
            values_dict["feedbackStateName"] = key
        value = meter.states.get(key) if key else None
        if not key or isinstance(value, bool) or self._as_float(value, None) is None:
            errors["feedbackStateName"] = "Choose a reading in watts from this device."
        on_watts = self._as_float(values_dict.get("feedbackOnWatts", ""), None)
        if on_watts is None or on_watts <= 0:
            errors["feedbackOnWatts"] = "Enter the number of watts above which it counts as on."
        timeout = self._as_int(values_dict.get("feedbackTimeoutSeconds", ""), None)
        if timeout is None or not 20 <= timeout <= 600:
            errors["feedbackTimeoutSeconds"] = "Enter a number of seconds from 20 to 600."
        heavy_text = str(values_dict.get("feedbackHeavyWatts", "") or "").strip()
        if heavy_text:
            heavy = self._as_float(heavy_text, None)
            if heavy is None or (on_watts is not None and heavy <= on_watts):
                errors["feedbackHeavyWatts"] = "Leave blank, or enter more watts than the on line."

    def meter_devices(self, filter_str="", values_dict=None, type_id="", target_id=0):
        """Devices carrying a power reading, for the relay's config dialog."""
        options = [("0", "None -- state is the last code sent")]
        for dev in indigo.devices.iter():
            if dev.pluginId == self.pluginId:
                continue
            if self._power_state_key(dev):
                options.append((str(dev.id), dev.name))
        return options

    def meter_states(self, filter_str="", values_dict=None, type_id="", target_id=0):
        """Numeric states of the chosen meter, power readings first."""
        values_dict = values_dict or {}
        meter = self._device_from_id(values_dict.get("feedbackDevice", 0))
        if meter is None:
            # Not ("", ...): Indigo refuses an empty option id and logs
            # "UI dynamic list function returned illegal ID string".
            return []
        keys = [k for k, v in meter.states.items()
                if not k.endswith(".ui") and not isinstance(v, bool) and isinstance(v, (int, float))]
        keys.sort(key=lambda k: (k not in self.POWER_STATE_PREFERENCE, k.lower()))
        return [(k, "%s (now %s)" % (k, meter.states.get(k))) for k in keys]

    def feedback_device_changed(self, values_dict, type_id="", dev_id=0):
        """Pick the likely reading as soon as a meter is chosen."""
        meter = self._device_from_id(values_dict.get("feedbackDevice", 0))
        if meter is not None:
            values_dict["feedbackStateName"] = self._power_state_key(meter)
        return values_dict

    # ------------------------------------------------------------------
    # Dynamic lists and menu dialogs
    # ------------------------------------------------------------------

    def hub_devices(self, filter_str="", values_dict=None, type_id="", target_id=0):
        # DELIBERATELY includes disabled hubs, unlike _watchdog_pass() and
        # _hub_for_command(). This is the picker: a hub switched off for the
        # afternoon must still be choosable, or configuring a device while its
        # hub is out of service becomes impossible. A command bound to a
        # disabled hub then fails at send time, which is the right place for it
        # to fail -- the user disabled the hub on purpose.
        return [(str(dev.id), dev.name) for dev in indigo.devices.iter("self")
                if dev.deviceTypeId == "rm4Pro"]

    def available_codes(self, filter_str="", values_dict=None, type_id="", target_id=0):
        hub = None
        values_dict = values_dict or {}
        selected_hub = values_dict.get("hubDevice", "")
        if selected_hub:
            hub = self._device_from_id(selected_hub)
        if hub is None and target_id:
            target = self._device_from_id(target_id)
            if target is not None:
                hub = target if target.deviceTypeId == "rm4Pro" else self._hub_for_command(target)
        options = []
        for name, entry in sorted(self._load_codes(hub).items()):
            frequency = entry.get("frequency", "")
            label = f"{name} ({frequency} MHz)" if frequency else name
            options.append((str(name), label))
        return options

    def getMenuActionConfigUiValues(self, menu_id):
        values = indigo.Dict()
        if menu_id == "learnRfFromMenu":
            hubs = self.hub_devices()
            if hubs:
                values["hubDevice"] = hubs[0][0]
            values["frequency"] = str(self.pluginPrefs.get("defaultFrequency", "433.92"))
        return values

    def learn_rf_from_menu(self, values_dict, menu_id):
        hub = self._device_from_id(values_dict.get("hubDevice"))
        if hub is None:
            return False, values_dict, indigo.Dict({"hubDevice": "Select an RM4 Pro device."})
        self._start_learning(
            hub,
            str(values_dict.get("codeName", "")).strip(),
            values_dict.get("frequency", ""),
        )
        return True

    def import_codes_from_menu(self):
        count = len(self._load_codes(force=True))
        self.logger.info("RF code store reloaded: %d code(s) available", count)

    def list_codes(self):
        codes = self._load_codes(force=True)
        if not codes:
            self.logger.warning("No RF codes are stored")
            return
        for name, entry in sorted(codes.items()):
            packet_hex = self._packet_hex(entry)
            self.logger.info(
                "RF code '%s': %s MHz, %d bytes, %s",
                name,
                entry.get("frequency", "unknown"),
                len(bytes.fromhex(packet_hex)) if packet_hex else 0,
                entry.get("note", "no note"),
            )

    def diagnose_hubs(self):
        # Every hub, disabled ones included: a diagnostic that silently omitted
        # a hub would answer the wrong question. Contrast _watchdog_pass() and
        # _hub_for_command(), which ACT and so must skip what is out of service.
        for hub in (dev for dev in indigo.devices.iter("self")
                    if dev.deviceTypeId == "rm4Pro"):
            self._diagnose_hub(hub)

    def discover_hubs(self):
        """Find Broadlink devices on the local network and log their addresses."""
        try:
            if self._broadlink is None:
                import broadlink
                self._broadlink = broadlink
            self.logger.info("Searching the local network for Broadlink devices...")
            found = self._broadlink.discover(timeout=5)
            if not found:
                self.logger.warning("No Broadlink devices were found on the local network")
                return
            for device in found:
                address = getattr(device, "host", ("unknown", 0))
                self.logger.info(
                    "Found Broadlink device: %s at %s:%s, type 0x%04x",
                    getattr(device, "model", "unknown"), address[0], address[1],
                    getattr(device, "devtype", 0),
                )
        except Exception as exc:
            self.logger.error("Broadlink discovery failed: %s", exc)

    # ------------------------------------------------------------------
    # Custom actions
    # ------------------------------------------------------------------

    def send_rf_command(self, action, dev):
        if dev.deviceTypeId != "rfCommand":
            return
        name = str(dev.pluginProps.get("codeName", ""))
        self._send_from_device(dev, name)

    def learn_rf_command(self, action, dev):
        # On a hub, learn with that hub. _hub_for_command() reads a hubDevice
        # prop a hub does not have, so with two hubs it found none.
        hub = dev if dev.deviceTypeId == "rm4Pro" else self._hub_for_command(dev)
        if hub is None:
            self.logger.error("No RM4 Pro selected for '%s'", dev.name)
            return
        props = getattr(action, "props", {})
        name = str(props.get("codeName", dev.pluginProps.get("codeName", ""))).strip()
        frequency = props.get("frequency", self._hub_frequency(hub))
        self._start_learning(hub, name, frequency, target_dev=None if dev.id == hub.id else dev)

    def scan_rf_frequency(self, action, dev):
        hub = dev if dev.deviceTypeId == "rm4Pro" else self._hub_for_command(dev)
        if hub is not None:
            self._start_scan(hub)

    def send_hub_code(self, action, dev):
        if dev.deviceTypeId != "rm4Pro":
            return
        name = str(getattr(action, "props", {}).get("codeName", "")).strip()
        self._send_code(hub=dev, code_name=name, target_dev=dev)

    def import_codes(self, action, dev):
        # A Command or Relay device sends from its hub's store, so that is the
        # store to reload -- not the plugin-wide one, which a hub with its own
        # store path never reads.
        hub = dev if dev.deviceTypeId == "rm4Pro" else self._hub_for_command(dev)
        if hub is None:
            self.logger.error("No RM4 Pro selected for '%s'; no RF code store reloaded", dev.name)
            return
        count = len(self._load_codes(hub, force=True))
        self.logger.info("RF code store for '%s' reloaded: %d code(s) available", hub.name, count)

    def diagnose_hub(self, action, dev):
        hub = dev if dev.deviceTypeId == "rm4Pro" else self._hub_for_command(dev)
        if hub is not None:
            self._diagnose_hub(hub)

    # ------------------------------------------------------------------
    # RF implementation
    # ------------------------------------------------------------------

    def _send_from_device(self, dev, code_name):
        if dev.deviceTypeId == "rm4Pro":
            hub = dev
        else:
            hub = self._hub_for_command(dev)
        if hub is None:
            self.logger.error("No Broadlink RM4 Pro is selected for '%s'", dev.name)
            self._update_states(dev, lastResult="Failed", lastError="No RM4 Pro selected")
            return False
        repeat = self._as_int(dev.pluginProps.get("repeatOverride", ""), 0)
        return self._send_code(hub, code_name, repeat=repeat or None, target_dev=dev)

    def _send_code(self, hub, code_name, repeat=None, target_dev=None):
        code_name = str(code_name).strip()
        codes = self._load_codes(hub)
        entry = codes.get(code_name)
        packet_hex = self._packet_hex(entry or {})
        if not packet_hex:
            message = f"No stored RF code named '{code_name}'"
            self.logger.error(message)
            self._update_states(target_dev or hub, lastResult="Failed", lastError=message)
            return False

        transmitted = False
        try:
            packet = bytes.fromhex(packet_hex)
            broadlink_device = self._connect(hub)
            count = repeat or self._hub_repeat(hub)
            for index in range(max(1, count)):
                transmitted = True      # from here the appliance may have had it
                broadlink_device.send_data(packet)
                if index + 1 < count:
                    self.sleep(0.20)
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._update_states(
                hub,
                connectionState="Connected",
                lastCommand=code_name,
                lastResult="Sent",
                lastError="",
                lastSentAt=timestamp,
                sentCount=self._state_int(hub, "sentCount") + 1,
                codeCount=len(codes),
            )
            if target_dev is not None and target_dev.id != hub.id:
                updates = {
                    "lastResult": "Sent",
                    "lastError": "",
                    "lastSentAt": timestamp,
                    "sentCount": self._state_int(target_dev, "sentCount") + 1,
                }
                # Only a relay declares lastCommand. A Command device always
                # sends its own code, which selectedCode already names, and
                # Indigo refuses a write to a state the device does not have.
                if target_dev.deviceTypeId == "rfRelay":
                    updates["lastCommand"] = code_name
                self._update_states(target_dev, **updates)
            self.logger.info("Sent Broadlink RF code '%s' at %s MHz (%d repeat(s))",
                             code_name, entry.get("frequency", "unknown"), count)
            return True
        except self.StopThread:
            if transmitted:
                self._record_uncertain(hub, target_dev, code_name, "the plugin was stopped part way")
            raise
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            if transmitted:
                self._record_uncertain(hub, target_dev, code_name, message, hub_fault=True)
                return None             # neither sent nor failed; never retried
            self.logger.error("Broadlink RF send failed for '%s': %s", code_name, message)
            self._update_states(hub, connectionState="Error", lastResult="Failed", lastError=message)
            if target_dev is not None and target_dev.id != hub.id:
                self._update_states(target_dev, lastResult="Failed", lastError=message)
            return False

    def _record_uncertain(self, hub, target_dev, code_name, reason, hub_fault=False):
        """The hub was handed the code and then something went wrong."""
        message = f"'{code_name}' may have been sent: {reason}"
        self.logger.error("Broadlink RF code %s. It has not been sent again.", message)
        updates = {"lastResult": "Uncertain", "lastError": message}
        if hub_fault:
            self._update_states(hub, connectionState="Error", **updates)
        else:
            self._update_states(hub, **updates)
        if target_dev is not None and target_dev.id != hub.id:
            if target_dev.deviceTypeId == "rfRelay":
                updates["measuredState"] = "unknown"
            self._update_states(target_dev, **updates)

    def _start_learning(self, hub, code_name, frequency, target_dev=None):
        code_name = str(code_name).strip()
        if not code_name:
            self.logger.error("RF learning needs a code name")
            return
        if self._learn_lock.locked():
            self.logger.warning("An RF learn or frequency scan is already running")
            return
        try:
            parsed_frequency = float(str(frequency).strip()) if str(frequency).strip() else 0.0
        except ValueError:
            self.logger.error("Invalid RF frequency: %s", frequency)
            return
        threading.Thread(
            target=self._learn_worker,
            args=(hub, code_name, parsed_frequency, target_dev),
            name="BroadlinkRFLearn",
            daemon=True,
        ).start()

    def _learn_worker(self, hub, code_name, frequency, target_dev):
        with self._learn_lock:
            device, listening = None, False
            try:
                device = self._connect(hub)
                if frequency <= 0:
                    listening = True
                    device.sweep_frequency()
                    self.logger.info("RF frequency scan started. Hold the remote button near the RM4 Pro.")
                    deadline = self._monotonic() + 30
                    found = False
                    while self._monotonic() < deadline and not self._stopping:
                        self.sleep(1)
                        found, frequency = device.check_frequency()
                        if found:
                            break
                    if not found:
                        self.logger.error("RF frequency scan timed out")
                        return
                    self.logger.info("RF frequency found: %.3f MHz", frequency)

                listening = True
                device.find_rf_packet(frequency)
                self._update_states(hub, connectionState="Learning", configuredFrequency=frequency)
                self.logger.info(
                    "RF learning ready at %.3f MHz. Press and hold the SAME remote button for 2–3 seconds now.",
                    frequency,
                )
                packet = None
                deadline = self._monotonic() + 30
                while self._monotonic() < deadline and not self._stopping:
                    self.sleep(1)
                    try:
                        candidate = device.check_data()
                    except Exception:
                        continue
                    if candidate and len(candidate) >= 20:
                        packet = bytes(candidate)
                        listening = False
                        break
                if packet is None:
                    self.logger.error("RF learning timed out; no usable packet was captured")
                    self._update_states(hub, connectionState="Ready", lastResult="Learn timed out")
                    return

                packet_hex = packet.hex()
                codes = self._load_codes(hub, force=True)
                codes[code_name] = {
                    "frequency": round(float(frequency), 3),
                    "hex": packet_hex,
                    "packet": packet_hex,
                    "bytes": len(packet),
                    "learned": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "valid": True,
                }
                self._save_codes(self._code_store_path(hub), codes)
                self._load_codes(hub, force=True)
                self._update_states(
                    hub,
                    connectionState="Ready",
                    configuredFrequency=float(frequency),
                    codeCount=len(codes),
                    lastCommand=f"Learned {code_name}",
                    lastResult="Learned",
                    lastError="",
                )
                if target_dev is not None:
                    # The action promises to SAVE a code under a name, not to
                    # re-point the device. So the device keeps sending the code
                    # in its settings, and selectedCode keeps saying which one
                    # that is. Only when the device's own code was re-learned
                    # does its selection change: the new capture's frequency.
                    updates = {"lastResult": "Learned", "lastError": ""}
                    if (target_dev.deviceTypeId == "rfCommand"
                            and str(target_dev.pluginProps.get("codeName", "")).strip() == code_name):
                        updates["selectedCode"] = code_name
                        updates["selectedFrequency"] = float(frequency)
                    self._update_states(target_dev, **updates)
                self.logger.info("RF code '%s' learned: %.3f MHz, %d bytes", code_name, frequency, len(packet))
            except Exception as exc:
                self.logger.exception("Broadlink RF learning failed: %s", exc)
                self._update_states(hub, connectionState="Error", lastResult="Learn failed", lastError=str(exc))
            finally:
                if listening:
                    self._cancel_listening(device)

    def _start_scan(self, hub):
        if self._learn_lock.locked():
            self.logger.warning("An RF learn or frequency scan is already running")
            return
        threading.Thread(target=self._scan_worker, args=(hub,), name="BroadlinkRFScan", daemon=True).start()

    def _scan_worker(self, hub):
        with self._learn_lock:
            device, listening = None, False
            try:
                device = self._connect(hub)
                listening = True
                device.sweep_frequency()
                self.logger.info("RF frequency scan started. Hold a remote button near the RM4 Pro.")
                deadline = self._monotonic() + 30
                while self._monotonic() < deadline and not self._stopping:
                    self.sleep(1)
                    found, frequency = device.check_frequency()
                    if found:
                        listening = False
                        self._update_states(hub, configuredFrequency=float(frequency), lastResult="Frequency found")
                        self.logger.info("RF frequency found: %.3f MHz", frequency)
                        return
                self.logger.warning("RF frequency scan timed out")
                self._update_states(hub, lastResult="Frequency scan timed out")
            except Exception as exc:
                self.logger.exception("Broadlink RF frequency scan failed: %s", exc)
            finally:
                if listening:
                    self._cancel_listening(device)

    def _cancel_listening(self, device):
        """Take the hub out of sweep or learn mode after a capture that did not finish."""
        try:
            device.cancel_sweep_frequency()
        except Exception as exc:
            self.logger.debug("Could not cancel the RF sweep: %s", exc)

    # ------------------------------------------------------------------
    # Storage, connection and state helpers
    # ------------------------------------------------------------------

    def _connect(self, hub):
        if self._broadlink is None:
            import broadlink
            self._broadlink = broadlink
        host = self._hub_host(hub)
        port = self._as_int(hub.pluginProps.get("port", self.pluginPrefs.get("defaultPort", 80)), 80)
        device = self._broadlink.hello(host, port=port, timeout=5)
        if not device.auth():
            raise RuntimeError("Broadlink authentication failed; check the app lock setting")
        return device

    def _diagnose_hub(self, hub):
        try:
            device = self._connect(hub)
            firmware = device.get_fwversion()
            self._update_states(
                hub,
                connectionState="Connected",
                firmwareVersion=str(firmware),
                codeCount=len(self._load_codes(hub)),
                lastResult="Diagnosis complete",
                lastError="",
            )
            self.logger.info(
                "RM4 Pro '%s': %s, type 0x%04x, firmware %s, %d RF code(s)",
                hub.name, device.model, device.devtype, firmware, len(self._load_codes(hub)),
            )
        except Exception as exc:
            self.logger.error("RM4 Pro diagnosis failed for '%s': %s", hub.name, exc)
            self._update_states(hub, connectionState="Error", lastResult="Diagnosis failed", lastError=str(exc))

    def _load_codes(self, hub=None, force=False, path=None):
        path = os.path.expanduser(path) if path else self._code_store_path(hub)
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            mtime = None
        with self._code_lock:
            if not force and path in self._codes_cache and self._code_mtimes.get(path) == mtime:
                return dict(self._codes_cache[path])
            try:
                with open(path, "r", encoding="utf-8") as handle:
                    data = json.load(handle)
                if not isinstance(data, dict):
                    raise ValueError("the JSON root is not an object")
            except FileNotFoundError:
                data = {}
            except Exception as exc:
                self.logger.error("Could not read RF code store %s: %s", path, exc)
                data = {}
            self._codes_cache[path] = data
            self._code_mtimes[path] = mtime
            return dict(data)

    def _save_codes(self, path, codes):
        parent = os.path.dirname(path) or "."
        os.makedirs(parent, exist_ok=True)
        temporary = f"{path}.tmp.{os.getpid()}"
        with self._code_lock:
            try:
                with open(temporary, "w", encoding="utf-8") as handle:
                    json.dump(codes, handle, indent=2)
                    handle.write("\n")
                os.replace(temporary, path)
                self._codes_cache[path] = dict(codes)
                self._code_mtimes[path] = os.path.getmtime(path)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)

    def _code_store_path(self, hub=None):
        if hub is not None:
            value = hub.pluginProps.get("codeStorePath", "")
            if str(value).strip():
                return os.path.expanduser(str(value).strip())
        value = self.pluginPrefs.get("codeStorePath", DEFAULT_CODE_STORE)
        return os.path.expanduser(str(value).strip() or DEFAULT_CODE_STORE)

    def _code_store_path_from_values(self, values_dict):
        value = values_dict.get("codeStorePath", "")
        if str(value).strip():
            return os.path.expanduser(str(value).strip())
        selected_hub = self._device_from_id(values_dict.get("hubDevice", ""))
        if selected_hub is not None and selected_hub.deviceTypeId == "rm4Pro":
            return self._code_store_path(selected_hub)
        return self._code_store_path()

    def _hub_for_command(self, dev):
        value = dev.pluginProps.get("hubDevice", "")
        hub = self._device_from_id(value)
        if hub is not None and hub.deviceTypeId == "rm4Pro":
            return hub
        # Count USABLE hubs, not every hub that exists. The watchdog already
        # pairs the type with `enabled`; this fallback did not, so a disabled
        # spare made the count two and the lone working hub was refused, while
        # a single disabled hub was returned and the send then failed at the
        # network layer instead of saying why (20-09-2026).
        hubs = [item for item in indigo.devices.iter("self")
                if item.deviceTypeId == "rm4Pro" and item.enabled]
        return hubs[0] if len(hubs) == 1 else None

    @staticmethod
    def _device_from_id(value):
        try:
            return indigo.devices[int(value)]
        except (TypeError, ValueError, KeyError):
            return None

    def _hub_host(self, hub):
        return str(hub.pluginProps.get("host", self.pluginPrefs.get("defaultHost", ""))).strip()

    def _hub_frequency(self, hub):
        value = hub.pluginProps.get("frequency", self.pluginPrefs.get("defaultFrequency", 433.92))
        # A blank frequency means "scan", exactly as 0 does -- not 433.92.
        if not str(value if value is not None else "").strip():
            return 0.0
        return self._as_float(value, 433.92)

    def _hub_repeat(self, hub):
        return self._as_int(hub.pluginProps.get("repeat", self.pluginPrefs.get("defaultRepeat", 3)), 3)

    @staticmethod
    def _packet_hex(entry):
        if not isinstance(entry, dict):
            return ""
        return str(entry.get("packet") or entry.get("hex") or "").strip()

    def _update_states(self, dev, **values):
        """Write states WITHOUT touching the device's error state.

        Indigo's state writes clear a device's error by default. The only error
        this plugin sets is the watchdog's "unreachable" on a hub, and the very
        next pass wrote lastCheckedAt and wiped it -- as did every failed send
        -- so a health monitor reading errorState rarely saw a missing hub. The
        error is now cleared only where the plugin decides the outage is over,
        with an explicit _set_error_state(dev, "").

        The documented form of clearErrorState is on the single-state write.
        The batch call is tried with it first (one batch is one SQL Logger row);
        if Indigo refuses the argument, the states go one at a time, and that
        choice is remembered.
        """
        if dev is None:
            return
        rows = [{"key": key, "value": value} for key, value in values.items()]
        try:
            if self._batch_keeps_error is not False:
                try:
                    dev.updateStatesOnServer(rows, clearErrorState=False)
                    self._batch_keeps_error = True
                    return
                except TypeError:
                    if self._batch_keeps_error is True:
                        raise   # it has worked before, so this is a real fault
                    self._batch_keeps_error = False
                    self.logger.debug("Indigo does not accept clearErrorState on a batch "
                                      "write; writing states one at a time instead")
            for row in rows:
                dev.updateStateOnServer(row["key"], row["value"], clearErrorState=False)
        except Exception as exc:
            self.logger.debug("Could not update '%s' states: %s", dev.name, exc)

    @staticmethod
    def _state_int(dev, key):
        try:
            return int(dev.states.get(key, 0))
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _as_bool(value):
        return str(value).lower() in ("true", "yes", "1", "on")

    @staticmethod
    def _as_int(value, default):
        try:
            return int(str(value).strip())
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _as_float(value, default):
        try:
            return float(str(value).strip())
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _monotonic():
        import time
        return time.monotonic()

    @staticmethod
    def _validate_number(values_dict, field_id, minimum, maximum, errors, integer=False):
        value = values_dict.get(field_id, "")
        try:
            number = int(str(value).strip()) if integer else float(str(value).strip())
            if not minimum <= number <= maximum:
                raise ValueError
        except (TypeError, ValueError):
            errors[field_id] = f"Enter a value from {minimum} to {maximum}."

    @classmethod
    def _validate_frequency(cls, value, field_id, errors, allow_blank=False):
        if allow_blank and not str(value).strip():
            return
        try:
            frequency = float(str(value).strip())
            if frequency != 0 and not 250 <= frequency <= 500:
                raise ValueError
        except (TypeError, ValueError):
            errors[field_id] = "Enter 0, 315, 433.92, or another frequency from 250–500 MHz."

    @staticmethod
    def _validate_repeat(value, field_id, errors):
        try:
            if int(str(value).strip()) not in (1, 2, 3, 5):
                raise ValueError
        except (TypeError, ValueError):
            errors[field_id] = "Choose 1, 2, 3, or 5 repeats."

    def _validate_code_name(self, value, field_id, path, errors, optional=False):
        name = str(value or "").strip()
        if not name and optional:
            return
        if not name:
            errors[field_id] = "Select an RF code."
        elif name not in self._load_codes(force=False, path=path):
            errors[field_id] = "This RF code is not present in the code store."
