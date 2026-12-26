"""Run in Blender background mode. Inspect the actual delivered asset and optionally render it."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector


def load(path):
    if path.suffix.lower() == '.blend':
        bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)
    elif path.suffix.lower() == '.glb':
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(path))
    else:
        raise ValueError('Expected a .glb or .blend file')


def upstream(socket):
    """Structural reachability within the current node tree. Node groups are flagged separately."""
    todo=[link.from_node for link in socket.links] if socket else []
    seen=set()
    while todo:
        node=todo.pop()
        if node in seen: continue
        seen.add(node)
        todo.extend(link.from_node for input_socket in node.inputs for link in input_socket.links)
    return seen


def inspect_material(mat):
    nodes=mat.node_tree.nodes
    output=next((n for n in nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output),None)
    reachable=upstream(output.inputs.get('Surface') if output else None)
    roles={'base_color':set(),'normal':set(),'emission':set()}
    for node in reachable:
        if node.type not in ('BSDF_PRINCIPLED','EMISSION','BSDF_DIFFUSE'):
            continue
        for label,role in [('Base Color','base_color'),('Color','emission' if node.type=='EMISSION' else 'base_color'),
                           ('Normal','normal'),('Emission Color','emission')]:
            for feeder in upstream(node.inputs.get(label)):
                if feeder.type=='TEX_IMAGE' and feeder.image:
                    roles[role].add(feeder.image.name)
    return dict(active_surface=bool(reachable), **{k:sorted(v) for k,v in roles.items()},
        surface_images=sorted({n.image.name for n in reachable if n.type=='TEX_IMAGE' and n.image}),
        inactive_images=sorted({n.image.name for n in nodes if n.type=='TEX_IMAGE' and n.image and n not in reachable}),
        nested_groups_requiring_inspection=sorted(n.name for n in reachable if n.type=='GROUP'))


def inventory():
    graph = bpy.context.evaluated_depsgraph_get()
    objects = [o.evaluated_get(graph) for o in bpy.context.scene.objects if o.type == 'MESH' and not o.hide_render]
    if not objects:
        raise ValueError('No renderable meshes')
    triangles = 0
    points = []
    meshes = []
    used = {};materials={}
    for obj in objects:
        data = obj.data
        data.calc_loop_triangles()
        triangles += len(data.loop_triangles)
        points.extend(obj.matrix_world @ Vector(corner) for corner in obj.bound_box)
        meshes.append(dict(name=obj.name, triangles=len(data.loop_triangles), uv=[u.name for u in data.uv_layers]))
        for slot in obj.material_slots:
            mat=slot.material
            if not mat or not mat.use_nodes:
                continue
            if mat.name not in materials: materials[mat.name]=inspect_material(mat)
            for node in mat.node_tree.nodes:
                if node.type == 'TEX_IMAGE' and node.image:
                    image = node.image
                    if image.name not in used:
                        used[image.name]=dict(size=list(image.size),packed=bool(image.packed_file),
                            packed_sha256=hashlib.sha256(image.packed_file.data).hexdigest() if image.packed_file else None,
                            color_space=image.colorspace_settings.name,uses=[])
                    if mat.name not in used[image.name]['uses']: used[image.name]['uses'].append(mat.name)
    bounds = [[fn(p[i] for p in points) for i in range(3)] for fn in (min,max)]
    return objects, dict(triangles=triangles, bounds_blender_zup=bounds, meshes=meshes, materials=materials, images=used)


def render(args, objects, report):
    # Create a separate scene so the supplied file, camera and materials remain available for inspection.
    graph=bpy.context.evaluated_depsgraph_get()
    scene = bpy.data.scenes.new('Exhibit review')
    for original in objects:
        datablock=bpy.data.meshes.new_from_object(original,preserve_all_data_layers=True,depsgraph=graph)
        mesh = bpy.data.objects.new(original.name,datablock)
        scene.collection.objects.link(mesh)
        mesh.matrix_world = original.matrix_world.copy()
        for src,dst in zip(original.original.material_slots,mesh.material_slots):
            if src.link=='OBJECT':
                dst.link='OBJECT';dst.material=src.material
    scene.world = bpy.data.worlds.new('Review environment')
    scene.world.use_nodes = True
    scene.world.node_tree.nodes.get('Background').inputs[0].default_value=(.40,.40,.40,1)
    scene.world.node_tree.nodes.get('Background').inputs[1].default_value=.5
    camera = bpy.data.objects.new('Review camera',bpy.data.cameras.new('Review camera'))
    scene.collection.objects.link(camera)
    scene.camera=camera
    camera.data.type='ORTHO'
    bmin,bmax=map(Vector,report['bounds_blender_zup'])
    diameter=max((bmax-bmin).length,.001)
    target=Vector(args.look_at) if args.look_at else (bmin+bmax)/2
    camera.data.ortho_scale=args.span or diameter*1.13
    camera.data.clip_start=diameter/10000
    camera.data.clip_end=diameter*12
    lamps=[]
    for power, size in [(95,.8),(58,.65),(34,.55)]:
        light=bpy.data.lights.new('Softbox','AREA')
        light.energy=power*diameter**2
        light.shape='DISK';light.size=size*diameter
        lamp=bpy.data.objects.new('Softbox',light)
        scene.collection.objects.link(lamp);lamps.append(lamp)
    scene.render.engine='CYCLES';scene.cycles.samples=args.samples
    scene.render.threads_mode='FIXED';scene.render.threads=args.threads
    scene.cycles.use_denoising=True
    scene.render.resolution_x=scene.render.resolution_y=args.width
    scene.render.resolution_percentage=100
    scene.render.film_transparent=True
    scene.render.image_settings.file_format='PNG';scene.render.image_settings.color_mode='RGBA'
    scene.view_settings.view_transform='AgX'
    clay=bpy.data.materials.new('Review clay');clay.use_nodes=True
    shader=clay.node_tree.nodes.get('Principled BSDF')
    shader.inputs['Base Color'].default_value=(.26,.26,.26,1)
    shader.inputs['Roughness'].default_value=.8
    for i, pair in enumerate(args.view or [(18,50),(145,18),(-60,-28)],1):
        az,el=map(math.radians,pair)
        eye=Vector((math.sin(az)*math.cos(el),-math.cos(az)*math.cos(el),math.sin(el)))
        rotation=(-eye).to_track_quat('-Z','Y')
        right=rotation@Vector((1,0,0));up=rotation@Vector((0,1,0))
        camera.location=target+eye*diameter*2.8;camera.rotation_euler=rotation.to_euler()
        for lamp,delta in zip(lamps,[eye*.8-right*.8+up*.92,eye*.6+right*.9+up*.22,-eye*.8+up*.82]):
            lamp.location=(bmin+bmax)/2+delta*diameter
            lamp.rotation_euler=((bmin+bmax)/2-lamp.location).to_track_quat('-Z','Y').to_euler()
        for key,mat in [('photo',None),('clay',clay)]:
            scene.view_layers[0].material_override=mat
            scene.render.filepath=str(args.out/f'{i:02d}-{key}.png')
            bpy.ops.render.render(write_still=True,scene=scene.name)
    report['framing']={'look_at_blender_zup':list(target),'ortho_width':camera.data.ortho_scale,
             'views':args.view or [(18,50),(145,18),(-60,-28)],'width_px':args.width}


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('model',type=Path);ap.add_argument('--out',required=True,type=Path)
    ap.add_argument('--render',action='store_true');ap.add_argument('--view',nargs=2,type=float,action='append')
    ap.add_argument('--look-at',nargs=3,type=float);ap.add_argument('--span',type=float)
    ap.add_argument('--width',type=int,default=800);ap.add_argument('--samples',type=int,default=16)
    ap.add_argument('--threads',type=int,default=4)
    args=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    args.model=args.model.resolve();args.out=args.out.resolve();args.out.mkdir(parents=True,exist_ok=True)
    load(args.model)
    objects,report=inventory()
    report.update(model=str(args.model),sha256=hashlib.sha256(args.model.read_bytes()).hexdigest())
    if args.render:
        render(args,objects,report)
    (args.out/'review.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(report['sha256'],report['triangles'],len(report['images']),'images',flush=True)


if __name__=='__main__':
    main()
