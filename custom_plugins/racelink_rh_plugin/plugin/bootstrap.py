"""RotorHazard bootstrap for the RaceLink plugin package."""

from __future__ import annotations

import atexit
import importlib
import logging
from dataclasses import dataclass
from typing import Any

from eventmanager import Evt
from racelink.controller import RaceLink_Host
from racelink.domain import state_scope

from .page_link import add_to_menu
from .ui import RotorHazardUIAdapter

logger = logging.getLogger(__name__)


def _load_runtime_module(module_name: str) -> Any:
    """Import one RaceLink host module lazily during plugin initialization."""
    return importlib.import_module(module_name)


def _sync_adapter_state(
    rh_adapter: RotorHazardUIAdapter,
    *,
    broadcast_panels: bool = False,
    scopes: Any = None,
) -> None:
    """Refresh RotorHazard-facing UI bindings after controller state changes.

    ``scopes`` is the ``set[str]`` state-scope hint forwarded by the Host via
    :attr:`RaceLink_Host.on_persistence_changed`. When omitted (or ``None``) the
    adapter falls back to a full sync (startup path).
    """
    try:
        rh_adapter.apply_scoped_update(scopes, broadcast_panels=broadcast_panels)
    except Exception:
        logger.exception("Unable to synchronize RaceLink RotorHazard bindings")


@dataclass(slots=True)
class RaceLinkPlugin:
    """Owner of per-plugin runtime references.

    Replaces the module-global ``_STATE`` singleton (plan P2-3). Instances are
    produced by :func:`initialize`; tests and teardown hooks can reach the
    live references through the returned object.
    """

    controller: RaceLink_Host | None = None
    rh_adapter: RotorHazardUIAdapter | None = None
    rl_app: Any = None
    rl_instance: Any = None

    def shutdown(self) -> None:
        """Dispose the host runtime (plan P1-2)."""
        ctrl = self.controller
        if ctrl is None:
            return
        shutdown_fn = getattr(ctrl, "shutdown", None)
        if callable(shutdown_fn):
            try:
                shutdown_fn()
            except Exception:
                logger.exception("RaceLink: host shutdown raised")


def _handle_startup(
    rl_instance: Any,
    rh_adapter: RotorHazardUIAdapter,
    args: Any,
) -> None:
    """Run the RaceLink startup flow after RotorHazard is fully initialized."""
    rl_instance.onStartup(args)
    _sync_adapter_state(rh_adapter, broadcast_panels=True)  # scopes=None → FULL


def _register_race_events(
    rhapi: Any,
    rl_app: Any,
    rh_adapter: RotorHazardUIAdapter,
) -> None:
    """Connect the host and the start/finish tint to RotorHazard's race events."""
    # RotorHazard keeps one handler per event and module. For the staging there
    # are two, this one of the host and that of the track effects.
    on_race_stage = getattr(rl_app.rl_instance, "onRaceStage", None)
    if on_race_stage is None:
        logger.warning(
            "RaceLink: this RaceLink_Host version does not lock anything during a race"
        )
    else:
        rhapi.events.on(Evt.RACE_STAGE, on_race_stage)
    rhapi.events.on(Evt.RACE_START, rl_app.rl_instance.onRaceStart)
    rhapi.events.on(Evt.RACE_FINISH, rl_app.rl_instance.onRaceFinish)
    rhapi.events.on(Evt.RACE_STOP, rl_app.rl_instance.onRaceStop)

    service = rl_app.services.get("track_effects")
    if service is None:
        logger.info("RaceLink: this RaceLink_Host version has no track effects")
        return
    track_effects = rh_adapter.enable_track_effects(service)
    rhapi.events.on(Evt.RACE_STAGE, track_effects.on_race_stage)
    rhapi.events.on(Evt.CROSSING_ENTER, track_effects.on_crossing_enter)


def initialize(rhapi: Any) -> RaceLinkPlugin:
    """Initialize the RaceLink host runtime inside RotorHazard.

    Returns the :class:`RaceLinkPlugin` owning every instantiated runtime
    reference. The returned object is also stashed on ``rhapi.racelink`` for
    discoverability by RotorHazard's lifecycle callbacks.
    """
    create_runtime = _load_runtime_module("racelink.app").create_runtime
    null_sink_factory = _load_runtime_module("racelink.core").NullSink
    rl_device_group = _load_runtime_module("racelink.domain").RL_DeviceGroup
    state_repository_factory = _load_runtime_module(
        "racelink.state"
    ).get_runtime_state_repository
    register_rl_blueprint = _load_runtime_module("racelink.web").register_rl_blueprint

    state_repository = state_repository_factory()
    controller = RaceLink_Host(
        rhapi,
        "RaceLink_Host",
        "RaceLink",
        state_repository=state_repository,
    )
    rh_adapter = RotorHazardUIAdapter(controller, rhapi)
    controller.rh_adapter = rh_adapter
    controller.rh_source = rh_adapter.source
    rhapi.event_source = rh_adapter.source
    controller.action_reg_fn = None

    # Plan P2-2: use the first-class persistence callback instead of wrapping
    # ``controller.load_from_db`` / ``save_to_db`` at runtime. The callback
    # accepts an optional ``scopes`` set-of-strings so we only refresh the
    # RotorHazard panels that actually depend on the mutated state.
    def _on_persistence_changed(scopes: Any = None) -> None:
        _sync_adapter_state(rh_adapter, broadcast_panels=True, scopes=scopes)

    controller.on_persistence_changed = _on_persistence_changed

    rl_app = create_runtime(
        rhapi,
        state_repository=state_repository,
        controller=controller,
        presets_apply_options=rh_adapter.apply_presets_options,
        integrations={
            "rotorhazard": rhapi,
            "rotorhazard_ui": rh_adapter,
            "rotorhazard_source": rh_adapter.source,
        },
        event_source=rh_adapter.source,
        data_sink=null_sink_factory(),
    )

    # Refresh RH-facing UI when RL-presets change (create / update /
    # delete / duplicate). The Host service exposes a single ``on_changed``
    # callback; the ``RL_PRESETS`` scope re-registers only the
    # ``rl_quickset_preset`` field, which is the sole RH UI element that
    # binds to the RL preset list.
    rl_presets_service = rl_app.services.get("rl_presets")
    if rl_presets_service is not None:

        def _on_rl_presets_changed() -> None:
            try:
                _sync_adapter_state(
                    rh_adapter,
                    broadcast_panels=True,
                    scopes={state_scope.RL_PRESETS},
                )
            except Exception:
                logger.exception("RL: failed to refresh RH UI after RL-presets change")

        rl_presets_service.on_changed = _on_rl_presets_changed

    # Same pattern for the scenes service — a SCENES-scoped refresh
    # re-registers the ``RaceLink Scene`` ActionEffect with the current
    # scene list (see ``RotorHazardActionsMixin._register_scene_action``).
    scenes_service = rl_app.services.get("scenes")
    if scenes_service is not None:

        def _on_scenes_changed() -> None:
            try:
                _sync_adapter_state(
                    rh_adapter,
                    broadcast_panels=True,
                    scopes={state_scope.SCENES},
                )
            except Exception:
                logger.exception("RL: failed to refresh RH UI after scenes change")

        scenes_service.on_changed = _on_scenes_changed

    plugin = RaceLinkPlugin(
        controller=controller,
        rh_adapter=rh_adapter,
        rl_app=rl_app,
        rl_instance=rl_app.rl_instance,
    )
    # Expose the live plugin on the host API so teardown hooks or tests can
    # locate it without touching a module global (plan P2-3).
    try:
        rhapi.racelink = plugin
    except Exception:
        logger.debug("RaceLink: could not attach plugin handle to rhapi", exc_info=True)

    register_rl_blueprint(
        rhapi,
        rl_instance=rl_app.rl_instance,
        state_repository=state_repository,
        services=rl_app.services,
        RL_DeviceGroup=rl_device_group,
        logger=logger,
    )

    add_to_menu(rhapi)

    rhapi.events.on(Evt.DATA_IMPORT_INITIALIZE, rh_adapter.register_rl_dataimporter)
    rhapi.events.on(Evt.DATA_EXPORT_INITIALIZE, rh_adapter.register_rl_dataexporter)
    rhapi.events.on(Evt.ACTIONS_INITIALIZE, rh_adapter.registerActions)
    rhapi.events.on(
        Evt.STARTUP,
        lambda args: _handle_startup(rl_app.rl_instance, rh_adapter, args),
    )
    _register_race_events(rhapi, rl_app, rh_adapter)
    shutdown_evt = getattr(Evt, "SHUTDOWN", None)
    if shutdown_evt is not None:
        rhapi.events.on(shutdown_evt, lambda _args: plugin.shutdown())

    # Hot-reload / SIGTERM / Ctrl-C do not fire Evt.SHUTDOWN, but still need
    # the serial transport to release its exclusive lock; otherwise the next
    # RH process sees ``Skip busy port ... exclusive lock failed`` on boot.
    # ``plugin.shutdown`` is idempotent, so a double-fire (atexit + event) is
    # safe.
    atexit.register(plugin.shutdown)

    return plugin
