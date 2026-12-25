"""Live ECMO picture inside a case: patient without any device, plus pump and oxygenator on their own layers.
The cannulas, tubing and numbers are drawn live over these by frontend/src/components/imaging/EcmoPatientPicture.tsx.
Frame: x -56..44 cm, z -12..70 cm, 10 picture units per cm (see frontend/src/lib/ecmoPicture.ts).
usage: python case_map.py patient|patient-desat|pump|oxygenator|oxygenator-b [hi]"""
import sys; sys.path.insert(0,'/tmp/anat'); from body import *; import body as B
W_CM,H_CM,T=100,82,(-6,0,29)
name=sys.argv[1]; hi='hi' in sys.argv
if name.startswith('patient'):
    B.RF.append((-7.7,-3.2,-18)); B.LF.append((8.0,-3.2,-18)); B.FV.append((-6.4,-3.4,-18))
    H,W=B.body()
    if name=='patient-desat': # same picture with dark arterial blood, blended in by saturation
        dark=mat('ad',(.09,.10,.36),.35,.1,coat=.3)
        for o in bpy.data.objects:
            if o.type in('MESH','CURVE') and o.data.materials and o.data.materials[0].name=='a': setmat(o,dark)
else:
    reset(); X=mats()
    if name=='pump': pump((-25,F-2,4),X,1.5)
    if name=='oxygenator': oxy((-24,F-2,25),X,1.3)
    if name=='oxygenator-b': oxy((-34,F-2,37),X,.95)
lights(T); r=(2000,1640) if hi else (1000,820)
camera(T,(0,1,0),80,W_CM,r); render(f'/tmp/anat/map-{name}.png',64 if hi else 12)
