"""Observed thread footprints and source-pixel needle/support evidence."""
import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage
from .needle import segments
from .values import value_range, InputError


def footprint(shape, commands, scale, thread_width):
    image=Image.new('1',(shape[1],shape[0]),0)
    draw=ImageDraw.Draw(image)
    width=max(1,int(round(thread_width/scale)))
    for _,before,after in segments(commands):
        if after.command=='stitch':
            draw.line([(before.x/scale,before.y/scale),(after.x/scale,after.y/scale)],fill=1,width=width)
    return np.asarray(image,dtype=bool)


def needle_density(shape, commands, scale, radius):
    counts=np.zeros(shape,dtype=float)
    outside=0
    for needle in commands:
        if needle.command!='stitch':
            continue
        x,y=int(round(needle.x/scale)),int(round(needle.y/scale))
        if 0<=x<shape[1] and 0<=y<shape[0]:
            counts[y,x]+=1
        else:
            outside+=1
    return ndimage.gaussian_filter(counts,radius/scale,mode='constant')/(scale*scale),outside


def support_check(frame,commands,scale):
    records=[]
    for i,needle in enumerate(commands):
        if needle.command!='stitch':
            continue
        x,y=int(round(needle.x/scale)),int(round(needle.y/scale))
        inside=0<=x<frame.shape[1] and 0<=y<frame.shape[0]
        records.append({'index':i,'source_x':x,'source_y':y,'inside':inside,
                        'observed':bool(inside and frame.valid[y,x])})
    return records


def sewn_segment_support(frame,commands,scale):
    """Read acquisition support along entire sewn spans, including their interiors."""
    records=[]
    budget=2000000
    for index,before,after in segments(commands):
        if after.command!='stitch':
            continue
        distance=float(np.hypot(after.x-before.x,after.y-before.y))
        count=max(2,int(np.ceil(distance/scale))+1)
        budget-=count
        if budget<0:
            raise InputError('Sewn-span support inspection exceeds two million source samples.')
        x=np.rint(np.linspace(before.x,after.x,count)/scale).astype(int)
        y=np.rint(np.linspace(before.y,after.y,count)/scale).astype(int)
        inside=(x>=0)&(x<frame.shape[1])&(y>=0)&(y<frame.shape[0])
        measured=np.zeros(count,dtype=bool)
        measured[inside]=frame.valid[y[inside],x[inside]]
        unknown=np.flatnonzero(~measured)
        records.append({'needle_index':index,'sample_count':count,
                        'unobserved_samples':int(len(unknown)),
                        'first_unobserved_source_site':[int(x[unknown[0]]),int(y[unknown[0]])] if len(unknown) else None})
    return records


def jump_crossings(frame,commands,scale,minimum_code):
    observations=[]
    luma=frame.rgb.astype(float).mean(axis=2)
    for index,before,after in segments(commands):
        if after.command!='jump':
            continue
        distance=np.hypot(after.x-before.x,after.y-before.y)
        count=max(2,int(np.ceil(distance/scale))+1)
        if count>100000:
            raise InputError('One travel move exceeds the original-pixel sampling budget.')
        x=np.rint(np.linspace(before.x,after.x,count)/scale).astype(int)
        y=np.rint(np.linspace(before.y,after.y,count)/scale).astype(int)
        inside=(x>=0)&(x<frame.shape[1])&(y>=0)&(y<frame.shape[0])
        valid=np.zeros(count,dtype=bool)
        dark=np.zeros(count,dtype=bool)
        valid[inside]=frame.valid[y[inside],x[inside]]
        dark[inside]=luma[y[inside],x[inside]]<minimum_code
        observations.append({'needle_index':index,'distance_mm':float(distance),'source_samples':count,
                             'unknown_samples':int((~valid).sum()),'observed_dark_samples':int((dark&valid).sum())})
    return observations


def source_trace(frame,commands,scale,index):
    if not 0<=index<len(commands):
        raise InputError('The selected needle index is outside this design.')
    needle=commands[index]
    x,y=needle.x/scale,needle.y/scale
    column,row=int(round(x)),int(round(y))
    inside=0<=column<frame.shape[1] and 0<=row<frame.shape[0]
    observed=inside and frame.valid[row,column]
    return {'needle_index':index,'needle':needle.row(),'original_site':[float(x),float(y)],
            'observed':bool(observed),'rgb':frame.rgb[row,column].tolist() if observed else None,
            'source_original_sha256':frame.metadata.original_sha256}


def compare_sewn(first,second,commands,options):
    if first.shape!=second.shape:
        raise InputError('The independent sewn photograph must use the same source-pixel grid.')
    scale=first.metadata.mm_per_pixel
    width=value_range(options.get('thread_width_mm',.35),'Observed thread width',.05,3)
    expected=footprint(first.shape,commands,scale,width)
    threshold=value_range(options.get('sewn_dark_max',130),'Dark stitched-thread code',0,254)
    actual=second.rgb.astype(float).mean(axis=2)<threshold
    valid=second.valid
    mismatch=(actual!=expected)&valid
    union=(actual|expected)&valid
    intersection=actual&expected&valid
    report={'measured_pixels':int(valid.sum()),'unknown_pixels':int((~valid).sum()),
            'different_pixels':int(mismatch.sum()),'thread_footprint_iou':float(intersection.sum()/union.sum()) if union.any() else None,
            'scope':'Same-grid dark thread occupancy with explicitly declared width. This does not infer hidden underlay, stitch order, thread loops or tension.'}
    return report,{'main':mismatch.astype(float),'support':valid,'selection':expected,'uncertain':mismatch}
