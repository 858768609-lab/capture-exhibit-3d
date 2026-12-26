"""Bake calibrated RGB views to a fixed, non-overlapping UV atlas. Keep a separate direct-source mask."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import cv2
import numpy as np
from PIL import Image

HERE=Path(__file__).resolve().parent


def unit(x):
    return x/np.maximum(np.linalg.norm(x,axis=1,keepdims=True),1e-12)


def rasterizer(tmp):
    system=Path(os.environ.get('WINDIR','C:/Windows'))
    compiler=shutil.which('csc') or str(system/'Microsoft.NET/Framework64/v4.0.30319/csc.exe')
    if not Path(compiler).is_file():
        compiler=shutil.which('mcs')
    if not compiler:
        raise RuntimeError('A local .NET csc or Mono mcs compiler is required for the depth/UV rasterizer')
    program=tmp/'atlas_raster.exe'
    subprocess.run([compiler,'-nologo','-optimize+','-out:'+str(program),str(HERE/'atlas_raster.cs')],check=True)
    runner=[str(program)] if os.name=='nt' else ['mono',str(program)]
    def run(mode,faces,vertices,output,width,height):
        subprocess.run(runner+[mode,str(faces),str(vertices),str(output),str(width),str(height)],check=True)
    return run


def bilinear(image,xy):
    ix=xy[:,0].astype(int);iy=xy[:,1].astype(int)
    x=(xy[:,0]-ix)[:,None];y=(xy[:,1]-iy)[:,None]
    return ((1-x)*image[iy,ix]+x*image[iy,ix+1])*(1-y)+((1-x)*image[iy+1,ix]+x*image[iy+1,ix+1])*y


def tiles(ids,uv,face_uv,size):
    for row in range(0,size,32):
        y,x=np.nonzero(ids[row:row+32]);y+=row
        if not len(x):
            continue
        face=ids[y,x]-1
        tri=uv[face_uv[face]]*size-.5
        a,b=tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]
        d=np.column_stack((x,y))-tri[:,0];det=a[:,0]*b[:,1]-a[:,1]*b[:,0]
        s=(d[:,0]*b[:,1]-d[:,1]*b[:,0])/det
        t=(a[:,0]*d[:,1]-a[:,1]*d[:,0])/det
        yield y,x,face,np.column_stack((1-s-t,s,t)).astype('f')


def bake(cfg,base,out,tmp,size):
    with np.load(base/cfg['geometry']) as m:
        v=m['v' if 'v' in m else 'V'].astype('f');f=m['f' if 'f' in m else 'F'].astype('i')
    with np.load(base/cfg['uv']) as m:
        if 'corners' in m:
            uv=m['corners'].reshape(-1,2).astype('f');uf=np.arange(len(uv),dtype='i').reshape(-1,3)
        else:
            uv=m['uv'].astype('f');uf=m['uf' if 'uf' in m else 'F'].astype('i')
            if 'mapping' in m and not np.array_equal(m['mapping'][uf],f):
                raise ValueError('Mismatched geometry and UV triangles')
    if cfg['uv_origin']=='bottom': uv[:,1]=1-uv[:,1]
    elif cfg['uv_origin']!='top': raise ValueError('Expected top or bottom uv_origin')
    if not len(f) or uf.shape!=f.shape or f.min()<0 or f.max()>=len(v) or uf.min()<0 or uf.max()>=len(uv):
        raise ValueError('Invalid mesh or UV triangle list')
    if not np.isfinite(v).all() or not np.isfinite(uv).all() or uv.min()<-.00001 or uv.max()>1.00001:
        raise ValueError('Expected finite mesh and non-wrapping UV')
    tri=v[f];norm=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0])
    normals=np.zeros_like(v)
    for corner in range(3): np.add.at(normals,f[:,corner],norm)
    normals=unit(normals)
    render=rasterizer(tmp)
    uf.tofile(tmp/'uf');f.tofile(tmp/'f');(uv*size-.5).tofile(tmp/'uv')
    render('uv',tmp/'uf',tmp/'uv',tmp/'atlas',size,size)
    ids=np.memmap(tmp/'atlas','i4','r',shape=(size,size))
    # Flat arrays keep 4K/8K intermediates on disk; memory use per view depends on the source photo.
    def array(name,channels=0,dtype='f4'):
        shape=(size,size,channels) if channels else (size,size)
        a=np.memmap(tmp/name,dtype,'w+',shape=shape);a[:]=0
        return a
    low_sum=array('low',3);weights=array('weights');winner=array('winner');detail=array('detail',3)
    source=array('source',dtype='uint16')
    if not cfg['views'] or len(cfg['views'])>65535:
        raise ValueError('Expected 1–65535 calibrated views')
    for i,item in enumerate(cfg['views'],1):
        camera=json.loads((base/item['camera']).read_text(encoding='utf8'))
        K=np.asarray(camera['K'],float);R=np.asarray(camera['R'],float)
        t=np.asarray(camera['t'],float).reshape(3) if 't' in camera else -R@np.asarray(camera['C'],float).reshape(3)
        rgb=np.array(Image.open(base/item['photo']).convert('RGB'))
        mask=np.array(Image.open(base/item['valid']).convert('L'))>127
        h,w=mask.shape
        if rgb.shape[:2]!=(h,w) or (camera['width'],camera['height'])!=(w,h):
            raise ValueError('Photo, mask and camera size must agree')
        tolerance=float(item.get('depth_tolerance',cfg['depth_tolerance']))
        if tolerance<=0: raise ValueError('depth_tolerance must be positive in mesh units')
        camera_pts=v@R.T+t
        if camera_pts[:,2].min()<=0:
            raise ValueError('This baking helper expects the full exhibit in front of each source camera')
        proj=camera_pts@K.T
        np.column_stack((proj[:,:2]/proj[:,2,None],camera_pts[:,2])).astype('f4').tofile(tmp/'projection')
        render('depth',tmp/'f',tmp/'projection',tmp/'z',w,h)
        inverse=np.fromfile(tmp/'z','f4').reshape(h,w)
        distance=cv2.distanceTransform(np.pad(mask.astype('uint8'),1),cv2.DIST_L2,5)[1:-1,1:-1]
        # Normalized blur avoids importing backdrop or fingers from outside the valid mask.
        blur=cv2.GaussianBlur(mask.astype('f4'),(0,0),2.0)
        low=cv2.GaussianBlur(rgb.astype('f4')*mask[:,:,None],(0,0),2.0)/np.maximum(blur[:,:,None],1e-7)
        gain=np.asarray(item.get('gain_rgb',[1,1,1]),'f')
        center=-R.T@t
        qualifier=np.load(base/item['vertex_weight']).reshape(-1) if 'vertex_weight' in item else None
        if qualifier is not None and len(qualifier)!=len(v): raise ValueError('Vertex confidence size mismatch')
        for yy,xx,faces,bary in tiles(ids,uv,uf,size):
            fv=f[faces];p=np.einsum('ij,ijk->ik',bary,v[fv]);n=unit(np.einsum('ij,ijk->ik',bary,normals[fv]))
            pc=p@R.T+t;q=pc@K.T;xy=q[:,:2]/q[:,2,None]
            keep=(xy[:,0]>=0)&(xy[:,0]<w-1)&(xy[:,1]>=0)&(xy[:,1]<h-1)
            loc=np.flatnonzero(keep)
            ix,iy=np.floor(xy[loc]).astype(int).T
            depth_error=np.zeros(len(loc),'f4')
            edge_margin=np.full(len(loc),np.inf,'f4')
            # The actual native RGB lookup uses four texels. All four must lie on the
            # accepted first surface; the nearest mask/ID alone can steal backdrop colors.
            for dy,dx in ((0,0),(0,1),(1,0),(1,1)):
                iy1,ix1=iy+dy,ix+dx
                inv=inverse[iy1,ix1]
                depth=np.divide(1,inv,out=np.full_like(inv,np.inf),where=inv>0)
                depth_error=np.maximum(depth_error,np.abs(pc[loc,2]-depth))
                edge_margin=np.minimum(edge_margin,distance[iy1,ix1])
            cosine=np.einsum('ij,ij->i',n[loc],unit(center-p[loc]))
            score=np.maximum(0,cosine)**2*np.clip(edge_margin/4,0,1)*np.clip(1-depth_error/tolerance,0,1)
            score*=float(item.get('weight',1))
            if qualifier is not None: score*=np.clip(np.einsum('ij,ij->i',bary[loc],qualifier[fv[loc]]),0,1)
            good=score>1e-5
            if not good.any(): continue
            score=score[good];loc=loc[good];pixel=xy[loc];y,x=yy[loc],xx[loc]
            base_color=bilinear(low,pixel)*gain;native=bilinear(rgb,pixel)*gain
            low_sum[y,x]+=base_color*score[:,None];weights[y,x]+=score
            best=score>winner[y,x];by,bx=y[best],x[best]
            detail[by,bx]=(native-base_color)[best];winner[by,bx]=score[best];source[by,bx]=i
    output=np.full((size,size,3),128,'uint8')
    if 'fallback' in cfg:
        output=np.array(Image.open(base/cfg['fallback']).convert('RGB'))
        if output.shape!=(size,size,3): raise ValueError('Fallback must have the same UV layout and dimensions')
    registered=np.zeros((size,size),'uint8')
    for top in range(0,size,128):
        sl=slice(top,top+128);live=weights[sl]>0
        col=low_sum[sl]/np.maximum(weights[sl][:,:,None],1e-7)+detail[sl]
        output[sl][live]=np.rint(col[live]).clip(0,255).astype('uint8')
        registered[sl][live]=255
    pad=int(cfg.get('padding_px',8))
    if pad<0: raise ValueError('padding_px must be nonnegative')
    if pad:
        for y in range(0,size,512):
            for x in range(0,size,512):
                y0=max(0,y-pad);x0=max(0,x-pad)
                y1=min(size,y+512+pad);x1=min(size,x+512+pad)
                filled=ids[y0:y1,x0:x1]>0
                if not filled.any() or filled.all(): continue
                dist,labels=cv2.distanceTransformWithLabels((~filled).astype('uint8'),cv2.DIST_L2,5,labelType=cv2.DIST_LABEL_PIXEL)
                tile=output[y0:y1,x0:x1]
                palette=np.zeros((labels.max()+1,3),'uint8');palette[labels[filled]]=tile[filled]
                block=(slice(y-y0,min(size,y+512)-y0),slice(x-x0,min(size,x+512)-x0))
                band=(~filled&(dist<=pad))[block]
                tile[block][band]=palette[labels[block][band]]
    out.mkdir(parents=True,exist_ok=True)
    Image.fromarray(output).save(out/'color.png')
    Image.fromarray(registered).save(out/'registered.png')
    Image.fromarray(np.asarray(source)).save(out/'source.png')
    meta={'size':size,'occupied_texels':int(np.count_nonzero(ids)),'registered_texels':int(np.count_nonzero(registered)),
          'source_ids':{i:v['photo'] for i,v in enumerate(cfg['views'],1)}}
    (out/'bake.json').write_text(json.dumps(meta,indent=2,ensure_ascii=False),encoding='utf8')
    del ids,low_sum,weights,winner,detail,source


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('manifest',type=Path);ap.add_argument('--out',type=Path,required=True);ap.add_argument('--size',type=int,default=2048)
    args=ap.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    if args.size<2: ap.error('Atlas size must be at least 2')
    with tempfile.TemporaryDirectory(dir=args.out) as work:
        bake(json.loads(args.manifest.read_text(encoding='utf8')),args.manifest.resolve().parent,args.out,Path(work),args.size)
