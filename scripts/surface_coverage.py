"""Measure registered-photo contribution on a triangular surface, independent of atlas packing density."""
import argparse
import json
from pathlib import Path
import numpy as np
from PIL import Image


def main():
    ap=argparse.ArgumentParser()
    for name in ('mesh','uv','confidence','out'):
        ap.add_argument('--'+name,type=Path,required=True)
    ap.add_argument('--uv-origin',choices=('top','bottom'),required=True)
    ap.add_argument('--subdivisions',type=int,default=4)
    args=ap.parse_args()
    if not 1<=args.subdivisions<=32:
        ap.error('Choose 1–32 subdivisions')
    with np.load(args.mesh) as m:
        v=m['v' if 'v' in m else 'V'];f=m['f' if 'f' in m else 'F']
    with np.load(args.uv) as m:
        if 'corners' in m:
            uv=m['corners']
        else:
            uf=m['uf' if 'uf' in m else 'F']
            uv=m['uv'][uf]
            if 'mapping' in m and not np.array_equal(m['mapping'][uf],f):
                ap.error('UV and mesh triangle corner order differ')
    if uv.shape!=(len(f),3,2) or not np.isfinite(uv).all() or uv.min()<-.00001 or uv.max()>1.00001:
        ap.error('Expected finite non-wrapping UV per mesh triangle corner')
    if args.uv_origin=='bottom':
        uv=uv.copy();uv[:,:,1]=1-uv[:,:,1]
    with Image.open(args.confidence) as im:
        w=np.asarray(im.convert('L'))
    h,width=w.shape
    tri=v[f].astype(np.float64)
    area=np.linalg.norm(np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]),axis=1)*.5
    total=area.sum()
    if total<=0:
        ap.error('Empty surface')
    points=[]
    n=args.subdivisions
    for y in range(n):
        for x in range(n-y):
            points.append(((x+1/3)/n,(y+1/3)/n))
            if x+y+1<n:
                points.append(((x+2/3)/n,(y+2/3)/n))
    assert len(points)==n*n
    direct=unknown=dominant=0.
    for start in range(0,len(f),30000):
        u=uv[start:start+30000]
        a=area[start:start+30000]
        for b,c in points:
            p=(1-b-c)*u[:,0]+b*u[:,1]+c*u[:,2]
            ix=np.clip((width*p[:,0]).astype(int),0,width-1)
            iy=np.clip((h*p[:,1]).astype(int),0,h-1)
            values=w[iy,ix].astype(np.float64)/255.
            direct+=np.sum(a*values)
            unknown+=np.sum(a[values<.05]);dominant+=np.sum(a[values>=.5])
    denom=len(points)*total
    report=dict(mesh=str(args.mesh),confidence=str(args.confidence),uv_origin=args.uv_origin,
        triangles=len(f),samples_per_triangle=len(points),surface_area_model_units_squared=float(total),
        mean_registered_photo_weight=float(direct/denom),
        area_with_less_than_5pct_weight=float(unknown/denom),area_with_at_least_half_weight=float(dominant/denom),
        interpretation='Area-weighted quadrature of supplied photo weights; measures source assignment, not physical accuracy.')
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf8')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':
    main()
