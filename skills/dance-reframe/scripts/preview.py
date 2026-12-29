"""Render a short, manually planned group-dance camera move and aligned reference."""
import argparse
import csv
import json
import math
import subprocess as sp
from fractions import Fraction
from tempfile import TemporaryDirectory
import media_input
from media_input import SDR, TAG_NAMES
from pathlib import Path
import cv2
import numpy as np

import roll
from scipy.interpolate import PchipInterpolator


def probe(src, *args):
    return sp.check_output(['ffprobe','-v','error',*args,str(src)])


def verify_pair(movie, ref, size, count, fps, has_audio):
    """Check the decoded frames, presentation grid and the shared cut of the soundtrack."""
    rate = Fraction(str(fps)).limit_denominator(1_000_000)
    baseline = None
    for path in (movie, ref):
        streams = media_input.probe(path, '-count_frames', '-show_streams')['streams']
        video = [s for s in streams if s['codec_type'] == 'video']
        audio = [s for s in streams if s['codec_type'] == 'audio']
        if len(video) != 1 or len(audio) != int(has_audio):
            raise ValueError('Unexpected preview stream count')
        v = video[0]
        tick = Fraction(v['time_base'])
        packets = media_input.probe(path, '-select_streams', 'v:0',
                                    '-show_entries', 'packet=pts,duration')['packets']
        pts = sorted(p['pts'] for p in packets)
        if ([v['width'], v['height']] != list(size) or v.get('start_pts') != 0
                or int(v.get('nb_read_frames', 0)) != count or len(pts) != count
                or v['duration_ts'] * tick * rate != count
                or any(t * tick * rate != i for i, t in enumerate(pts))
                or any(p.get('duration', 0) * tick * rate != 1 for p in packets)):
            raise ValueError('Preview frame count, size, clock or endpoint mismatch')
        if audio:
            a = audio[0]
            sound = media_input.probe(path, '-select_streams', 'a:0', '-show_data_hash', 'sha256',
                                      '-show_entries', 'packet=pts,dts,duration,data_hash:packet_side_data')['packets']
            clock = Fraction(a['time_base'])
            end = a['duration_ts']
            if (a['codec_name'] != 'aac' or a.get('start_pts') != 0 or not sound
                    or abs(end * clock - count / rate) * int(a['sample_rate']) > 1
                    or any(not s.get('data_hash') or s.get('duration', 0) <= 0 for s in sound)
                    or any(p['pts'] + p['duration'] != q['pts'] for p,q in zip(sound, sound[1:]))
                    or not sound[-1]['pts'] < end <= sound[-1]['pts'] + sound[-1]['duration']):
                raise ValueError('Missing or incomplete preview audio')
            current = (clock, end, a['sample_rate'], a['channels'], sound)
            if baseline is not None and current != baseline:
                raise ValueError('Preview AAC packet or clock mismatch')
            baseline = current
        sp.run(['ffmpeg','-nostdin','-v','error','-xerror','-i',str(path),
                '-map','0:v:0','-map','0:a:0?','-f','null','-'], check=True)
    return dict(frames=count, fps=str(rate), size=list(size), first_pts=0,
                video_end_seconds=float(count/rate), full_decode=True,
                audio='matching AAC' if has_audio else 'no audio in source',
                audio_packets=len(baseline[-1]) if baseline else 0)


def render(src, plan, dest):
    p = json.loads(plan.read_text(encoding='utf-8-sig'))
    meta = json.loads(probe(src,'-show_streams','-of','json'))['streams']
    video = next(m for m in meta if m['codec_type']=='video')
    w,h = video['width'],video['height']
    if [w,h] != p['size'] or w%2 or h%2 or video['pix_fmt']!='yuv420p':
        raise ValueError('Check source dimensions and 8-bit 4:2:0 format')
    if tuple(video.get(k) for k in TAG_NAMES) != SDR:
        raise ValueError('Use prepare.py first. Preview needs explicit limited BT.709 tags')
    if (video.get('field_order') != 'progressive' or float(video.get('tags', {}).get('rotate', 0))
        or video.get('sample_aspect_ratio','1:1') not in ('1:1','N/A')
        or any(m.get('rotation',0) or 'displaymatrix' in m for m in video.get('side_data_list',[]))
        or any(float(m.get('start_time',0)) != 0 for m in meta if m['codec_type'] in ('audio','video'))):
        raise ValueError('Requires zero origin, square pixels, progressive scan and no display transform. Check prepare.py.')
    start, duration, fps = p['start'],p['duration'],p['fps']
    if type(fps) not in (int, float) or not math.isfinite(fps) or fps <= 0:
        raise ValueError('Preview needs numeric fps (e.g. 24). For a source_pts plan, use '
                         'director.py render or full.py. See examples/short.json for a preview plan.')
    n = round(duration*fps)
    if start<0 or n<1 or abs(n-duration*fps)>1e-6:
        raise ValueError('Invalid duration or fps')
    pts = np.sort(np.fromstring(probe(src,'-select_streams','v:0','-show_entries','packet=pts_time',
                                      '-of','csv=p=0'),sep=' '))
    i = int(np.argmin(abs(pts-start)))
    actual = pts[i:i+n]
    if len(actual)!=n or np.max(abs(actual-start-np.arange(n)/fps))>0.501/fps:
        raise ValueError('Source timing diverges by more than half a frame. Use a timestamp-aware workflow.')
    seek = 0 if not i else (pts[i]+pts[i-1])/2
    roll.aspect(p, video)
    key = np.array(p['keys'],dtype=float)
    if key[0,0]!=0 or abs(key[-1,0]-duration)>1e-9 or min(key[:,1])<1:
        raise ValueError('Need first and final keys, zoom >= 1')
    key[:,1] = 1/key[:,1]
    lens = PchipInterpolator(key[:,0],key[:,1:4],axis=0)(np.arange(n)/fps)
    scale, cx, bottom = lens.T
    boxes = np.column_stack((cx-w*scale/2,bottom-h*scale,cx+w*scale/2,bottom))
    if not np.isfinite(boxes).all() or boxes.min() < -1e-6 or (boxes-[w,h,w,h]).max()>1e-6:
        raise ValueError('Plan exceeds source edges')
    angles = None
    if 'roll' in p:
        from review import evaluate
        boxes = evaluate(p, np.arange(n)/fps)
        if p['roll']:
            angles = roll.degrees(p, np.arange(n)/fps)
    if p.get('checks'):
        from review import protect
        protect(p, np.arange(n)/fps, boxes, actual)
    dest.mkdir(parents=True,exist_ok=True)
    names = ('运镜.mp4','原幅.mp4','轨迹.csv','verification.json')
    if any((dest/name).exists() or (dest/name).is_symlink() for name in names):
        raise FileExistsError('Select an unused output folder')
    audio = next((s for s in meta if s['codec_type']=='audio'), None)
    with TemporaryDirectory(dir=dest) as staging:
        movie, ref, log, report = [Path(staging)/name for name in names]
        encode(src, movie, ref, log, start, duration, fps, n, w, h, seek, i, actual,
               scale, boxes, audio, angles)
        result = verify_pair(movie, ref, [w,h], n, fps, audio is not None)
        report.write_text(json.dumps(result, indent=2), encoding='utf-8')
        for path in (movie, ref, log, report):
            path.rename(dest/path.name)
        print('Verified both previews:', result)
        return result


def encode(src, movie, ref, log, start, duration, fps, n, w, h, seek, i, actual,
           scale, boxes, audio, angles=None):
    rate = Fraction(str(fps)).limit_denominator(1_000_000)
    movie_hz = math.lcm(rate.numerator, int(audio['sample_rate']) if audio else 1)
    if movie_hz > 2147483647:
        raise ValueError('Combined time base is too large for MP4')
    ff = ['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-n']
    inp = ['-ss',f'{seek:.7f}','-threads','4','-i',str(src)]
    enc = ['-t',str(duration),'-c:v','libx264','-crf','15','-preset','veryfast','-threads','6',
           '-movie_timescale',str(movie_hz),'-video_track_timescale',str(rate.numerator),
           '-map_metadata','-1','-map_chapters','-1','-pix_fmt','yuv420p','-colorspace','bt709',
           '-color_primaries','bt709','-color_trc','bt709','-color_range','tv','-movflags','+faststart']
    tags = 'setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709'
    dec_cmd = ff+inp+['-map','0:v:0','-an','-frames:v',str(n),'-fps_mode','passthrough',
                       '-pix_fmt','yuv420p','-f','rawvideo','pipe:1']
    enc_cmd = ff+['-f','rawvideo','-pix_fmt','yuv420p','-s',f'{w}x{h}','-framerate',str(rate),'-i','pipe:0',
                  '-ss',str(start),'-t',str(duration),'-i',str(src),'-map','0:v','-map','1:a:0?',
                  '-vf','setsar=1,'+tags,'-c:a','aac','-b:a','256k']+enc+[str(movie)]
    area = w*h
    cv2.setNumThreads(5)
    print('Frames:',n,'first index:',i,'max time error (ms):',max(abs(actual-start-np.arange(n)/fps))*1000,flush=True)
    with log.open('x',newline='',encoding='utf-8') as file, sp.Popen(dec_cmd,stdout=sp.PIPE) as dec, sp.Popen(enc_cmd,stdin=sp.PIPE) as encproc:
        table = csv.writer(file)
        table.writerow(['frame','time','source_pts','zoom','left','top','right','bottom']
                       + (['roll_cw_deg'] if angles is not None else []))
        for j,(x,y,r,b) in enumerate(boxes):
            raw = dec.stdout.read(area*3//2)
            if len(raw)!=area*3//2:
                raise EOFError(j)
            s = scale[j]
            for offset,d in [(0,1),(area,2),(area+area//4,2)]:
                plane = np.frombuffer(raw,np.uint8,area//(d*d),offset).reshape(h//d,w//d)
                if angles is not None and angles[j]:
                    mat = roll.inverse(boxes[j]/d, w//d, h//d, angles[j])
                else:
                    mat = np.array([[s,0,x/d+(s-1)/2],[0,s,y/d+(s-1)/2]])
                out = cv2.warpAffine(plane,mat,(w//d,h//d),flags=cv2.INTER_CUBIC|cv2.WARP_INVERSE_MAP,
                                     borderMode=cv2.BORDER_REPLICATE)
                encproc.stdin.write(memoryview(out))
            table.writerow([j,round(j/fps,7),actual[j],round(1/s,6),*boxes[j].round(4)]
                           + ([round(float(angles[j]), 7)] if angles is not None else []))
        encproc.stdin.close()
        if dec.wait() or encproc.wait():
            raise RuntimeError('Preview failed')
    sp.run(ff+inp+['-i',str(movie),'-map','0:v:0','-map','1:a:0?','-c:a','copy',
                   '-vf',f'trim=end_frame={n},settb={rate.denominator}/{rate.numerator},setpts=N,setsar=1,{tags}',
                   '-r',str(rate)]+enc+[str(ref)],check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'plan', 'destination'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        render(args.source.resolve(strict=True), args.plan.resolve(strict=True), args.destination.resolve())
    except (ValueError, FileExistsError) as exc:
        parser.error(str(exc))
