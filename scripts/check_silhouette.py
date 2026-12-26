"""Evaluate an object mesh against visible wood in an independent calibrated photograph."""
import argparse
import json
from pathlib import Path
import cv2
import numpy as np
from PIL import Image


def read_mask(path):
    return np.array(Image.open(path).convert('L')) > 127


def render_mask(vertices, faces, K, R, t, shape):
    camera=vertices@R.T+t
    height,width=shape
    near=1e-7
    mask=np.zeros(shape,np.uint8)

    def project(points):
        coords=points@K.T
        return coords[:,:2]/coords[:,2,None]

    visible=camera[:,2] > near
    uv=np.zeros((len(camera),2))
    uv[visible]=project(camera[visible])
    tri=uv[faces];lo,hi=tri.min(1),tri.max(1)
    front=visible[faces]
    selected=front.all(1)&(hi[:,0]>=0)&(hi[:,1]>=0)&(lo[:,0]<width)&(lo[:,1]<height)
    def draw(poly):
        # OpenCV clips to the viewport. Guard its fixed-point integer range.
        cv2.fillConvexPoly(mask,np.rint(np.clip(poly,-1e6,1e6)*16).astype('int32'),255,shift=4)
    for poly in tri[selected]:
        draw(poly)
    for face in faces[front.any(1)&~front.all(1)]:
        polygon=camera[face]
        clipped=[]
        for a,b in zip(polygon,np.roll(polygon,-1,axis=0)):
            if a[2]>near:
                clipped.append(a)
            if (b[2]>near)!=(a[2]>near):
                clipped.append(a+(b-a)*((near-a[2])/(b[2]-a[2])))
        if len(clipped)>=3:
            draw(project(np.asarray(clipped)))
    return mask.astype(bool)


def main():
    ap=argparse.ArgumentParser()
    for name in ('mesh','camera','observed','out'):
        ap.add_argument('--'+name,type=Path,required=True)
    for name in ('roi','ignore','photo'):
        ap.add_argument('--'+name,type=Path)
    args=ap.parse_args()
    observed=read_mask(args.observed); height,width=observed.shape
    region=np.ones_like(observed) if not args.roi else read_mask(args.roi)
    ignore=np.zeros_like(observed) if not args.ignore else read_mask(args.ignore)
    if region.shape!=observed.shape or ignore.shape!=observed.shape:
        ap.error('Mask, ROI and ignore image must have identical dimensions')
    cam=json.loads(args.camera.read_text(encoding='utf8'))
    if (cam['width'],cam['height'])!=(width,height):
        ap.error('Intrinsics and observation must have the same calibrated raster size')
    K=np.asarray(cam['K'],float).reshape(3,3);R=np.asarray(cam['R'],float).reshape(3,3)
    t=np.asarray(cam['t'],float).reshape(3) if 't' in cam else -R@np.asarray(cam['C'],float).reshape(3)
    with np.load(args.mesh) as m:
        v=m['v' if 'v' in m else 'V'];f=m['f' if 'f' in m else 'F']
    if not np.isfinite(v).all() or f.min()<0 or f.max()>=len(v):
        ap.error('Invalid mesh coordinates or indices')
    predicted=render_mask(v,f,K,R,t,observed.shape)
    domain=region & ~ignore
    if not domain.any():
        ap.error('Empty measurement region')
    kernel=np.ones((3,3),np.uint8)
    reliable=(cv2.erode((~ignore).astype('uint8'),kernel,borderType=cv2.BORDER_CONSTANT,borderValue=0)>0)
    allowed=reliable.copy()
    allowed[:2]=False;allowed[-2:]=False;allowed[:,:2]=False;allowed[:,-2:]=False
    def edge(mask):
        return mask & ~(cv2.erode(mask.astype('uint8'),kernel).astype(bool)) & allowed
    real,model=edge(observed),edge(predicted)
    def distances(a,b):
        measure=a&region
        if not measure.any() or not b.any():
            return {'count':int(measure.sum()),'median_px':None,'p90_px':None}
        d=cv2.distanceTransform((~b).astype('uint8'),cv2.DIST_L2,cv2.DIST_MASK_PRECISE)[measure]
        return dict(count=int(len(d)),median_px=round(float(np.median(d)),3),
                    p90_px=round(float(np.percentile(d,90)),3))
    union=np.count_nonzero((predicted|observed)&domain)
    report=dict(mesh=str(args.mesh),camera=str(args.camera),observed=str(args.observed),size=[width,height],
        roi=str(args.roi) if args.roi else None,ignore=str(args.ignore) if args.ignore else None,
        valid_pixels=int(domain.sum()),iou=round(np.count_nonzero(predicted&observed&domain)/union,5) if union else None,
        observed_to_model=distances(real,model),model_to_observed=distances(model,real))
    args.out.mkdir(parents=True,exist_ok=True)
    if args.photo:
        overlay=np.array(Image.open(args.photo).convert('RGB'))
        if overlay.shape[:2]!=(height,width):
            ap.error('Comparison photo must use the calibrated raster size')
    else:
        overlay=np.repeat((45+observed.astype('uint8')*70)[:,:,None],3,axis=2)
    overlay[cv2.dilate((real&region).astype('uint8'),kernel).astype(bool)]=(43,222,201)
    yy,xx=np.indices(observed.shape)
    dashed=model&region&(((xx+yy)//5)%2==0)
    overlay[cv2.dilate(dashed.astype('uint8'),kernel).astype(bool)]=(255,150,32)
    Image.fromarray(overlay).save(args.out/'edges.png')
    Image.fromarray(predicted.astype('uint8')*255).save(args.out/'projected.png')
    (args.out/'scores.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf8')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':
    main()
