"""Clearly marked procedural source art and independent needle-file examples."""
from datetime import datetime, timezone
from io import BytesIO
import numpy as np
from PIL import Image, ImageDraw
from .frame import from_upload
from .needle_doc import from_design, rendered
from .stitching import tatami, DEFAULT_POLYGON

TRAINING_SOURCE='Synthetic embroidery source, declared 0.1 mm source-pixel scale'
TRAINING_LABEL='S-01 · Synthetic embroidery sampler'


def encoded(image):
    buffer=BytesIO()
    image.save(buffer,format='PNG')
    return buffer.getvalue()


def original_photo():
    image=Image.new('RGB',(400,320),(246,242,232))
    draw=ImageDraw.Draw(image)
    draw.text((12,12),'SYNTHETIC NEEDLE SAMPLER   0.1 mm / pixel',fill=(25,30,35))
    draw.polygon([tuple(p) for p in DEFAULT_POLYGON],fill=(140,165,210),outline=(30,50,100))
    draw.line([(270,70),(265,130),(280,205)],fill=(25,40,110),width=2)
    draw.line([(300,70),(320,130),(315,205)],fill=(25,40,110),width=2)
    draw.line([(45,245),(100,230),(165,250),(235,230)],fill=(125,35,50),width=2)
    for x in range(50,351,50):
        draw.line((x,285,x,293),fill=(30,35,40),width=1)
    draw.line((50,289,350,289),fill=(30,35,40),width=1)
    draw.text((50,298),'30 mm photographed ruler',fill=(25,30,35))
    return image


def survey_frames():
    image=original_photo()
    mask=Image.new('L',image.size,255)
    shared={'captured_at':datetime(2026,12,3,tzinfo=timezone.utc).isoformat(),
            'instrument':'Procedural embroidery teaching camera','orientation':'upright','light_mode':'reflected',
            'mm_per_pixel':.1,'specimen_part':'front','notes':'Explicitly synthetic source and needle evidence.'}
    source=from_upload(encoded(image),shared|{'name':'S-01 · Original synthetic design','specimen_kind':'design'},
                       encoded(mask),source_name='SYNTHETIC-S01-design.png',support_name='SYNTHETIC-S01-support.png',synthetic=True)
    commands=tatami(source,{})
    doc=from_design(source,commands)
    returned=from_upload(doc.encoded(),shared|{'name':'S-01 · Independent original needle file','specimen_kind':'needle_file'},
                         source_name='SYNTHETIC-S01-return.stjson',synthetic=True)
    sewn=Image.fromarray(rendered(doc))
    stitched=from_upload(encoded(sewn),shared|{'name':'S-01 · Independent synthetic sewn footprint','specimen_kind':'sewn'},
                         encoded(mask),source_name='SYNTHETIC-S01-sewn.png',support_name='SYNTHETIC-S01-sewn-support.png',synthetic=True)
    missing=mask.copy()
    ImageDraw.Draw(missing).rectangle((130,70,155,105),fill=0)
    incomplete=from_upload(encoded(image),shared|{'name':'S-01 · Design with real missing camera support','specimen_kind':'design'},
                           encoded(missing),source_name='SYNTHETIC-S01-incomplete.png',support_name='SYNTHETIC-S01-incomplete-mask.png',synthetic=True)
    return [source,returned,stitched,incomplete]
