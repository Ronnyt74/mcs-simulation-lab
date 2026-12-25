import sys; sys.path.insert(0,'/tmp/anat'); from scene import *; import json
Q=sys.argv[-1]=='hi'
PL=((.65,-2.6,50),(.25,-.86,.42))
H,W,M=base(PL)
glass=glassy('aog',(.85,.10,.07),.10,.8)
for n in('aortic_arch','descending_aorta_a','descending_aorta_b'): setmat(W[n],glass)
cut(W['ascending_aorta'],(0,-2.95,0),(.0,-1,.0),M['face'])
cut(W['aortic_arch'],(0,-2.95,0),(.0,-1,.0),None)
# pump path, tip to groin
pts=[(3.75,-3.45,46.75),(2.7,-3.05,48.0),(1.7,-2.85,49.0),(.72,-2.85,49.95),(.05,-2.85,51.0),(-.35,-2.8,52.2),(-.42,-2.75,53.3),(-.15,-2.3,54.75),(.55,-1.5,55.5),(1.15,-.6,55.75),(1.5,.4,55.45),(1.5,1.4,54.6),(1.35,2.2,53.4),(1.17,2.75,52),(1.15,3.0,50),(1.34,3.05,46),(1.38,2.5,42),(1.3,2.1,39),(1.25,1.25,35),(1.1,-.8,30)]
P=Path(pts)
steel=mat('steel',(.78,.76,.72),.22,metal=1); gold=mat('gold',(.72,.52,.27),.3,metal=1); can=mat('can',(.80,.66,.42),.32,metal=.55,coat=.4); white=mat('white',(.93,.91,.86),.35,.1,coat=.4); blue=mat('blue',(.16,.22,.75),.35,coat=.4); cath=mat('cath',(.88,.88,.86),.35,coat=.4); dark=mat('dark',(.03,.03,.035),.5)
R=.235
# pigtail beyond the inlet
d0=P.at(0); t=-P.tan(0); side=V((-.35,-.25,-.9)); side=(side-t*side.dot(t)).normalized(); up=-side
pig=[d0+t*(x) for x in (0,.2,.4,.6,.8)]; c=pig[-1]+side*.48
for i in range(1,30): a=i/29*math.radians(285); pig.append(c-side*.48*math.cos(a)+t*.48*math.sin(a))
tube([d0-t*.0]+pig[1:4],.10,blue); tube(pig[2:],lambda k:.095-.02*k,white)
# inlet cage 0.05..0.75, cannula .75..4.35, outlet cage 4.35..4.9, motor 4.9..6.1, catheter on
tube([P.at(0)+t*.12,P.at(0),P.at(.12)],lambda k:[.10,.2,R][round(k*2)],gold); ringat(P,.14,R*1.02,gold,.1)
tube(P.seg(.1,.8),.05,dark); struts(P,.14,.8,R*.92,.035,5,gold); ringat(P,.84,R*1.03,gold,.12)
tube(P.seg(.88,4.4),R*.93,can); coil(P,.9,4.35,R*.95,.022,.085,can); ringat(P,4.42,R*1.03,gold,.12)
tube(P.seg(4.4,5.05),.07,dark); struts(P,4.44,5.0,R*.92,.035,5,gold); ringat(P,5.04,R*1.05,steel,.12)
tube(P.seg(5.05,6.3),R*1.0,steel); ringat(P,6.3,R*.9,steel,.14); tube(P.seg(6.3,6.8),lambda k:R*(.85-.25*k),blue)
tube(P.seg(6.7,P.L),.135,cath)
T=(1.6,-3,49.6); lights(T); cam=camera(T,(0,1,-.12),50,15.5,(1500,1500) if Q else (900,900))
A=project(cam,dict(inlet=P.at(.45),outlet=P.at(4.72),valve=P.at(3.3),motor=P.at(5.7),catheter=P.at(12),pigtail=c,lv=(4.6,-3.4,46),rv=(1.6,-3,45),ra=(-2,-3,47),la=(3.6,-2.4,48),arch=(1,-1,56.6),asc=(-.9,-2,53)))
A['path']=project(cam,{str(i):P.at(P.L*0+i*.25) for i in range(0,40)}); json.dump(A,open('/tmp/anat/micro.json','w'))
render('/tmp/anat/micro.png',96 if Q else 24)
