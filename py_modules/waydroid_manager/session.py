"""Coordinate one owned Android session and its per-launch display leases."""

import asyncio
from dataclasses import dataclass, field
import logging
from pathlib import Path
import re
import subprocess
import tempfile
import time
from typing import Callable

from .async_work import complete_thread
from .audio_payload import AudioPayload
from .codec_manifest import codec_files
from .container import container_identity, container_pid, session_uses_socket
from .control import Launch, ServiceControl
from .display_payload import HWC_PATH, inspect_vendor
from .display_resources import prepare_payload
from .guest import GUEST_STARTING, LaunchPolicy, android_user_ready
from .proc import steam_wayland_socket
from .native_payload import select_native
from .provider_payload import PROVIDER_PATH, prepare_provider
from .runtime_display import RuntimeDisplayLease
from .second_screen import discover_external_display
from .shared_storage import SharedStorage


@dataclass
class SessionServices:
    run: Callable
    run_user: Callable
    ensure_service: Callable
    user: Callable
    enabled: Callable
    logger: logging.Logger = field(default_factory=lambda: logging.getLogger(__name__))
    companion: Callable = lambda package: None
    bottom: Callable = lambda package: False


class LaunchSession:
    def __init__(self, config: Path, plugin: Path, services: SessionServices):
        self.config, self.plugin, self.services = config, plugin, services
        self.overlay = RuntimeDisplayLease(config)
        self.audio = AudioPayload(config, plugin)
        self.policy = LaunchPolicy(services.run, container_identity)
        self.control: ServiceControl | None = None
        self.lock = asyncio.Lock()
        self.capable: bool | None = None
        self.native_display = False
        self.bottom_only = False
        self.requests: dict[tuple[int, str], bool] = {}
        self.companions: dict[tuple[int, str], str] = {}
        self.bottoms: dict[tuple[int, str], bool] = {}
        self.external_display: str | None = None
        self.display_users: set[tuple[int, str]] = set()
        self.presented_users: set[tuple[int, str]] = set()
        self.presented_packages: dict[tuple[int, str], str] = {}
        self.storage = SharedStorage(config, plugin)

    async def ensure_service(self) -> None:
        async with self.lock:
            if self.control and self.control.release_task is not None:
                raise RuntimeError("Waydroid launch is closing")
            if not self.requests:
                await self.services.ensure_service()

    async def start(self, launch: Launch, owner: bool) -> None:
        async with self.lock:
            if launch.request is None:
                raise RuntimeError("The Waydroid launch request is missing")
            enabled = self.services.enabled(launch.request.package)
            bottom = bool(self.services.bottom(launch.request.package))
            # Without second screen support the bottom output becomes Android's only display.
            bottom_only = bottom and not enabled
            companion = self.services.companion(launch.request.package) if enabled and launch.request.package else None
            if companion:
                self.companions[launch.process] = companion
            if bottom and enabled:
                self.bottoms[launch.process] = True
            if not owner:
                if self.capable is None or (enabled and not self.capable):
                    raise RuntimeError("Close the running Waydroid shortcuts before enabling the second screen")
                if bottom_only != self.bottom_only:
                    raise RuntimeError("Close the running Waydroid shortcuts before changing the bottom screen setting")
                self.requests[launch.process] = enabled
                return
            await self.services.ensure_service()
            if container_pid() is not None:
                raise RuntimeError("Close the running Waydroid session before launching this shortcut")
            provider = await complete_thread(prepare_provider, self.plugin, self.config)
            files = {PROVIDER_PATH: provider}
            external_relay = None
            density_reference = None
            native_display = False
            if enabled or (self.plugin / "bin/display-native").is_dir():
                try:
                    _, uid, _ = self.services.user()
                    external = discover_external_display(uid, primary=steam_wayland_socket(uid))
                    if external is None and (enabled or bottom_only):
                        raise RuntimeError("The host has no available external Wayland display")
                    if bottom_only:
                        external = None
                    identity = await complete_thread(inspect_vendor, self.config, self.services.run,
                                                     display_resources=external is not None)
                    native = select_native(self.plugin / "bin/display-native", identity.sdk,
                                           identity.vndk, identity.machine)
                    native.validate_runtime(identity)
                    resources = {}
                    if external is not None:
                        try:
                            resources = await complete_thread(prepare_payload, self.plugin, self.config, identity,
                                                              self.services.run)
                        except RuntimeError:
                            if enabled:
                                raise
                            external = None
                    if external is not None and "external-presentation" not in native.capabilities:
                        raise RuntimeError("The native display build does not support deferred presentation")
                    host = self.control.host if self.control else None
                    if host is None:
                        raise RuntimeError("The shared Waydroid relay is not registered")
                    if external is not None:
                        external_relay = host.display.parent / "external"
                        self.control.identify_launch(host.process[0], external_relay)
                    resources[f"vendor/{HWC_PATH}"] = native.root / "hwcomposer.waydroid.so"
                    resources["vendor/lib64/libhwc2on1adapter.so"] = native.root / "libhwc2on1adapter.so"
                except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                    if enabled or bottom_only:
                        raise
                    self.services.logger.info("Native display extensions unavailable for this session: %s", error)
                    external_relay = None
                else:
                    files.update(resources)
                    density_reference = native.density_reference
                    native_display = True
            try:
                files.update(await complete_thread(self.audio.files, self.services.run))
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
                self.services.logger.info("Audio extension unavailable for this session: %s", error)
            with tempfile.TemporaryDirectory(prefix="waydroid-manager-codec-") as staging:
                files.update(await complete_thread(codec_files, self.config, Path(staging), self.services.run))
                await complete_thread(self.overlay.acquire, files, external_relay,
                                      self.services.run, launch.display, density_reference=density_reference,
                                      native=native_display)
            capable = external_relay is not None
            self.capable = capable
            self.native_display = native_display
            self.bottom_only = bottom_only
            self.requests[launch.process] = enabled

    async def depart(self, launch: Launch) -> None:
        async with self.lock:
            self.presented_packages.pop(launch.process, None)
            registered = self.requests.pop(launch.process, None) is not None
            companion = self.companions.pop(launch.process, None)
            self.bottoms.pop(launch.process, None)
            try:
                request = launch.request
                if registered and request and request.package and self.control and session_uses_socket(launch.display):
                    used = {active.request.package for active in self.control.launches.values() if active.request}
                    used.update(self.companions.values())
                    for package in dict.fromkeys(filter(None, (request.package, companion))):
                        if package not in used:
                            await complete_thread(self.services.run,
                                                  ["waydroid", "shell", "--", "am", "force-stop", package])
            finally:
                if launch.process in self.presented_users:
                    self.presented_users.remove(launch.process)
                    if not self.presented_users and session_uses_socket(launch.display):
                        await complete_thread(self.services.run, ["waydroid", "shell", "--", "setprop",
                                                                   "waydroid.external_display_visible", "0"])
                if launch.process in self.display_users:
                    self.display_users.remove(launch.process)
                    if not self.display_users and session_uses_socket(launch.display):
                        await complete_thread(self.services.run, ["waydroid", "shell", "--", "setprop",
                                                                   "waydroid.external_display_active", "0"])

    async def present(self, launch: Launch, mode: str) -> None:
        async with self.lock:
            await complete_thread(self._prepare_presentation, launch, mode)

    async def refresh_storage(self) -> None:
        async with self.lock:
            await complete_thread(self.storage.refresh, self.services.run)

    def _prepare_presentation(self, launch: Launch, mode: str) -> None:
        if not session_uses_socket(launch.display):
            raise RuntimeError("Waydroid launch is no longer active")
        if not android_user_ready(self.services.run):
            raise RuntimeError(GUEST_STARTING)
        _, uid, home = self.services.user()
        self.storage.ensure(home, uid, launch.display, self.services.run)
        self._initialize_external(launch)
        self.policy.save(mode)

    def _initialize_external(self, launch: Launch) -> None:
        if self.requests.get(launch.process) and launch.process not in self.display_users:
            self.services.run(["waydroid", "shell", "--", "setprop", "waydroid.external_display_active", "1"])
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                output = self.services.run(["waydroid", "shell", "--", "cmd", "display", "get-displays",
                                            "android.hardware.display.category.PRESENTATION"], timeout=5)
                display = re.search(r"Display id ([1-9][0-9]*)", output)
                if display and self.policy.display_ready(display[1]):
                    self.external_display = display[1]
                    self.display_users.add(launch.process)
                    break
                time.sleep(0.1)
            else:
                if not self.display_users:
                    self.services.run(["waydroid", "shell", "--", "setprop", "waydroid.external_display_active", "0"])
                raise RuntimeError("Android did not connect the external display")

    async def show(self, launch: Launch) -> None:
        async with self.lock:
            if not session_uses_socket(launch.display) or launch.process not in self.requests:
                raise RuntimeError("Waydroid launch is no longer active")
            await complete_thread(self.policy.present, launch.request.package, whole_display=self.native_display,
                                  companion=self.companions.get(launch.process), secondary_display=self.external_display,
                                  bottom=self.bottoms.get(launch.process, False))
            if self.control is not None and launch.process not in self.control.launches:
                raise RuntimeError("Waydroid launch is no longer active")
            if self.requests.get(launch.process):
                if launch.process not in self.display_users:
                    raise RuntimeError("The external Android display is not initialized")
                await complete_thread(self.services.run, ["waydroid", "shell", "--", "setprop",
                                                           "waydroid.external_display_visible", "1"])
                self.presented_users.add(launch.process)
            if launch.request.package:
                self.presented_packages[launch.process] = launch.request.package
            await complete_thread(self._repaint)

    def _repaint(self) -> None:
        # Android only commits frames when its content changes, so a still screen stays blank on the host.
        try:
            self.services.run(["waydroid", "shell", "--", "service", "call", "SurfaceFlinger", "1006"])
        except Exception as error:
            self.services.logger.info("Android did not repaint after the launch: %s", error)

    async def release(self, launch: Launch) -> None:
        async with self.lock:
            try:
                await complete_thread(self._stop, launch)
            finally:
                self.capable = None
                self.native_display = False
                self.bottom_only = False
                self.requests.clear()
                self.companions.clear()
                self.bottoms.clear()
                self.external_display = None
                self.display_users.clear()
                self.presented_users.clear()
                self.presented_packages.clear()

    def _stop(self, launch: Launch) -> None:
        try:
            if session_uses_socket(launch.display):
                try:
                    self.storage.release(self.services.run)
                except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                    self.services.logger.warning("Could not detach the shared home: %s", error)
                try:
                    self.policy.restore()
                except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                    self.services.logger.warning("Could not restore Android display policy: %s", error)
                if session_uses_socket(launch.display):
                    self.services.run(["busctl", "--system", "--timeout=12s", "call", "id.waydro.Container",
                                       "/ContainerManager", "id.waydro.ContainerManager", "Stop", "b", "true"], timeout=15)
        finally:
            # Unit cleanup must not prevent restoring an already stopped container's mounts.
            try:
                for unit in (launch.unit, "waydroid-manager-shared-relay"):
                    try:
                        self.services.run_user(["systemctl", "--user", "is-active", "--quiet", unit], timeout=5)
                    except RuntimeError:
                        continue
                    try:
                        self.services.run_user(["systemctl", "--user", "stop", "--no-block", unit], timeout=5)
                    except RuntimeError as error:
                        self.services.logger.warning("Could not stop %s: %s", unit, error)
            finally:
                deadline = time.monotonic() + 15
                while container_pid() is not None and time.monotonic() < deadline:
                    time.sleep(0.1)
                if container_pid() is None:
                    self.overlay.recover()
                    self.storage.recover()
