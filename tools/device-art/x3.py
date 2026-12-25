import sys; sys.path.insert(0,'/tmp/anat'); from lib import *
def boxcut(o,co,no,m,size=40):
    no=V(no).normalized(); bpy.ops.mesh.primitive_cube_add(size=size); c=bpy.context.object; c.matrix_world=Matrix.Translation(V(co)+no*size/2)@no.to_track_quat('Z','Y').to_matrix().to_4x4()
    c.data.materials.append(m)
    d=o.modifiers.new('b','BOOLEAN'); d.operation='DIFFERENCE'; d.object=c; d.solver='EXACT'; d.material_mode='TRANSFER'
    bpy.context.view_layer.objects.active=o; bpy.context.view_layer.update(); bpy.ops.object.modifier_apply(modifier='b'); bpy.data.objects.remove(c)
def join(os,name,vox):
    bpy.ops.object.select_all(action='DESELECT')
    for o in os:o.select_set(True)
    bpy.context.view_layer.objects.active=os[0]; bpy.ops.object.join(); o=bpy.context.object; o.name=name
    r=o.modifiers.new('r','REMESH'); r.mode='VOXEL'; r.voxel_size=vox; bpy.ops.object.modifier_apply(modifier='r')
    s=o.modifiers.new('s','SMOOTH'); s.factor=.5; s.iterations=3; bpy.ops.object.modifier_apply(modifier='s'); o.data.shade_smooth(); return o
