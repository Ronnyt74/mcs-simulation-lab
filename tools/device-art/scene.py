import sys; sys.path.insert(0,'/tmp/anat'); from x3 import *
def base(P,vkeys=('aort','cava','pulmonary','coronary','marginal_branch','right_marginal','descending_artery','cardiac_vein','brachiocephalic_artery','carotid_artery_a','subclavian_artery_a'),tilt=-.12):
    reset(); H=load(['/tmp/anat/heart.glb']); W=load(['/tmp/anat/vasc.glb'],lambda n:any(k in n for k in vkeys) and 'left_common_carotid_artery_b' not in n)
    M=dict(my=mat('my',(.34,.035,.03),.38,.25,bump=.35,bscale=3,coat=.35,col2=(.48,.08,.055)), face=mat('face',(.47,.07,.055),.42,.2,bump=.3,bscale=9,coat=.3,col2=(.56,.11,.08)),
     valve=mat('va',(.92,.80,.66),.35,.3,coat=.3), at=mat('at',(.42,.07,.07),.4,.25,bump=.3,bscale=4,coat=.3), art=mat('art',(.62,.05,.04),.35,.2,coat=.4), vein=mat('v',(.07,.13,.42),.35,.2,coat=.4))
    muscle=[n for n in H if n in('heart_left_ventricle','heart_right_ventricle','interventricular_septum','papillary_muscle_of_heart_anterolateral','papillary_muscle_of_heart_posteromedial')]
    v=join([H[n] for n in muscle],'vent',.045)
    for n in list(H):
        if n in muscle: H.pop(n)
        elif 'papillary' in n: bpy.data.objects.remove(H.pop(n))
    H['v']=v; setmat(v,M['my']); r=join([H['right_cardiac_atrium']],'ra',.04); H['right_cardiac_atrium']=r
    for n,o in H.items():
        if n!='v': setmat(o,M['valve'] if 'valve' in n else M['at'])
    cor=[]
    for n,o in W.items():
        setmat(o,M['vein'] if('cava' in n or 'pulmonary_a' in n or 'trunk' in n or 'cardiac_vein' in n) else M['art'])
        if any(k in n for k in('coronary','marginal','descending_artery','cardiac_vein')): cor.append(o)
    for n,o in H.items():
        if n=='aortic_valve': cut(o,*P,M['valve'])
        elif 'valve' in n: boxcut(o,*P,M['valve'])
        else: boxcut(o,*P,M['face'])
    for o in cor: cut(o,*P,None)
    return H,W,M
def glassy(name,col,lo=.16,hi=.9):
    m=mat(name,col,.25,0,coat=.5); nt=m.node_tree; b=nt.nodes['Principled BSDF']; lw=nt.nodes.new('ShaderNodeLayerWeight'); lw.inputs[0].default_value=.35
    r=nt.nodes.new('ShaderNodeMapRange'); r.inputs[3].default_value=lo; r.inputs[4].default_value=hi; nt.links.new(lw.outputs['Facing'],r.inputs[0]); nt.links.new(r.outputs[0],b.inputs['Alpha']); return m
def spline(pts,n=40):
    p=[V(a) for a in pts]; p=[2*p[0]-p[1]]+p+[2*p[-1]-p[-2]]; out=[]
    for i in range(1,len(p)-2):
        for k in range(n):
            t=k/n; a,b,c,d=p[i-1:i+3]; out.append(.5*((2*b)+(c-a)*t+(2*a-5*b+4*c-d)*t*t+(3*b-a-3*c+d)*t**3))
    out.append(p[-2]); return out
def arclen(q):
    s=[0]
    for a,b in zip(q,q[1:]): s.append(s[-1]+(b-a).length)
    return s
class Path:
    def __init__(s,pts): s.q=spline(pts); s.s=arclen(s.q); s.L=s.s[-1]
    def at(s,d):
        d=max(0,min(s.L,d)); 
        import bisect
        i=min(max(bisect.bisect(s.s,d)-1,0),len(s.q)-2); t=(d-s.s[i])/max(1e-9,s.s[i+1]-s.s[i]); return s.q[i].lerp(s.q[i+1],t)
    def tan(s,d): return (s.at(d+.03)-s.at(d-.03)).normalized()
    def seg(s,a,b,step=.05): n=max(2,int((b-a)/step)); return [s.at(a+(b-a)*i/n) for i in range(n+1)]
def tube(pts,r,m,name='t',caps=True):
    c=bpy.data.curves.new(name,'CURVE'); c.dimensions='3D'; c.bevel_depth=1; c.bevel_resolution=8; c.use_fill_caps=caps; sp=c.splines.new('POLY'); sp.points.add(len(pts)-1)
    for i,p in enumerate(pts): sp.points[i].co=(*p,1); sp.points[i].radius=r(i/(len(pts)-1)) if callable(r) else r
    sp.use_smooth=True; o=bpy.data.objects.new(name,c); bpy.context.collection.objects.link(o); c.materials.append(m); return o
def frame(t):
    a=V((0,0,1)) if abs(t.z)<.9 else V((1,0,0)); u=t.cross(a).normalized(); return u,t.cross(u).normalized()
def coil(P,a,b,R,r,pitch,m):
    n=int((b-a)/pitch*18); q=[]; t=P.tan(a); u,_=frame(t)
    for i in range(n+1):
        d=a+(b-a)*i/n; t=P.tan(d); u=(u-t*u.dot(t)).normalized(); w=t.cross(u); th=2*math.pi*(b-a)/pitch*i/n; q.append(P.at(d)+(u*math.cos(th)+w*math.sin(th))*R)
    tube(q,r,m,'coil')
def struts(P,a,b,R,r,k,m):
    u,_=frame(P.tan(a))
    for j in range(k):
        q=[]
        for i in range(9):
            d=a+(b-a)*i/8; t=P.tan(d); uu=(u-t*u.dot(t)).normalized(); w=t.cross(uu); th=2*math.pi*j/k; q.append(P.at(d)+(uu*math.cos(th)+w*math.sin(th))*R)
        tube(q,r,m,'strut')
def ringat(P,d,R,m,w=.06): tube([P.at(d-w/2),P.at(d+w/2)],R,m,'ring')
def lights(T):
    world((.8,.86,.95),.5); T=V(T)
    light(T+V((-15,-37,26)),12,13000,(1,.96,.9),T); light(T+V((28,-27,6)),18,5000,(.8,.9,1),T); light(T+V((4,24,30)),14,9000,(.75,.88,1),T); bpy.context.scene.render.film_transparent=True
def project(cam,pts):
    from bpy_extras.object_utils import world_to_camera_view as w; bpy.context.view_layer.update()
    return {k:[round(w(bpy.context.scene,cam,V(p)).x,4),round(1-w(bpy.context.scene,cam,V(p)).y,4)] for k,p in pts.items()}
