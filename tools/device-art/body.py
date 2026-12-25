"""Body views: vessels in a translucent torso, cannulas, catheters and circuits. usage: python body.py <name> [hi]"""
import sys; sys.path.insert(0,'/tmp/anat'); import dev; from dev import *
RF=[(1.15,-2.4,19.2),(.6,-2.0,17.6),(-1.6,-1.6,14.5),(-3.6,-1.9,11.5),(-4.9,-3.6,8.0),(-5.9,-5.0,4.0),(-6.9,-5.4,.0),(-7.4,-5.0,-4),(-7.6,-4.0,-10)]
LF=[(1.15,-2.4,19.2),(1.7,-2.0,17.6),(3.2,-1.6,14.5),(4.4,-1.9,11.5),(5.6,-3.6,8.0),(6.5,-5.0,4.0),(7.3,-5.4,.0),(7.7,-5.0,-4),(7.9,-4.0,-10)]
FV=[(-4.6,-4.0,6.2),(-5.2,-4.6,3),(-5.8,-4.8,-1),(-6.2,-4.2,-10)]
VR=[(-4.6,6.2),(-3.9,9),(-2.6,12.5),(-1.0,16.2),(-.35,18.9),(-.3,22.8),(-1.4,26.7),(-2.03,30.6),(-2.7,34.5),(-2.64,38.5),(-2.35,42),(-2.4,45)]  # right femoral vein to the right atrium
F=-9.5 # everything inside vessels is drawn just in front of them, as a see-through view
def f(p,y=F): return [(a[0],y,a[-1]) for a in p]
def body():
    reset(); H=load(['/tmp/anat/heart.glb'],lambda n:'papill' not in n and 'valve' not in n)
    W=load(['/tmp/anat/vasc.glb'],lambda n:any(k in n for k in('aort','cava','pulmonary_t','pulmonary_a','brachiocephalic','common_carotid','subclavian','common_iliac','external_iliac','celiac','superior_mesenteric_artery','renal_artery')))
    K=load(['/tmp/anat/VH_M_Skin.glb']); hm=mat('h',(.45,.05,.045),.4,.2,coat=.3); art=mat('a',(.75,.06,.05),.35,.1,coat=.3); vein=mat('v',(.08,.16,.5),.4,coat=.3)
    for o in H.values(): setmat(o,hm)
    for n,o in W.items(): setmat(o,vein if 'vein' in n or 'cava' in n or 'pulm' in n else art)
    for o in K.values(): setmat(o,glassy('skin',(.5,.64,.85),.04,.8))
    for q in(RF,LF): tube(Path(q).seg(0,99),lambda k:.72-.3*k,art)
    for s in(1,-1): tube(Path([(x*s,y,z) for x,y,z in FV]).seg(0,99),.55,vein)
    tube(Path([(-4.0,-2.6,60.5),(-4.3,-2.8,63),(-4.4,-2.6,67),(-4.6,-2,71)]).seg(0,99),.55,vein) # right internal jugular
    tube(Path([(2.3,-.7,61),(4.5,-1,63.2),(8,-1.5,63.2),(12,-1,61.5),(15.5,0,58)]).seg(0,99),lambda k:.45-.12*k,art)
    tube(Path([(-1.6,-2.3,60.5),(-4.5,-1,63.0),(-8,-1.5,63.2),(-12,-1,61.5),(-15.5,0,58)]).seg(0,99),lambda k:.45-.12*k,art)
    return H,W
def pump(c,X,s=1.0):
    c=V(c); disc(c,(0,-1,.35),2.6*s,1.5*s,mat('ph',(.75,.85,.95),.12,coat=.8),.3); disc(c+V((0,-.8*s,.28*s)),(0,-1,.35),1.6*s,.5*s,X['clear'],.2); disc(c+V((0,2.2*s,-.75*s)),(0,-1,.35),2.3*s,2.8*s,X['steel'],.3)
def oxy(c,X,s=1.0):
    c=V(c); bpy.ops.mesh.primitive_cube_add(size=1,location=c); o=bpy.context.object; o.scale=(6.4*s,3.4*s,6.4*s); o.rotation_euler=(0,math.radians(45),0); bpy.ops.object.transform_apply(location=False,rotation=True,scale=True); b=o.modifiers.new('b','BEVEL'); b.width=.5*s; b.segments=4; setmat(o,mat('oxf',(.80,.84,.88),.3,coat=.5))
    bpy.ops.mesh.primitive_cube_add(size=1,location=c+V((0,-1.75*s,0))); o=bpy.context.object; o.scale=(5.2*s,.3*s,5.2*s); o.rotation_euler=(0,math.radians(45),0); setmat(o,mat('oxb',(.38,.015,.02),.2,coat=1,bump=.5,bscale=1.2))
def line(pts,m,r=.62): P=Path(pts); tube(P.seg(0,P.L,.2),r,m); return P
def run(name,hi):
    H,W=body(); X=mats(); A={}; sq=name in('va','vv')
    B,R_=X['tubeblue'],X['tubered']; glow=mat('cat',(1,.95,.75),.3,emit=1.2); path=None
    lum=mat('dc',(.25,.42,1),.3,coat=.5,emit=.35); ret=mat('rc',(1,.16,.12),.3,coat=.5,emit=.35)
    ven=[(-2.3,F,48.0)]+f(VR)[::-1]
    if name in('va','vv'):
        px,pz=-26,4; ox,oz=-25,20
        # drainage: right atrium/IVC to right femoral vein, out to the pump
        dv=ven if name=='va' else [(-2.35,F,42.5)]+f(VR)[::-1][2:]
        D=line(dv+[(-5.0,F,3.6),(-5.5,F-2,.6)],lum,.42); T1=line([(-5.5,F-2,.6),(-9,F-4,-1.0),(-16,F-4,-1.2),(-22,F-3,1),(px+1.8,F-2.5,pz-1.2)],B)
        pump((px,F-2,pz),X,1.25); oxy((ox,F-2,oz),X,1.05)
        T2=line([(px-1.6,F-2.5,pz+2.4),(px-3,F-3,pz+6),(ox-1.6,F-3,oz-6.5),(ox-1,F-3,oz-4.2)],B)
        if name=='va':
            T3=line([(ox+1.2,F-3,oz+4.2),(ox+3.2,F-4,oz+6.4),(ox+7.5,F-5,oz+3),(ox+9.5,F-6,8),(-12.5,F-6,-.8),(-9.5,F-5,-2.6),(0,F-5.5,-3.2),(6,F-5,-2.8),(7.6,F-2,-.6)],R_)
            S=line([(7.6,F-2,-.6)]+f(LF)[1:7][::-1][1:5],ret,.36)
            up=f(LF)[1:6][::-1]+[(1.05,F,20),(1.2,F,25),(1.1,F,30),(1.25,F,35),(1.38,F,42),(1.34,F,46),(1.2,F,50)]
            A=dict(tip=(-2.3,F,47.6),ret=(4.2,F,11.8),groinv=(-5.6,F,2.6),groina=(7.2,F,1),pump=(px,F-4,pz),oxy=(ox,F-4,oz),aorta=(1.25,F,36)); path=up
        else:
            T3=line([(ox+1.2,F-3,oz+4.2),(ox+2.4,F-4,oz+10),(ox+4,F-5,oz+24),(ox+9,F-5,oz+38),(-9.5,F-4,65.5),(-5.6,F-2,65)],R_)
            S=line([(-5.6,F-2,65),(-4.5,F-.3,63.2),(-4.0,F,60),(-2.9,F,56),(-2.8,F,52),(-2.6,F,49.2)],ret,.36)
            A=dict(tip=(-2.4,F,42.6),ret=(-2.65,F,49.6),groinv=(-5.6,F,2.6),neck=(-4.6,F,63.3),pump=(px,F-4,pz),oxy=(ox,F-4,oz)); path=[(-4.2,F,61),(-2.9,F,56),(-2.8,F,52),(-2.6,F,49.2),(-1.6,F,47),(.2,F,46),(1.6,F,48),(1.9,F,51.5)]
    if name=='rp-route':
        P=Path([(2.3,F,53.6),(1.7,F,50.8),(1.5,F,48),(.3,F,46.2),(-1.4,F,46)]+f(VR)[::-1][1:]+[(-5.4,F,2.6)]); tube(P.seg(0,P.L),.3,glow); tube([V((-5.4,F,2.6)),V((-7.6,F-3,-2))],.42,glow)
    if name=='iabp-route':
        P=Path([(1.3,F,53.6),(1.16,F,51),(1.34,F,46),(1.38,F,42),(1.25,F,35),(1.1,F,30),(1.29,F,25),(1.0,F,20)]+f(RF)[1:7]); tube(P.seg(0,P.L),.2,glow); b=mat('bl',(.7,.88,1),.3,emit=.6); tube(P.seg(.3,22.5),lambda t:.62*min(1,math.sqrt(min(t,1-t)/.04)) if min(t,1-t)<.04 else .62,b); tube([V(f(RF)[6]),V(f(RF)[6])+V((-2.2,-4,-4.5))],.4,glow)
    if name=='hm-route':
        disc((7.2,F,41.5),(.6,-.5,-.6),2.4,1.8,mat('ti',(.7,.72,.75),.25,metal=1),.4)
        G=line([(5.5,F-.5,40),(2,F-1,39.3),(-3.5,F-1,41.5),(-5,F-1,46),(-3.8,F-1,51),(-.8,F-.5,53)],mat('g',(.95,.94,.9),.5,emit=.25),.65)
        line([(7.5,F,39.5),(8,F,34),(3,F-1,27),(-5,F-1,25),(-9,F-1.5,24.5)],glow,.26); line([(-9,F-1.5,24.5),(-13,F-3,20),(-15,F-4,14)],X['white'],.34)
        for x,z,w,h in((-15.5,10,5.5,8.5),): 
            bpy.ops.mesh.primitive_cube_add(size=1,location=(x,F-4,z)); o=bpy.context.object; o.scale=(w,2,h); bpy.ops.object.transform_apply(scale=True); b=o.modifiers.new('b','BEVEL'); b.width=.7; b.segments=5; setmat(o,mat('ctl',(.09,.1,.12),.35,coat=.5)); 
            bpy.ops.mesh.primitive_cube_add(size=1,location=(x,F-5.05,z+1.2)); o=bpy.context.object; o.scale=(3.6,.1,2.6); setmat(o,mat('scr',(.2,.8,.45),.4,emit=.7))
        for s in(-1,1):
            line([(-15.5,F-4,5.8),(-12*1,F-4,3) if s<0 else (-6,F-4,1.5),(s*19.5,F-3,3 if s<0 else 6),(s*19.8,F-3,14)],X['cath'],.2)
            bpy.ops.mesh.primitive_cube_add(size=1,location=(s*20.2,F-3,19)); o=bpy.context.object; o.scale=(4.2,2,10); bpy.ops.object.transform_apply(scale=True); b=o.modifiers.new('b','BEVEL'); b.width=.6; b.segments=4; setmat(o,mat('bat',(.62,.65,.7),.4,coat=.3))
    if name=='tvad-route':
        for s,m in((-1,B),(1,R_)):
            c=(s*11.5,F-4,8); pump(c,X,1.1)
            if s<0: line([(-3.4,F,46.5),(-6.5,F-3,42),(-9.5,F-5,28),(-10.2,F-5,14),(-11,F-6,9)],B,.55); line([(-13,F-5,10),(-14,F-5,18),(-9,F-6,33),(-1,F-4,46),(1.8,F,52)],B,.5)
            else: line([(6.8,F,42.5),(8.5,F-3,38),(10.4,F-5,26),(11,F-5,14),(11,F-6,9)],R_,.55); line([(13,F-5,10),(14.5,F-5,18),(12.5,F-6,36),(6,F-5,50),(-.4,F,53)],R_,.5)
    if name=='dl-route':
        line([(2.45,F,53.2),(1.8,F,51.2),(1.5,F,48),(.3,F,46.2),(-1.3,F,46.6),(-2.3,F,48.6)],lum,.32); line([(-2.3,F,48.6),(-2.7,F,51),(-2.9,F,56),(-4.0,F,60),(-4.6,F,63.2),(-5.8,F-1.5,65.2)],lum,.5)
        pump((-17,F-2,44),X,1.15); line([(-5.8,F-1.5,65.2),(-8,F-3,65.8),(-11.5,F-4,62),(-13.6,F-4,54),(-15.4,F-3,46.6)],B,.5); line([(-18.6,F-3,46.4),(-20.5,F-4,52),(-18.5,F-4,60),(-13,F-4,66.6),(-8,F-3,67.4),(-5.8,F-1.5,65.2)],B,.5)
    if name=='m55-route':
        line([(3.9,F,46.2),(.72,F,49.95),(-.35,F,52.3),(-.6,F,55.5),(-.9,F,57.6),(-2.2,F,60),(-4.5,F,62.6),(-7.5,F,63.1),(-10,F,62.4)],glow,.3); line([(-10,F,62.4),(-11.6,F-2,60.6),(-12.4,F-3,57),(-13.4,F-3,52)],X['white'],.42)
    if name=='cva-route':
        line([(-2.3,F,46.4),(-2.6,F-1,48.4),(-4.4,F-3,48.2),(-6,F-4,43),(-8,F-5,30),(-12,F-5,14),(-16.4,F-3,7.6)],B,.6); pump((-19,F-2,8),X,1.05); oxy((-19.5,F-2,22),X,.85)
        line([(-20.4,F-3,10.4),(-22,F-3,13),(-20.8,F-3,16.8),(-20.2,F-3,18.6)],B,.6); line([(-18.6,F-3,25.4),(-17,F-4,28.5),(-12.5,F-5,31),(-9.4,F-5,40),(-7.4,F-4,48),(-4,F-3,52.6),(-.6,F-1,53)],R_,.55)
    if name=='lafa-route':
        D=line([(2,F,49),(0,F,48.6),(-2.2,F,46)]+f(VR)[::-1][1:]+[(-5.0,F,3.6),(-6.2,F-2,.5)],ret,.42); line([(-6.2,F-2,.5),(-9,F-4,-1.8),(-14,F-4,0),(-17,F-4,4),(-18.3,F-3,6.5)],R_); pump((-20,F-2,8),X,1.15)
        line([(-21.6,F-3,10.6),(-23.5,F-4,6),(-20,F-6,-2.6),(-9,F-6,-3.6),(3,F-6,-3.4),(7.6,F-2,-.6)],R_); line([(7.6,F-2,-.6)]+f(LF)[1:6][::-1],ret,.36)
    T=(-7,0,29.8 if name=='va' else 33.4) if sq else (0,0,32.5)
    if sq: dev.finish(name,T,70,hi,A,path,ytilt=0)
    else:
        lights(T); r=(840,1080) if hi else (420,540); cam=camera(T,(0,1,0),80,72,r); render(f'/tmp/anat/{name}.png',64 if hi else 14)
if __name__=='__main__': run(sys.argv[1],'hi' in sys.argv)
