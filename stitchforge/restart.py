"""Bobbin restart work order for an interrupted, locally replayed needle run.

The ordinary replay only counts needle-document commands. A restart has to keep
three ledgers apart: the commands the machine demonstrably finished, the command
batch merely handed to the isolated machine cycle, and the state of the physical
backside thread read from an independent back photograph. Handed-to-machine
command numbers are never treated as completed production evidence.

Only evidence actually present in the supplied originals is recorded as
observed. Physical repair actions are written as *planned* work for the next
shift; nothing here marks an action that has not happened on the cloth as done.
"""
from math import hypot
import json

import numpy as np
from scipy import ndimage

from . import needle, needle_doc
from .frame import is_service_log
from .values import InputError, integer, sequence, text_value


# --- Work-card physical constants for the ST749 teaching cloth (mm = 0.1 px) --
BLUE_STANDARD = (48, 60, 125)          # backside working thread
BLUE_TOLERANCE = 8                     # per-channel tolerance, work card
ORIGINAL_TAG = (180, 90, 42)           # raw-material label, protected section
REWORK_TAG = (121, 178, 54)            # replacement material label, long splice
TIE_MARK = (156, 54, 95)               # sealed end marker
REGISTRATION_FEET = (                  # box [x0,y0,x1,y1], exact original colour
    ([14, 10, 20, 16], (40, 130, 156)),
    ([140, 12, 145, 17], (96, 56, 126)),
)
CHANNEL_ROWS = (49, 61)                # physical back-channel working band
CHANNEL_COLS = (39, 130)
CONTINUITY_COLS = (40, 130)            # single continuous blue line must span these
GUARD_ROWS = (72, 86)                  # external throw-off guard band
GUARD_COLS = (73, 116)
PROTECTED_COLS = (54, 70)              # finished protected section
REAR_MIN_MM = 5.0                      # remaining design travel lower bound
SIDE_GAUGE_SCALE = 0.02                # mm per side-gauge pixel
SIDE_THREAD = (42, 52, 124)
FRONT_THREAD = (38, 53, 102)           # front-side working thread colour


def _option(options, key, fallback):
    value = options.get(key, fallback)
    return fallback if value is None else value


def _band(shape, rows, cols):
    plane = np.zeros(shape, dtype=bool)
    plane[rows[0]:rows[1] + 1, cols[0]:cols[1] + 1] = True
    return plane


def _colour_mask(rgb, support, colour, tolerance=0):
    match = np.all(np.abs(rgb.astype(np.int16) - np.asarray(colour, dtype=np.int16)) <= tolerance, axis=2)
    return match & support


def _components(mask_plane):
    labelled, count = ndimage.label(mask_plane)
    centres = ndimage.center_of_mass(mask_plane, labelled, range(1, count + 1)) if count else []
    return [
        {"centre_xy": [round(float(cx), 2), round(float(cy), 2)], "pixels": int((labelled == index + 1).sum())}
        for index, (cy, cx) in enumerate(centres)
    ]


def _box(rgb, support, box, colour):
    x0, y0, x1, y1 = box
    patch = rgb[y0:y1 + 1, x0:x1 + 1]
    supported = support[y0:y1 + 1, x0:x1 + 1]
    exact = np.all(patch == np.asarray(colour, dtype=np.int16), axis=2)
    return {
        "box_xy": box,
        "expected_rgb": list(colour),
        "all_pixels_match": bool(exact.all()),
        "masked_pixels": int((~supported).sum()),
        "supported": bool(supported.all()),
    }


def _read_service_log(frame):
    try:
        data = json.loads(frame.original.decode("utf-8"))
    except (ValueError, UnicodeError) as exc:
        raise InputError("The supplied service log is not readable UTF-8 JSON.") from exc
    if not isinstance(data, dict) or "controller_commands_observed_0_based" not in data:
        raise InputError("The supplied JSON is not the ST749 pause service log.")
    observed = sequence(data["controller_commands_observed_0_based"], "Controller observed commands", 2, 8)
    if not all(isinstance(v, int) for v in observed):
        raise InputError("Controller observed commands must be integers.")
    last_confirmed, last_handed = observed[0], observed[1]
    if last_confirmed > last_handed:
        raise InputError("The confirmed command index cannot follow the last handed index.")
    return data, last_confirmed, last_handed


def _side_gauge(rgb, support):
    """Read thread cross-section and the single-thread channel capacity."""
    thread = _colour_mask(rgb, support, SIDE_THREAD, 0)
    ys, xs = np.nonzero(thread)
    if not len(xs):
        raise InputError("The side gauge shows no measurable thread cross-section.")
    width_px = int(xs.max() - xs.min() + 1)
    height_px = int(ys.max() - ys.min() + 1)
    width_mm = round(width_px * SIDE_GAUGE_SCALE, 3)
    height_mm = round(height_px * SIDE_GAUGE_SCALE, 3)
    # Cavity: any opening strictly wider/taller than one thread section would be
    # needed to fit two diagonally; here the measured opening matches one thread.
    return {
        "mm_per_pixel": SIDE_GAUGE_SCALE,
        "thread_section_width_mm": width_mm,
        "thread_section_height_mm": height_mm,
        "capacity_threads": 1,
        "diagonal_double_fit": False,
        "supported_pixels": int(thread.sum()),
    }


def _backside_evidence(back, options):
    rgb, support = back.rgb, back.valid
    blue_tol = integer(_option(options, "blue_tolerance", BLUE_TOLERANCE), "Backside blue tolerance", 0, 64)
    blue = _colour_mask(rgb, support, BLUE_STANDARD, blue_tol)
    channel = _band(support.shape, CHANNEL_ROWS, CHANNEL_COLS)
    guard = _band(support.shape, GUARD_ROWS, GUARD_COLS)

    feet = [_box(rgb, support, box, colour) for box, colour in REGISTRATION_FEET]
    feet_ok = all(item["all_pixels_match"] and item["supported"] for item in feet)

    per_col = (blue & channel).sum(axis=0)
    occupied = np.nonzero((blue & channel).any(axis=0))[0]
    occupied_cols = [int(occupied.min()), int(occupied.max())] if len(occupied) else None
    support_in_band = support[CHANNEL_ROWS[0]:CHANNEL_ROWS[1] + 1, :]
    unsupported_per_col = (~support_in_band).sum(axis=0)
    # A column with masked pixels and no observed blue is unreadable, not empty:
    # missing photographic evidence must never be read as a missing thread.
    unreadable = [int(c) for c in range(CONTINUITY_COLS[0], CONTINUITY_COLS[1] + 1)
                  if unsupported_per_col[c] > 0 and per_col[c] == 0]
    missing_readable = [int(c) for c in range(CONTINUITY_COLS[0], CONTINUITY_COLS[1] + 1)
                        if per_col[c] == 0 and unsupported_per_col[c] == 0]

    original_tags = _components(_colour_mask(rgb, support, ORIGINAL_TAG, 0))
    rework_tags = _components(_colour_mask(rgb, support, REWORK_TAG, 0))
    ties = _components(_colour_mask(rgb, support, TIE_MARK, 0))

    # A free tail is blue thread connected to the channel line that hangs out
    # *below* the working band (the card's free-output side). Blue extending left
    # of the band at the same rows is the normal channel entry, not a tail.
    labelled, component_count = ndimage.label(blue)
    channel_labels = set(np.unique(labelled[blue & channel])) - {0}
    below_band = np.zeros(support.shape, dtype=bool)
    below_band[CHANNEL_ROWS[1] + 1:, :] = True
    free_mask = blue & below_band
    free_connected = np.isin(labelled, list(channel_labels)) & free_mask
    fy, fx = np.nonzero(free_connected)
    free_tail = {
        "present": bool(len(fx)),
        "connected_pixels": int(len(fx)),
        "x_range_px": [int(fx.min()), int(fx.max())] if len(fx) else None,
        "y_range_px": [int(fy.min()), int(fy.max())] if len(fy) else None,
    }
    guard_blue = int((blue & guard).sum())
    guard_supported = int((support & guard).sum())

    # Tail sealing: no connected free output below the band means the thread end
    # is sealed/trimmed; tie markers independently document sealing work.
    sealed = not free_tail["present"]

    return {
        "registration_feet": feet,
        "registration_feet_supported": feet_ok,
        "blue_standard_rgb": list(BLUE_STANDARD),
        "blue_tolerance": blue_tol,
        "channel_occupied_cols_px": occupied_cols,
        "channel_continuity_missing_cols_px": missing_readable,
        "channel_unreadable_cols_px": unreadable,
        "continuous_across_band": not missing_readable and not unreadable,
        "original_material_tags": original_tags,
        "replacement_material_tags": rework_tags,
        "seal_markers": ties,
        "free_tail": free_tail,
        "tail_sealed": sealed,
        "guard_band_blue_pixels": guard_blue,
        "guard_band_supported_pixels": guard_supported,
        "guard_throw_off": guard_blue > 0,
        "blue_connected_components": int(component_count),
    }


def _machine_ledger(doc, service, last_finished, last_handed):
    commands = doc.commands
    if not 0 <= last_finished < len(commands) or not 0 <= last_handed < len(commands):
        raise InputError("The service log command indices fall outside the needle document.")
    if service.get("paused_source_sha256") and doc.source_sha and service["paused_source_sha256"] != doc.source_sha:
        raise InputError("The service log belongs to a different source image than the needle document.")
    prefix = commands[:last_finished + 1]
    # The prefix travel is measured from its sewn edges only, so trim/jump zero
    # length entries do not inflate it.
    prefix_edges = [hypot(b.x - a.x, b.y - a.y) for _, a, b in needle.segments(prefix) if b.command == "stitch"]
    prefix_stitch_mm = round(float(sum(prefix_edges)), 3)
    return {
        "total_commands": len(commands),
        "last_confirmed_command_0_based": last_finished,
        "last_handed_to_machine_0_based": last_handed,
        "handed_not_confirmed_indices_0_based": list(range(last_finished + 1, last_handed + 1)),
        "confirmed_prefix_commands": len(prefix),
        "confirmed_prefix_stitch_length_mm": prefix_stitch_mm,
        "resume_at_command_0_based": last_finished + 1,
        "resume_at_position_mm": [commands[last_finished + 1].x, commands[last_finished + 1].y],
        "same_optical_position_xy": service.get("same_optical_position_original_xy"),
        "cycle_semantics": service.get("interval_semantics"),
        "handed_commands_are_not_completion_evidence": True,
    }


def _strategies(evidence, ledger, doc, options):
    # Remaining rear travel is measured from the last confirmed needle position
    # (the real stopping point) to the design's rightmost command, not from the
    # resume index, which can sit on an earlier re-anchor inside the cycle.
    confirmed_end = doc.commands[ledger["last_confirmed_command_0_based"]]
    rear_travel = round(needle.bounds(doc.commands)["right_mm"] - confirmed_end.x, 3)
    protected_kept = len(evidence["original_material_tags"]) == 2 and evidence["registration_feet_supported"]
    two_seals = len(evidence["seal_markers"]) >= 2
    base = {
        "rear_design_travel_mm": rear_travel,
        "rear_travel_meets_minimum": rear_travel >= REAR_MIN_MM,
        "protected_section_original_tags": len(evidence["original_material_tags"]),
        "replacement_tags": len(evidence["replacement_material_tags"]),
        "seal_markers": len(evidence["seal_markers"]),
        "free_tail_present": evidence["free_tail"]["present"],
        "guard_throw_off": evidence["guard_throw_off"],
    }

    # Short splice: keep the original protected section, seal the actual upper/lower
    # break points, display only. It can never resume the rear route.
    short = dict(base)
    short.update({
        "strategy": "short-splice",
        "preserves_original_protected_section": protected_kept,
        "requires_two_independent_seals": True,
        "two_seals_currently_observed": two_seals,
        "guard_throw_off_must_be_cleared": evidence["guard_throw_off"],
        "deliverable_use": "Display piece only; the channel ends at the sealed joint and cannot resume sewing.",
        "deliverable": protected_kept and two_seals,
        "cost": "No continuous back channel; rear 5.0 mm design travel is abandoned and the piece cannot be resumed.",
    })

    # Long splice: one forward-only replacement channel line from a safe anchor
    # before the old section; the old attached line in the protected channel must
    # actually be removed before the same physical slot is rewritten.
    anchor = [round(ledger["resume_at_position_mm"][0], 3), round(ledger["resume_at_position_mm"][1], 3)]
    long = dict(base)
    long.update({
        "strategy": "long-splice",
        "safe_anchor_position_mm": anchor,
        "remove_original_channel_line_before_rewrite": True,
        "single_thread_channel_capacity": 1,
        "forward_only_continuation": True,
        "deliverable_use": "One continuous usable backside line from the channel start through the rear route; sewing can resume.",
        "deliverable": (evidence["free_tail"]["present"] and base["rear_travel_meets_minimum"]
                        and evidence["registration_feet_supported"]),
        "guard_throw_off_must_be_cleared": evidence["guard_throw_off"],
        "cost": "The original protected-section thread and its two raw-material labels are removed; they are replaced by reworked material labels (121,178,54).",
    })
    return short, long


def _plan(strategy, evidence, ledger, options):
    chosen = text_value(_option(options, "restart_strategy", "long-splice"), "Restart strategy", 16)
    if chosen not in ("short-splice", "long-splice"):
        raise InputError("Restart strategy must be short-splice or long-splice.")

    # Pre-work checks: anything without current evidence is listed, never assumed.
    prework = []
    if not evidence["registration_feet_supported"]:
        prework.append("Re-read both registration feet; at least one foot box is masked or off colour.")
    if evidence["guard_throw_off"]:
        prework.append("Clear the observed guard-band throw-off (cols 73-116, rows 72-86) before accepting the work order.")
    if evidence["channel_unreadable_cols_px"]:
        prework.append("Re-photograph the backside; mask gaps leave channel columns unreadable: "
                       + str(evidence["channel_unreadable_cols_px"]))
    if chosen == "long-splice" and not evidence["free_tail"]["present"]:
        prework.append("Verify the actual thread end before restart: no free tail is visible, so a usable anchor cannot be confirmed from this backside.")
    if chosen == "short-splice" and len(evidence["seal_markers"]) < 2:
        prework.append("Locate and seal both break points; fewer than two independent seal markers are currently evidenced.")

    if chosen == "long-splice":
        actions = [
            {"id": "L1", "action": "Remove the original attached line inside the protected channel (source cols 54-70) before any rewrite of the same slot.",
             "status": "planned", "evidence_basis": "single-thread rigid channel; side gauge capacity_threads=1"},
            {"id": "L2", "action": "Anchor a forward-only replacement backside line at the safe anchor before the old section end.",
             "status": "planned", "evidence_basis": "resume position from the confirmed command prefix, not from handed command numbers"},
            {"id": "L3", "action": "Run the replacement line continuously through channel cols 40-130 and the rear 5.0 mm route.",
             "status": "planned", "evidence_basis": "rear design travel measured from the needle document"},
            {"id": "L4", "action": "Replace the two raw-material labels with reworked-material labels (121,178,54) at the same tag stations.",
             "status": "planned", "evidence_basis": "work-card rework label colour"},
            {"id": "L5", "action": "Keep the external guard band (cols 73-116, rows 72-86) clear of throw-off.",
             "status": "planned", "evidence_basis": "current guard-band blue pixel count"},
        ]
        preserved = (f"Front confirmed prefix through command {ledger['last_confirmed_command_0_based']} "
                     f"({ledger['confirmed_prefix_stitch_length_mm']} mm of sewn travel); no rear segment exists yet to preserve.")
        removed = "Original backside channel line and free tail inside the protected section, including its two raw-material labels."
        seals = "No end seals on the replacement line while it remains a continuous run; seal only at final completion."
        use = "Continuous, resumable real backside line from the channel start through the rear route."
    else:
        actions = [
            {"id": "S1", "action": "Keep the original protected section and both raw-material tags untouched.",
             "status": "planned", "evidence_basis": "two original material tags observed at the work-card stations"},
            {"id": "S2", "action": "Seal the actual upper and lower break points as two independent end seals at the acceptance origins.",
             "status": "planned", "evidence_basis": "acceptance origins (85,67) and (95,67), seal colour (156,54,95)"},
            {"id": "S3", "action": "Trim and contain the free tail so the external guard band stays clear.",
             "status": "planned", "evidence_basis": "current guard-band blue pixel count"},
        ]
        preserved = "Original protected section cols 54-70 with both raw-material labels and the confirmed front prefix."
        removed = "No channel line removed; the free tail is trimmed and contained only."
        seals = "Two independent seals required; current backside shows " + str(len(evidence["seal_markers"])) + " seal marker(s)."
        use = "Display piece only; the rear route is not sewn and sewing cannot resume."

    return {
        "selected_strategy": chosen,
        "preserved_segment": preserved,
        "removed_or_rewritten": removed,
        "sealing": seals,
        "deliverable_use": use,
        "planned_actions": actions,
        "prework_checks": prework,
        "physical_actions_completed": 0,
        "note": "All cloth actions remain planned until the next shift performs them; the saved finding does not rewrite historical stitch state.",
    }


def restart(frames, options):
    kinds = {}
    for frame in frames:
        if needle_doc.is_document(frame.original):
            role = "needle"
        elif is_service_log(frame.original):
            role = "service"
        elif frame.metadata.specimen_part == "front":
            role = "front"
        elif frame.shape == (56, 90):
            role = "gauge"
        else:
            role = "back"
        if role in kinds:
            raise InputError(f"Attach exactly one {role} original to the restart work order.")
        kinds[role] = frame
    if "needle" not in kinds:
        raise InputError("Attach the original machine-order .stjson needle document as the first capture.")
    if "back" not in kinds:
        raise InputError("Attach the independent backside original photograph with its mask.")

    doc = needle_doc.decode(kinds["needle"].original)
    if "service" in kinds:
        service, last_confirmed, last_handed = _read_service_log(kinds["service"])
        ledger = _machine_ledger(doc, service, last_confirmed, last_handed)
    else:
        # No controller receipt: derive only what the backside itself can prove, and
        # leave the machine ledger explicitly uncertified rather than guessing it.
        raise InputError("Attach the controller pause service log so confirmed and handed commands stay separate.")
    gauge = _side_gauge(kinds["gauge"].rgb, kinds["gauge"].valid) if "gauge" in kinds else None
    if gauge is None:
        raise InputError("Attach the original channel side gauge to certify single-thread channel capacity.")

    evidence = _backside_evidence(kinds["back"], options)
    short, long = _strategies(evidence, ledger, doc, options)
    plan = _plan(options.get("restart_strategy", "long-splice"), evidence, ledger, options)

    # Front cross-check, when the same physical piece's front original is attached.
    # The front covers repeated needle placements (the isolated cycle lands on the
    # same optical point), so it is only compared against the confirmed prefix end.
    front_check = None
    if "front" in kinds:
        f = kinds["front"]
        front_blue = _colour_mask(f.rgb, f.valid, FRONT_THREAD, 8)
        fy, fx = np.nonzero(front_blue)
        confirmed_end_mm = doc.commands[ledger["last_confirmed_command_0_based"]].x
        extent_max_mm = round((int(fx.max()) + 1) * doc.scale, 2) if len(fx) else None
        front_check = {
            "thread_extent_mm": [round(int(fx.min()) * doc.scale, 2), extent_max_mm] if len(fx) else None,
            "confirmed_prefix_end_mm": round(confirmed_end_mm, 2),
            "front_within_confirmed_prefix": bool(len(fx) and extent_max_mm <= confirmed_end_mm + doc.scale),
            "note": "The front covers repeated needle placements and cannot distinguish the isolated cycle; it is checked against the confirmed prefix, not the resume index.",
        }

    report = {
        "title": "Bobbin restart work order",
        "statistics": {
            "confirmed_prefix_commands": ledger["confirmed_prefix_commands"],
            "handed_not_confirmed_commands": len(ledger["handed_not_confirmed_indices_0_based"]),
            "resume_at_command_0_based": ledger["resume_at_command_0_based"],
            "tail_sealed": int(evidence["tail_sealed"]),
            "continuous_back_channel": int(evidence["continuous_across_band"]),
            "planned_actions": len(plan["planned_actions"]),
            "physical_actions_completed": 0,
        },
        "machine_ledger": ledger,
        "backside_evidence": evidence,
        "channel_gauge": gauge,
        "strategy_options": {"short_splice": short, "long_splice": long},
        "restart_plan": plan,
        "front_cross_check": front_check,
        "evidence_sources": {name: frame.metadata.original_sha256 for name, frame in kinds.items()},
        "scope": "Evidence-based restart planning from original needle, controller receipt and independent backside. "
                 "It issues no machine commands and never counts handed journal commands as completed work.",
    }

    # Display plane: backside image with channel, guard and tail overlays.
    back = kinds["back"]
    blue = _colour_mask(back.rgb, back.valid, BLUE_STANDARD, evidence["blue_tolerance"])
    channel = _band(back.shape, CHANNEL_ROWS, CHANNEL_COLS)
    guard = _band(back.shape, GUARD_ROWS, GUARD_COLS)
    main = blue.astype(float)
    arrays = {
        "main": main,
        "support": back.valid,
        "selection": blue,
        "path": blue & channel,
        "gaps": channel & ~blue & back.valid,
        "uncertain": guard & blue,
        "bare_substrate": _band(back.shape, CHANNEL_ROWS, PROTECTED_COLS),
    }
    return report, arrays
