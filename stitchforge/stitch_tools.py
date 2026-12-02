"""Ordinary public needle operations and their source-pixel result planes."""
from hashlib import sha256
import numpy as np
from scipy import ndimage
from . import needle,needle_doc,stitching,stitch_coverage
from .values import InputError,value_range


def commands(frame,options):
    if needle_doc.is_document(frame.original):
        return needle_doc.decode(frame.original).commands
    if options.get('stitch_kind')=='blocks':
        from .stitch_layers import block_commands
        return block_commands(frame,options)
    return stitching.design(frame,options)


def document(frame,options):
    scale=stitching.source_scale(frame,options)
    values=commands(frame,options)
    if options.get('hoop_degrees',0) or options.get('hoop_shift_mm',[0,0])!=[0,0]:
        values=needle.transform(values,options)
    return needle_doc.Document(frame.shape[1],frame.shape[0],scale,values,frame.metadata.synthetic,
                                sha256(frame.original).hexdigest() if frame.original else None)


def planes(frame,doc,width=.35):
    occupied=stitch_coverage.footprint(frame.shape,doc.commands,doc.scale,width)
    rgb=needle_doc.rendered(doc,width)
    return {'main':occupied.astype(float),'support':frame.valid,'selection':occupied,
            'needle_red':rgb[...,0].astype(np.int32),'needle_green':rgb[...,1].astype(np.int32),'needle_blue':rgb[...,2].astype(np.int32)}


def constructed(frame,options,kind):
    options=dict(options,stitch_kind=kind)
    doc=document(frame,options)
    report={'title':kind.title()+' needle design','stitch_kind':kind,
            'statistics':needle.command_statistics(doc.commands),'commands':[c.row() for c in doc.commands],
            'source_mm_per_pixel':doc.scale,'source_original_sha256':doc.source_sha,
            'scope':'Declared geometry and needle positions. Thread tension, cloth pull and hidden underlay are not inferred.'}
    return report,planes(frame,doc)


def running(frame,options):
    return constructed(frame,options,'running')


def satin(frame,options):
    return constructed(frame,options,'satin')


def tatami(frame,options):
    return constructed(frame,options,'tatami')


def underlay(frame,options):
    return constructed(frame,options,'underlay')


def original_region(frame,options):
    region=stitching.polygon_mask(frame,options)
    scale=stitching.source_scale(frame,options)
    valid=region&frame.valid
    labels,count=ndimage.label(region)
    report={'title':'Observed stitchable source region','statistics':{
        'observed_area_mm2':float(valid.sum()*scale*scale),'unobserved_area_mm2':float((region&~frame.valid).sum()*scale*scale),
        'connected_parts':count},'source_polygon':stitching.polygon_points(frame,options).tolist(),
        'source_mm_per_pixel':scale,'scope':'Explicit original region and supplied holes; missing pixels remain unobserved.'}
    return report,{'main':region.astype(float),'support':frame.valid,'selection':region,'uncertain':region&~frame.valid}


def geometry(frame,options):
    doc=document(frame,options)
    maximum=value_range(options.get('maximum_stitch_mm',7),'Maximum sewn stitch length',.1,30)
    minimum=value_range(options.get('minimum_stitch_mm',.15),'Minimum sewn stitch length',.01,10)
    if minimum>maximum:
        raise InputError('Minimum stitch length exceeds the maximum.')
    violations=[]
    for i,a,b in needle.segments(doc.commands):
        if b.command!='stitch':
            continue
        length=float(np.hypot(b.x-a.x,b.y-a.y))
        if length<minimum or length>maximum:
            violations.append({'needle_index':i,'length_mm':length,'too_long':length>maximum})
    support=stitch_coverage.support_check(frame,doc.commands,doc.scale)
    span_support=stitch_coverage.sewn_segment_support(frame,doc.commands,doc.scale)
    report={'title':'Needle length and original support','statistics':{
        **needle.command_statistics(doc.commands),'length_violations':len(violations),
        'needles_without_original_support':sum(not row['observed'] for row in support),
        'sewn_spans_crossing_unobserved_source':sum(row['unobserved_samples']>0 for row in span_support)},
        'violations':violations[:300],'needle_support':support[:1000],
        'sewn_span_support':span_support[:1000]}
    return report,planes(frame,doc)


def hoop(frame,options):
    doc=document(frame,options)
    width=value_range(options.get('hoop_width_mm',100),'Hoop width',1,1000)
    height=value_range(options.get('hoop_height_mm',100),'Hoop height',1,1000)
    outside=[i for i,c in enumerate(doc.commands) if not 0<=c.x<=width or not 0<=c.y<=height]
    report={'title':'Physical hoop placement','statistics':{'commands':len(doc.commands),'out_of_hoop':len(outside),
              'width_mm':width,'height_mm':height},'outside_indices':outside[:500],
            'bounds':needle.bounds(doc.commands),'placement':{'degrees':options.get('hoop_degrees',0),'shift_mm':options.get('hoop_shift_mm',[0,0])}}
    return report,planes(frame,doc)


def coverage(frame,options):
    doc=document(frame,options)
    width=value_range(options.get('thread_width_mm',.35),'Visible thread width',.05,3)
    target=stitching.polygon_mask(frame,options)
    covered=stitch_coverage.footprint(frame.shape,doc.commands,doc.scale,width)
    shared=frame.valid
    misses=target&~covered&shared
    spill=covered&~target&shared
    density,outside=stitch_coverage.needle_density(frame.shape,doc.commands,doc.scale,.6)
    report={'title':'Declared thread footprint and source coverage','statistics':{
        'observed_target_pixels':int((target&shared).sum()),'covered_target_pixels':int((target&covered&shared).sum()),
        'missed_target_pixels':int(misses.sum()),'spill_pixels':int(spill.sum()),
        'outside_needles':outside,'maximum_blurred_needles_per_mm2':float(density.max())},
        'thread_width_mm':width,'scope':'Raster footprint under a declared thread width, not a sewn-textile deformation model.'}
    return report,{'main':density,'support':shared,'selection':covered,'gaps':misses,'uncertain':spill}


def travel(frame,options):
    doc=document(frame,options)
    records=stitch_coverage.jump_crossings(frame,doc.commands,doc.scale,
        value_range(options.get('backing_dark_max',150),'Source dark trace maximum',0,254))
    return {'title':'Raised-needle travel ledger','statistics':{'travel_moves':len(records),
             'travel_length_mm':float(sum(row['distance_mm'] for row in records)),
             'moves_with_unknown_source':sum(row['unknown_samples']>0 for row in records)},
            'travel':records,'scope':'Raised-needle moves and observed photographic crossings. It does not infer snagging from image tone.'},planes(frame,doc)


def trace(frame,options):
    doc=document(frame,options)
    raw=options.get('needle_index',10)
    if type(raw) is not int:
        raise InputError('Needle index must be an integer.')
    report=stitch_coverage.source_trace(frame,doc.commands,doc.scale,raw)
    return {'title':'Needle to original-pixel trace',**report},planes(frame,doc)


def quantize(frame,options):
    from .needle_geometry import geometric_distance
    doc=document(frame,options)
    grid=value_range(options.get('machine_grid_mm',.1),'Machine coordinate grid',.001,1)
    result=needle_doc.quantized(doc,grid)
    distances=[float(np.hypot(round(c.x/grid)*grid-c.x,round(c.y/grid)*grid-c.y)) for c in doc.commands]
    original_points=np.asarray([[c.x,c.y] for c in doc.commands if c.command=='stitch'])
    sewn_edges=[(np.array([a.x,a.y]),np.array([b.x,b.y])) for _,a,b in needle.segments(result.commands) if b.command=='stitch']
    deviations=geometric_distance(original_points,sewn_edges)
    return {'title':'Declared machine-grid rounding','statistics':{
        'original_commands':len(doc.commands),'retained_commands':len(result.commands),
        'maximum_coordinate_shift_mm':max(distances,default=0.),
        'maximum_original_needle_to_rounded_sewn_path_mm':float(deviations.max()) if deviations is not None else None},'grid_mm':grid,
        'commands':[c.row() for c in result.commands],
        'scope':'Direct grid rounding and zero-length stitch removal; no optimized machine-format export.'},planes(frame,result)


def replay(frame,options):
    doc=document(frame,options)
    fraction=value_range(options.get('replay_fraction',.5),'Sewn fraction',0,1)
    count=max(1,int(np.ceil(len(doc.commands)*fraction)))
    part=needle_doc.Document(doc.width,doc.height,doc.scale,doc.commands[:count],doc.synthetic,doc.source_sha)
    return {'title':'Ordered needle replay','statistics':{'shown_commands':count,'total_commands':len(doc.commands)},
            'last_needle':part.commands[-1].row(),'commands':[c.row() for c in part.commands]},planes(frame,part)


def returned(first,second,options):
    expected=document(first,options)
    if not needle_doc.is_document(second.original):
        raise InputError('Attach a returned .stjson needle document as the second original.')
    actual=needle_doc.decode(second.original)
    report=needle_doc.compare_documents(expected,actual,value_range(options.get('needle_tolerance_mm',.05),'Needle tolerance',0,2))
    return {'title':'Independent needle-file comparison',**report},planes(first,expected)


def sewn(first,second,options):
    doc=document(first,options)
    report,arrays=stitch_coverage.compare_sewn(first,second,doc.commands,options)
    return {'title':'Independent sewn footprint comparison',**report},arrays


def condition(frame,options):
    doc=document(frame,options)
    maximum=value_range(options.get('maximum_stitch_mm',4),'Maximum subdivided stitch length',.2,20)
    values=needle.subdivide(doc.commands,maximum)
    lock=value_range(options.get('tie_length_mm',.7),'Explicit initial tie-in length',0,3)
    if lock>0:
        values=needle.tie_stitches(values,lock)
    result=needle_doc.Document(doc.width,doc.height,doc.scale,values,doc.synthetic,doc.source_sha)
    return {'title':'Explicit stitch subdivision and initial tie-in','statistics':needle.command_statistics(values),
            'original_commands':len(doc.commands),'commands':[c.row() for c in values],
            'scope':'Declared subdivision and initial locking traversals. Fabric-specific secure ties are not inferred.'},planes(frame,result)
