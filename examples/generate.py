"""Generate the original five-performer rehearsal. All geometry is drawn locally."""
from __future__ import annotations

import argparse
from math import cos, sin, pi, radians, sqrt
from pathlib import Path
import subprocess as sp

import cv2 as cv
import numpy as np

W, H, FPS, SECONDS = 960, 540, 24, 12
SS = 2
INK = '161635'
HAIR = ['482548', '191831', '20162E', '261B3C', '553042']
SKIN = ['DE956F', 'F6BC97', 'C77F60', 'F5BEA0', 'BB7D62']
JACKET = ['638AE0', '3DD3C0', 'FD594D', '41CCBF', '86A8FF']


def rgb(hexcode):
    return tuple(bytes.fromhex(hexcode))


def tone(base, gain):
    return tuple(int(min(255, v * gain)) for v in rgb(base))


def color(c):
    return rgb(c) if isinstance(c, str) else c


def xy(p):
    return (round(p[0]*SS), round(p[1]*SS))


def poly(im, pts, c):
    cv.fillPoly(im, [np.array([xy(p) for p in pts], np.int32)], color(c), cv.LINE_AA)


def line(im, p, q, w, c):
    cv.line(im, xy(p), xy(q), color(c), max(1, round(w*SS)), cv.LINE_AA)


def oval(im, p, a, b, c, angle=0):
    cv.ellipse(im, xy(p), xy((a, b)), angle, 0, 360, color(c), -1, cv.LINE_AA)


def arc(im, p, a, b, r, start, end, w, c):
    cv.ellipse(im, xy(p), xy((a,b)), r, start, end, color(c), max(1,round(w*SS)), cv.LINE_AA)


def interp(t, times, values):
    i = min(len(times)-2, max(0, int(np.searchsorted(times, t)-1)))
    s = max(0., min(1., (t-times[i])/(times[i+1]-times[i])))
    return np.array(values[i]) + (np.array(values[i+1])-values[i]) * (s*s*(3-2*s))


def ramp(t, start, peak, hold, end):
    return float(interp(t, [start, peak, hold, end], [0, 1, 1, 0]))


def backdrop():
    y, x = np.ogrid[:H*SS,:W*SS]
    x, y = x.astype('f')/SS, y.astype('f')/SS
    # Indigo cyclorama, amber sun, polished lacquer floor.
    horizon = 354
    f = np.exp(-((x-480)/435)**2 - ((y-283)/193)**2)
    c = np.array(rgb('161334'), 'f') + f[...,None]*np.array([128,38,68],'f')
    floor = np.exp(-((x-480)/620)**2 - ((y-365)/126)**2)
    c[horizon*SS:] = [21,18,43]+floor[horizon*SS:, :,None]*[80,48,89]
    sun = ((x-480)**2+(y-242)**2 < 175**2) & (y<335)
    glow = np.broadcast_to(((y-60)/280)[...,None], c.shape)
    c[sun] = ([255,218,158]+glow[sun]*[-15,-122,-55])
    im = np.clip(c,0,255).astype('uint8')
    for k in range(8):
        a = 233 + 14*k
        w = np.sqrt(175**2-(a-242)**2)
        line(im,(480-w,a),(480+w,a),1.1+.44*k,'BD4963')
    for r,co in [(186,'F19489'),(196,'D87492'),(252,'A05C97'),(264,'774986')]:
        arc(im,(480,242),r,r,0,160,380,1.25,co)
    for side in [-1,1]:
        for i in range(5):
            base = 480+side*(240+62*i)
            outer = base+side*32
            high = 206-i*35
            poly(im,[(base,344),(base,high),(outer,high-17),(outer,344)],'382451')
            line(im,(base,342),(base,high),2,'FB927D')
            line(im,(base,high),(outer,high-17),1.3,'F3A989')
            line(im,(outer,high-17),(outer,343),3,'814576')
            for h in range(high+15,339,17):
                line(im,(base+side*9,h),(outer-side*9,h-6),1,'7F4E78')
        # Small practical lights act as a stable scale reference.
        for i in range(6):
            pos=(480+side*(259+39*i),56+i*10)
            oval(im,pos,4,2.6,'FBB692')
            oval(im,pos,2.5,1.5,'FFF0DB')
    for x0 in range(-744,1801,102):
        line(im,(480+(x0-480)*.29,horizon),(x0,H),.7,'665182')
    for h in [357,370,390,421,469,533]:
        line(im,(0,h),(960,h),.65,'826181')
    for h,col in [(329,'4F2C60'),(339,'35214E'),(348,'251E43')]:
        poly(im,[(0,h),(960,h),(960,h+9),(0,h+9)],col)
        line(im,(0,h),(960,h),1.3,'CE7488')
    for x0 in range(15,960,30):
        line(im,(x0,345),(x0+12,345),1.6,'FFC292')
    return im


def add(p,q):
    return p[0]+q[0],p[1]+q[1]


def polar(angle, length):
    a=radians(angle)
    return (length*sin(a), length*cos(a))


def avg(a,b,p=.5):
    return (a[0]*(1-p)+b[0]*p, a[1]*(1-p)+b[1]*p)


def normal(a,b,r):
    dx,dy=b[0]-a[0],b[1]-a[1]
    scale=r/max(.01,sqrt(dx*dx+dy*dy))
    return -scale*dy,scale*dx


def tint(p,q):
    return tuple(round((a+b)*.5) for a,b in zip(color(p),color(q)))


# Arm angles are measured from the downward vertical. Each pair controls
# upper arm and forearm, with independent shoulder, torso and planted-foot timing.
REST = [26,-27, 26,-27, 1,0]
FAN = [95,131, 95,131, 0,4]
CROSS = [-12,-101,-12,-98, 0,11]
DIVE = [35,-20, 17,-36, -12,30]
WAVE = [24,-48, 100,158, -9,2]
CROWN = [104,171, 104,171, 0,1]
ECHO = [4,-31, 17,205, 8,12]
T = [91,85,91,85,0,3]
STEPS = [
    (0,REST),(.35,CROSS),(.7,FAN),(.88,FAN),(1.15,REST),
    (1.7,DIVE),(2.45,[-2,-23,24,-26,-17,37]),(2.96,DIVE),
    (3.38,[42,25,35,7,13,19]),(3.93,T),(4.17,T),(4.45,CROSS),
    (4.97,REST),(5.51,[-12,-28,21,-18,-8,14]),(6.19,DIVE),
    (6.69,CROSS),(7.27,DIVE),(7.95,REST),(8.38,CROSS),
    (8.94,FAN),(9.24,FAN),(9.53,[70,28,70,28,7,13]),
    (9.95,[-10,-64,86,128,8,2]),(10.31,CROSS),(10.74,T),
    (11.03,CROWN),(11.43,[19,-40,120,165,-5,1]),(12,[19,-40,120,165,-5,1])]
SOLO = [(1.1,REST),(1.53,[31,-62,54,135,8,4]),(1.96,ECHO),
        (2.19,[40,-19,62,192,-6,1]),(2.43,[88,80,14,-32,11,10]),
        (2.72,[92,91,6,-48,12,4]),(3.07,CROSS),(3.39,WAVE),(3.93,T)]
PASS = [(0,CROSS),(.34,REST),(.71,[85,135,15,-49,-6,1]),
        (.91,[85,131,24,-34,-7,0]),(1.29,[-13,-85,84,111,9,8]),
        (1.7,ECHO),(1.89,CROSS)]


def pose(t,i):
    direction = -1 if i<2 else 1
    def sample(seq,t):
        points,values=zip(*seq)
        return interp(t,points,values)
    p = sample(STEPS, t)
    if i==2 and 1.1<t<3.93:
        p=sample(SOLO,t)
    if i<2:
        p=p[[2,3,0,1,4,5]]
        p[4]*=-1
    if i!=2:
        later = 4.63 if i>=3 else 6.43
        local=t-later
        if 0<local<1.89:
            q=sample(PASS,local)
            if i in (0,3):
                q=q[[2,3,0,1,4,5]]
                q[4]*=-1
            w=ramp(local,0,.32,1.63,1.89)
            p=p*(1-w)+q*w
    return p


def placement(t,i):
    a=ramp(t,1.12,2.05,3.03,3.96)
    b=ramp(t,4.23,5.13,6.06,6.78)
    c=ramp(t,6.07,6.93,7.75,8.55)
    d=ramp(t,9.46,10.95,12,13)
    x0=[121,297,480,663,839][i]
    x=x0+a*[-4,-13,-22,18,4][i]+b*[-12,-32,-108,-78,-49][i]
    x+=c*[49,78,108,32,12][i]+d*[92,37,0,-37,-92][i]
    depth=a*[-.65,-.8,1,-.8,-.65][i]+b*[-.6,-.6,-.7,.6,.6][i]
    depth+=c*[.6,.6,-.7,-.6,-.6][i]+d*[-.26,.3,1,.3,-.26][i]
    y=416+depth*36+(i%2)*3
    return x,y,1.025+depth*.145



def performer(im,t,i):
    x0,y0,scale=placement(t,i)
    c=JACKET[i]
    skin=SKIN[i]
    hair=HAIR[i]
    pants='F2E1CF' if i in (1,3) else '28263F'
    shade='BAA7AD' if i in (1,3) else '19182F'
    def world(p):
        return (x0+scale*p[0],y0+scale*p[1])
    def dot(p,w,h,col,tilt=0):
        oval(im,world(p),w*scale,h*scale,col,tilt)
    def ln(a,b,w,col):
        line(im,world(a),world(b),w*scale,col)
    def shape(points,col):
        poly(im,[world(p) for p in points],col)
    def taper(a,b,r,s,col):
        shape([add(a,normal(a,b,r)),add(b,normal(a,b,s)),
               add(b,normal(a,b,-s)),add(a,normal(a,b,-r))],col)
    left,lf,right,rf,lean,bend=pose(t,i)
    phase=2*pi*t
    pulse=(.5+.5*cos(2*phase))**2
    # Each foot takes a turn carrying weight as the formation changes.
    groove=sin(phase+(.5 if i%2 else 0)*.18)
    # A step travels as a stance change with staggered toe-offs.
    stride=12+15*(.5+.5*cos(pi*t))**2+12*ramp(t,10,11,12,13)
    kick=ramp(t,8.97,9.43,9.52,9.94)
    side=-1 if i<2 else 1
    if i==2:
        side=-1
    active=[ramp(t,1.44,1.94,2.03,2.43) if i==2 else 0,
            ramp(t,4.38,4.92,5.05,5.42) if i>=3 else 0,
            ramp(t,6.2,6.7,6.78,7.24) if i<=1 else 0]
    raised=kick+max(active)
    magnitude=1-ramp(t,11.06,11.45,12,13)*.93
    hip=(6.6*groove*magnitude-8.3*raised*side,-113+bend+3.8*pulse*magnitude)
    lean+=3.3*groove*magnitude
    shoulder=add(hip,polar(180-lean,58))
    neck=add(shoulder,polar(180-lean,9))
    head=add(neck,polar(180-lean*.65,18))
    # The leg solves a two-link chain between hip and ankle. A bent knee
    # rotates outwards while the planted leg keeps its heel on the floor.
    for s in [-1,1]:
        lift=raised if s==side else 0
        # During stance keep the heel in stage space. The other foot travels
        # to the next mark with a smooth vertical clearance, then settles.
        period=.56
        phase0=.28 if s==1 else 0
        plant=t-(t-phase0)%period
        swing=max(0.,min(1.,(t-plant-.25)/.31))
        blend=swing*swing*(3-2*swing)
        a=placement(max(0.,plant+.12),i)
        b=placement(min(SECONDS,plant+.68),i)
        pitch=(a[0]+(b[0]-a[0])*blend-x0)/scale
        height=(a[1]+(b[1]-a[1])*blend-y0)/scale
        step=sin(pi*swing)**2*min(1.,.12+abs(a[0]-b[0])/27+abs(a[1]-b[1])/25)*magnitude
        ankle=(s*(stride+24*lift)+max(-23,min(23,pitch)),
               -10-43*lift-10*step+max(-4,min(4,height)))
        pelvis=add(hip,(s*10,0))
        dx,dy=ankle[0]-pelvis[0],ankle[1]-pelvis[1]
        spread=max(0,54**2-(dx*dx+dy*dy)*.25)**.5
        knee=add(avg(pelvis,ankle),normal(pelvis,ankle,-s*spread*(.46+lift*.49)))
        shoe=add(ankle,(5*s,5))
        dot(shoe,14,5,INK,-s*7)
        dot(add(shoe,(0,-1.5)),13,4.6,'F9EADF',-s*7)
        ln(add(shoe,(-s*6,1)),add(shoe,(s*9,1)),1.75,'27203E')
        taper(pelvis,knee,12.8,10.6,pants)
        dot(pelvis,12.95,12,pants)
        dot(knee,10.7,10.8,pants)
        hem=avg(knee,ankle,.99)
        taper(knee,hem,10.6,13.3,pants)
        taper(add(pelvis,(-s*7,1)),add(knee,(-s*7,0)),3.6,2.8,shade)
        taper(add(knee,(-s*7,0)),add(hem,(-s*9,0)),2.8,4.2,shade)
        ln(add(pelvis,(s*10,0)),add(knee,(s*8,0)),1.4,c)
        ln(add(knee,(s*8,0)),add(hem,(s*10,0)),1.6,c)
        ln(add(knee,(-6,0)),add(knee,(5*s,-4)),1,shade)
    dot(hip,21,13,pants)
    # Secondary hair motion follows the shoulder with a small phase delay.
    motion=7*sin(phase-.52)*magnitude-lean*.68
    dot(add(head,(0,-2)),15.9,19,hair,lean*.37)
    if i in (0,2,4):
        tip=add(head,(-18+motion,41+.5*bend))
        root=add(head,(-11,-9))
        middle=add(head,(-22+motion*.58,14))
        taper(root,middle,6,10,hair)
        dot(middle,10,11,hair)
        taper(middle,tip,10,4,hair)
        ln(root,middle,1.4,tint(hair,'C26A75'))
        dot(root,4,4,c)
    else:
        dot(add(head,(2,-18)),9,8,hair)
        dot(add(head,(-4,-17)),7.6,8.5,hair)
        ln(add(head,(-8,-14)),add(head,(8,-14)),2,c)
    ln(add(shoulder,(0,10)),neck,12,tone(skin,.82))
    waist=avg(hip,shoulder,.2)
    taper(shoulder,waist,21.3,16.8,INK)
    taper(waist,hip,17,20.1,'28243D')
    taper(shoulder,waist,9,8,'FFEDDA')
    ln(add(waist,(-17,1)),add(waist,(17,1)),4,INK)
    ln(add(waist,(-3,1)),add(waist,(3,1)),3,'F6C875')
    for s in [-1,1]:
        top=add(shoulder,(s*20,s*lean*.22))
        edge=add(waist,(s*19,2))
        inner=add(waist,(s*7,0))
        collar=add(neck,(s*6,4))
        shape([top,collar,inner,edge],c)
        shape([collar,add(top,(-s*5,7)),add(shoulder,(s*5,16))],tone(c,1.22))
        ln(add(top,(0,6)),edge,2.5,tone(c,.72))
        ln(add(inner,(s*3,-7)),add(edge,(-s*3,-8)),1.3,'F4EEDD')
        dot(top,9,9,c)
    # Small graphic faces, earrings and hairlines remain legible in the crop.
    face=add(head,(lean*.18,1))
    dot(face,12.4,15.8,skin,lean*.36)
    for s in [-1,1]:
        ear=add(face,(12*s,2))
        dot(ear,2.6,3,skin)
        dot(add(ear,(0,4)),1.45,2.4,'FAD08A')
        eye=add(face,(s*5,.12*lean*s))
        ln(add(eye,(-1.8,-.5)),add(eye,(1.9,.1)),1.5,INK)
        ln(add(eye,(-2.1,-3.6)),add(eye,(1.4,-4)),1.1,hair)
    dot(add(face,(0,7.8)),3.2,1.1,'9D3F52')
    ln(add(face,(-.8,3.8)),add(face,(1,4.2)),1.1,tone(skin,.7))
    dot(add(face,(-3,-12)),12.8,6.8,hair,-10)
    dot(add(face,(7,-10)),8.5,5.7,hair,34)
    ln(add(face,(-11,-10)),add(face,(-4,-14)),1.6,tint(hair,'C57571'))
    for s,upper,lower in [(-1,left,lf),(1,right,rf)]:
        top=add(shoulder,(s*19,s*lean*.22))
        elbow=add(top,polar(s*upper,36))
        wrist=add(elbow,polar(s*lower,31))
        hand=add(wrist,polar(s*lower,6.4))
        dot(top,10,10,c)
        taper(top,elbow,10,8.6,c)
        dot(elbow,8.6,8.6,c)
        ln(add(top,normal(top,elbow,6*s)),add(elbow,normal(top,elbow,5*s)),1.9,tone(c,.74))
        taper(elbow,wrist,8.65,5.9,tone(c,.96))
        ln(add(elbow,normal(elbow,wrist,5*s)),add(wrist,normal(elbow,wrist,3*s)),1.6,tone(c,.76))
        for factor in [.7,.8]:
            cuff=avg(elbow,wrist,factor)
            ln(add(cuff,normal(elbow,wrist,5.8)),add(cuff,normal(elbow,wrist,-5.8)),1.55,'F9EBDE')
        ln(wrist,hand,7.1,skin)
        dot(add(hand,normal(wrist,hand,3*s)),2.2,2.2,skin)
        fingers=4.3 if lower<120 else 7.6
        ln(hand,add(hand,polar(s*lower,fingers)),3.6,skin)
    return y0


def frame(t, scene):
    stage=scene.copy()
    # Backlights breathe on the half-second count without moving the camera.
    pulse=(.5+.5*cos(4*pi*t))**3
    beams=stage.copy()
    for s in [-1,1]:
        p=480+s*380
        end=480+s*(192+65*sin(t*.8))
        poly(beams,[(p-8,0),(p+8,0),(end+88,352),(end-88,352)],'FDDABE')
    cv.addWeighted(beams,.06+.045*pulse,stage,.94-.045*pulse,0,stage)
    for i in range(5):
        x,y,k=placement(t,i)
        oval(stage,(x,y-1),63*k,6*k,'352344')
        oval(stage,(x,y-1),39*k,3*k,'271C3D')
    for i in sorted(range(5), key=lambda j:placement(t,j)[1]):
        performer(stage,t,i)
    return cv.resize(stage,(W,H),interpolation=cv.INTER_AREA)


def generate(out):
    out.parent.mkdir(parents=True,exist_ok=True)
    if out.exists():
        raise FileExistsError('Choose a new output file')
    bg=backdrop()
    command=['ffmpeg','-nostdin','-v','error','-xerror','-n','-f','rawvideo','-s',f'{W}x{H}',
             '-pix_fmt','rgb24','-framerate',str(FPS),'-i','pipe:0','-f','lavfi','-i',
             f'anullsrc=r=48000:cl=stereo:d={SECONDS}','-map','0:v','-map','1:a',
             '-vf','scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setsar=1,'
             'setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709',
             '-c:v','libx264','-preset','medium','-crf','14','-bf','0','-threads','4',
             '-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709','-color_range','tv',
             '-video_track_timescale','24000','-movie_timescale','48000',
             '-c:a','aac','-movflags','+faststart',str(out)]
    cv.setNumThreads(2)
    with sp.Popen(command,stdin=sp.PIPE) as pipe:
        for n in range(SECONDS*FPS):
            pipe.stdin.write(frame(n/FPS,bg).tobytes())
    if pipe.returncode:
        raise SystemExit(pipe.returncode)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('output',type=Path)
    generate(cli.parse_args().output)

