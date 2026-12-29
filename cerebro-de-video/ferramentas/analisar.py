"""Uso: python3 analisar.py video.mp4 pasta_de_saida
Gera dados.json (técnica, volume, trocas de plano) e folhas de quadros (1 por segundo, 30 por folha).
Precisa de ffmpeg e ffprobe. Troca de plano é estimativa: corte suave pode escapar e efeito forte pode contar a mais."""
import json, re, subprocess, sys
from pathlib import Path
v, out = sys.argv[1], Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
run = lambda *a: subprocess.run(a, capture_output=True, text=True, check=True)
p = json.loads(run("ffprobe","-v","error","-show_streams","-show_format","-of","json",v).stdout)
vs = next(s for s in p["streams"] if s["codec_type"]=="video")
audio = any(s["codec_type"]=="audio" for s in p["streams"])
dur = float(p["format"]["duration"])
e = run("ffmpeg","-hide_banner","-i",v,"-an","-vf","select='gt(scene,0.25)',showinfo","-f","null","-").stderr
cuts = [round(float(x),2) for x in re.findall(r"pts_time:([\d.]+)", e)]
# transicao de 2 quadros (folha branca) conta como uma troca so
unicos = []
for c in cuts:
    if not unicos or c - unicos[-1] > 0.15: unicos.append(c)
cuts = unicos
lufs = None
if audio:
    e = run("ffmpeg","-hide_banner","-i",v,"-vn","-af","ebur128","-f","null","-").stderr
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", e); lufs = float(m[-1]) if m else None
pts = [0]+cuts+[dur]
d = dict(duracao_s=round(dur,2), largura=vs["width"], altura=vs["height"], fps=vs["avg_frame_rate"], volume_lufs=lufs,
  trocas=cuts, trocas_por_minuto=round(len(cuts)/dur*60,1), plano_mais_longo_s=round(max(b-a for a,b in zip(pts,pts[1:])),2))
(out/"dados.json").write_text(json.dumps(d,indent=1))
run("ffmpeg","-v","error","-y","-i",v,"-vf","fps=1,scale=240:-2,tile=6x5:padding=4","-q:v","4",str(out/"quadros-%02d.jpg"))
print(json.dumps(d))
