"""Main illustrations. usage: python dev.py <device> [hi]"""
import sys; sys.path.insert(0,'/tmp/anat'); from scene import *; import json
def mats():
    return dict(steel=mat('steel',(.78,.76,.72),.22,metal=1),gold=mat('gold',(.72,.52,.27),.3,metal=1),can=mat('can',(.80,.66,.42),.32,metal=.55,coat=.4),white=mat('white',(.93,.91,.86),.35,.1,coat=.4),blue=mat('blue',(.16,.22,.75),.35,coat=.4),cath=mat('cath',(.88,.88,.86),.35,coat=.4),dark=mat('dark',(.03,.03,.035),.5),
      clear=mat('clr',(.86,.9,.95),.25,coat=.5),tubeblue=mat('tb',(.05,.09,.35),.25,coat=.6),tubered=mat('tr',(.62,.03,.03),.25,coat=.6),graft=mat('gr',(.93,.92,.88),.6),balloon=mat('bal',(.75,.86,.95),.18,coat=.6),hole=mat('ho',(.02,.02,.025),.6))
def holes(P,a,b,R,m,step=.45,r=.075):
    k=0; d=a
    while d<b:
        t=P.tan(d); u,w=frame(t)
        for j in range(4):
            th=k*.8+j*math.pi/2; n=u*math.cos(th)+w*math.sin(th); bpy.ops.mesh.primitive_uv_sphere_add(radius=r,location=P.at(d)+n*R*.97,segments=12,ring_count=8); setmat(bpy.context.object,m)
        d+=step; k+=1
def wire(P,a,b,R,X,m,r=.025,pitch=.16): coil(P,a,b,R,r,pitch,m)
def frontsheet(o):
    from mathutils.bvhtree import BVHTree
    bm=bmesh.new(); bm.from_mesh(o.data); bm.faces.ensure_lookup_table(); t=BVHTree.FromBMesh(bm); kill=[]
    for f in bm.faces:
        c=f.calc_center_median(); h=t.ray_cast(c+V((0,-.02,0)),V((0,-1,0)),30)
        if h[0] is not None or f.normal.y>0.02: kill.append(f)
    bmesh.ops.delete(bm,geom=kill,context='FACES'); bm.to_mesh(o.data); bm.free()
def dacron(P,a,b,R,m):
    q=P.seg(a,b,.05); tube(q,lambda k:R*(1+.045*math.sin(k*(b-a)/.17*2*math.pi)),m)
def disc(c,axis,r,h,m,bev=.12):
    bpy.ops.mesh.primitive_cylinder_add(radius=r,depth=h,location=c,vertices=96); o=bpy.context.object; o.rotation_mode='QUATERNION'; o.rotation_quaternion=V(axis).to_track_quat('Z','Y'); b=o.modifiers.new('b','BEVEL'); b.width=bev; b.segments=5; b.limit_method='ANGLE'; o.data.shade_auto_smooth() if hasattr(o.data,'shade_auto_smooth') else o.data.shade_smooth(); setmat(o,m); return o
def finish(name,T,width,hi,pts,path=None,samples=None,res=1500,ytilt=-.12,aspect=1):
    lights(T); s=width/15.5
    for o in bpy.data.objects:
        if o.type=='LIGHT': o.location=V(T)+(o.location-V(T))*s; o.data.size*=s; o.data.energy*=s*s
    r=res if hi else 640; cam=camera(T,(0,1,ytilt),60+width,width,(r,r))
    if path: pts.update({f'p{i:02d}':p for i,p in enumerate(path)})
    json.dump(project(cam,pts),open(f'/tmp/anat/{name}.json','w')); render(f'/tmp/anat/{name}.png',(samples or 56) if hi else 16)
name=sys.argv[1]; hi='hi' in sys.argv
if __name__=='__main__':
    if name=='rp':
        PL=((0,-4.5,48),(0,-1,0)); H,W,M=base(PL); X=mats()
        cut(W['pulmonary_trunk'],(0,-2.9,0),(0,-1,0),M['face'])
        P=Path([(3.1,-1.7,53.7),(2.5,-2.5,53.3),(1.9,-3.2,52.2),(1.7,-3.9,50.8),(1.6,-4.6,49.0),(1.4,-4.9,47.5),(.6,-4.9,46.4),(-.5,-4.5,46.1),(-1.7,-3.4,45.9),(-2.35,-1.6,45.0),(-2.35,-.4,43.6),(-2.35,.4,42),(-2.4,1.0,40.4),(-2.6,1.1,38)])
        for n in('inferior_vena_cava_a','inferior_vena_cava_b'): setmat(W[n],glassy('vg',(.12,.22,.75),.12,.85))
        R=.34; Lc=P.L-6.6
        t=-P.tan(0); pig=[P.at(0)+t*x for x in(0,.2,.4)]; c=pig[-1]+V((0,0,-1))*.38
        for i in range(1,26): a=i/25*math.radians(280); pig.append(c+V((0,0,1))*.38*math.cos(a)+t*.38*math.sin(a))
        tube(pig,lambda k:.1-.02*k,X['white']); tube([P.at(0)+t*.1,P.at(0),P.at(.12)],lambda k:[.12,.26,R][round(k*2)],X['gold'])
        tube(P.seg(.1,.85),.08,X['dark']); struts(P,.12,.85,R*.92,.045,5,X['gold']); ringat(P,.9,R*1.03,X['gold'],.14)
        b=13.2; tube(P.seg(.95,b),R*.93,X['can']); coil(P,.97,b,R*.95,.028,.11,X['can']); ringat(P,b+.05,R*1.04,X['gold'],.14)
        tube(P.seg(b,b+.8),.1,X['dark']); struts(P,b+.05,b+.8,R*.92,.045,5,X['gold']); ringat(P,b+.85,R*1.05,X['steel'],.14); tube(P.seg(b+.85,b+2.3),R,X['steel']); tube(P.seg(b+2.3,b+2.8),lambda k:R*(.9-.35*k),X['blue']); tube(P.seg(b+2.7,P.L),.185,X['cath'])
        print('LEN',P.L)
        finish('rp',(1.0,-3,48.6),15.8,hi,dict(inlet=P.at(b+.45),outlet=P.at(.5),motor=P.at(b+1.6),tv=(-.4,-4.5,46.1),pv=P.at(3.5),cath=P.at(P.L-1.2)),[P.at(d) for d in [b+.4-i*(b)/14 for i in range(15)]])
    if name in('iabp','iabp0'):
        reset(); H=load(['/tmp/anat/heart.glb'],lambda n:'papill' not in n and 'valve' not in n); W=load(['/tmp/anat/vasc.glb'],lambda n:any(k in n for k in('aort','pulmonary_t','pulmonary_a','brachiocephalic_artery','carotid','subclavian','renal_artery','celiac','superior_mesenteric_artery','coronary','descending_artery','marginal')) and 'cava_b' not in n and 'Drum' not in n)
        X=mats(); g=glassy('hg',(.75,.12,.1),.10,.62); a=glassy('ag',(.9,.12,.08),.10,.85); art=mat('ar',(.62,.05,.04),.35,.2,coat=.4); v=glassy('vg',(.15,.25,.8),.10,.55); k=glassy('kg',(.55,.12,.08),.45,.95)
        g=glassy('hg2',(.85,.16,.13),.10,.75)
        h=join(list(H.values()),'whole',.06); frontsheet(h); setmat(h,g)
        for n,o in W.items(): setmat(o,a if 'aort' in n else v if('cava' in n or 'pulm' in n) else art)
        for o in list(load(['/tmp/anat/VH_M_Kidney_L.glb'],lambda n:'capsule' in n or 'outer_cortex' in n).values()):
            setmat(o,k); q=o.copy(); q.data=o.data.copy(); bpy.context.collection.objects.link(q); q.data.transform(Matrix.Translation((1.6,0,-.8))@Matrix.Scale(-1,4,(1,0,0))); q.data.flip_normals()
        C=Path([(1.4,1.2,54.4),(1.33,2.25,53.4),(1.16,2.75,52),(1.14,3.0,50),(1.34,3.05,46),(1.38,2.5,42),(1.3,2.1,39),(1.25,1.25,35),(1.1,-.8,30),(1.29,-2.1,25),(1.0,-2.42,20),(1.1,-2.4,18.8)])
        on=name=='iabp'; b0,b1=1.4,22.5
        prof=lambda t:min(1,math.sqrt(max(0,1-(1-min(t,1-t)/.045)**2)) if min(t,1-t)<.045 else 1)
        if on: tube(C.seg(b0,b1),lambda t:max(.12,.66*prof(t)),glassy('bal',(.70,.88,1),.86,1))
        else:
            tube(C.seg(b0,b1),lambda t:max(.12,.2*prof(t)),X['balloon']); coil(C,b0+.4,b1-.4,.17,.07,5,X['balloon'])
        tube(C.seg(b0-.35,C.L),.115,X['white']); ringat(C,b0-.1,.15,X['steel'],.2); ringat(C,b1+.1,.17,X['steel'],.2)
        finish(name,(1.3,0,41.8),31.5,hi,dict(tip=C.at(b0-.2),balloon=C.at(11),bottom=C.at(b1-1),cath=C.at(b1+4),renal=(4,0,30.4),subcl=(1.7,-.7,58.5),heart=(5.5,-5,46),cor=(1.9,-2.4,50.6),arch=(1.3,-.5,56),mid=C.at(6),low=C.at(16)),ytilt=0)
    if name=='hm':
        PL=((.65,-2.6,50),(.25,-.86,.42)); H,W,M=base(PL); X=mats()
        cut(W['ascending_aorta'],(0,-2.95,0),(0,-1,0),M['face'])
        ax=V((.60,-.10,-.79)).normalized(); c0=V((4.35,-3.55,46.3)); tip=c0; 
        tube([tip+ax*(i*.1) for i in range(0,42)],1.0*.98,X['steel'],caps=False); tube([tip+ax*(i*.1) for i in range(0,42)],.86,X['hole'],caps=True)
        pc=tip+ax*5.0; bod=mat('ti',(.62,.63,.65),.28,metal=1); disc(pc,ax,2.45,1.9,bod,.45); disc(pc-ax*1.05,ax,1.7,.5,X['steel'],.1); disc(pc+ax*1.0,ax,1.5,.25,mat('ti2',(.5,.51,.54),.35,metal=1),.08); disc(tip+ax*3.55,ax,1.75,.35,X['white'],.12)
        out=V((-.80,-.25,-.55)); out=(out-ax*out.dot(ax)).normalized(); s0=pc+out*2.2+V((0,-.5,0))
        tube([pc+out*1.6+V((0,-.4,0)),s0+out*.9],.85,bod); ringP=Path([s0+out*.6,s0+out*1.3]); tube([s0+out*.6,s0+out*1.2],1.0,X['steel'])
        G=Path([s0+out*1.0,s0+out*2.2+V((-.2,-.3,0)),(1.5,-7.2,39.9),(-2.2,-7.4,41.3),(-4.7,-6.9,44.6),(-5.1,-6.2,48.4),(-3.6,-5.2,51.6),(-1.5,-3.6,53.3)])
        dacron(G,0,G.L,.72,X['graft']); 
        D=Path([pc+ax*1.0+V((1.0,0,.6)),pc+ax*2.0+V((1.4,-.3,.3)),pc+V((4.0,-.5,-3.4)),pc+V((3.0,-.5,-6))]); tube(D.seg(0,D.L),.2,X['white'])
        finish('hm',(1.9,-3,47.2),20.5,hi,dict(inflow=tip+ax*.2,pump=pc+V((0,-2,0)),graft=G.at(G.L*.55),anast=G.at(G.L-.3),drive=D.at(3.5)),[G.at(G.L*i/24) for i in range(25)])

    if name=='dl': # dual-lumen RA-to-PA cannula from the right internal jugular vein
        PL=((0,-4.5,48),(0,-1,0)); H,W,M=base(PL); X=mats(); cut(W['pulmonary_trunk'],(0,-2.9,0),(0,-1,0),M['face'])
        for n in W:
            if 'cava' in n or 'brachiocephalic_vein' in n: setmat(W[n],glassy('vg'+n,(.12,.22,.75),.10,.85))
        P=Path([(2.45,-2.5,53.2),(1.9,-3.2,52.2),(1.7,-3.9,50.8),(1.6,-4.6,49.0),(1.4,-4.9,47.5),(.6,-4.9,46.4),(-.5,-4.5,46.2),(-1.6,-3.7,46.9),(-2.3,-2.9,48.4),(-2.6,-2.4,50.2),(-2.75,-2.1,52),(-2.7,-2.0,54),(-2.65,-2.2,56),(-3.0,-2.5,58.5)])
        inn=mat('inn',(.42,.55,.92),.25,coat=.6); out=glassy('outl',(.72,.82,1),.22,.95); e=9.3 # outer sleeve ends in the right atrium
        tube(P.seg(0,P.L),.27,inn); wire(P,.9,P.L,.265,X,X['steel'],.014,.16); holes(P,.18,.8,.27,X['hole'],.3,.07); tube([P.at(0)-P.tan(0)*.02,P.at(0)+P.tan(0)*.05],.22,X['hole'])
        tube([P.at(e-.5+.05*i) for i in range(11)],lambda k:.28+.21*k,X['white']); tube(P.seg(e,P.L),.5,out,caps=False); wire(P,e+2.6,P.L,.5,X,X['steel'],.016,.2); holes(P,e+.25,e+2.4,.5,X['hole'],.45,.11); ringat(P,e+.02,.51,X['steel'],.08)
        print('LEN',P.L); u=V((-.33,0,0)); L=P.L
        A=dict(tip=P.at(.4),pv=P.at(3.3),tv=(-.4,-4.5,46.1),ports=P.at(e+1.3)+u,sleeve=P.at(L-3.2),ra=(-3,-1,48),svc=(-2.7,-3,54))
        A.update({f'a{i:02d}':P.at(e+.9+(L-e-.9)*i/12)+u for i in range(13)}); A.update({f'b{i:02d}':P.at(L*(1-i/20)) for i in range(21)})
        finish('dl',(1.0,-3,49.4),16.2,hi,A)

    if name=='m55': # surgical left-sided microaxial pump through a graft on the right axillary artery
        PL=((.65,-2.6,50),(.25,-.86,.42)); H,W,M=base(PL,('aort','cava','pulmonary','coronary','marginal_branch','right_marginal','descending_artery','cardiac_vein','brachiocephalic_artery','carotid_artery_a','subclavian_artery')); X=mats(); g=glassy('aog',(.85,.10,.07),.10,.8)
        for n in W:
            if n in('aortic_arch','descending_aorta_a','descending_aorta_b') or 'brachiocephalic_artery' in n: setmat(W[n],g)
        cut(W['ascending_aorta'],(0,-2.95,0),(0,-1,0),M['face']); cut(W['aortic_arch'],(0,-2.95,0),(0,-1,0),None)
        P=Path([(4.35,-3.6,46.2),(3.3,-3.3,47.3),(1.9,-2.95,48.8),(.72,-2.85,49.95),(.05,-2.85,51),(-.35,-2.8,52.3),(-.5,-2.75,53.8),(-.62,-2.5,55.3),(-.65,-2.3,56.6),(-.8,-2.28,57.6),(-1.3,-2.38,58.4),(-2.0,-2.4,59.4),(-2.6,-2.45,60.4)])
        R=.34; o=6.0; t=-P.tan(0)
        tube([P.at(0)+t*.22,P.at(0)+t*.1,P.at(.05)],lambda k:[.1,.24,R][round(k*2)],X['blue']); ringat(P,.12,R*1.02,X['gold'],.12)
        tube(P.seg(.1,.95),.07,X['dark']); struts(P,.12,.95,R*.92,.05,5,X['gold']); ringat(P,1.0,R*1.03,X['gold'],.14)
        tube(P.seg(1.05,o),R*.93,X['can']); coil(P,1.07,o,R*.95,.026,.1,X['can']); ringat(P,o+.03,R*1.03,X['gold'],.14)
        tube(P.seg(o,o+.75),.1,X['dark']); struts(P,o+.05,o+.72,R*.92,.05,5,X['gold']); ringat(P,o+.76,R*1.05,X['steel'],.14); tube(P.seg(o+.76,o+1.85),R*.97,X['steel']); tube(P.seg(o+1.85,o+2.3),lambda k:R*(.85-.35*k),X['blue']); tube(P.seg(o+2.2,P.L),.15,X['cath'])
        v=min((((P.at(i*.05)-V((.72,-2.85,49.95))).length,i*.05) for i in range(200)))[1]; print('LEN',P.L,'valve at',v)
        finish('m55',(1.0,-3,49.8),17.8,hi,dict(inlet=P.at(.55),outlet=P.at(o+.4),valve=P.at(v),motor=P.at(o+1.4),cath=P.at(P.L-3.2),innom=P.at(P.L-1.6)),[P.at(d) for d in [.6+i*(o-.3)/14 for i in range(15)]])
