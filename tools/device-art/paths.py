"""Projects the blood paths of the 3D scenes to image coordinates (thousandths) for the SVG overlay."""
import json,re,sys
def J(n): return json.load(open(f'/tmp/anat/{n}.json'))
def seq(d,p): return [[round(a*1000) for a in d[k]] for k in sorted(d) if re.fullmatch(p+r'\d\d',k)]
def smooth(p,n=6):
    p=[[2*p[0][i]-p[1][i] for i in(0,1)]]+p+[[2*p[-1][i]-p[-2][i] for i in(0,1)]]; o=[]
    for i in range(1,len(p)-2):
        a,b,c,d=p[i-1:i+3]
        for k in range(n):
            t=k/n; o.append([round(.5*(2*b[j]+(c[j]-a[j])*t+(2*a[j]-5*b[j]+4*c[j]-d[j])*t*t+(3*b[j]-a[j]-3*c[j]+d[j])*t**3)) for j in(0,1)])
    return o+[p[-2]]
def body(pts,Tz): return smooth([[500+(x+7)/70*1000,500-(z-Tz)/70*1000] for x,z in pts])
VR=[(-4.6,6.2),(-3.9,9),(-2.6,12.5),(-1.0,16.2),(-.35,18.9),(-.3,22.8),(-1.4,26.7),(-2.03,30.6),(-2.7,34.5),(-2.64,38.5),(-2.35,42),(-2.4,45)][::-1]
px,pz,ox,oz=-26,4,-25,20
drain=[(-5,3.6),(-5.5,.6),(-9,-1),(-16,-1.2),(-22,1),(px+1.8,pz-1.2)]; mid=[(px-1.6,pz+2.4),(px-3,pz+6),(ox-1.6,oz-6.5),(ox-1,oz-4.2)]
O={}
O['va-ecmo']=[body([(-2.3,48)]+VR+drain,29.8),body(mid,29.8),body([(ox+1.2,oz+4.2),(ox+3.2,oz+6.4),(ox+7.5,oz+3),(ox+9.5,8),(-12.5,-.8),(-9.5,-2.6),(0,-3.2),(6,-2.8),(7.6,-.6)],29.8),body([(7.3,0),(6.5,4),(5.6,8),(4.4,11.5),(3.2,14.5),(1.7,17.6),(1.05,20),(1.2,25),(1.1,30),(1.25,35),(1.38,42),(1.34,46),(1.2,50)],29.8)]
O['vv-ecmo']=[body([(-2.35,42.5)]+VR[2:]+drain,33.4),body(mid,33.4),body([(ox+1.2,oz+4.2),(ox+2.4,oz+10),(ox+4,oz+24),(ox+9,oz+38),(-9.5,65.5),(-5.6,65),(-4.5,63.2),(-4,60),(-2.9,56),(-2.8,52),(-2.6,49.2)],33.4)]
O['right-microaxial']=[seq(J('rp'),'p')]
d=J('dl'); O['dual-lumen-rvad']=[seq(d,'a'),seq(d,'b')]
O['durable-lvad']=[[[628,560],[690,655],[735,720]],seq(J('hm'),'p')]
O['la-fa']=[[p for p in seq(J('lafa'),'p') if p[1]<=1000]]
O['microaxial-surgical']=[seq(J('m55'),'p')]
c=J('cva'); O['central-va-ecmo']=[[p for p in seq(c,'a') if p[1]<=1000],[p for p in seq(c,'d')[::-1] if p[1]<=1000]]
t=J('tvad'); O['temporary-vad']=[seq(t,'a'),seq(t,'b')[::-1],seq(t,'c'),seq(t,'d')[::-1]]
O['microaxial']=[[[620,662],[599,636],[568,600],[523,554],[476,509],[442,475]]]
open(sys.argv[1],'w').write('{\n'+',\n'.join(f'  {json.dumps(k)}: {json.dumps(v,separators=(",",":"))}' for k,v in O.items())+'\n}\n')
