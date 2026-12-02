"""Declared multicolour sewing blocks and their physical overlap evidence."""
from dataclasses import replace
import numpy as np
from . import stitching, needle, needle_doc, stitch_coverage
from .values import InputError, mapping, sequence, value_range

DEFAULT_BLOCKS = [
    {'kind':'tatami','thread':0,'polygon':stitching.DEFAULT_POLYGON},
    {'kind':'running','thread':1,'path':stitching.DEFAULT_PATH},
    {'kind':'satin','thread':2,'left_rail':stitching.DEFAULT_LEFT,'right_rail':stitching.DEFAULT_RIGHT},
]


def read_blocks(options):
    raw=sequence(options.get('blocks',DEFAULT_BLOCKS),'Ordered sewing blocks',1,32)
    blocks=[]
    for index,item in enumerate(raw):
        row=mapping(item,'Sewing block')
        kind=row.get('kind')
        if kind not in ('running','satin','tatami','underlay'):
            raise InputError('Each block needs a declared running, satin, tatami or convex-underlay kind.')
        thread=row.get('thread',index)
        if type(thread) is not int or not 0<=thread<=31:
            raise InputError('Each sewing block needs a valid thread index.')
        blocks.append(row|{'kind':kind,'thread':thread})
    return blocks


def block_commands(frame,options):
    blocks=read_blocks(options)
    result=[]
    for index,block in enumerate(blocks):
        local=dict(options)
        local.update(block)
        local['stitch_kind']=block['kind']
        values=stitching.design(frame,local)
        if result:
            last=result[-1]
            result.append(needle.Needle(last.x,last.y,'trim',last.thread))
            result.append(needle.Needle(last.x,last.y,'colour',block['thread']))
        result.extend(replace(command,thread=block['thread']) for command in values)
    if len(result)>needle.MAX_COMMANDS:
        raise InputError('The multicolour plan exceeds the combined command budget.')
    return result


def coloured_plan(frame,options):
    values=block_commands(frame,options)
    scale=stitching.source_scale(frame,options)
    doc=needle_doc.Document(frame.shape[1],frame.shape[0],scale,values,frame.metadata.synthetic,frame.metadata.original_sha256)
    width=value_range(options.get('thread_width_mm',.35),'Declared thread width',.05,3)
    footprints=[]
    details=[]
    for index,block in enumerate(read_blocks(options)):
        local=dict(options,**block)
        local['stitch_kind']=block['kind']
        commands=stitching.design(frame,local)
        covered=stitch_coverage.footprint(frame.shape,commands,scale,width)
        overlap=np.zeros(frame.shape,dtype=bool)
        if footprints:
            overlap=covered & np.logical_or.reduce(footprints)
        details.append({'block':index,'kind':block['kind'],'thread':block['thread'],
                        'covered_source_pixels':int(covered.sum()),
                        'pixels_over_prior_thread':int(overlap.sum()),
                        'needle_commands':len(commands)})
        footprints.append(covered)
    union=np.logical_or.reduce(footprints)
    report={'title':'Declared colour-block sewing order','statistics':needle.command_statistics(values),
            'blocks':details,'commands':[c.row() for c in values],
            'scope':'Exact declared block order with explicit colour changes and trims. No order optimization or material pull prediction.'}
    rgb=needle_doc.rendered(doc,width)
    arrays={'main':union.astype(float),'support':frame.valid,'selection':union,
            'needle_red':rgb[...,0].astype(np.int32),'needle_green':rgb[...,1].astype(np.int32),'needle_blue':rgb[...,2].astype(np.int32)}
    return report,arrays


def palette_read(frame,options):
    palette=sequence(options.get('thread_rgb',needle_doc.PALETTE),'Thread RGB reference swatches',1,32)
    colours=[]
    for raw in palette:
        triple=sequence(raw,'Thread swatch RGB',3,3)
        colours.append([value_range(v,'Thread swatch code',0,255) for v in triple])
    colours=np.asarray(colours,dtype=float)
    region=stitching.polygon_mask(frame,options)
    distances=np.linalg.norm(frame.rgb.astype(float)[...,None,:]-colours,axis=-1)
    choice=np.argmin(distances,axis=-1)
    nearest=np.take_along_axis(distances,choice[...,None],axis=-1)[...,0]
    limit=value_range(options.get('maximum_rgb_distance',100),'Maximum source-to-thread RGB distance',0,442)
    valid=frame.valid&region
    accepted=valid&(nearest<=limit)
    counts=[]
    for index,colour in enumerate(colours):
        sites=accepted&(choice==index)
        counts.append({'thread':index,'rgb':colour.tolist(),'observed_pixels':int(sites.sum()),
                       'mean_rgb_distance':float(nearest[sites].mean()) if sites.any() else None})
    report={'title':'Observed source-to-thread palette reading','statistics':{
        'observed_region_pixels':int(valid.sum()),'accepted_pixels':int(accepted.sum()),
        'outside_palette_pixels':int((valid&~accepted).sum())},'threads':counts,
        'scope':'Direct original RGB distances to supplied thread swatches, without colourimetric textile prediction.'}
    return report,{'main':choice.astype(float),'support':valid,'selection':accepted,'uncertain':valid&~accepted}
