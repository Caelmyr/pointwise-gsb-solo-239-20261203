"""Source-plane polygon clipping and explicitly convex edge-underlay geometry."""
import numpy as np
from .values import InputError


def signed_area(points):
    return float(np.sum(points[:,0]*np.roll(points[:,1],-1)-points[:,1]*np.roll(points[:,0],-1))/2)


def convex_polygon(points):
    if abs(signed_area(points))<1e-9:
        raise InputError('The underlay polygon has zero physical area.')
    cross=[]
    for a,b,c in zip(points,np.roll(points,-1,axis=0),np.roll(points,-2,axis=0)):
        u,v=b-a,c-b
        cross.append(u[0]*v[1]-u[1]*v[0])
    values=np.asarray(cross)
    if np.any(values>1e-9) and np.any(values< -1e-9):
        raise InputError('Normal edge underlay requires one convex contour. Use separate convex parts for concave work.')
    return points if signed_area(points)>0 else points[::-1]


def clip_halfplane(points,normal,bound):
    result=[]
    for a,b in zip(points,np.roll(points,-1,axis=0)):
        da,db=float(np.dot(normal,a)-bound),float(np.dot(normal,b)-bound)
        ina,inb=da>=-1e-9,db>=-1e-9
        if ina:
            result.append(a)
        if ina!=inb:
            fraction=da/(da-db)
            result.append(a+fraction*(b-a))
    return np.asarray(result).reshape((-1,2))


def inset_convex(points,inset):
    original=convex_polygon(points)
    result=original.copy()
    for a,b in zip(original,np.roll(original,-1,axis=0)):
        delta=b-a
        length=float(np.linalg.norm(delta))
        if length<1e-9:
            raise InputError('Consecutive contour vertices must be distinct.')
        normal=np.array([-delta[1],delta[0]])/length
        result=clip_halfplane(result,normal,float(np.dot(normal,a))+inset)
        if len(result)<3:
            raise InputError('The edge-underlay inset removes this entire convex contour.')
    return result


def line_distance(points,a,b):
    delta=b-a
    squared=float(np.dot(delta,delta))
    if squared==0:
        return np.linalg.norm(points-a,axis=1)
    t=np.clip(((points-a)@delta)/squared,0,1)
    return np.linalg.norm(points-(a+t[:,None]*delta),axis=1)


def geometric_distance(first,second):
    if not len(first) or not len(second):
        return None
    result=np.full(len(first),np.inf)
    for a,b in second:
        result=np.minimum(result,line_distance(first,a,b))
    return result
