"""Build an annotated side-by-side preview from the sample and a real full.py output."""
from pathlib import Path
import argparse
import csv
import subprocess as sp

import cv2
import numpy as np

SRC = Path(__file__).resolve().with_name('source.mp4')
FF = ['ffmpeg', '-v', 'error', '-xerror', '-nostdin', '-n']


def header(index, zoom):
    out = np.empty((64,1600,3), np.uint8)
    out[:] = (22,19,47)
    for base,title,accent in [(0,'Original',(196,195,223)),(800,'Dance Director',(109,239,205))]:
        cv2.circle(out,(base+32,30),6,accent,-1,cv2.LINE_AA)
        cv2.putText(out,title,(base+54,39),cv2.FONT_HERSHEY_DUPLEX,.82,
                    (249,245,242),1,cv2.LINE_AA)
        stamp=f'{index/24:05.2f} s' if not base else f'{float(zoom):.2f} x'
        cv2.putText(out,stamp,(base+650,39),cv2.FONT_HERSHEY_DUPLEX,.75,accent,1,cv2.LINE_AA)
        cv2.line(out,(base,61),(base+round(799*(index+1)/288),61),accent,3)
    return out


def build(render, out, webp=True):
    with (render/'轨迹.csv').open(encoding='utf-8') as f:
        rows=list(csv.DictReader(f))
    if len(rows)!=288:
        raise ValueError('Use the 12-second example at its original frame rate')
    out.mkdir(exist_ok=False,parents=True)
    paired=out/'comparison.mp4'
    inputs=['-f','rawvideo','-pix_fmt','rgb24','-s','1600x64','-framerate','24','-i','pipe:0',
            '-i',str(SRC),'-i',str(render/'运镜.mp4')]
    graph=('[0:v]scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setsar=1[head];'
           '[1:v]scale=800:450:flags=lanczos,setsar=1[left];'
           '[2:v]scale=800:450:flags=lanczos,setsar=1[right];'
           '[left][right]hstack=shortest=1[body];'
           '[head][body]vstack=shortest=1,drawbox=x=798:y=0:w=4:h=ih:color=0x16132f:t=fill,'
           'setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709[pair]')
    args=['-filter_complex_threads','4','-filter_complex',graph,'-map','[pair]','-map','1:a:0',
          '-map_metadata','-1','-map_chapters','-1','-c:v','libx264','-crf','16',
          '-pix_fmt','yuv420p','-threads:v','4','-preset','medium','-bf','0',
          '-c:a','copy','-video_track_timescale','24000','-movie_timescale','48000',
          '-movflags','+faststart',str(paired)]
    with sp.Popen(FF+inputs+args,stdin=sp.PIPE) as process:
        for i,row in enumerate(rows):
            process.stdin.write(header(i,row['zoom']).tobytes())
    if process.returncode:
        raise SystemExit(process.returncode)
    if webp:
        sp.run(FF+['-i',str(paired),'-an','-vf','fps=12,scale=960:308:flags=lanczos',
                   '-c:v','libwebp_anim','-quality','78','-loop','0',str(out/'preview.webp')],check=True)
    print('Open',paired)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('render',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--no-webp',action='store_true')
    args=parser.parse_args()
    build(args.render,args.output,not args.no_webp)

