"""Smooths the pelvis of the patient layers (no genital anatomy in the picture) and writes the WebP layers.
usage: python case_map_export.py <renders dir> <frontend/public/devices/art>"""
import sys
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
src,out=sys.argv[1:3]
for n in('patient','patient-desat','pump','oxygenator','oxygenator-b','atria'):
    i=Image.open(f'{src}/map-{n}.png').convert('RGBA')
    if n.startswith('patient'):
        k=i.width/1000; a=np.asarray(i).astype(np.float32); x0,x1=int(521*k),int(599*k); y0=int(735*k)
        fill=a.copy(); L=a[y0:,x0-6:x0].mean(1,keepdims=True); R=a[y0:,x1:x1+6].mean(1,keepdims=True); w=np.linspace(0,1,x1-x0,dtype=np.float32)[None,:,None]
        fill[y0:,x0:x1]=np.asarray(Image.fromarray((L*(1-w)+R*w).round().astype(np.uint8),'RGBA').filter(ImageFilter.GaussianBlur(9*k)))
        m=Image.new('L',i.size,0); ImageDraw.Draw(m).rectangle((x0+6*k,y0+8*k,x1-6*k,i.height+40*k),fill=255); m=np.asarray(m.filter(ImageFilter.GaussianBlur(5*k))).astype(np.float32)[...,None]/255
        i=Image.fromarray((a*(1-m)+fill*m).round().astype(np.uint8),'RGBA')
        if n=='patient': base=np.asarray(i).astype(np.int16)
        else: # keep only the arteries, the one thing that differs
            b=np.asarray(i); d=np.abs(b.astype(np.int16)-base)[...,:3].max(-1)>14
            m=np.asarray(Image.fromarray((d*255).astype(np.uint8)).filter(ImageFilter.MedianFilter(5)).filter(ImageFilter.MaxFilter(7)))>0
            b=b.copy(); b[~m]=0; i=Image.fromarray(b,'RGBA')
    i.save(f'{out}/ecmo-case-{n}.webp',quality=74,alpha_quality=74,method=6)
