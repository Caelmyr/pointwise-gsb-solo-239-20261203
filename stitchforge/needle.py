"""Millimetre needle records and source-preserving geometric stitch sampling."""
from dataclasses import dataclass
import math
import numpy as np
from .values import InputError, value_range, sequence, mapping

MAX_COMMANDS = 80000
COMMANDS = {'stitch', 'jump', 'trim', 'colour', 'end'}


@dataclass(frozen=True)
class Needle:
    x: float
    y: float
    command: str = 'stitch'
    thread: int = 0

    def row(self):
        return {'x_mm': self.x, 'y_mm': self.y, 'command': self.command, 'thread': self.thread}


def point(value, label='Needle point'):
    pair = sequence(value, label, 2, 2)
    return np.array([value_range(v, label, -10000, 10000) for v in pair], dtype=float)


def read_path(raw, minimum=2):
    values = sequence(raw, 'Source path vertices', minimum, 10000)
    return np.asarray([point(p) for p in values])


def path_lengths(points):
    lengths = np.linalg.norm(np.diff(points, axis=0), axis=1)
    return lengths, np.r_[0., np.cumsum(lengths)]


def sample_path(points, step):
    lengths, station = path_lengths(points)
    if station[-1] <= 1e-12:
        raise InputError('A stitch path must have nonzero physical length.')
    count = max(1, int(math.ceil(station[-1] / step)))
    if count > MAX_COMMANDS:
        raise InputError('The path exceeds the needle-command budget.')
    target = np.linspace(0, station[-1], count + 1)
    result = np.empty((len(target), 2))
    for column in range(2):
        result[:, column] = np.interp(target, station, points[:, column])
    return result


def command_path(points, thread=0):
    if len(points) < 2:
        return []
    first = points[0]
    return [Needle(float(first[0]), float(first[1]), 'jump', thread)] + [
        Needle(float(p[0]), float(p[1]), 'stitch', thread) for p in points[1:]
    ]


def read_commands(raw):
    values = sequence(raw, 'Needle commands', 1, MAX_COMMANDS)
    commands = []
    for item in values:
        row = mapping(item, 'Needle command')
        command = row.get('command', 'stitch')
        if command not in COMMANDS:
            raise InputError('Unknown stitch command.')
        thread = row.get('thread', 0)
        if type(thread) is not int or not 0 <= thread <= 31:
            raise InputError('Thread index must be an integer from zero through 31.')
        commands.append(Needle(value_range(row.get('x_mm'), 'Needle x', -10000, 10000),
                               value_range(row.get('y_mm'), 'Needle y', -10000, 10000), command, thread))
    return commands


def segments(commands):
    previous = None
    for index, needle in enumerate(commands):
        if previous is not None and needle.command in ('jump', 'stitch'):
            yield index, previous, needle
        previous = needle


def bounds(commands):
    coordinates = np.asarray([[c.x, c.y] for c in commands])
    lo = coordinates.min(axis=0)
    hi = coordinates.max(axis=0)
    return {'left_mm': float(lo[0]), 'top_mm': float(lo[1]), 'right_mm': float(hi[0]),
            'bottom_mm': float(hi[1]), 'width_mm': float(hi[0]-lo[0]), 'height_mm': float(hi[1]-lo[1])}


def command_statistics(commands):
    lengths = {'stitch': [], 'jump': []}
    for _, previous, current in segments(commands):
        lengths[current.command].append(math.hypot(current.x-previous.x, current.y-previous.y))
    return {'commands': len(commands), 'stitches': sum(c.command == 'stitch' for c in commands),
            'jumps': sum(c.command == 'jump' for c in commands),
            'trims': sum(c.command == 'trim' for c in commands),
            'thread_blocks': 1 + sum(a.thread != b.thread for a, b in zip(commands, commands[1:])),
            'thread_length_mm': float(sum(lengths['stitch'])), 'jump_length_mm': float(sum(lengths['jump'])),
            'longest_stitch_mm': max(lengths['stitch'], default=0.),
            'shortest_stitch_mm': min(lengths['stitch'], default=0.), 'bounds': bounds(commands)}


def transform(commands, options):
    angle = math.radians(value_range(options.get('hoop_degrees', 0), 'Hoop rotation', -360, 360))
    shift = point(options.get('hoop_shift_mm', [0, 0]), 'Hoop shift')
    matrix = np.array([[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]])
    result = []
    for command in commands:
        p = matrix @ np.array([command.x, command.y]) + shift
        result.append(Needle(float(p[0]), float(p[1]), command.command, command.thread))
    return result


def subdivide(commands, maximum):
    result = [commands[0]]
    for previous, current in zip(commands, commands[1:]):
        if current.command != 'stitch':
            result.append(current)
            continue
        length = math.hypot(current.x-previous.x, current.y-previous.y)
        count = max(1, int(math.ceil(length/maximum)))
        for i in range(1, count+1):
            fraction = i/count
            result.append(Needle(previous.x+(current.x-previous.x)*fraction,
                                 previous.y+(current.y-previous.y)*fraction, 'stitch', current.thread))
    if len(result) > MAX_COMMANDS:
        raise InputError('Subdividing long stitches exceeds the command budget.')
    return result


def tie_stitches(commands, distance):
    first = commands[0]
    second = next((c for c in commands[1:] if c.command == 'stitch' and (c.x != first.x or c.y != first.y)), None)
    if second is None:
        return commands
    direction = np.array([second.x-first.x, second.y-first.y])
    direction /= np.linalg.norm(direction)
    lock = Needle(first.x+float(direction[0])*distance, first.y+float(direction[1])*distance, 'stitch', first.thread)
    return [first, lock, Needle(first.x, first.y, 'stitch', first.thread), lock] + commands[1:]
