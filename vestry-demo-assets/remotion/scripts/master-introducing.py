"""Two-pass audio mastering; preserve the rendered video bitstream."""
from pathlib import Path
import subprocess,json,re,sys
import imageio_ffmpeg
root=Path(__file__).resolve().parents[1]
src=Path(sys.argv[1]).resolve()
out=Path(sys.argv[2]).resolve()
ff=imageio_ffmpeg.get_ffmpeg_exe()
scan=subprocess.run([ff,'-hide_banner','-i',str(src),'-vn','-af','loudnorm=I=-17.6:TP=-2:LRA=8.6:print_format=json','-f','null','-'],capture_output=True,text=True,check=True)
d=json.loads(re.findall(r'\{\s*"input_i".*?\}',scan.stderr,re.S)[-1])
flt=f"loudnorm=I=-17.6:TP=-2:LRA=8.6:measured_I={d['input_i']}:measured_TP={d['input_tp']}:measured_LRA={d['input_lra']}:measured_thresh={d['input_thresh']}:offset={d['target_offset']}:linear=true:print_format=json"
p=subprocess.run([ff,'-y','-hide_banner','-i',str(src),'-map','0:v:0','-map','0:a:0','-c:v','copy','-af',flt,'-c:a','aac','-b:a','256k','-ar','48000','-movflags','+faststart',str(out)],capture_output=True,text=True,check=True)
(root/'out/introducing-vestry/audio-mastering.json').write_text(json.dumps({'before':d,'after':json.loads(re.findall(r'\{\s*"input_i".*?\}',p.stderr,re.S)[-1]),'target':'-17.6 LUFS, -2 dBTP, source reference measured at -17.63 LUFS'},indent=2))
print(out)
