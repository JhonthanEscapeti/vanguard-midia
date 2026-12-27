#!/usr/bin/env python3
"""Acha e baixa cenas do YouTube para a parte de baixo do corte. Não custa nada.

  python buscar_cenas.py --procurar "coringa queima dinheiro cena" [--quantos 8]
  python buscar_cenas.py --folha LINK PASTA           quadros do vídeo inteiro, com o tempo escrito
  python buscar_cenas.py --baixar LINK --trecho 1:02-1:10 PASTA_DO_BANCO/cenas/coringa-queima-dinheiro.mp4

A ordem é essa: procurar, olhar a folha para achar o momento e baixar só os
segundos escolhidos, em até 1080p e sem som. O link e o trecho ficam em
origem.csv, na pasta de cima da cena. Usa o mesmo acesso do baixar.py.

Um pedido por vez: muitos ao mesmo tempo fazem o YouTube derrubar o login. Se
outro já estiver rodando, este espera a vez.
"""
import argparse
import csv
import datetime
import fcntl
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np

from baixar import ACESSO

MAXIMO = 20          # segundos por cena


def ytdlp(*args):
    if not ACESSO.exists():
        sys.exit("ERRO: falta o login. O Jhonathan precisa rodar: baixar.py --login")
    fila = open(Path(tempfile.gettempdir()) / "buscar-cenas.fila", "w")
    fcntl.flock(fila, fcntl.LOCK_EX)
    r = subprocess.run([sys.executable, "-m", "yt_dlp", "--remote-components", "ejs:github", "--no-playlist",
                        "--cookies", str(ACESSO), "--no-warnings", "--sleep-requests", "1", *map(str, args)],
                       capture_output=True, text=True)
    time.sleep(3)
    fila.close()
    if r.returncode:
        sys.exit(f"ERRO do YouTube: {r.stderr.strip()[-600:]}")
    return r.stdout


def segundos(t):
    s = 0.0
    for p in t.strip().split(":"):
        s = s * 60 + float(p)
    return s


def procurar(texto, quantos):
    for linha in ytdlp("--flat-playlist", "--dump-json", f"ytsearch{quantos}:{texto}").splitlines():
        d = json.loads(linha)
        print(json.dumps({"titulo": d.get("title"), "canal": d.get("channel"), "segundos": d.get("duration"),
                          "vistas": d.get("view_count"), "link": f"https://www.youtube.com/watch?v={d['id']}"},
                         ensure_ascii=False))


def folha(link, pasta):
    pasta.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        ytdlp("-f", "bv*[height<=360]/b[height<=360]/wv*", "-o", f"{tmp}/v.%(ext)s", link)
        cap = cv2.VideoCapture(str(next(Path(tmp).glob("v.*"))))
        dur = cap.get(cv2.CAP_PROP_FRAME_COUNT) / (cap.get(cv2.CAP_PROP_FPS) or 30)
        quadros = []
        for t in np.linspace(0, max(dur - 0.5, 0), min(60, max(12, int(dur / 2)))):
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
            ok, q = cap.read()
            if not ok:
                continue
            q = cv2.resize(q, (320, 180), interpolation=cv2.INTER_AREA)
            cv2.rectangle(q, (0, 0), (92, 28), (0, 0, 0), -1)
            cv2.putText(q, f"{int(t // 60)}:{t % 60:04.1f}", (5, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 236, 255), 2, cv2.LINE_AA)
            quadros.append(q)
        cap.release()
    if not quadros:
        sys.exit("ERRO: não consegui ler o vídeo")
    quadros += [np.zeros_like(quadros[0])] * (-len(quadros) % 6)
    destino = pasta / f"folha-{link.split('v=')[-1].split('&')[0].split('/')[-1]}.jpg"
    ok, buf = cv2.imencode(".jpg", np.vstack([np.hstack(quadros[i: i + 6]) for i in range(0, len(quadros), 6)]))
    destino.write_bytes(buf.tobytes())
    print(json.dumps({"folha": str(destino), "segundos": round(dur, 1)}, ensure_ascii=False))


def baixar(link, trecho, destino):
    try:
        ini, fim = map(segundos, trecho.split("-"))
    except ValueError:
        sys.exit("ERRO: o trecho é assim: 1:02-1:10")
    if not 1 <= fim - ini <= MAXIMO:
        sys.exit(f"ERRO: a cena precisa ter de 1 a {MAXIMO} segundos")
    if destino.exists():
        sys.exit(f"ERRO: já existe {destino}. Não baixo por cima.")
    destino.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        ytdlp("-f", "bv*[height<=1080]/b[height<=1080]", "-S", "res:1080,vcodec:h264", "--force-keyframes-at-cuts",
              "--download-sections", f"*{ini}-{fim}", "-o", f"{tmp}/c.%(ext)s", link)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(next(Path(tmp).glob("c.*"))), "-an", "-c:v", "libx264",
                        "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p", f"{tmp}/pronta.mp4"], check=True)
        destino.write_bytes(Path(f"{tmp}/pronta.mp4").read_bytes())
    cap = cv2.VideoCapture(str(destino))
    larg, alt = int(cap.get(3)), int(cap.get(4))
    dur = cap.get(cv2.CAP_PROP_FRAME_COUNT) / (cap.get(cv2.CAP_PROP_FPS) or 30)
    cap.release()
    banco = destino.parent.parent
    origem = banco / "origem.csv"
    novo = not origem.exists()
    with origem.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if novo:
            w.writerow(["arquivo", "origem", "link", "licença", "data"])
        w.writerow([destino.relative_to(banco), "YouTube", f"{link} ({trecho})", "sem licença livre", datetime.date.today()])
    print(json.dumps({"cena": str(destino), "largura": larg, "altura": alt, "segundos": round(dur, 1),
                      "aviso": "menos de 720p: procure outra" if alt < 720 and larg < 1280 else None}, ensure_ascii=False))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    acao = ap.add_mutually_exclusive_group(required=True)
    acao.add_argument("--procurar", metavar="TEXTO")
    acao.add_argument("--folha", metavar="LINK")
    acao.add_argument("--baixar", metavar="LINK")
    ap.add_argument("destino", nargs="?", type=Path)
    ap.add_argument("--quantos", type=int, default=8)
    ap.add_argument("--trecho", metavar="INI-FIM")
    o = ap.parse_args()
    if o.procurar:
        procurar(o.procurar, o.quantos)
    elif not o.destino:
        ap.error("falta o destino")
    elif o.folha:
        folha(o.folha, o.destino)
    elif not o.trecho:
        ap.error("falta o --trecho")
    else:
        baixar(o.baixar, o.trecho, o.destino)
