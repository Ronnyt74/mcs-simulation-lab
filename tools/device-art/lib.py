import bpy,bmesh,math,sys,time
from mathutils import Vector as V, Matrix
S=100.0 # 1 unit = 1 cm
def mm(x,y,z): return V((x,y,z))/10
def reset(): bpy.ops.wm.read_factory_settings(use_empty=True)
def load(files,keep=None):
    out={}
    for f in files:
        old=set(bpy.data.objects); bpy.ops.import_scene.gltf(filepath=f)
        for o in set(bpy.data.objects)-old:
            if o.type!='MESH': continue
            n=o.name.replace('VH_M_','')
            if keep and not keep(n): bpy.data.objects.remove(o); continue
            m=o.matrix_world.copy(); o.parent=None; o.data.transform(Matrix.Scale(S,4)@m); o.matrix_world=Matrix(); o.name=n; o.data.materials.clear()
            bm=bmesh.new(); bm.from_mesh(o.data); bmesh.ops.remove_doubles(bm,verts=bm.verts,dist=1e-4); bmesh.ops.recalc_face_normals(bm,faces=bm.faces); bm.to_mesh(o.data); bm.free(); o.data.shade_smooth()
            if hasattr(o.data,'free_normals_split'): pass
            out[n]=o
    for o in list(bpy.data.objects):
        if o.type=='EMPTY': bpy.data.objects.remove(o)
    return out
def mat(name,col,rough=.45,sss=0,metal=0,alpha=1,trans=0,emit=0,bump=0,bscale=8,coat=0,col2=None):
    m=bpy.data.materials.new(name); m.use_nodes=True; nt=m.node_tree; b=nt.nodes['Principled BSDF']
    c=(*col,1); b.inputs['Base Color'].default_value=c; b.inputs['Roughness'].default_value=rough; b.inputs['Metallic'].default_value=metal; b.inputs['Alpha'].default_value=alpha
    b.inputs['Subsurface Weight'].default_value=sss; b.inputs['Subsurface Radius'].default_value=(.5,.15,.08); b.inputs['Subsurface Scale'].default_value=.4
    b.inputs['Transmission Weight'].default_value=trans; b.inputs['Coat Weight'].default_value=coat; b.inputs['Coat Roughness'].default_value=.15
    if emit: b.inputs['Emission Color'].default_value=c; b.inputs['Emission Strength'].default_value=emit
    if bump or col2:
        tc=nt.nodes.new('ShaderNodeTexCoord'); n=nt.nodes.new('ShaderNodeTexNoise'); n.inputs['Scale'].default_value=bscale; n.inputs['Detail'].default_value=6; nt.links.new(tc.outputs['Object'],n.inputs['Vector'])
        if bump:
            bp=nt.nodes.new('ShaderNodeBump'); bp.inputs['Strength'].default_value=bump; bp.inputs['Distance'].default_value=.05; nt.links.new(n.outputs[0],bp.inputs['Height']); nt.links.new(bp.outputs[0],b.inputs['Normal'])
        if col2:
            r=nt.nodes.new('ShaderNodeValToRGB'); r.color_ramp.elements[0].position=.35; r.color_ramp.elements[1].position=.65; r.color_ramp.elements[0].color=c; r.color_ramp.elements[1].color=(*col2,1); nt.links.new(n.outputs[0],r.inputs[0]); nt.links.new(r.outputs[0],b.inputs['Base Color'])
    return m
def setmat(o,m): o.data.materials.clear(); o.data.materials.append(m)
def light(loc,size,power,col=(1,1,1),target=(0,0,0)):
    l=bpy.data.lights.new('a','AREA'); l.size=size; l.energy=power; l.color=col; o=bpy.data.objects.new('a',l); o.location=loc; o.rotation_euler=(V(target)-V(loc)).to_track_quat('-Z','Y').to_euler(); bpy.context.collection.objects.link(o)
def camera(target,dirv,dist,width,res=(1000,1000)):
    c=bpy.data.cameras.new('c'); c.type='ORTHO'; c.ortho_scale=width; o=bpy.data.objects.new('c',c); d=V(dirv).normalized(); o.location=V(target)-d*dist; o.rotation_euler=d.to_track_quat('-Z','Y').to_euler(); bpy.context.collection.objects.link(o)
    s=bpy.context.scene; s.camera=o; s.render.resolution_x,s.render.resolution_y=res; return o
def render(path,samples=48):
    s=bpy.context.scene; s.render.engine='CYCLES'; s.cycles.device='CPU'; s.cycles.samples=samples; s.cycles.use_denoising=True; s.cycles.adaptive_threshold=.03
    s.view_settings.view_transform='AgX'
    for l in ('AgX - High Contrast','AgX - Medium High Contrast','High Contrast','Medium High Contrast'):
        try: s.view_settings.look=l; print('LOOK',l); break
        except TypeError: pass
    s.view_settings.exposure=.25
    s.render.image_settings.file_format='PNG'; s.render.filepath=path; t=time.time(); bpy.ops.render.render(write_still=True); print('RT',path,round(time.time()-t,1))
def world(c,st=1):
    w=bpy.data.worlds.new('w'); bpy.context.scene.world=w; w.use_nodes=True; b=w.node_tree.nodes['Background']; b.inputs[0].default_value=(*c,1); b.inputs[1].default_value=st
def cut(o,co,no,fillmat=None):
    bm=bmesh.new(); bm.from_mesh(o.data); r=bmesh.ops.bisect_plane(bm,geom=bm.verts[:]+bm.edges[:]+bm.faces[:],plane_co=V(co),plane_no=V(no),clear_outer=True)
    if fillmat is not None:
        o.data.materials.append(fillmat); e=[g for g in r['geom_cut'] if isinstance(g,bmesh.types.BMEdge)]
        f=bmesh.ops.triangle_fill(bm,use_beauty=True,use_dissolve=False,edges=e,normal=V(no))
        for g in f['geom']:
            if isinstance(g,bmesh.types.BMFace): g.material_index=len(o.data.materials)-1; g.smooth=False
    bm.to_mesh(o.data); bm.free()
