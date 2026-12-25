#!/usr/bin/env python3
"""How often does the headset get a new camera picture? Compares the camera grain of neighbouring video frames:
a high value means the same camera picture was shown again. Usage: camera_rate.py scans/<time>"""
import sys, pathlib
import re,json,struct,subprocess as sp,numpy as np,cv2; from core import *
d=sys.argv[1]; raw=open(d+'/video.mp4','rb').read(); i=raw.find(b'#VV1NSC0PET1ME2#'); n,=struct.unpack('<I',raw[i+28:i+32]); ft=np.array(struct.unpack(f'<{n}Q',raw[i+32:i+32+8*n]))/1e9
z=np.load(d+'/tracks.npz'); pose=Poses(z['pt'],z['rows']); L=json.load(open(pathlib.Path(__file__).parent/'lens.json'))['lens']
a0,N=200,260; s=2; w,h=W//s,H//s
buf=sp.run(['ffmpeg','-v','error','-i',d+'/video.mp4','-vf',f"select='between(n,{a0},{a0+N-1})',format=gray,crop={W}:{H}:0:0,scale={w}:{h}:flags=area",'-fps_mode','passthrough','-frames:v',str(N),'-f','rawvideo','-'],capture_output=True,check=True).stdout
im=np.frombuffer(buf,'u1').reshape(-1,h,w).astype('f4'); t=ft[a0:a0+len(im)]; O,R=pose(t+.014,0)
c=im[:,250:710,230:690]; yy,xx=np.mgrid[250:710,230:690]; r=ray([*L,0],(xx+.5)*s-.5,(yy+.5)*s-.5)
def warp(j,k):   # frame j seen from the direction of frame k
    p=r@(R[j].T@R[k]).T; u,v=project(np,[*L,0],p); return cv2.remap(im[j],((u+.5)/s-.5).astype('f4'),((v+.5)/s-.5).astype('f4'),cv2.INTER_LINEAR)
hp=lambda x:x-cv2.GaussianBlur(x,(0,0),2)
val=[]
for k in range(1,len(im)):
    a,b=hp(c[k]),hp(warp(k-1,k)); 
    m=np.abs(hp(cv2.GaussianBlur(c[k],(0,0),1.5)))<1.2   # flat areas only: grain, not edges
    val.append(np.corrcoef(a[m],b[m])[0,1])
val=np.array(val); dt=np.diff(t)*1000; w_=np.degrees(np.arccos(np.clip((np.einsum('nij,nij->n',R[1:],R[:-1])-1)/2,-1,1)))/np.diff(t)
print(d,'video frame gap ms: median',np.median(dt).round(1),'spread',np.percentile(dt,[5,95]).round(1),'| turn speed deg/s median',np.median(w_).round())
print('grain similarity to previous frame, sorted deciles',np.percentile(val,range(0,101,10)).round(2)); q=np.argsort(w_)[:1]; j=int(np.argmin(np.convolve(w_,np.ones(40)/40,'valid'))); print('calmest stretch:',val[j:j+40].round(2).tolist(),'gaps',dt[j:j+40].round().astype(int).tolist())
