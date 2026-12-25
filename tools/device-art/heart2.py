import sys; sys.path.insert(0,'/tmp/anat'); from dev import *
name=sys.argv[1]; hi='hi' in sys.argv
def tip(P,L,R,m,X): # multi-hole drainage tip
    tube(P.seg(0,P.L),R,m); wire(P,.3,P.L,R*.99,X,X['steel'],.018,.2); holes(P,.35,L,R,X['hole'],.5,R*.24); tube([P.at(0)-P.tan(0)*.02,P.at(0)+P.tan(0)*.05],R*.8,X['hole'])
if name in('ra-va','ra-vv'):
    PL=((0,-4.2,48),(0,-1,0)); H,W,M=base(PL); X=mats(); g=glassy('vg',(.12,.22,.75),.10,.85)
    for n in('inferior_vena_cava_a','inferior_vena_cava_b','superior_vena_cava'): setmat(W[n],g)
    dr=mat('dr',(.30,.42,.80),.25,coat=.6); rt=mat('rt',(.80,.13,.10),.25,coat=.6)
    ivc=[(-2.35,-.9,45.0),(-2.35,-.3,43.6),(-2.35,.5,42),(-2.4,1.0,40.4),(-2.6,1.1,38),(-2.7,.6,35.5)]
    if name=='ra-va':
        P=Path([(-2.5,-2.4,49.6),(-2.4,-2.1,47.5)]+ivc); tip(P,7,.40,dr,X); A=dict(tip=P.at(1.5),svc=(-2.7,-3,53)); fl=[P.at(3+i*.6) for i in range(12)][::1]
    else:
        P=Path(ivc[1:]); tip(P,4.5,.42,dr,X); Q=Path([(-1.9,-2.9,48.0),(-2.4,-2.5,49.3),(-2.75,-2.1,51),(-2.75,-2,53),(-2.5,-2.1,54.9),(-2.4,-2.4,57),(-2.8,-2.6,59)]); tube(Q.seg(0,Q.L),.32,rt); holes(Q,.3,1.4,.32,X['hole'],.45,.08); A=dict(tip=P.at(.8),ret=Q.at(.3),tv=(-.4,-4.5,46.2)); fl=[Q.at(Q.L*(1-i/12)) for i in range(13)]
    T=(-1.0,-3,47.6); lights(T); r=(840,1080) if hi else (420,540); cam=camera(T,(0,1,-.12),60,18.5,r); A.update({f'p{i:02d}':p for i,p in enumerate(fl)}); json.dump(project(cam,A),open(f'/tmp/anat/{name}.json','w')); render(f'/tmp/anat/{name}.png',64 if hi else 14)
if name=='lafa':
    y=float(sys.argv[2]) if len(sys.argv)>2 and sys.argv[2]!='hi' else -1.0
    PL=((0,y,48),(0,-1,0)); H,W,M=base(PL); X=mats(); 
    for n in('pulmonary_trunk','ascending_aorta'): cut(W[n],(0,y-1.0,48),(0,-1,0),M['face'])
    g=glassy('vg',(.12,.22,.75),.10,.85); setmat(W['inferior_vena_cava_a'],g); setmat(W['inferior_vena_cava_b'],g)
    c=mat('lc',(.88,.88,.86),.3,coat=.6)
    P=Path([(2.4,y+.1,49.2),(1.2,y+.1,49.1),(-.2,y+.05,48.6),(-1.4,y,47.4),(-2.2,y,45.8),(-2.35,-.4,43.8),(-2.35,.5,42),(-2.4,1.0,40.4),(-2.6,1.1,38)]); tip(P,2.6,.36,c,X)
    finish('lafa',(1.2,-1,48.2),16.5,hi,dict(tip=P.at(.8),sept=P.at(3.4),ivc=P.at(P.L-2.6),la=(2.5,-1,50),lv=(5,-1.5,46.5),ra=(-3,-1,48)),[P.at(d*.6) for d in range(0,18)])
if name=='tvad':
    PL=((.65,-2.6,50),(.25,-.86,.42)); H,W,M=base(PL); X=mats(); cut(W['ascending_aorta'],(0,-2.95,0),(0,-1,0),M['face']); cut(W['pulmonary_trunk'],(0,-3.0,0),(0,-1,0),M['face'])
    dr=mat('dr',(.10,.18,.60),.22,coat=.7); rt=mat('rt',(.70,.05,.04),.22,coat=.7); A={}
    a=Path([(-1.6,-3.8,46.6),(-3.0,-4.3,45.8),(-4.6,-5.0,44.4),(-5.9,-5.6,42),(-6.3,-6,39),(-6.3,-6,36)]); tip(a,1.4,.5,dr,X)
    b=Path([(1.6,-2.5,53.2),(1.7,-3.4,51.8),(1.5,-5.4,49.6),(.2,-7.0,46),(-1.8,-7.4,42.4),(-3.3,-7.2,39.5),(-3.8,-7,36)]); tip(b,.6,.45,dr,X)
    c=Path([(4.3,-3.5,46.4),(5.3,-3.9,45.1),(6.4,-4.4,43.6),(7.4,-5,41.6),(7.8,-5.4,39),(7.8,-5.5,36)]); tip(c,1.5,.55,rt,X)
    d=Path([(-.4,-2.9,53.0),(-.3,-3.9,54.2),(1.2,-5.6,55.0),(4.6,-6,54.6),(8.0,-6,51.8),(9.8,-6,47),(10.3,-6,42),(10.3,-6,36)]); tip(d,.6,.42,rt,X)
    for i,(k,p) in enumerate(dict(a=a,b=b,c=c,d=d).items()): A[k]=p.at(.6); A[k+'m']=p.at(p.L*.6); A.update({f'{k}{i:02d}':p.at(p.L*i/16) for i in range(17)})
    finish('tvad',(2.0,-3,46.9),21,hi,A)
if name=='cva': # central VA-ECMO: right atrium to ascending aorta through the open chest
    PL=((.65,-2.6,50),(.25,-.86,.42)); H,W,M=base(PL); X=mats(); cut(W['ascending_aorta'],(0,-2.95,0),(0,-1,0),M['face'])
    dr=mat('dr',(.10,.18,.60),.22,coat=.7); rt=mat('rt',(.70,.05,.04),.22,coat=.7); A={}
    a=Path([(-2.35,-2.7,45.4),(-2.45,-3.0,47.0),(-3.0,-4.2,48.7),(-4.3,-5.4,49.2),(-5.6,-6,47.8),(-6.2,-6,44.5),(-6.3,-6,41),(-6.3,-6,36)]); tip(a,2.3,.52,dr,X)
    d=Path([(-.35,-2.7,54.4),(-.5,-3.1,53.5),(-1.1,-4.4,52.9),(-3.0,-5.9,53.1),(-5.8,-6.4,52.2),(-7.9,-6.4,49),(-8.6,-6.3,44),(-8.7,-6.2,36)]); tip(d,.5,.42,rt,X)
    for k,p in dict(a=a,d=d).items(): A[k]=p.at(.6); A[k+'m']=p.at(p.L*.7); A.update({f'{k}{i:02d}':p.at(p.L*i/16) for i in range(17)})
    finish('cva',(.4,-3,47.6),20,hi,A)
