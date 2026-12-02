"""Basic running, paired-rail satin and observed-region tatami construction."""
import math
import numpy as np
from scipy import ndimage
from PIL import Image, ImageDraw
from .needle import command_path, read_path, sample_path, path_lengths
from .values import InputError, value_range, sequence

DEFAULT_POLYGON = [[70,70],[220,70],[220,210],[170,210],[170,135],[120,135],[120,210],[70,210]]
DEFAULT_PATH = [[45,245],[100,230],[165,250],[235,230]]
DEFAULT_LEFT = [[270,70],[265,130],[280,205]]
DEFAULT_RIGHT = [[300,70],[320,130],[315,205]]


def source_scale(frame, options):
    return value_range(options.get('mm_per_pixel', frame.metadata.mm_per_pixel), 'Original scale in mm/px', .001, 10)


def polygon_points(frame, options):
    from .needle_geometry import signed_area
    points = read_path(options.get('polygon', DEFAULT_POLYGON), minimum=3)
    if abs(signed_area(points))<1e-9:
        raise InputError('The source stitch region must have nonzero area.')
    if np.any(points[:, 0] < 0) or np.any(points[:, 0] >= frame.shape[1]) or np.any(points[:, 1] < 0) or np.any(points[:, 1] >= frame.shape[0]):
        raise InputError('Region vertices must lie inside the original image.')
    return points


def polygon_mask(frame, options):
    points = polygon_points(frame, options)
    picture = Image.new('1', (frame.shape[1], frame.shape[0]), 0)
    draw = ImageDraw.Draw(picture)
    draw.polygon([tuple(p) for p in points], fill=1)
    holes = sequence(options.get('holes', []), 'Explicit unstitched holes', 0, 100)
    for hole in holes:
        p = read_path(hole, minimum=3)
        draw.polygon([tuple(v) for v in p], fill=0)
    return np.array(picture, dtype=bool)


def running(frame, options):
    scale = source_scale(frame, options)
    original = read_path(options.get('path', DEFAULT_PATH))
    step = value_range(options.get('length_mm', 2), 'Running stitch length', .1, 20)
    points = sample_path(original*scale, step)
    return command_path(points)


def rail_point(points, positions):
    _, stations = path_lengths(points)
    if stations[-1] < 1e-9:
        raise InputError('A satin rail must have physical length.')
    return np.column_stack([np.interp(positions*stations[-1], stations, points[:, i]) for i in range(2)])


def satin(frame, options):
    scale = source_scale(frame, options)
    left = read_path(options.get('left_rail', DEFAULT_LEFT))*scale
    right = read_path(options.get('right_rail', DEFAULT_RIGHT))*scale
    pitch = value_range(options.get('satin_pitch_mm', .45), 'Satin advance per rail', .1, 5)
    _, a = path_lengths(left)
    _, b = path_lengths(right)
    count = max(2, int(math.ceil(max(a[-1], b[-1])/pitch))+1)
    if count > 20000:
        raise InputError('The paired rails exceed the satin command budget.')
    t = np.linspace(0, 1, count)
    a = rail_point(left, t)
    b = rail_point(right, t)
    points = np.empty((count*2, 2))
    points[0::2] = a
    points[1::2] = b
    return command_path(points)


def row_runs(row):
    changes = np.diff(np.r_[False, row, False].astype(int))
    return list(zip(np.flatnonzero(changes == 1), np.flatnonzero(changes == -1)-1))


def tatami(frame, options):
    scale = source_scale(frame, options)
    mask = polygon_mask(frame, options)
    angle = value_range(options.get('fill_angle_degrees', 0), 'Fill direction', -180, 180)
    density = value_range(options.get('row_spacing_mm', .5), 'Fill row spacing', .1, 8)
    length = value_range(options.get('length_mm', 2.5), 'Fill stitch length', .1, 20)
    rotated = ndimage.rotate(mask.astype(float), angle, order=0, reshape=True, mode='constant', cval=0) > .5
    original_center = np.array([(frame.shape[1]-1)/2, (frame.shape[0]-1)/2])
    rotated_center = np.array([(rotated.shape[1]-1)/2, (rotated.shape[0]-1)/2])
    radians = math.radians(angle)
    inverse = np.array([[math.cos(radians), -math.sin(radians)], [math.sin(radians), math.cos(radians)]])
    commands = []
    increment = max(1., density/scale)
    rows = np.arange(0, rotated.shape[0], increment)
    for row_number, yf in enumerate(rows):
        y = min(rotated.shape[0]-1, int(round(yf)))
        runs = row_runs(rotated[y])
        if row_number % 2:
            runs.reverse()
        for start, end in runs:
            if end <= start:
                continue
            endpoints = np.array([[start, y], [end, y]], dtype=float)
            if row_number % 2:
                endpoints = endpoints[::-1]
            points = (endpoints-rotated_center) @ inverse.T + original_center
            points = sample_path(points*scale, length)
            commands.extend(command_path(points))
    if not commands:
        raise InputError('The observed region has no fillable scanline at this spacing.')
    if len(commands) > 80000:
        raise InputError('The fill exceeds 80,000 needle commands.')
    return commands


def edge_underlay(frame, options):
    from .needle_geometry import inset_convex
    scale = source_scale(frame, options)
    inset = value_range(options.get('underlay_inset_mm', .6), 'Edge-underlay inset', 0, 10)
    if options.get('holes'):
        raise InputError('Normal convex edge underlay does not join contours around holes.')
    points = inset_convex(polygon_points(frame, options)*scale,inset)
    points = np.vstack([points,points[0]])
    return command_path(sample_path(points,value_range(options.get('length_mm',2),'Underlay length',.2,10)))


def design(frame, options):
    kind = options.get('stitch_kind', 'tatami')
    handlers = {'running': running, 'satin': satin, 'tatami': tatami, 'underlay': edge_underlay}
    if kind not in handlers:
        raise InputError('Choose running, satin, tatami or underlay stitches.')
    return handlers[kind](frame, options)
