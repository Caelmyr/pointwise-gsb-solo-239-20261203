"""Workbench operation metadata, dispatch and numerical reproduction."""

from collections import OrderedDict
from dataclasses import dataclass

import numpy as np

from . import colour, colour_change, cover, contours, stitch_tools, stitch_layers, lineaments, native_check, optical_quality, quality, reflectance, registration, render, restart, scale, texture, transects
from .store import hash_data, json_text
from .values import InputError, mapping, record_id, sequence


@dataclass(frozen=True)
class Operation:
    title: str
    group: str
    minimum: int
    maximum: int
    drawing: str
    handler: object
    defaults: dict
    layer: str | None
    unit: str
    allows_beam: bool = False

    def public(self):
        return {
            "title": self.title, "group": self.group, "minimum": self.minimum,
            "maximum": self.maximum, "drawing": self.drawing, "defaults": self.defaults,
            "layer": self.layer, "unit": self.unit, "allows_beam": self.allows_beam,
        }

    def capture_ids(self, records):
        reference_count = 4 if self.allows_beam else 0
        limit = self.maximum + reference_count
        sources = sequence(records, "Selected captures", self.minimum, limit)
        if self.maximum < len(sources) < limit:
            raise InputError("Attach all four original beam observations or leave the beam reference empty.")
        ids = [record_id(value, "capture") for value in sources]
        if len(set(ids)) != len(ids):
            raise InputError("Choose different captures for this comparison.")
        return ids


TOOLS = OrderedDict([
    ('colour-blocks', Operation('Declared colour-block sewing order', 'Needle design', 1, 1, 'none', stitch_layers.coloured_plan, {'stitch_kind':'blocks'}, None, 'mm')),
    ('thread-palette', Operation('Observed thread palette', 'Source design', 1, 1, 'none', stitch_layers.palette_read, {}, None, 'RGB')),
    ('needle-condition', Operation('Explicit stitch subdivision and tie-in', 'Needle design', 1, 1, 'none', stitch_tools.condition, {'stitch_kind':'satin'}, None, 'mm')),
    ('source-region', Operation('Observed stitchable source region', "Needle design", 1, 1, "none", stitch_tools.original_region, {}, None, "mm")),
    ('running', Operation('Running needle path', "Needle design", 1, 1, "none", stitch_tools.running, {'stitch_kind': 'running'}, None, "mm")),
    ('satin', Operation('Paired-rail satin stitches', "Needle design", 1, 1, "none", stitch_tools.satin, {'stitch_kind': 'satin'}, None, "mm")),
    ('tatami', Operation('Original-region tatami fill', "Needle design", 1, 1, "none", stitch_tools.tatami, {'stitch_kind': 'tatami'}, None, "mm")),
    ('underlay', Operation('Convex edge underlay', "Needle design", 1, 1, "none", stitch_tools.underlay, {'stitch_kind': 'underlay', 'polygon': [[70, 70], [220, 70], [220, 210], [70, 210]]}, None, "mm")),
    ('needle-geometry', Operation('Needle length and original support', "Needle design", 1, 1, "none", stitch_tools.geometry, {}, None, "mm")),
    ('hoop', Operation('Physical hoop placement', "Needle design", 1, 1, "none", stitch_tools.hoop, {}, None, "mm")),
    ('thread-coverage', Operation('Declared thread coverage', "Needle design", 1, 1, "none", stitch_tools.coverage, {}, None, "mm")),
    ('raised-travel', Operation('Raised-needle travel ledger', "Needle design", 1, 1, "none", stitch_tools.travel, {}, None, "mm")),
    ('needle-source', Operation('Needle original-pixel trace', "Needle design", 1, 1, "none", stitch_tools.trace, {}, None, "mm")),
    ('machine-grid', Operation('Declared machine-grid rounding', "Needle design", 1, 1, "none", stitch_tools.quantize, {}, None, "mm")),
    ('needle-replay', Operation('Ordered needle replay', "Needle design", 1, 1, "none", stitch_tools.replay, {}, None, "mm")),
    ('needle-repeat', Operation('Independent needle-file comparison', "Needle design", 2, 2, "none", stitch_tools.returned, {}, None, "mm")),
    ('sewn-repeat', Operation('Independent sewn footprint comparison', "Needle design", 2, 2, "none", stitch_tools.sewn, {}, None, "mm")),
    ('needle-restart', Operation('Bobbin restart work order', "Needle design", 5, 5, "none", restart.restart,
        {'restart_strategy': 'long-splice', 'blue_tolerance': 8}, "path", "mm")),
    ("transect", Operation("Original transmission profile", "Inspection scan", 1, 1, "line", transects.transect,
                          {"spacing_mm": .012, "half_width_mm": .024, "blue_trace_threshold": .02, "min_change": .019}, "edge", "relative cue")),
    ("boundary-compare", Operation("Compare recorded transmission profiles", "Inspection scan", 2, 2, "line", transects.boundary_difference,
                               {"second_shift_x":0,"second_shift_y":0,"blue_trace_threshold":.02,"half_width_mm":.024}, None, "relative cue")),
    ("support", Operation("Original acquisition coverage gaps", "Inspection scan", 1, 1, "polygon", cover.survey_gap,
                         {"reliable_margin_mm":.12}, "gaps", "mm")),
    ("patch", Operation("Colour patch readings", "Photometry", 1, 1, "polygon", colour.patch_colour,
                       {"maximum_chroma":10.5}, "unusual", "L*")),
    ("neutral", Operation("Neutral-panel balance", "Photometry", 1, 1, "polygon", colour.neutral_balance,
                         {"gain_limit":1.55}, "clipping", "L*")),
    ("exposure", Operation("Broad exposure consistency", "Photometry", 1, 1, "polygon", colour.exposure_falloff,
                          {"radius":12,"limit":.18}, "shade", "relative luma")),
    ("tone", Operation("Image tone clipping", "Photometry", 1, 1, "none", render.histogram_review,
                      {"palette":"relief","low":.06,"high":.55}, None, "linear luma")),
    ("glint", Operation("Specular glint", "Photometry", 1, 1, "polygon", reflectance.glint_map,
                       {"light_limit":.65,"departure":.17,"minimum_pixels":6}, "glint", "linear luma")),
    ("shadow", Operation("Shadow interpretation", "Photometry", 1, 1, "polygon", reflectance.shadows,
                        {"reference_radius":12,"shadow_ratio":.67,"blue_change":.19}, "shade", "relative luma")),
    ("hue", Operation("Local hue departure", "Photometry", 1, 1, "polygon", reflectance.glare_gradient,
                     {"radius":4.2,"minimum":.15}, "unusual", "degrees")),
    ("registration", Operation("Repeat scan registration", "Repeat examination", 2, 2, "none", registration.registration_report,
                               {"model":"translation","shift_x":0,"shift_y":0}, None, "linear luma")),
    ("light-compare", Operation("Paired image luminance", "Repeat examination", 2, 2, "polygon", registration.paired_light,
                               {"model":"translation","shift_x":0,"shift_y":0,"delta_light":.12}, "selection", "linear luma difference")),
    ("overlay", Operation("Optical layer overlay", "Repeat examination", 2, 2, "none", registration.overlay_payload,
                         {"shift_x":0,"shift_y":0,"weight":.5}, None, "linear luma")),
    ("lab-pair", Operation("Matched photo colour change", "Repeat examination", 2, 2, "polygon", colour_change.matched_lab,
                          {"model":"translation","shift_x":0,"shift_y":0,"minimum_delta":8}, "unusual", "ΔE Lab")),
    ("texture", Operation("Surface microtexture", "Surface detail", 1, 1, "polygon", texture.surface_roughness,
                         {"radius":2.4,"rough_limit":.04}, "ripple", "local luma departure")),
    ("direction", Operation("Surface line texture direction", "Surface detail", 1, 1, "polygon", texture.surface_direction,
                           {"confidence":.61,"radius":4.5}, "ripple", "degrees")),
    ("spectrum", Operation("Surface line texture spacing spectrum", "Surface detail", 1, 1, "polygon", texture.ripple_spectrum,
                          {"minimum_cycle_pixels":4,"maximum_cycle_pixels":50}, "selection", "linear luma")),
    ("edge-density", Operation("Image edge density", "Surface detail", 1, 1, "polygon", texture.edge_density,
                              {"radius":2.5,"threshold":.07}, "edge", "local luma gradient")),
    ("scale", Operation("Measured board-scale cross-check", "Scale", 1, 1, "none", scale.scale_crosscheck,
                       {"min_coverage":.88,"relative_tolerance":.055}, "path", "linear luma")),
    ("known-area", Operation("Known-area calibration check", "Scale", 1, 1, "polygon", scale.polygon_scale,
                            {"reference_area_mm2":.55,"minimum_coverage":.75}, "selection", "linear luma")),
    ("distance", Operation("Measured plate distance", "Scale", 1, 1, "line", scale.distance_read,
                          {"spacing_mm":.012}, None, "linear luma")),
    ("edges", Operation("Connected image edges", "Surface detail", 1, 1, "polygon", lineaments.measured_edge_network,
                        {"strong_edge":.082,"near_edge":.026,"smoothing":1.2}, "edge", "luma gradient")),
    ("landmarks", Operation("Plate landmark density", "Surface detail", 1, 1, "polygon", lineaments.survey_distinctness,
                            {"footprint_px":9,"strong":.05}, "selection", "gradient interaction")),
    ("flatness", Operation("Flat target consistency", "Photometry", 1, 1, "polygon", quality.flatness_grid,
                          {"cell_px":24,"maximum_deviation":.09}, "uncertain", "linear luma")),
    ("focus", Operation("Optical focus field", "Photometry", 1, 1, "polygon", quality.focus_grid,
                       {"cell_px":32,"minimum_structure":.025}, "uncertain", "relative support")),
    ("edge-resolution", Operation("Optical edge resolution", "Photometry", 1, 1, "pair", optical_quality.inspect_edge,
                                  {"half_width_px":6.5,"minimum_contrast":.10}, "selection", "linear luma")),
    ("symmetry", Operation("Opposite-side contrast", "Photometry", 1, 1, "polygon", quality.symmetry_check,
                           {"delta_light":.065}, "uncertain", "linear luma")),
    ("contours", Operation("Luminance contour paths", "Surface detail", 1, 1, "polygon", contours.draw_contours,
                           {"smoothing":.85}, "path", "linear luma")),
    ("transport", Operation("Portable photo fidelity", "Photometry", 1, 1, "none", native_check.transport,
                           {"delta_limit":.05}, "unusual", "Lab distance")),
    ("colour-variation", Operation("Local colour variability", "Photometry", 1, 1, "polygon", native_check.contextual_colour_spread,
                                  {"averaging":3.5,"limit":5}, "unusual", "Lab chroma")),
])


def known_operation(name):
    if not isinstance(name, str) or name not in TOOLS:
        raise InputError("Choose an available measurement operation.")
    return TOOLS[name]


def compute(store, workspace_id, operation, capture_ids, parameters):
    tool = known_operation(operation)
    frame_ids = tool.capture_ids(capture_ids)
    handles = [store.find_capture(key, workspace_id) for key in frame_ids]
    frames = [store.load_frame(handle) for handle in handles]
    options = dict(tool.defaults)
    options.update(mapping(parameters, "Measurement parameters"))
    if operation == 'needle-restart':
        report, arrays = tool.handler(frames, options)
    elif tool.maximum > 2:
        report, arrays = tool.handler(frames, options)
    else:
        report, arrays = tool.handler(*frames, options)
    if np.asarray(arrays["main"]).shape != frames[0].shape:
        raise RuntimeError("An operation returned a plane outside its reference coordinate grid.")
    report.setdefault("title", tool.title)
    eligibility = report.get("eligibility")
    if eligibility and not eligibility["eligible"]:
        report["decision"] = {"usable": False, "reason": "The saved optical evidence does not meet this operation’s measurement requirements."}
    report["unit"] = tool.unit
    report["default_layer"] = tool.layer
    source = [
        {"id": handle.id, "name": handle.measurement.name, "capture_time": handle.measurement.captured_at}
        for handle in handles
    ]
    report["captures"] = source
    return handles, options, report, arrays


def compare_planes(expected, current):
    features = []
    for name in sorted(set(expected) | set(current)):
        a = expected.get(name)
        b = current.get(name)
        if a is None or b is None or a.shape != b.shape or a.dtype != b.dtype:
            features.append({"plane": name, "match": False, "reason": "Plane dimensions, data type or name changed."})
        elif np.array_equal(a, b, equal_nan=True):
            features.append({"plane": name, "match": True, "size": list(a.shape)})
        else:
            finite = np.isfinite(a) & np.isfinite(b)
            unequal_support = np.count_nonzero(np.isfinite(a) != np.isfinite(b))
            deviation = np.abs(a[finite].astype(float) - b[finite].astype(float))
            features.append(
                {
                    "plane": name, "match": False, "max_abs_change": float(deviation.max()) if len(deviation) else None,
                    "different_support": int(unequal_support), "size": list(a.shape),
                }
            )
    return features


def reproduce(store, result):
    store.verify_result_sources(result)
    expected = store.load_result_arrays(result)
    _, _, report, arrays = compute(store, result.workspace_id, result.operation, result.captures, result.params)
    normalized = {
        key: np.asarray(value, dtype=expected[key].dtype) if key in expected else value for key, value in arrays.items()
    }
    files = compare_planes(expected, normalized)
    same_report = json_text(report) == json_text(result.report)
    return {
        "match": same_report and all(plane["match"] for plane in files),
        "report_match": same_report,
        "current_report_hash": hash_data(json_text(report).encode()),
        "stored_report_hash": hash_data(json_text(result.report).encode()),
        "compared_planes": files,
    }
