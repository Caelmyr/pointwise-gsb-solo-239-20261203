"""A documented, machine-neutral needle document with real millimetre commands."""
from dataclasses import dataclass
from hashlib import sha256
import json
from xml.sax.saxutils import escape
import numpy as np
from PIL import Image, ImageDraw
from .needle import Needle, read_commands, segments, command_statistics
from .values import InputError, value_range

SCHEMA = 'stitchforge-needle-v1'
MAX_BYTES = 18*1024*1024
PALETTE = [(26,66,150),(170,42,63),(35,125,70),(214,151,28),(105,50,151)]


@dataclass(frozen=True)
class Document:
    width: int
    height: int
    scale: float
    commands: list
    synthetic: bool
    source_sha: str | None = None

    def payload(self):
        return {'schema': SCHEMA, 'width': self.width, 'height': self.height,
                'mm_per_pixel': self.scale, 'synthetic': self.synthetic,
                'source_sha256': self.source_sha, 'commands': [c.row() for c in self.commands],
                'semantics': 'Absolute millimetre needle positions. Jump raises the needle. Stitch sews from the preceding position. Y increases down the source photograph.'}

    def encoded(self):
        return json.dumps(self.payload(), ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')


def is_document(raw):
    return isinstance(raw, bytes) and raw.lstrip().startswith(b'{') and b'stitchforge-needle-v1' in raw[:512]


def decode(raw):
    if not isinstance(raw, bytes) or not raw or len(raw)>MAX_BYTES:
        raise InputError('Choose an original needle document within 18 MiB.')
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeError) as error:
        raise InputError('The needle document must be UTF-8 JSON.') from error
    if not isinstance(data, dict) or data.get('schema') != SCHEMA:
        raise InputError('Unsupported needle-document schema.')
    width, height = data.get('width'), data.get('height')
    if type(width) is not int or type(height) is not int or not 8<=width<=1024 or not 8<=height<=1024 or width*height>750000:
        raise InputError('The source canvas must be 8–1,024 pixels per side within 750,000 pixels.')
    scale = value_range(data.get('mm_per_pixel'), 'Needle source scale', .001, 10)
    synthetic = data.get('synthetic', False)
    if type(synthetic) is not bool:
        raise InputError('The simulated-source flag must be boolean.')
    source = data.get('source_sha256')
    if source is not None and (not isinstance(source, str) or len(source)!=64 or any(c not in '0123456789abcdef' for c in source)):
        raise InputError('The source image digest is invalid.')
    return Document(width,height,scale,read_commands(data.get('commands')),synthetic,source)


def from_design(frame, commands):
    return Document(frame.shape[1],frame.shape[0],frame.metadata.mm_per_pixel,commands,
                    frame.metadata.synthetic,sha256(frame.original).hexdigest() if frame.original else None)


def rendered(document, width_mm=.35, show_jumps=False):
    image = Image.new('RGB',(document.width,document.height),(246,242,232))
    draw = ImageDraw.Draw(image)
    width = max(1,int(round(width_mm/document.scale)))
    for _,before,after in segments(document.commands):
        if after.command=='jump' and not show_jumps:
            continue
        color = PALETTE[after.thread % len(PALETTE)] if after.command=='stitch' else (150,150,150)
        draw.line([(before.x/document.scale,before.y/document.scale),
                   (after.x/document.scale,after.y/document.scale)],fill=color,width=width)
    return np.asarray(image)


def svg(document):
    pieces=[]
    for index,before,after in segments(document.commands):
        color=PALETTE[after.thread % len(PALETTE)] if after.command=='stitch' else (140,140,140)
        dash=' stroke-dasharray=".4 .4"' if after.command=='jump' else ''
        pieces.append(f'<path data-command="{after.command}" data-needle="{index}" d="M {before.x:.6f} {before.y:.6f} L {after.x:.6f} {after.y:.6f}" stroke="rgb{color}" stroke-width=".15" fill="none"{dash}/>')
    body=''.join(pieces)
    text=f'<svg xmlns="http://www.w3.org/2000/svg" width="{document.width*document.scale}mm" height="{document.height*document.scale}mm" viewBox="0 0 {document.width*document.scale} {document.height*document.scale}"><title>{escape("StitchForge needle positions in millimetres")}</title>{body}</svg>'
    return text.encode('utf-8')


def quantized(document, grid_mm):
    commands=[]
    previous=None
    for needle in document.commands:
        item=Needle(round(needle.x/grid_mm)*grid_mm,round(needle.y/grid_mm)*grid_mm,needle.command,needle.thread)
        if previous is not None and item.command=='stitch' and item.x==previous.x and item.y==previous.y:
            continue
        commands.append(item)
        previous=item
    return Document(document.width,document.height,document.scale,commands,document.synthetic,document.source_sha)


def compare_documents(expected,returned,tolerance):
    a,b=expected.commands,returned.commands
    same_dimensions=expected.width==returned.width and expected.height==returned.height and abs(expected.scale-returned.scale)<1e-10
    differences=[]
    for i in range(max(len(a),len(b))):
        if i>=len(a) or i>=len(b):
            differences.append({'index':i,'reason':'Missing or extra original needle command'})
            continue
        x,y=a[i],b[i]
        distance=float(np.hypot(x.x-y.x,x.y-y.y))
        if x.command!=y.command or x.thread!=y.thread or distance>tolerance:
            differences.append({'index':i,'distance_mm':distance,'expected_command':x.command,
                                'returned_command':y.command,'expected_thread':x.thread,'returned_thread':y.thread})
    return {'same_source_grid':same_dimensions,'different_commands':len(differences),
            'examples':differences[:100],'matches':same_dimensions and not differences,
            'expected':command_statistics(a),'returned':command_statistics(b),
            'scope':'Direct needle-position, command, thread and source-grid comparison. It does not certify physical thread tension or sewn density.'}
