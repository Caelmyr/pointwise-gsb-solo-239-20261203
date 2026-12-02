"""Machine-grid corner-preserving resampling of an already declared running path.

The workbench already stores the traced contour as a ``stitchforge-needle-v1``
document.  This module does not re-recognise artwork: it takes the declared source
polyline and a public work-card commission (grid, stitch gauge, whole-path
deviation allowance and the corner punctures that must be retained) and produces
one forward, continuously sewn needle sequence on the machine grid.

Two close promised corners can be mutually incompatible: the leg between them may
be shorter than the minimum legal stitch while the corner tolerance is half a grid
step, so no grid puncture can sit inside both tolerances with a legal connecting
stitch.  The planner therefore:

1. builds a small constrained graph of grid candidates inside the deviation
   corridor of every source sub-arc;
2. finds the minimum-needle chain between every pair of mandatory stations
   (endpoints and promised corners) with real gauge and synchronized-deviation
   checks on every edge;
3. selects the maximum-cardinality feasible set of retained corners, using a
   deterministic forward-order tie break (when one of two adjacent corners must
   be dropped, the earlier corner is anchored);
4. validates the resulting actual commands with the independent delivery
   checker used by ``needle-repeat``.

The acceptance checker in this module is deliberately file-first: it reads the
actual commands of an independently delivered ``.stjson`` and the actual support
plane of the work-order capture.  Needle count and intermediate positions may
differ from the adoption; grid, gauge, endpoints, forward order, deviation,
support and the adopted corner promises are what decide acceptance.
"""

from bisect import bisect_right
import math

import numpy as np

from .needle import Needle, segments
from .values import InputError

GRID_EPS_MM = 1e-6
GAUGE_EPS_MM = 1e-7
DEV_EPS_MM = 1e-7
ARC_EPS_MM = 1e-6
ENDPOINT_EPS_MM = 1e-6
SAMPLE_STEP_MM = 0.02


# ---------------------------------------------------------------------------
# Commission normalization
# ---------------------------------------------------------------------------

def _pair(value, label):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise InputError(f"{label} must be a [x_mm, y_mm] pair.")
    try:
        return np.array([float(value[0]), float(value[1])], dtype=float)
    except (TypeError, ValueError) as exc:
        raise InputError(f"{label} must contain numeric millimetre coordinates.") from exc


def _number(value, label, default=None, *, low=None, high=None):
    if value is None:
        if default is None:
            raise InputError(f"{label} is required.")
        return default
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise InputError(f"{label} must be numeric.") from exc
    if not math.isfinite(result):
        raise InputError(f"{label} must be finite.")
    if low is not None and result < low:
        raise InputError(f"{label} must be at least {low:g}.")
    if high is not None and result > high:
        raise InputError(f"{label} must be at most {high:g}.")
    return result


def commission_from_options(options, scale=None, canvas_mm=None):
    """Normalize a work-card object and/or flat parameter overrides.

    Accepted shapes::

        {"work_card": { ...work-card.json... }, "required_corner_labels": ["B"]}

    or flat keys (``source_path_mm``, ``machine_grid_mm``, ...).  Flat keys win
    over the card so callers can rerun a card with a single changed value.
    """
    options = options or {}
    card = options.get("work_card")
    if not isinstance(card, dict):
        card = options.get("commission") if isinstance(options.get("commission"), dict) else {}
    machine = card.get("machine") if isinstance(card.get("machine"), dict) else {}
    promise = card.get("physical_path_promise") if isinstance(card.get("physical_path_promise"), dict) else {}

    path_raw = options.get("source_path_mm", card.get("source_path_mm"))
    if path_raw is None:
        raise InputError("Machine-grid resampling needs the declared source path (source_path_mm).")
    if not isinstance(path_raw, (list, tuple)) or len(path_raw) < 2:
        raise InputError("source_path_mm must contain at least two ordered [x_mm, y_mm] vertices.")
    path = np.asarray([_pair(p, "source path vertex") for p in path_raw], dtype=float)

    grid = _number(options.get("machine_grid_mm", machine.get("grid_mm")),
                   "Machine grid", 0.1, low=1e-4, high=10.0)
    origin_raw = options.get("grid_origin_mm", machine.get("grid_origin_mm", [0.0, 0.0]))
    origin = _pair(origin_raw, "Grid origin")

    minimum = _number(options.get("minimum_stitch_mm", machine.get("minimum_stitch_mm")),
                      "Minimum stitch length", 0.6, low=0.01, high=100.0)
    maximum = _number(options.get("maximum_stitch_mm", machine.get("maximum_stitch_mm")),
                      "Maximum stitch length", 2.5, low=0.01, high=100.0)
    if minimum > maximum + GAUGE_EPS_MM:
        raise InputError("The minimum stitch length must not exceed the maximum.")

    first = _pair(options.get("first_position_mm", machine.get("first_position_mm", path[0].tolist())),
                  "First needle position")
    last = _pair(options.get("last_position_mm", machine.get("last_position_mm", path[-1].tolist())),
                  "Last needle position")
    thread_raw = options.get("thread", machine.get("thread", 0))
    if type(thread_raw) is not int or not 0 <= thread_raw <= 31:
        raise InputError("Thread index must be an integer from zero through 31.")

    max_dev = _number(options.get("max_deviation_mm",
                                  promise.get("maximum_synchronized_source_deviation_mm")),
                      "Maximum synchronized source deviation", 0.35, low=0.0, high=100.0)
    scale_mm_px = _number(options.get("source_scale_mm_per_pixel",
                                     card.get("source_scale_mm_per_pixel", scale)),
                          "Source scale", 0.1, low=0.001, high=10.0)

    labels = card.get("original_labels")
    if not isinstance(labels, list) or len(labels) != len(path):
        labels = [f"P{i}" for i in range(len(path))]
    labels = [str(label) for label in labels]

    corners_raw = options.get("corner_promises", card.get("corner_promises", []))
    if not isinstance(corners_raw, list):
        raise InputError("corner_promises must be a list.")
    corners = []
    for index, item in enumerate(corners_raw):
        if not isinstance(item, dict):
            raise InputError("Each corner promise must be an object.")
        label = str(item.get("label", f"corner-{index}"))
        if "source_mm" in item and item["source_mm"] is not None:
            mm = _pair(item["source_mm"], f"Corner {label} source_mm")
        elif "source_xy" in item and item["source_xy"] is not None:
            xy = _pair(item["source_xy"], f"Corner {label} source_xy")
            mm = xy * scale_mm_px
        else:
            raise InputError(f"Corner {label} needs source_mm or source_xy.")
        tolerance = _number(item.get("needle_tolerance_mm"), f"Corner {label} tolerance",
                           0.05, low=0.0, high=10.0)
        xy = item.get("source_xy")
        source_xy = [int(round(float(v))) for v in xy] if isinstance(xy, (list, tuple)) and len(xy) == 2 else None
        corners.append({"label": label, "mm": mm, "tol": tolerance, "source_xy": source_xy})

    required = options.get("required_corner_labels")
    if required is None and isinstance(card.get("adoption"), dict):
        required = card["adoption"].get("retained_corners")
    if required is not None and not isinstance(required, (list, tuple)):
        raise InputError("required_corner_labels must be a list of corner labels.")
    required_labels = [str(v) for v in required] if required else []

    canvas = None
    if canvas_mm is not None:
        canvas = (float(canvas_mm[0]), float(canvas_mm[1]))

    return {
        "title": str(card.get("title", "Machine-grid corner commission")),
        "path": path,
        "labels": labels,
        "grid": grid,
        "origin": origin,
        "min_stitch": minimum,
        "max_stitch": maximum,
        "first": first,
        "last": last,
        "thread": thread_raw,
        "max_dev": max_dev,
        "scale": scale_mm_px,
        "corners": corners,
        "required_labels": required_labels,
        "canvas_mm": canvas,
        "card": card,
    }


def commission_public(commission):
    """JSON-safe summary stored in the finding report."""
    return {
        "title": commission["title"],
        "source_path_mm": commission["path"].tolist(),
        "original_labels": commission["labels"],
        "machine_grid_mm": commission["grid"],
        "grid_origin_mm": commission["origin"].tolist(),
        "minimum_stitch_mm": commission["min_stitch"],
        "maximum_stitch_mm": commission["max_stitch"],
        "first_position_mm": commission["first"].tolist(),
        "last_position_mm": commission["last"].tolist(),
        "thread": commission["thread"],
        "maximum_synchronized_source_deviation_mm": commission["max_dev"],
        "mm_per_pixel": commission["scale"],
        "corner_promises": [
            {"label": c["label"], "source_mm": c["mm"].tolist(),
             "source_xy": c["source_xy"], "needle_tolerance_mm": c["tol"]}
            for c in commission["corners"]
        ],
        "required_corner_labels": commission["required_labels"],
    }


# ---------------------------------------------------------------------------
# Polyline geometry
# ---------------------------------------------------------------------------

def arc_table(path):
    lengths = np.linalg.norm(np.diff(path, axis=0), axis=1)
    arcs = np.concatenate([[0.0], np.cumsum(lengths)])
    return lengths, arcs


def snap_grid(point, grid, origin):
    point = np.asarray(point, dtype=float)
    steps = np.rint((point - origin) / grid).astype(np.int64)
    snapped = origin + steps * grid
    # Remove binary noise while keeping exact tenths-style coordinates.
    return np.array([round(float(v), 10) for v in snapped], dtype=float), steps


def grid_residual(point, grid, origin):
    snapped, _ = snap_grid(point, grid, origin)
    return float(np.linalg.norm(np.asarray(point, dtype=float) - snapped))


def project_to_polyline(point, path, arcs):
    """Nearest point on the polyline; returns (point, global arc, distance)."""
    point = np.asarray(point, dtype=float)
    best = None
    for i in range(len(path) - 1):
        a, b = path[i], path[i + 1]
        delta = b - a
        length2 = float(delta @ delta)
        t = 0.0 if length2 <= 1e-15 else float(np.clip((point - a) @ delta / length2, 0.0, 1.0))
        projected = a + t * delta
        distance = float(np.linalg.norm(point - projected))
        arc = float(arcs[i] + t * (arcs[i + 1] - arcs[i]))
        candidate = (distance, projected, arc)
        if best is None or candidate[0] < best[0]:
            best = candidate
    return best[1], best[2], best[0]


def subpolyline(path, arcs, start_arc, end_arc):
    """Slice the source polyline between two arc positions; returns (points, arcs)."""
    start_arc = max(0.0, min(float(start_arc), float(arcs[-1])))
    end_arc = max(0.0, min(float(end_arc), float(arcs[-1])))
    if end_arc < start_arc:
        start_arc, end_arc = end_arc, start_arc
    points = []
    out_arcs = []

    def at(arc):
        index = int(np.searchsorted(arcs, arc, side="right") - 1)
        index = max(0, min(index, len(path) - 2))
        span = arcs[index + 1] - arcs[index]
        t = 0.0 if span <= 1e-15 else (arc - arcs[index]) / span
        return path[index] + t * (path[index + 1] - path[index])

    points.append(at(start_arc))
    out_arcs.append(start_arc)
    for i, arc in enumerate(arcs[1:-1], start=1):
        if start_arc + ARC_EPS_MM < arc < end_arc - ARC_EPS_MM:
            points.append(path[i])
            out_arcs.append(float(arc))
    if end_arc - start_arc > ARC_EPS_MM:
        points.append(at(end_arc))
        out_arcs.append(end_arc)
    else:
        points = [at(start_arc)]
        out_arcs = [start_arc]
    return np.asarray(points, dtype=float), np.asarray(out_arcs, dtype=float)


def _point_segment_distance_scalar(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    if length2 <= 1e-15:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / length2
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    qx, qy = ax + t * dx, ay + t * dy
    return math.hypot(px - qx, py - qy)


def chord_max_deviation(chord_a, chord_b, source_points, step=SAMPLE_STEP_MM):
    """Conservative synchronized deviation of one sewn chord vs a source sub-chain.

    Source vertices are checked exactly against the chord (the corner peak is a
    source vertex in this commission family); the chord is then coarsely sampled
    against every source segment.  Scalar math keeps the tens of thousands of DP
    edge checks fast for these millimetre-scale paths.
    """
    ax, ay = float(chord_a[0]), float(chord_a[1])
    bx, by = float(chord_b[0]), float(chord_b[1])
    pts = [(float(p[0]), float(p[1])) for p in np.asarray(source_points, dtype=float)]
    if not pts:
        return 0.0
    worst = 0.0
    for vx, vy in pts:
        worst = max(worst, _point_segment_distance_scalar(vx, vy, ax, ay, bx, by))
    length = math.hypot(bx - ax, by - ay)
    sample_count = max(9, min(48, int(math.ceil(length / 0.05)) + 1))
    source_segments = list(zip(pts[:-1], pts[1:]))
    for k in range(sample_count):
        t = k / (sample_count - 1)
        sx, sy = ax + (bx - ax) * t, ay + (by - ay) * t
        if source_segments:
            nearest = min(_point_segment_distance_scalar(sx, sy, q0x, q0y, q1x, q1y)
                          for (q0x, q0y), (q1x, q1y) in source_segments)
        else:
            nearest = math.hypot(sx - pts[0][0], sy - pts[0][1])
        if nearest > worst:
            worst = nearest
    return float(worst)


def vertex_max_deviation(chord_a, chord_b, source_points):
    """Exact distance of every source sub-chain vertex to the chord segment."""
    ax, ay = float(chord_a[0]), float(chord_a[1])
    bx, by = float(chord_b[0]), float(chord_b[1])
    worst = 0.0
    for point in source_points:
        worst = max(worst, _point_segment_distance_scalar(
            float(point[0]), float(point[1]), ax, ay, bx, by))
    return worst


def subchain_tuples(path_list, arc_list, start_arc, end_arc):
    """Pure-Python arc slice of the source polyline as ``[(x, y), ...]``."""
    total = arc_list[-1]
    start_arc = max(0.0, min(float(start_arc), total))
    end_arc = max(0.0, min(float(end_arc), total))
    if end_arc < start_arc:
        start_arc, end_arc = end_arc, start_arc

    def at(arc):
        index = bisect_right(arc_list, arc) - 1
        index = max(0, min(index, len(path_list) - 2))
        span = arc_list[index + 1] - arc_list[index]
        t = 0.0 if span <= 1e-15 else (arc - arc_list[index]) / span
        p0, p1 = path_list[index], path_list[index + 1]
        return (p0[0] + t * (p1[0] - p0[0]), p0[1] + t * (p1[1] - p0[1]))

    points = [at(start_arc)]
    for i in range(1, len(arc_list) - 1):
        arc = arc_list[i]
        if start_arc + ARC_EPS_MM < arc < end_arc - ARC_EPS_MM:
            points.append(tuple(path_list[i]))
    if end_arc - start_arc > ARC_EPS_MM:
        points.append(at(end_arc))
    return points


def edge_metrics_fast(a, b, arc_a, arc_b, path_list, arc_list, commission):
    """DP hot-path edge verdict: gauge + order + exact source-vertex deviation.

    The dense chord-vs-chain check is run later on the final adopted edges and by
    the independent acceptance checker, so the search can prune with the exact
    vertex bound (the corner-cutting peak in this family is a source vertex).
    """
    length = math.hypot(float(b[0] - a[0]), float(b[1] - a[1]))
    if length < commission["min_stitch"] - GAUGE_EPS_MM:
        return None
    if length > commission["max_stitch"] + GAUGE_EPS_MM:
        return None
    if arc_b < arc_a - ARC_EPS_MM:
        return None
    source_points = subchain_tuples(path_list, arc_list, arc_a, arc_b)
    deviation = vertex_max_deviation(a, b, source_points)
    if deviation > commission["max_dev"] + DEV_EPS_MM:
        return None
    return {"length_mm": length, "deviation_mm": deviation}


def edge_metrics(a, b, arc_a, arc_b, path, arcs, commission):
    """Gauge + forward-order + full deviation verdict for one proposed sewn edge."""
    length = math.hypot(float(b[0] - a[0]), float(b[1] - a[1]))
    if length < commission["min_stitch"] - GAUGE_EPS_MM:
        return None
    if length > commission["max_stitch"] + GAUGE_EPS_MM:
        return None
    if arc_b < arc_a - ARC_EPS_MM:
        return None
    source_points, _ = subpolyline(path, arcs, arc_a, arc_b)
    deviation = chord_max_deviation(a, b, source_points)
    if deviation > commission["max_dev"] + DEV_EPS_MM:
        return None
    return {"length_mm": length, "deviation_mm": deviation}


# ---------------------------------------------------------------------------
# Planner
# ---------------------------------------------------------------------------

def _candidate_grid_points(sub_points, sub_arcs, path, arcs, commission):
    """All machine-grid points inside the deviation corridor of a source sub-arc."""
    grid = commission["grid"]
    origin = commission["origin"]
    allowance = commission["max_dev"] + GRID_EPS_MM
    lo = sub_points.min(axis=0) - allowance
    hi = sub_points.max(axis=0) + allowance
    kx0 = int(math.floor((lo[0] - origin[0]) / grid))
    kx1 = int(math.ceil((hi[0] - origin[0]) / grid))
    ky0 = int(math.floor((lo[1] - origin[1]) / grid))
    ky1 = int(math.ceil((hi[1] - origin[1]) / grid))
    canvas = commission.get("canvas_mm")
    seen = set()
    candidates = []
    for ky in range(ky0, ky1 + 1):
        for kx in range(kx0, kx1 + 1):
            point = np.array([round(float(origin[0] + kx * grid), 10),
                              round(float(origin[1] + ky * grid), 10)], dtype=float)
            key = (kx, ky)
            if key in seen:
                continue
            seen.add(key)
            if canvas is not None and not (-GRID_EPS_MM <= point[0] <= canvas[0] + GRID_EPS_MM
                                          and -GRID_EPS_MM <= point[1] <= canvas[1] + GRID_EPS_MM):
                continue
            projected, arc_global, distance = project_to_polyline(point, sub_points, sub_arcs)
            if distance > commission["max_dev"] + DEV_EPS_MM:
                continue
            candidates.append({"p": point, "arc": float(arc_global), "kind": "candidate",
                               "off_path": float(distance)})
    candidates.sort(key=lambda node: (node["arc"], float(node["p"][0]), float(node["p"][1])))
    return candidates


def build_interval(start, end, path, arcs, commission):
    """Minimum-needle legal chain from mandatory start node to mandatory end node.

    Returns the list of grid points (including both terminals) or ``None`` when
    no gauge/order/deviation-compliant chain exists.
    """
    if float(np.linalg.norm(end["p"] - start["p"])) <= GRID_EPS_MM:
        return [start["p"].copy()]
    sub_points, sub_arcs = subpolyline(path, arcs, start["arc"], end["arc"])
    candidates = _candidate_grid_points(sub_points, sub_arcs, path, arcs, commission)
    nodes = [start] + candidates + [end]
    # Drop candidate duplicates that coincide with a terminal.
    deduped = []
    for node in nodes:
        if deduped and float(np.linalg.norm(node["p"] - deduped[-1]["p"])) <= GRID_EPS_MM:
            continue
        deduped.append(node)
    nodes = deduped
    count = len(nodes)
    path_list = [tuple(map(float, row)) for row in path]
    arc_list = [float(v) for v in arcs]

    def metrics(i, j):
        return edge_metrics_fast(nodes[i]["p"], nodes[j]["p"], nodes[i]["arc"], nodes[j]["arc"],
                                 path_list, arc_list, commission)

    # DP: primary cost is edge count.  Among equal needle counts the tie prefers
    # chains whose needles lie on the declared route (off-path excursion penalty),
    # then low chord deviation and balanced spans.  The dense deviation check is
    # repeated on the final chain and by the independent acceptance checker.
    cost = [None] * count
    previous = [-1] * count
    cost[0] = (0, 0.0)
    for j in range(1, count):
        best = None
        best_i = -1
        node_off_path = float(nodes[j].get("off_path", 0.0))
        for i in range(j):
            if cost[i] is None:
                continue
            metric = metrics(i, j)
            if metric is None:
                continue
            balance = abs(metric["length_mm"] - 0.5 * (commission["min_stitch"] + commission["max_stitch"]))
            tie = (metric["deviation_mm"]
                   + 5.0 * node_off_path
                   + 1e-4 * balance)
            candidate_cost = (cost[i][0] + 1, cost[i][1] + tie)
            if best is None or candidate_cost < best:
                best = candidate_cost
                best_i = i
        if best is not None:
            cost[j] = best
            previous[j] = best_i
    if cost[-1] is None:
        return None
    chain = []
    cursor = count - 1
    while cursor != -1:
        chain.append(nodes[cursor]["p"].copy())
        if cursor == 0:
            break
        cursor = previous[cursor]
    chain.reverse()
    return chain

def plan_adoption(commission):
    """Choose and construct the adopted sequence for the commission."""
    path = commission["path"]
    _, arcs = arc_table(path)
    grid = commission["grid"]
    origin = commission["origin"]

    first_anchor, first_steps = snap_grid(commission["first"], grid, origin)
    last_anchor, _ = snap_grid(commission["last"], grid, origin)
    if grid_residual(commission["first"], grid, origin) > GRID_EPS_MM:
        raise InputError("The declared first position is not on the machine grid; no grid-locked "
                         "adoption can start at the commissioned station.")
    if grid_residual(commission["last"], grid, origin) > GRID_EPS_MM:
        raise InputError("The declared last position is not on the machine grid; no grid-locked "
                         "adoption can end at the commissioned station.")

    start_node = {"label": commission["labels"][0], "p": first_anchor, "arc": 0.0,
                  "kind": "endpoint", "corner_index": None}
    end_node = {"label": commission["labels"][-1], "p": last_anchor, "arc": float(arcs[-1]),
                "kind": "endpoint", "corner_index": None}

    corner_nodes = []
    corner_info = []
    for index, corner in enumerate(commission["corners"]):
        anchor, _ = snap_grid(corner["mm"], grid, origin)
        grid_error = float(np.linalg.norm(anchor - corner["mm"]))
        _, corner_arc, station_distance = project_to_polyline(corner["mm"], path, arcs)
        certifiable = grid_error <= corner["tol"] + GRID_EPS_MM
        info = {
            "label": corner["label"],
            "source_mm": [round(float(v), 6) for v in corner["mm"]],
            "grid_anchor_mm": [round(float(v), 6) for v in anchor],
            "grid_error_mm": grid_error, "grid_certifiable": certifiable,
            "arc_mm": corner_arc, "station_match_mm": station_distance,
            "tolerance_mm": corner["tol"], "source_xy": corner["source_xy"],
        }
        corner_info.append(info)
        if certifiable:
            corner_nodes.append({"label": corner["label"], "p": anchor, "arc": float(corner_arc),
                                 "kind": "corner", "corner_index": index})
        else:
            info["unreachable_reason"] = (
                f"nearest grid puncture is {grid_error:.3f} mm from the corner, beyond the "
                f"{corner['tol']:g} mm retention tolerance")
    corner_nodes.sort(key=lambda node: (node["arc"], float(node["p"][0]), float(node["p"][1])))

    node_sequence = [start_node] + corner_nodes + [end_node]
    size = len(node_sequence)
    interval_chains = {}
    feasible_edges = set()
    for i in range(size):
        for j in range(i + 1, size):
            chain = build_interval(node_sequence[i], node_sequence[j], path, arcs, commission)
            if chain is not None:
                interval_chains[(i, j)] = chain
                feasible_edges.add((i, j))

    # Longest (max retained corners) route through the mandatory-station DAG, with
    # deterministic forward-order tie break: among equal counts prefer retaining
    # the earlier corner (lexicographic retention bit vector, 1 beats 0).
    corner_position = {node["corner_index"]: pos for pos, node in enumerate(corner_nodes)}
    m = len(corner_nodes)

    def route_score(route):
        bits = tuple(1 if node_sequence[pos]["kind"] == "corner" else 0 for pos in route)
        retained = [node_sequence[pos]["label"] for pos in route if node_sequence[pos]["kind"] == "corner"]
        bit_vector = tuple(1 if node_sequence[pos]["corner_index"] in
                           {node_sequence[r]["corner_index"] for r in route
                            if node_sequence[r]["kind"] == "corner"} else 0
                           for pos in range(m))
        needle_edges = sum(max(0, len(interval_chains[(route[k], route[k + 1])]) - 1)
                           for k in range(len(route) - 1))
        return len(retained), bit_vector, -needle_edges, route

    best_route = {0: [0]}
    for j in range(1, size):
        candidates = []
        for i in range(j):
            if (i, j) not in feasible_edges or i not in best_route:
                continue
            candidates.append(best_route[i] + [j])
        if not candidates:
            continue
        best_route[j] = max(candidates, key=route_score)

    if size - 1 not in best_route:
        raise InputError("No machine-grid needle sequence satisfies the grid, stitch gauge and "
                         "deviation allowance for this commission.")
    route = best_route[size - 1]

    points = []
    route_edges = []
    for k in range(len(route) - 1):
        i, j = route[k], route[k + 1]
        chain = interval_chains[(i, j)]
        route_edges.append((i, j, chain))
        if k == 0:
            points.extend(chain)
        else:
            points.extend(chain[1:])
    # Defensive de-duplication of any repeated junction.
    cleaned = []
    for point in points:
        if not cleaned or float(np.linalg.norm(point - cleaned[-1])) > GRID_EPS_MM:
            cleaned.append(point)
    points = cleaned

    thread = commission["thread"]
    commands = [Needle(round(float(points[0][0]), 10), round(float(points[0][1]), 10), "jump", thread)]
    commands += [Needle(round(float(p[0]), 10), round(float(p[1]), 10), "stitch", thread)
                 for p in points[1:]]

    retained_labels = [node_sequence[pos]["label"] for pos in route if node_sequence[pos]["kind"] == "corner"]
    dropped = [info["label"] for info in corner_info if info["label"] not in retained_labels]

    # Per-needle correspondence to the original source stations (drives the
    # "View pixel / 回到原站" table in the Saved finding).
    station_rows = []
    edge_rows = []
    for index, needle in enumerate(commands):
        point = np.array([needle.x, needle.y], dtype=float)
        source_point, source_arc, source_distance = project_to_polyline(point, path, arcs)
        label = None
        for vertex_index, vertex_arc in enumerate(arcs):
            if abs(source_arc - vertex_arc) <= ARC_EPS_MM and np.linalg.norm(source_point - path[vertex_index]) < 1e-6:
                label = commission["labels"][min(vertex_index, len(commission["labels"]) - 1)]
                break
        if label is None:
            segment_index = int(np.searchsorted(arcs, source_arc, side="right") - 1)
            segment_index = max(0, min(segment_index, len(path) - 2))
            label = f"{commission['labels'][segment_index]}→{commission['labels'][segment_index + 1]}"
        source_x = int(round(float(source_point[0]) / commission["scale"]))
        source_y = int(round(float(source_point[1]) / commission["scale"]))
        row = {
            "needle_index": index,
            "command": needle.command,
            "x_mm": needle.x,
            "y_mm": needle.y,
            "grid_residual_mm": round(grid_residual(point, grid, origin), 6),
            "source_label": label,
            "source_x": source_x,
            "source_y": source_y,
            "source_arc_mm": round(source_arc, 4),
            "distance_to_source_mm": round(source_distance, 4),
            "capture_index": 1,
            "corner_label": "",
            "note": "",
        }
        station_rows.append(row)

    for index, (before, after) in enumerate(zip(commands[:-1], commands[1:]), start=1):
        if after.command != "stitch":
            continue
        a = np.array([before.x, before.y])
        b = np.array([after.x, after.y])
        _, arc_a, _ = project_to_polyline(a, path, arcs)
        _, arc_b, _ = project_to_polyline(b, path, arcs)
        metrics = edge_metrics(a, b, arc_a, arc_b, path, arcs, commission)
        source_points, _ = subpolyline(path, arcs, arc_a, arc_b)
        deviation = chord_max_deviation(a, b, source_points)
        length = float(np.linalg.norm(b - a))
        edge_rows.append({
            "needle_index": index,
            "from_x_mm": before.x,
            "from_y_mm": before.y,
            "to_x_mm": after.x,
            "to_y_mm": after.y,
            "length_mm": round(length, 6),
            "length_within_gauge": commission["min_stitch"] - GAUGE_EPS_MM <= length <= commission["max_stitch"] + GAUGE_EPS_MM,
            "max_source_deviation_mm": round(deviation, 6),
            "deviation_within_limit": deviation <= commission["max_dev"] + DEV_EPS_MM,
            "source_arc_from_mm": round(arc_a, 4),
            "source_arc_to_mm": round(arc_b, 4),
            "edge_valid": metrics is not None,
        })

    adoption = {
        "decision_code": "MAX_FEASIBLE_CORNERS_FORWARD_TIE_BREAK",
        "retained_corners": retained_labels,
        "dropped_corners": dropped,
        "corner_analysis": corner_info,
        "route_nodes": [node_sequence[pos]["label"] for pos in route],
        "needle_count": len(commands),
        "stitch_count": sum(c.command == "stitch" for c in commands),
        "maximum_edge_deviation_mm": max((row["max_source_deviation_mm"] for row in edge_rows), default=0.0),
        "decision": _decision_text(commission, retained_labels, dropped, corner_info, edge_rows),
    }

    return {
        "commands": commands,
        "station_rows": station_rows,
        "edge_rows": edge_rows,
        "adoption": adoption,
        "retained_labels": retained_labels,
        "corner_info": corner_info,
    }


def _decision_text(commission, retained, dropped, corner_info, edge_rows):
    names = ", ".join(retained) if retained else "none"
    if not dropped:
        return (f"All promised corners ({names}) have actual grid-locked needle punctures within "
                f"their {commission['corners'][0]['tol']:g} mm tolerance; the complete commission is retained.")
    kept = retained[0] if retained else None
    dropped_label = dropped[0]
    peak = max((row["max_source_deviation_mm"] for row in edge_rows), default=0.0)
    if kept:
        return (f"Corner conflict under grid {commission['grid']:g} mm and stitch gauge "
                f"[{commission['min_stitch']:g}, {commission['max_stitch']:g}] mm: the adjacent "
                f"corner leg is shorter than the minimum legal stitch, so both corner punctures "
                f"cannot be kept in one forward continuous line. Adopted file retains corner "
                f"{kept} with an exact grid puncture; corner {dropped_label} is not punctured. "
                f"The micro-leg through {dropped_label} is replaced by a grid-locked bridging "
                f"stitch whose largest synchronized source deviation is {peak:.3f} mm "
                f"(allowance {commission['max_dev']:g} mm). No promises are combined across files.")
    return ("No promised corner is retained in this grid adoption; the sequence satisfies gauge, "
            "order and deviation but misses every corner tolerance.")


# ---------------------------------------------------------------------------
# Independent delivery acceptance
# ---------------------------------------------------------------------------

def _check_row(check_id, title, ok, detail, **measured):
    row = {"check_id": check_id, "check": title,
           "status": "pass" if ok is True else ("missing_evidence" if ok is None else "fail"),
           "ok": ok}
    for key, value in measured.items():
        row[key] = value
    row["detail"] = detail
    return row


def support_audit(frame, commands, path, arcs, scale):
    """Read the ACTUAL support plane along needle sites and whole sewn spans."""
    valid = np.asarray(frame.valid, dtype=bool)
    height, width = valid.shape
    mask_attached = bool(getattr(getattr(frame, "metadata", None), "support_sha256", None))

    needle_sites = []
    needles_without = 0
    for index, needle in enumerate(commands):
        px = int(round(needle.x / scale))
        py = int(round(needle.y / scale))
        inside = 0 <= px < width and 0 <= py < height
        observed = bool(inside and valid[py, px])
        if not observed:
            needles_without += 1
        needle_sites.append({"needle_index": index, "source_x": px, "source_y": py,
                             "inside": inside, "observed": observed})

    span_rows = []
    total_samples = 0
    total_unobserved = 0
    budget = 2_000_000
    for index, before, after in segments(commands):
        if after.command != "stitch":
            continue
        distance = float(math.hypot(after.x - before.x, after.y - before.y))
        count = max(2, int(math.ceil(distance / scale)) + 1)
        budget -= count
        if budget < 0:
            raise InputError("Support inspection exceeds the two million source-sample budget.")
        xs = np.rint(np.linspace(before.x, after.x, count) / scale).astype(int)
        ys = np.rint(np.linspace(before.y, after.y, count) / scale).astype(int)
        inside = (xs >= 0) & (xs < width) & (ys >= 0) & (ys < height)
        measured = np.zeros(count, dtype=bool)
        measured[inside] = valid[ys[inside], xs[inside]]
        unobserved = int(np.count_nonzero(~measured))
        total_samples += count
        total_unobserved += unobserved
        span_rows.append({"needle_index": index, "sample_count": count,
                          "unobserved_samples": unobserved,
                          "first_unobserved_source_site": [int(xs[np.flatnonzero(~measured)[0]]),
                                                          int(ys[np.flatnonzero(~measured)[0]])]
                          if unobserved else None})

    # Support along the commissioned source route itself.
    source_samples = []
    for a, b in zip(path[:-1], path[1:]):
        distance = float(np.linalg.norm(b - a))
        count = max(2, int(math.ceil(distance / scale)) + 1)
        xs = np.rint(np.linspace(a[0], b[0], count) / scale).astype(int)
        ys = np.rint(np.linspace(a[1], b[1], count) / scale).astype(int)
        inside = (xs >= 0) & (xs < width) & (ys >= 0) & (ys < height)
        measured = np.zeros(count, dtype=bool)
        measured[inside] = valid[ys[inside], xs[inside]]
        source_samples.append(int(np.count_nonzero(~measured)))
    source_unobserved = int(sum(source_samples))

    return {
        "mask_attached": mask_attached,
        "support_mask_sha256": getattr(frame.metadata, "support_sha256", None) if mask_attached else None,
        "valid_fraction": round(float(valid.mean()), 5),
        "needle_sites": needle_sites,
        "sewn_span_support": span_rows,
        "needles_without_original_support": needles_without,
        "sewn_span_unobserved_samples": total_unobserved,
        "sewn_span_sample_count": total_samples,
        "source_path_unobserved_samples": source_unobserved,
    }


def evaluate_delivery(frame, document, commission, required_labels=None):
    """File-first acceptance of an independent needle document against the card.

    Returns ``{"summary": ..., "check_rows": ..., "corner_rows": ...,
    "edge_rows": ..., "support": ...}``.  Every hard gate is evaluated from the
    actual command bytes decoded into ``document`` and the work-order frame's
    real support plane.
    """
    commands = list(document.commands)
    path = commission["path"]
    _, arcs = arc_table(path)
    grid = commission["grid"]
    origin = commission["origin"]
    checks = []
    reasons = []

    def add(check):
        checks.append(check)
        if check["ok"] is False:
            reasons.append(f"[{check['check_id']}] {check['detail']}")

    scale = float(getattr(getattr(frame, "metadata", None), "mm_per_pixel", commission["scale"]))

    # 1. Same source grid / scale as the work order.
    same_grid = (int(document.width) == int(frame.shape[1])
                 and int(document.height) == int(frame.shape[0])
                 and abs(float(document.scale) - scale) < 1e-9)
    add(_check_row("source_grid", "Same source canvas and scale", same_grid,
                   (f"delivered {document.width}x{document.height} @ {document.scale} mm/px; "
                    f"work order {frame.shape[1]}x{frame.shape[0]} @ {scale} mm/px"),
                   delivered_width_px=document.width, delivered_height_px=document.height,
                   delivered_mm_per_pixel=document.scale, work_order_mm_per_pixel=scale))
    if not same_grid:
        reasons.append("[source_grid] The delivery must use the work order's 160x100 source grid and scale.")

    # 2. Machine grid conformance of every actual needle position.
    grid_violations = []
    for index, needle in enumerate(commands):
        residual = grid_residual((needle.x, needle.y), grid, origin)
        if residual > GRID_EPS_MM:
            grid_violations.append({"needle_index": index, "x_mm": needle.x, "y_mm": needle.y,
                                    "grid_residual_mm": round(residual, 6)})
    add(_check_row("machine_grid", f"All needle positions on the {grid:g} mm machine grid",
                   not grid_violations,
                   f"{len(grid_violations)} coordinate(s) off the grid" if grid_violations
                   else f"every command coordinate is a {grid:g} mm grid step from origin {origin.tolist()}",
                   grid_mm=grid, violation_count=len(grid_violations),
                   violations=grid_violations[:50]))

    # 3. Endpoints and the declared single-continuous-line travel structure.
    first_ok = commands and math.hypot(commands[0].x - commission["first"][0],
                                       commands[0].y - commission["first"][1]) <= ENDPOINT_EPS_MM
    last_needle = commands[-1] if commands else None
    last_ok = last_needle is not None and math.hypot(last_needle.x - commission["last"][0],
                                                      last_needle.y - commission["last"][1]) <= ENDPOINT_EPS_MM
    jumps = [i for i, c in enumerate(commands) if c.command == "jump"]
    structural = (bool(commands) and commands[0].command == "jump" and jumps == [0]
                  and all(c.command == "stitch" for c in commands[1:])
                  and all(c.thread == commission["thread"] for c in commands))
    endpoint_travel_ok = bool(first_ok and last_ok and structural)
    problems = []
    if not first_ok:
        problems.append(f"first command {commands[0].row() if commands else None} is not the commissioned first position {commission['first'].tolist()}")
    if not last_ok:
        problems.append(f"last command is not the commissioned last position {commission['last'].tolist()}")
    if commands and commands[0].command != "jump":
        problems.append("the first command must be the single raised initial positioning move")
    if jumps != [0]:
        problems.append(f"the travel promise allows exactly one initial jump; found jump indices {jumps}")
    extra_commands = [i for i, c in enumerate(commands[1:], start=1) if c.command != "stitch"]
    if extra_commands:
        problems.append(f"intermediate non-stitch commands at indices {extra_commands} (trim/colour/jump/end forbidden)")
    if any(c.thread != commission["thread"] for c in commands):
        problems.append(f"all commands must use thread {commission['thread']}")
    add(_check_row("endpoints_travel", "Fixed endpoints and one continuous sewn line",
                   endpoint_travel_ok, "; ".join(problems) if problems else
                   "starts with one jump at the first station, ends at the last station, all later commands are stitches on thread "
                   f"{commission['thread']}",
                   first_mm=[commands[0].x, commands[0].y] if commands else None,
                   last_mm=[last_needle.x, last_needle.y] if last_needle else None,
                   jump_indices=jumps))

    # 4. Needle gauge: every real sewn span length inside [min, max].
    gauge_violations = []
    lengths = []
    for index, before, after in segments(commands):
        if after.command != "stitch":
            continue
        length = math.hypot(after.x - before.x, after.y - before.y)
        lengths.append(length)
        if length < commission["min_stitch"] - GAUGE_EPS_MM or length > commission["max_stitch"] + GAUGE_EPS_MM:
            gauge_violations.append({"needle_index": index, "length_mm": round(length, 6),
                                      "too_short": length < commission["min_stitch"],
                                      "too_long": length > commission["max_stitch"]})
    add(_check_row("stitch_gauge",
                   f"Every sewn stitch within [{commission['min_stitch']:g}, {commission['max_stitch']:g}] mm",
                   not gauge_violations,
                   f"{len(gauge_violations)} illegal stitch span(s)" if gauge_violations else
                   f"all {len(lengths)} sewn spans satisfy the needle gauge",
                   minimum_stitch_mm=commission["min_stitch"], maximum_stitch_mm=commission["max_stitch"],
                   shortest_stitch_mm=round(min(lengths), 6) if lengths else None,
                   longest_stitch_mm=round(max(lengths), 6) if lengths else None,
                   violation_count=len(gauge_violations), violations=gauge_violations[:100]))

    # 5. Forward order and whole-segment synchronized deviation.
    edge_rows = []
    order_violations = []
    deviation_violations = []
    max_deviation = 0.0
    previous_arc = 0.0
    for index, before, after in segments(commands):
        if after.command != "stitch":
            continue
        a = np.array([before.x, before.y])
        b = np.array([after.x, after.y])
        _, arc_a, _ = project_to_polyline(a, path, arcs)
        _, arc_b, _ = project_to_polyline(b, path, arcs)
        if arc_a < previous_arc - ARC_EPS_MM:
            order_violations.append({"needle_index": index, "arc_from_mm": round(arc_a, 4),
                                      "arc_previous_mm": round(previous_arc, 4)})
        previous_arc = max(previous_arc, arc_a, arc_b)
        source_points, _ = subpolyline(path, arcs, arc_a, arc_b)
        deviation = chord_max_deviation(a, b, source_points)
        max_deviation = max(max_deviation, deviation)
        length = math.hypot(after.x - before.x, after.y - before.y)
        row = {"needle_index": index,
               "length_mm": round(length, 6),
               "max_source_deviation_mm": round(deviation, 6),
               "source_arc_from_mm": round(arc_a, 4),
               "source_arc_to_mm": round(arc_b, 4),
               "order_forward": arc_b >= arc_a - ARC_EPS_MM}
        edge_rows.append(row)
        if arc_b < arc_a - ARC_EPS_MM:
            order_violations.append({"needle_index": index, "arc_from_mm": round(arc_a, 4),
                                     "arc_to_mm": round(arc_b, 4)})
        if deviation > commission["max_dev"] + DEV_EPS_MM:
            deviation_violations.append({"needle_index": index,
                                         "max_deviation_mm": round(deviation, 6),
                                         "limit_mm": commission["max_dev"]})
    order_dev_ok = not order_violations and not deviation_violations
    add(_check_row("order_deviation",
                   f"Forward A→D order and ≤ {commission['max_dev']:g} mm synchronized deviation",
                   order_dev_ok,
                   ("order regressions: " + jsonish(order_violations) if order_violations else
                    ("deviation exceedances: " + jsonish(deviation_violations) if deviation_violations else
                     f"all {len(edge_rows)} sewn segments stay forward and within the deviation bound; "
                     f"largest synchronized deviation {max_deviation:.4f} mm")),
                   max_deviation_mm=round(max_deviation, 6),
                   deviation_limit_mm=commission["max_dev"],
                   order_violation_count=len(order_violations),
                   deviation_violation_count=len(deviation_violations)))

    # 6. Actual original support along stations and spans (missing mask = missing
    #    original measurement evidence, never assumed white/black pixels).
    support = support_audit(frame, commands, path, arcs, scale)
    if not support["mask_attached"]:
        support_ok = None
        support_detail = ("No independent support mask is attached to the work-order capture; "
                          "the all-valid grid comes from the decoded needle document rendering, "
                          "not from measured original support. Attach source-support.png to the "
                          "work order before accepting against the source-support promise.")
    else:
        support_ok = (support["needles_without_original_support"] == 0
                      and support["sewn_span_unobserved_samples"] == 0
                      and support["source_path_unobserved_samples"] == 0)
        support_detail = (f"support mask {support['support_mask_sha256'][:12]}… covers "
                          f"{support['valid_fraction'] * 100:.1f}% of the grid; "
                          f"{support['sewn_span_sample_count']} span samples, "
                          f"{support['sewn_span_unobserved_samples']} unobserved; "
                          f"source-route unobserved samples {support['source_path_unobserved_samples']}; "
                          f"needles without support {support['needles_without_original_support']}")
    add(_check_row("original_support", "Actual original support along the route", support_ok,
                   support_detail,
                   mask_attached=support["mask_attached"],
                   support_mask_sha256=support["support_mask_sha256"],
                   valid_fraction=support["valid_fraction"],
                   sewn_span_unobserved_samples=support["sewn_span_unobserved_samples"],
                   source_path_unobserved_samples=support["source_path_unobserved_samples"],
                   needles_without_original_support=support["needles_without_original_support"]))
    if support_ok is None:
        reasons.append("[original_support] Missing independent original measurement support for the work order.")
    elif support_ok is False:
        reasons.append("[original_support] The route crosses source pixels without measured support.")

    # 7. Corner punctures (actual command positions only; a thread passing near is
    #    not a retained corner).
    required = list(required_labels if required_labels is not None else commission.get("required_labels", []))
    corner_rows = []
    retained_labels = []
    for corner in commission["corners"]:
        cmm = corner["mm"]
        hits = []
        for index, needle in enumerate(commands):
            distance = math.hypot(needle.x - cmm[0], needle.y - cmm[1])
            if distance <= corner["tol"] + GRID_EPS_MM:
                _, corner_arc, _ = project_to_polyline(cmm, path, arcs)
                _, needle_arc, _ = project_to_polyline((needle.x, needle.y), path, arcs)
                hits.append({"index": index, "needle": needle, "distance": distance,
                             "arc_delta": abs(needle_arc - corner_arc)})
        if hits:
            best_hit = min(hits, key=lambda h: h["distance"])
            retained = True
            retained_labels.append(corner["label"])
            needle = best_hit["needle"]
            note = (f"actual puncture at command {best_hit['index']} within {corner['tol']:g} mm; "
                    f"anchored to corner station in forward correspondence")
            nearest_distance = best_hit["distance"]
            needle_index = best_hit["index"]
            needle_xy = [needle.x, needle.y]
        else:
            retained = False
            distances = [math.hypot(c.x - cmm[0], c.y - cmm[1]) for c in commands]
            nearest_distance = min(distances) if distances else None
            needle_index = min(range(len(commands)), key=lambda i: distances[i]) if distances else None
            # Format with round() (not fixed decimals) so report text stays stable
            # across recomputation and the stored finding reproduces byte-for-byte.
            nearest_text = str(round(nearest_distance, 4)) if nearest_distance is not None else "—"
            note = (f"no actual needle puncture within {corner['tol']:g} mm; nearest command is "
                    f"{nearest_text} mm away (a thread passing the corner does not certify it)")
            needle_xy = [commands[needle_index].x, commands[needle_index].y] if needle_index is not None else None
        source_xy = corner.get("source_xy")
        if source_xy is None:
            source_xy = [int(round(cmm[0] / scale)), int(round(cmm[1] / scale))]
        row = {
            "label": corner["label"],
            "source_x": int(source_xy[0]),
            "source_y": int(source_xy[1]),
            "source_mm_x": round(float(cmm[0]), 4),
            "source_mm_y": round(float(cmm[1]), 4),
            "needle_tolerance_mm": corner["tol"],
            "retained": retained,
            "required_by_adoption": corner["label"] in required,
            "needle_index": needle_index,
            "needle_x_mm": needle_xy[0] if needle_xy else None,
            "needle_y_mm": needle_xy[1] if needle_xy else None,
            "distance_mm": round(float(nearest_distance), 6) if nearest_distance is not None else None,
            "note": note,
        }
        corner_rows.append(row)

    missing_required = [label for label in required if label not in retained_labels]
    corners_ok = not missing_required
    add(_check_row("adopted_corners",
                   f"Adopted corner promises retained: {', '.join(required) if required else '(none pinned)'}",
                   corners_ok,
                   ("required corner(s) not punctured: " + ", ".join(missing_required)) if missing_required
                   else (f"retained in this file: {', '.join(retained_labels) or 'none'}; "
                          "non-adopted card corners are reported separately and may be bridged within the deviation allowance"),
                   required_labels=required, retained_labels=retained_labels,
                   missing_required_labels=missing_required))
    if missing_required:
        reasons.append(f"[adopted_corners] Missing the adopted corner puncture(s): {', '.join(missing_required)}.")

    hard_failures = [row for row in checks if row["ok"] is False]
    missing_evidence = [row for row in checks if row["ok"] is None]
    # Every gate must explicitly pass; a missing-evidence gate (e.g. no attached
    # independent support mask) withholds acceptance just like a failed gate.
    accepted = not hard_failures and not missing_evidence
    summary = {
        "evaluated": True,
        "accepted": accepted,
        "required_corner_labels": required,
        "retained_corner_labels": retained_labels,
        "card_corner_labels": [c["label"] for c in commission["corners"]],
        "grid_mm": grid,
        "stitch_gauge_mm": [commission["min_stitch"], commission["max_stitch"]],
        "shortest_stitch_mm": round(min(lengths), 6) if lengths else None,
        "longest_stitch_mm": round(max(lengths), 6) if lengths else None,
        "maximum_deviation_mm": round(max_deviation, 6),
        "deviation_limit_mm": commission["max_dev"],
        "grid_violation_count": len(grid_violations),
        "gauge_violation_count": len(gauge_violations),
        "order_violation_count": len(order_violations),
        "deviation_violation_count": len(deviation_violations),
        "missing_required_corner_labels": missing_required,
        "support_mask_attached": support["mask_attached"],
        "support_unobserved_samples": support["sewn_span_unobserved_samples"] + support["source_path_unobserved_samples"],
        "checks_passed": sum(1 for row in checks if row["ok"] is True),
        "checks_failed": [row["check_id"] for row in checks if row["ok"] is False],
        "checks_missing_evidence": [row["check_id"] for row in checks if row["ok"] is None],
        "reasons": reasons,
        "policy": ("Semantic acceptance against the work-card commission and the selected adoption's "
                  "corner set. Different needle counts or intermediate positions are allowed; a file "
                  "that violates grid, gauge, order, deviation, support or required corners is rejected "
                  "even if its drawn line looks identical."),
    }
    return {"summary": summary, "check_rows": checks, "corner_rows": corner_rows,
            "edge_rows": edge_rows, "support": {k: v for k, v in support.items()
                                                if k not in ("needle_sites", "sewn_span_support")}}


def jsonish(value):
    import json
    return json.dumps(value, ensure_ascii=False, default=str)
