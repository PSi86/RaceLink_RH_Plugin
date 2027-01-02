"""RotorHazard-specific action and quickset adapter methods."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from EventActions import ActionEffect
from racelink.domain import get_specials_config
from RHUI import UIField, UIFieldSelectOption, UIFieldType

from .group_numbers import OPT_QUICKSET_GROUP, group_number

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

logger = logging.getLogger(__name__)

NOT_SENT = "its preset is gone or no gateway has sent it. The log says which."
START_BLOCK_CONTROL = "startblock_control"
ALL_START_BLOCKS = 255

# Some reasons for a failed step come from the host as a code.
STEP_ERRORS = {
    "degraded": "not everything was sent",
    "missing_preset_id": "no preset is chosen",
    "offset_group_partial_failure": "not everything was sent",
    "scene_not_found": "it does not exist any more",
    "send_failed": "the gateway did not send it",
    "target_not_found": "its device or group does not exist any more",
}

ActionPayload = dict[str, Any]
RegisterArgs = dict[str, Any]
OptionMeta = dict[str, Any]
SelectOptions = list[UIFieldSelectOption]
UIFields = list[UIField]


def _not_confirmed(blocks: Iterable[dict[str, Any]]) -> str:
    """Say which start blocks have not confirmed which slots."""
    named = [
        f"{block['name']} (slot{'s' if len(block['slots']) > 1 else ''}"
        f" {', '.join(map(str, block['slots']))})"
        for block in blocks
    ]
    return f"RaceLink: the pilots are not confirmed by start block {', '.join(named)}."


def _step_error(error: Any) -> str:
    """Say a reason in words."""
    error = str(error)
    if error.startswith("preset_not_found"):
        return "its preset does not exist any more"
    return STEP_ERRORS.get(error, error)


class RotorHazardActionsMixin:
    """Provide RotorHazard action registration and dispatch helpers."""

    def registerActions(self, args: RegisterArgs | None = None) -> None:  # noqa: N802
        """Register RaceLink actions with RotorHazard."""
        logger.debug("Registering RaceLink actions")

        register_fn = args.get("register_fn") if args else None
        if register_fn is not None:
            self.controller.action_reg_fn = register_fn
            logger.debug("Saved action register function in RaceLink instance")

        action_reg_fn = getattr(self.controller, "action_reg_fn", None)
        if not action_reg_fn:
            return

        self._register_default_group_action()
        self._register_scene_action()
        self._register_special_actions()

    def _register_action(
        self,
        label: str,
        run: Callable[[ActionPayload, Any], None],
        fields: UIFields,
        name: str,
    ) -> None:
        """Register an action that does what RotorHazard's page shows.

        The page shows the preset value of a field until somebody changes it,
        but only then RotorHazard saves the field with the action.
        """
        shown = {field.name: field.value for field in fields}

        def _run(action: ActionPayload, args: Any = None) -> None:
            unsaved = {k: value for k, value in shown.items() if not action.get(k)}
            run({**action, **unsaved}, args)

        self.controller.action_reg_fn(ActionEffect(label, _run, fields, name=name))

    def _register_default_group_action(self) -> None:
        """Register the default group control action.

        Phase C: the preset dropdown is backed by ``RLPresetsService`` (stable
        int ids), not by the legacy WLED ``presets_*.json`` list. WLED-presets
        live only in the RaceLink WebUI now.
        """
        if not getattr(self.controller, "uiGroupList", None):
            logger.debug("Skipping default RaceLink action registration: no groups")
            return
        if not getattr(self.controller, "action_reg_fn", None):
            # RotorHazard has not injected the action register fn yet. The
            # initial Evt.ACTIONS_INITIALIZE call does that; scope-limited
            # refreshes before then are intentionally skipped.
            return

        preset_options = self._rl_preset_options_for_action()
        default_preset = preset_options[0].value if preset_options else "0"
        fields = [
            UIField(
                "rl_action_group",
                "Node Group",
                UIFieldType.SELECT,
                options=self.with_no_group(self.controller.uiGroupList),
                value=self.controller.uiGroupList[0].value,
            ),
            UIField(
                "rl_action_preset",
                "RL Preset",
                UIFieldType.SELECT,
                options=preset_options,
                value=default_preset,
            ),
            UIField(
                "rl_action_brightness",
                "Brightness",
                UIFieldType.BASIC_INT,
                value=70,
            ),
        ]
        self._register_action("RaceLink Action", self.groupSwitch, fields, "gcaction")

    def _rl_preset_options_for_action(self) -> list[UIFieldSelectOption]:
        """Build select-options for the group ActionEffect from the RL preset store.

        Mirrors :meth:`RotorHazardUIAdapter._rl_preset_options` but stays local to the
        actions mixin to keep import graphs simple.
        """
        rl_service = getattr(self.controller, "rl_presets_service", None)
        if rl_service is None:
            return [UIFieldSelectOption("0", "— no RL presets —")]
        try:
            presets = rl_service.list()
        except Exception:
            # swallow-ok: never block action registration on preset-load issues
            logger.exception("RL: failed to load RL preset list for action")
            return [UIFieldSelectOption("0", "— no RL presets —")]
        if not presets:
            return [UIFieldSelectOption("0", "— no RL presets —")]
        return [UIFieldSelectOption(str(p["id"]), p["label"]) for p in presets]

    # ------------------------------------------------------------------
    # Scene action — pattern-identical to gcaction above. One ActionEffect
    # with one scene-picker SELECT field; the operator binds RH events to
    # ``RaceLink Scene`` instances using RotorHazard's standard action UI.
    # ------------------------------------------------------------------

    def _register_scene_action(self) -> None:
        """Register the ``RaceLink Scene`` ActionEffect.

        Single ActionEffect with one SELECT field (``rl_action_scene``). The
        RH operator binds events to scenes through RotorHazard's standard
        action-binding UI; this plugin does not maintain its own
        event→scene table.
        """
        if not getattr(self.controller, "action_reg_fn", None):
            # See note in _register_default_group_action.
            return

        scene_options = self._scene_options_for_action()
        default_scene = scene_options[0].value if scene_options else "0"
        fields = [
            UIField(
                "rl_action_scene",
                "RaceLink Scene",
                UIFieldType.SELECT,
                options=scene_options,
                value=default_scene,
            ),
        ]
        self._register_action(
            "RaceLink Scene", self.applyScene, fields, "rl_scene_action"
        )

    def _scene_options_for_action(self) -> list[UIFieldSelectOption]:
        """Pull the scene list for the action's scene-picker SELECT.

        The option ``value`` is the scene's slug ``key`` (stable across
        renames). Falls back to a single placeholder when no scenes exist
        yet so RotorHazard still renders a valid SELECT field.
        """
        scenes_service = getattr(self.controller, "scenes_service", None)
        if scenes_service is None:
            return [UIFieldSelectOption("", "— no scenes —")]
        try:
            scenes = scenes_service.list()
        except Exception:
            # swallow-ok: never block action registration on scene-load issues
            logger.exception("RL: failed to load scene list for action")
            return [UIFieldSelectOption("", "— no scenes —")]
        if not scenes:
            return [UIFieldSelectOption("", "— no scenes —")]
        return [UIFieldSelectOption(str(s["key"]), str(s["label"])) for s in scenes]

    def applyScene(self, action: ActionPayload, _args: Any = None) -> None:  # noqa: N802
        """Run a scene by key when invoked by RotorHazard at event time."""
        scene_key = str(action.get("rl_action_scene") or "").strip()
        if not scene_key:
            logger.debug("applyScene: no scene selected; skipping")
            return
        runner = getattr(self.controller, "runScene", None)
        if not callable(runner):
            logger.warning("applyScene: controller.runScene not wired")
            return
        try:
            result = runner(scene_key)
        except Exception:
            logger.exception("applyScene: runScene(%r) raised", scene_key)
            return
        ok = bool(getattr(result, "ok", False))
        stopped = getattr(result, "stopped_at_index", None)
        if isinstance(stopped, int):
            # Somebody has stopped it on the page. Only the steps before count.
            ok = all(step.ok for step in result.actions[: stopped + 1])
        self._report_outcome(
            f'scene "{self._scene_name(scene_key)}"',
            ok=ok,
            detail="" if ok else self._scene_error(result),
        )

    def _scene_name(self, key: str) -> str:
        """Return the name of a scene as the page shows it."""
        names = {str(o.value): o.label for o in self._scene_options_for_action()}
        return names.get(key, key)

    @staticmethod
    def _scene_error(result: Any) -> str:
        """Say why a scene failed: its first step that did."""
        for number, step in enumerate(getattr(result, "actions", None) or [], 1):
            if not getattr(step, "ok", True):
                error = _step_error(getattr(step, "error", None) or "failed")
                return f"step {number}: {error}"
        return _step_error(getattr(result, "error", None) or "it failed")

    def _report_outcome(self, what: str, *, ok: bool, detail: str = "") -> None:
        """Tell the operator that ``what`` was not done.

        Once for each reason, until it has worked again: these actions run by
        themselves, in a race many times.
        """
        if ok:
            self._failing.pop(what, None)
            return
        message = f"RaceLink: {what} failed, {detail}"
        logger.warning(message)
        shown = self._failing.setdefault(what, set())
        if detail not in shown:
            shown.add(detail)
            self.rhapi.ui.message_notify(message)

    def _report_start_blocks(self, result: dict[str, Any]) -> None:
        """Name the start blocks that have not confirmed the pilots.

        Each of them once, until it has confirmed again. That does not depend on
        the others: one that is off all day must not hide the next one.
        """
        missed = {block["device"]: block for block in result.get("unconfirmed") or ()}
        problem = None if missed else result.get("problem")
        self._report_outcome(
            "start block control",
            ok=bool(result) and not problem,
            detail=problem or "no gateway has sent it.",
        )
        asked = {block["device"] for block in result.get("devices") or ()}
        self._silent_start_blocks -= asked - missed.keys()
        if not missed:
            return
        logger.warning(_not_confirmed(missed.values()))
        new = missed.keys() - self._silent_start_blocks
        if new:
            self._silent_start_blocks |= new
            self.rhapi.ui.message_notify(
                f"{_not_confirmed(b for addr, b in missed.items() if addr in new)}"
                " Is it switched on and in reach? Shown once, until it confirms again."
            )

    # The ``wled_preset`` Specials function picks a classical WLED preset
    # id from the device's ``presets.json``. RotorHazard's race-side UI
    # has no use for WLED presets (operators interact with RaceLink-native
    # RL presets via ``rl_preset``), so we skip the WLED-preset action
    # panel entry to keep the RH UI uncluttered.
    _RH_SKIPPED_SPECIAL_FUNCTIONS = frozenset({"wled_preset"})

    def _register_special_actions(self, *, presets_only: bool = False) -> None:
        """Register capability-driven special actions.

        ``presets_only=True`` is a fast path that skips capabilities whose
        UI bindings do not depend on the RL preset list: the only
        preset-dependent RH UI (the ``rl_quickset_preset`` select and the
        default group-action preset select) is rebuilt directly in
        ``_register_quickset_preset_only`` / ``_register_default_group_action``
        from ``RLPresetsService``. The remaining special actions
        (``rl_preset``, ``startblock_control``) are unaffected by RL-preset
        mutations themselves, so a ``presets_only`` refresh skips them.
        """
        if not getattr(self.controller, "action_reg_fn", None):
            # See note in _register_default_group_action.
            return
        if presets_only:
            return
        specials = get_specials_config(
            context={"rhapi": self.rhapi, "gc": self.controller}
        )
        for cap_key, cap_info in specials.items():
            self._register_special_actions_for_capability(cap_key, cap_info)

    def _register_special_actions_for_capability(
        self,
        cap_key: str,
        cap_info: OptionMeta,
    ) -> None:
        """Register special actions for one capability entry."""
        functions = cap_info.get("functions", []) or []
        if not functions:
            return

        cap_label = cap_info.get("label", cap_key)
        options_by_key = {
            option.get("key"): option
            for option in cap_info.get("options", [])
            if option.get("key") is not None
        }

        for fn_info in functions:
            if fn_info.get("type", "control") != "control":
                continue
            # Phase C: some functions are WebUI-only (see _RH_SKIPPED_...).
            if fn_info.get("key") in self._RH_SKIPPED_SPECIAL_FUNCTIONS:
                continue
            self._register_special_action_variants(
                cap_key=cap_key,
                cap_label=cap_label,
                fn_info=fn_info,
                options_by_key=options_by_key,
            )

    def _register_special_action_variants(
        self,
        *,
        cap_key: str,
        cap_label: str,
        fn_info: OptionMeta,
        options_by_key: dict[str, OptionMeta],
    ) -> None:
        """Register device and/or group variants for one special action."""
        fn_key = str(fn_info.get("key", ""))
        if not fn_key:
            return

        action_meta = {
            "cap_label": cap_label,
            "fn_key": fn_key,
            "fn_label": str(fn_info.get("label") or cap_label),
            "vars_list": [str(var) for var in fn_info.get("vars", []) or []],
        }

        if bool(fn_info.get("unicast")):
            self._register_special_action(
                action_meta=action_meta,
                cap_key=cap_key,
                options_by_key=options_by_key,
                mode="device",
            )

        if bool(fn_info.get("broadcast")):
            self._register_special_action(
                action_meta=action_meta,
                cap_key=cap_key,
                options_by_key=options_by_key,
                mode="group",
            )

    def _register_special_action(
        self,
        *,
        action_meta: OptionMeta,
        cap_key: str,
        options_by_key: dict[str, OptionMeta],
        mode: str,
    ) -> None:
        """Register a single special-action handler."""
        fields = self._build_special_fields(
            cap_key=cap_key,
            fn_key=str(action_meta["fn_key"]),
            vars_list=list(action_meta["vars_list"]),
            options_by_key=options_by_key,
            mode=mode,
        )
        if not fields:
            return

        target_suffix = "Device" if mode == "device" else "Group"
        cap_label = str(action_meta["cap_label"])
        fn_label = str(action_meta["fn_label"])
        label_prefix = cap_label if fn_label == cap_label else fn_label
        self._register_action(
            f"{label_prefix} by {target_suffix}",
            self._make_special_action_handler(str(action_meta["fn_key"]), mode),
            fields,
            f"rl_special_{action_meta['fn_key']}_{mode}",
        )

    def _build_special_fields(
        self,
        *,
        cap_key: str,
        fn_key: str,
        vars_list: list[str],
        options_by_key: dict[str, OptionMeta],
        mode: str,
    ) -> UIFields | None:
        """Build UI fields for a special action definition."""
        target_field = self._build_special_target_field(
            cap_key=cap_key,
            fn_key=fn_key,
            mode=mode,
        )
        if target_field is None:
            return None

        fields = [target_field]
        fields.extend(
            self._build_special_variable_fields(
                fn_key=fn_key,
                vars_list=vars_list,
                options_by_key=options_by_key,
            )
        )
        return fields

    def _build_special_target_field(
        self,
        *,
        cap_key: str,
        fn_key: str,
        mode: str,
    ) -> UIField | None:
        """Build the device/group target selector field."""
        if mode == "device":
            options = self.rl_createUiDevList(
                capabilities=[cap_key],
                outputGroups=False,
            )["devices"]
            if not options:
                return None
            return UIField(
                f"rl_special_{fn_key}_device",
                "Device",
                UIFieldType.SELECT,
                options=options,
                value=options[0].value,
            )

        options = self.rl_createUiDevList(
            capabilities=[cap_key],
            outputDevices=False,
        )["groups"]
        if not options:
            return None
        if fn_key == START_BLOCK_CONTROL:
            options = [
                UIFieldSelectOption(ALL_START_BLOCKS, "All start blocks"),
                *options,
            ]
        return UIField(
            f"rl_special_{fn_key}_group",
            "Group",
            UIFieldType.SELECT,
            options=self.with_no_group(options),
            value=options[0].value,
        )

    def _build_special_variable_fields(
        self,
        *,
        fn_key: str,
        vars_list: list[str],
        options_by_key: dict[str, OptionMeta],
    ) -> UIFields:
        """Build per-variable input fields for a special action."""
        fields: UIFields = []
        for variable in vars_list:
            opt_meta = options_by_key.get(variable, {})
            label = str(opt_meta.get("label", variable))
            default_value = opt_meta.get("min", 0)
            select_options = self._get_select_options(fn_key, variable)
            if select_options:
                fields.append(
                    UIField(
                        f"rl_special_{fn_key}_{variable}",
                        label,
                        UIFieldType.SELECT,
                        options=select_options,
                        value=self._resolve_default_select_value(
                            select_options,
                            default_value,
                        ),
                    )
                )
                continue

            fields.append(
                UIField(
                    f"rl_special_{fn_key}_{variable}",
                    label,
                    UIFieldType.BASIC_INT,
                    value=default_value,
                )
            )
        return fields

    def _resolve_default_select_value(
        self,
        select_options: SelectOptions,
        default_value: Any,
    ) -> Any:
        """Resolve the preferred default value from a select option list."""
        default_select = select_options[0].value
        if default_value is None:
            return default_select

        for option in select_options:
            try:
                if int(option.value) == int(default_value):
                    return option.value
            except Exception:  # noqa: PERF203 - a handful of options
                if str(option.value) == str(default_value):
                    return option.value
        return default_select

    def _make_special_action_handler(
        self,
        fn_key: str,
        mode: str,
    ) -> Any:
        """Create a framework callback for one special action."""

        def _handler(action: ActionPayload, _args: Any = None) -> None:
            self.specialAction(action, fn_key, mode)

        return _handler

    def specialAction(  # noqa: N802
        self,
        action: ActionPayload,
        fn_key: str,
        mode: str,
    ) -> None:
        """Dispatch a special action to the controller."""
        fn_info, cap_key = self._find_special_function(fn_key)
        if fn_info is None:
            logger.warning("specialAction: function not found: %s", fn_key)
            return

        comm_name = fn_info.get("comm")
        if not comm_name:
            logger.warning("specialAction: missing comm function for %s", fn_key)
            return

        comm_fn = getattr(self.controller, comm_name, None)
        if not callable(comm_fn):
            logger.warning("specialAction: comm function missing: %s", comm_name)
            return

        params = self._collect_special_params(action, fn_key, fn_info)
        target_device, target_group = self._resolve_special_target(
            action=action,
            fn_key=fn_key,
            mode=mode,
        )
        # Without a target the start block control would go to all start blocks.
        if mode == "group" and target_group is None:
            self._report_no_group()
            return
        if mode == "device" and target_device is None:
            addr = action.get(f"rl_special_{fn_key}_device")
            self._report_not_sent(f"device {addr} is not known")
            return

        logger.debug("RL: specialAction %s (%s)", fn_key, cap_key or "unknown")
        try:
            sent = comm_fn(
                targetDevice=target_device,
                targetGroup=target_group,
                params=params,
            )
        except Exception:
            logger.exception("RL: specialAction failed: %s", fn_key)
            return
        if fn_key == START_BLOCK_CONTROL:
            self._report_start_blocks(sent)
        else:
            self._report_outcome(f"action {fn_key}", ok=bool(sent), detail=NOT_SENT)

    def _find_special_function(
        self,
        fn_key: str,
    ) -> tuple[OptionMeta | None, str | None]:
        """Find a special function definition by key."""
        specials = get_specials_config()
        for cap_key, info in specials.items():
            for fn_info in info.get("functions", []) or []:
                if fn_info.get("key") == fn_key:
                    return fn_info, cap_key
        return None, None

    def _collect_special_params(
        self,
        action: ActionPayload,
        fn_key: str,
        fn_info: OptionMeta,
    ) -> dict[str, Any]:
        """Collect typed parameter values for a special action."""
        params: dict[str, Any] = {}
        for variable in fn_info.get("vars", []) or []:
            option_key = f"rl_special_{fn_key}_{variable}"
            params[str(variable)] = self._coerce_action_value(action.get(option_key, 0))
        return params

    def _resolve_special_target(
        self,
        *,
        action: ActionPayload,
        fn_key: str,
        mode: str,
    ) -> tuple[Any, int | None]:
        """Resolve the target device/group for a special action."""
        if mode == "device":
            target_addr = action.get(f"rl_special_{fn_key}_device")
            target_device = None
            if target_addr:
                target_device = self.controller.getDeviceFromAddress(target_addr)
            return target_device, None

        return None, group_number(action.get(f"rl_special_{fn_key}_group"))

    def _coerce_action_value(self, value: Any) -> Any:
        """Coerce string-like values to integers when possible."""
        try:
            return int(value)
        except Exception:
            return value

    def nodeSwitch(  # noqa: N802
        self,
        action: ActionPayload,
        _args: Any = None,
    ) -> None:
        """Apply a direct device action or quickset action.

        Phase C: ``rl_action_preset`` is a stable int preset id from
        ``RLPresetsService``. The host-side ``sendRlPresetById`` resolves it
        and sends ``OPC_CONTROL_ADV`` with the persisted parameter snapshot.
        """
        if "rl_action_device" in action:
            self._apply_device_action(
                device_addr=str(action["rl_action_device"]),
                brightness=int(action.get("rl_action_brightness", 70)),
                preset_id=int(action["rl_action_preset"]),
            )

        if "manual" in action:
            self._apply_manual_device_action()

    def _apply_device_action(
        self,
        *,
        device_addr: str,
        brightness: int,
        preset_id: int,
    ) -> None:
        """Apply a RL preset to a specific device by id."""
        logger.debug("Action triggered")
        target_device = self.controller.getDeviceFromAddress(device_addr)
        if target_device is None:
            logger.warning("nodeSwitch: device not found: %r", device_addr)
            return

        self._apply_preset_to_device(target_device, brightness, preset_id)

    def _apply_manual_device_action(self) -> None:
        """Apply the saved quickset values to a specific device."""
        logger.debug("Manual triggered")
        target_device = self.controller.getDeviceFromAddress(
            self.rhapi.db.option("rl_quickset_device", None)
        )
        if target_device is None:
            logger.warning("nodeSwitch(manual): device not found in DB option")
            return

        brightness = int(self.rhapi.db.option("rl_quickset_brightness", None))
        preset_id = int(self.rhapi.db.option("rl_quickset_preset", None))
        self._apply_preset_to_device(target_device, brightness, preset_id)

    def _apply_preset_to_device(
        self, device: Any, brightness: int, preset_id: int
    ) -> None:
        ok = self.controller.sendRlPresetById(
            preset_id,
            targetDevice=device,
            brightness_override=brightness,
        )
        self._report_outcome(
            f"preset {preset_id} for {device.name}", ok=ok, detail=NOT_SENT
        )

    def groupSwitch(  # noqa: N802
        self,
        action: ActionPayload,
        _args: Any = None,
    ) -> None:
        """Apply a group action or quickset action."""
        if "rl_action_group" in action:
            logger.debug("Action triggered")
            self._send_group_action(
                group_id=group_number(action["rl_action_group"]),
                brightness=int(action.get("rl_action_brightness", 70)),
                preset_id=int(action["rl_action_preset"]),
            )

        if "manual" in action:
            logger.debug("Manual triggered")
            self._send_group_action(
                group_id=group_number(self.rhapi.db.option(OPT_QUICKSET_GROUP, None)),
                brightness=int(self.rhapi.db.option("rl_quickset_brightness", None)),
                preset_id=int(self.rhapi.db.option("rl_quickset_preset", None)),
            )

    def _send_group_action(
        self,
        *,
        group_id: int | None,
        brightness: int,
        preset_id: int,
    ) -> None:
        """Apply a RL preset to a group (broadcast) by id."""
        if group_id is None:
            self._report_no_group()
            return
        ok = self.controller.sendRlPresetById(
            preset_id,
            targetGroup=group_id,
            brightness_override=brightness,
        )
        self._report_outcome(
            f"preset {preset_id} for group {group_id}", ok=ok, detail=NOT_SENT
        )

    def _report_no_group(self) -> None:
        """Tell the operator that an action has no group and did nothing."""
        self._report_not_sent("no group chosen")

    def _report_not_sent(self, why: str) -> None:
        message = f"RaceLink: {why}, nothing was sent."
        logger.warning(message)
        self.rhapi.ui.message_notify(message)
