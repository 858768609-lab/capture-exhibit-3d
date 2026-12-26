"""Build a welded editable mesh and a matching self-contained glTF from photo-bake outputs (Blender)."""
import argparse
import json
from pathlib import Path
import struct
import sys
import tempfile
import bpy
import numpy as np
from mathutils import Matrix


def load_arrays(manifest,base):
    with np.load(base/manifest['geometry']) as data:
        v=data['v' if 'v' in data else 'V'].astype('f4')
        f=data['f' if 'f' in data else 'F'].astype('i4')
    if v.ndim!=2 or v.shape[1]!=3 or f.ndim!=2 or f.shape[1]!=3 or not len(f):
        raise ValueError('Expected triangle geometry in Blender Z-up coordinates')
    if f.min()<0 or f.max()>=len(v) or not np.isfinite(v).all():
        raise ValueError('Invalid vertex array')
    with np.load(base/manifest['uv']) as uvdata:
        if 'corners' in uvdata:
            uv=uvdata['corners']
        else:
            ids=uvdata['uf' if 'uf' in uvdata else 'F']
            if 'mapping' in uvdata and not np.array_equal(uvdata['mapping'][ids],f):
                raise ValueError('Per-corner geometry and UV index orders disagree')
            uv=uvdata['uv'][ids]
        slot=uvdata['face_material'] if 'face_material' in uvdata else np.zeros(len(f),'i4')
    uv=uv.astype('f4')
    if uv.shape!=(len(f),3,2) or not np.isfinite(uv).all():
        raise ValueError('Expected three finite UV coordinates per triangle')
    if manifest['uv_origin']=='top':
        uv[:,:,1]=1-uv[:,:,1]
    elif manifest['uv_origin']!='bottom':
        raise ValueError('Set uv_origin to top or bottom')
    if slot.shape!=(len(f),) or slot.dtype.kind not in 'ui' or slot.min()<0 or slot.max()>=len(manifest['materials']):
        raise ValueError('Invalid per-face material slots')
    return v,f,uv,slot.astype('i4')


def create_material(spec,base):
    mat=bpy.data.materials.new(spec['name']);mat.use_nodes=True
    tree=mat.node_tree;bsdf=tree.nodes.get('Principled BSDF')
    bsdf.inputs['Metallic'].default_value=spec.get('metallic',0)
    bsdf.inputs['Roughness'].default_value=spec.get('roughness',.85)
    def texture(key,space):
        image=bpy.data.images.load(str((base/spec[key]).resolve()),check_existing=False)
        image.colorspace_settings.name=space;image.pack()
        node=tree.nodes.new('ShaderNodeTexImage');node.image=image;node.extension='EXTEND'
        return node
    tree.links.new(texture('base_color','sRGB').outputs['Color'],bsdf.inputs['Base Color'])
    if 'normal' in spec:
        normal=tree.nodes.new('ShaderNodeNormalMap')
        tree.links.new(texture('normal','Non-Color').outputs['Color'],normal.inputs['Color'])
        tree.links.new(normal.outputs['Normal'],bsdf.inputs['Normal'])
    return mat


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('manifest',type=Path);ap.add_argument('--out',required=True,type=Path)
    args=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    base=args.manifest.resolve().parent;out=args.out.resolve();out.mkdir(parents=True,exist_ok=True)
    config=json.loads(args.manifest.read_text(encoding='utf8'))
    name=config['name']
    if not name or name in ('.','..') or Path(name).name!=name:
        ap.error('name must be a filename stem')
    v,f,uv,slot=load_arrays(config,base)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(v.tolist(),[],f.tolist());mesh.update()
    obj=bpy.data.objects.new(name,mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.matrix_world=Matrix(config.get('matrix_world',np.eye(4).tolist()))
    layer=mesh.uv_layers.new(name='UVMap')
    layer.uv.foreach_set('vector',uv.ravel())
    for mat in config['materials']:
        mesh.materials.append(create_material(mat,base))
    mesh.polygons.foreach_set('material_index',slot)
    mesh.polygons.foreach_set('use_smooth',np.ones(len(f),bool))
    bpy.context.view_layer.objects.active=obj;obj.select_set(True)
    bpy.context.preferences.filepaths.save_version=0
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        project=Path(tmp)/(name+'.blend');glb=Path(tmp)/(name+'.glb')
        bpy.ops.wm.save_as_mainfile(filepath=str(project),compress=True)
        bpy.ops.export_scene.gltf(filepath=str(glb),export_format='GLB',use_selection=True,export_texcoords=True)
        with glb.open('rb') as stream:
            magic,version,length,n,typ=struct.unpack('<4sIII4s',stream.read(20))
            doc=json.loads(stream.read(n))
        if (magic,version,length,typ)!=(b'glTF',2,glb.stat().st_size,b'JSON'):
            raise ValueError('Incomplete GLB')
        primitives=[p for m in doc['meshes'] for p in m['primitives']]
        if sum(doc['accessors'][p['indices']]['count'] for p in primitives)!=3*len(f):
            raise ValueError('GLB triangle count differs from baked surface')
        if not all('TEXCOORD_0' in p['attributes'] for p in primitives) or not all(
                'bufferView' in im for im in doc.get('images',[])) or not doc.get('images'):
            raise ValueError('Missing fixed UV or embedded image')
        bpy.ops.wm.open_mainfile(filepath=str(project),load_ui=False)
        saved=bpy.data.objects[name].data
        read_v=np.empty_like(v);saved.vertices.foreach_get('co',read_v.ravel())
        read_uv=np.empty_like(uv);saved.uv_layers.active.uv.foreach_get('vector',read_uv.ravel())
        if not np.array_equal(read_v,v) or not np.array_equal(read_uv,uv):
            raise ValueError('Editable mesh or per-corner UV differs after reopening')
        images=[i for i in bpy.data.images if i.source=='FILE']
        if not images or not all(i.packed_file for i in images):
            raise ValueError('Editable file has an unpacked image')
        project.replace(out/project.name)
        glb.replace(out/glb.name)
    print(name,len(v),'vertices',len(f),'triangles',len(images),'packed images')


if __name__=='__main__':
    main()
