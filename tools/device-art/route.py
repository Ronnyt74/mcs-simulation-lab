import sys; sys.path.insert(0,'/tmp/anat'); from scene import *; import json
Q=sys.argv[-1]=='hi'
reset(); H=load(['/tmp/anat/heart.glb'],lambda n:'papill' not in n and 'valve' not in n)
W=load(['/tmp/anat/vasc.glb'],lambda n:any(k in n for k in('aort','cava','pulmonary_t','pulmonary_a','brachiocephalic','common_carotid','subclavian','common_iliac','external_iliac')))
K=load(['/tmp/anat/VH_M_Skin.glb'])
hm=mat('h',(.45,.05,.045),.4,.2,coat=.3); art=mat('a',(.75,.06,.05),.35,.1,coat=.3); vein=mat('v',(.08,.16,.5),.4,coat=.3)
for o in H.values(): setmat(o,hm)
for n,o in W.items(): setmat(o,vein if 'vein' in n or 'cava' in n or 'pulm' in n else art)
sk=glassy('skin',(.5,.64,.85),.04,.8)
for o in K.values(): setmat(o,sk)
rf=[(1.15,-2.4,19.2),(.6,-2.0,17.6),(-1.6,-1.6,14.5),(-3.6,-1.9,11.5),(-4.9,-3.6,8.0),(-5.9,-5.0,4.0),(-6.9,-5.4,.0),(-7.4,-5.0,-4),(-7.6,-4.0,-10)]
lf=[(1.15,-2.4,19.2),(1.7,-2.0,17.6),(3.2,-1.6,14.5),(4.4,-1.9,11.5),(5.6,-3.6,8.0),(6.5,-5.0,4.0),(7.3,-5.4,.0),(7.7,-5.0,-4),(7.9,-4.0,-10)]
for q in(rf,lf): tube(Path(q).seg(0,99),lambda k:.72-.3*k,art)
fv=[(-4.6,-4.0,6.2),(-5.2,-4.6,3),(-5.8,-4.8,-1),(-6.2,-4.2,-10)]
for s in(1,-1): tube(Path([(-x if s<0 else x,y,z) for x,y,z in fv]).seg(0,99),.5,vein)
cat=mat('cat',(1,.95,.75),.3,emit=1.4)
route=[(3.75,-9.5,46.75),(.72,-9.5,49.95),(-.42,-9.5,53.3),(.2,-9.5,55.2),(1.3,-9.5,55.3),(1.5,-9.5,53.4),(1.2,-9.5,50),(1.34,-9.5,46),(1.38,-9.5,42),(1.25,-9.5,35),(1.1,-9.5,30),(1.2,-9.5,25),(1.05,-9.5,20)]+[(x,-9.5,z) for x,y,z in rf[1:7]]
P=Path(route); tube(P.seg(0,P.L),.27,cat); tube([V(route[-1]),V(route[-1])+V((-2.2,-4,-4.5))],.4,cat)
T=(0,0,32.5); lights(T); cam=camera(T,(0,1,0),80,62,(840,1080) if Q else (560,720))
bpy.context.scene.camera.data.ortho_scale=72
json.dump(project(cam,dict(groin=route[-1],heart=(2,-5,47),arch=(1,0,56.5))),open('/tmp/anat/route.json','w'))
render('/tmp/anat/route.png',64 if Q else 24)
