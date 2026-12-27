#!/usr/bin/env python3
"""Acha e baixa cenas para a parte de baixo do corte, no YouTube (de graça) ou no TikTok (centavos).

  python buscar_cenas.py --procurar "coringa queima dinheiro cena" [--quantos 8]
  python buscar_cenas.py --folha LINK PASTA           quadros do vídeo inteiro, com o tempo escrito
  python buscar_cenas.py --baixar LINK --trecho 1:02-1:10 PASTA_DO_BANCO/cenas/coringa-queima-dinheiro.mp4

  python buscar_cenas.py --tiktok buscas.json PASTA_DO_VIDEO/opcoes/corte-NN-cenas [--teto 0.20]
  python buscar_cenas.py --recortar VIDEO.mp4 --trecho 0:03-0:10 [--caixa 0,420,1080,1500] CENA.mp4

No YouTube a ordem é essa: procurar, olhar a folha para achar o momento e baixar só os
segundos escolhidos, em até 1080p e sem som. O link e o trecho ficam em
origem.csv, na pasta de cima da cena. Usa o mesmo acesso do baixar.py.

No TikTok, buscas.json é uma lista: [{"nome": "ze-pequeno", "buscas": ["zé pequeno cidade
de deus cena"], "por_busca": 6}]. Ele baixa os vídeos pela Apify, em até 1080p (menos de
US$ 0,01 cada), e gera uma folha por nome, com uma linha de quadros por vídeo. Depois,
--recortar tira só os segundos bons. A --caixa (esquerda, topo, direita, base, em px do
vídeo) corta fora o texto e a moldura em volta da cena.

Um pedido ao YouTube por vez: muitos ao mesmo tempo fazem o YouTube derrubar o login. Se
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
import urllib.request
from pathlib import Path

import cv2
import numpy as np

from baixar import ACESSO
from buscar_imagens import rodar
from transcrever import ler_chave

MAXIMO = 20          # segundos por cena
TIKTOK = "xmolodtsov~tiktok-search-scraper"
MAX_BYTES = 64 * 1024 * 1024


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


def limites(trecho):
    try:
        ini, fim = map(segundos, trecho.split("-"))
    except ValueError:
        sys.exit("ERRO: o trecho é assim: 1:02-1:10")
    if not 1 <= fim - ini <= MAXIMO:
        sys.exit(f"ERRO: a cena precisa ter de 1 a {MAXIMO} segundos")
    return ini, fim


def registrar(destino, origem_nome, link):
    """Anota a cena em origem.csv e mostra o tamanho dela."""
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
        w.writerow([destino.relative_to(banco), origem_nome, link, "sem licença livre", datetime.date.today()])
    print(json.dumps({"cena": str(destino), "largura": larg, "altura": alt, "segundos": round(dur, 1),
                      "aviso": "pequena demais: vai ficar borrada" if larg < 700 or alt < 400 else None}, ensure_ascii=False))


def baixar(link, trecho, destino):
    ini, fim = limites(trecho)
    if destino.exists():
        sys.exit(f"ERRO: já existe {destino}. Não baixo por cima.")
    destino.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        ytdlp("-f", "bv*[height<=1080]/b[height<=1080]", "-S", "res:1080,vcodec:h264", "--force-keyframes-at-cuts",
              "--download-sections", f"*{ini}-{fim}", "-o", f"{tmp}/c.%(ext)s", link)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(next(Path(tmp).glob("c.*"))), "-an", "-c:v", "libx264",
                        "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p", f"{tmp}/pronta.mp4"], check=True)
        destino.write_bytes(Path(f"{tmp}/pronta.mp4").read_bytes())
    registrar(destino, "YouTube", f"{link} ({trecho})")


def endereco(valor):
    """Primeiro link https dentro do registro do arquivo salvo pela Apify."""
    if isinstance(valor, str):
        return valor if valor.startswith("https://") else None
    if isinstance(valor, dict):
        valor = [valor[k] for k in sorted(valor, key=lambda k: "url" not in k.lower())]
    return next((u for u in map(endereco, valor) if u), None) if isinstance(valor, list) else None


def faixa_de_quadros(video, titulo, quantos=9, alt=300):
    cap = cv2.VideoCapture(str(video))
    dur = cap.get(cv2.CAP_PROP_FRAME_COUNT) / (cap.get(cv2.CAP_PROP_FPS) or 30)
    quadros = []
    for t in np.linspace(0.2, max(dur - 0.5, 0.2), quantos):
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, q = cap.read()
        q = q if ok else np.zeros((alt, alt, 3), np.uint8)
        esc = min(alt / q.shape[0], 260 / q.shape[1])
        q = cv2.resize(q, None, fx=esc, fy=esc, interpolation=cv2.INTER_AREA)
        tela = np.full((alt + 28, 264, 3), 24, np.uint8)
        y, x = (alt - q.shape[0]) // 2, (264 - q.shape[1]) // 2
        tela[y: y + q.shape[0], x: x + q.shape[1]] = q
        cv2.putText(tela, f"{int(t // 60)}:{t % 60:04.1f}", (8, alt + 21), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 236, 255), 2, cv2.LINE_AA)
        quadros.append(tela)
    cap.release()
    linha = np.hstack(quadros)
    cabeca = np.full((34, linha.shape[1], 3), 60, np.uint8)
    cv2.putText(cabeca, titulo, (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2, cv2.LINE_AA)
    return np.vstack([cabeca, linha])


def tiktok(arquivo, pasta, teto):
    buscas = json.loads(arquivo.read_text(encoding="utf-8"))
    if (pasta / "cenas.csv").exists():
        sys.exit(f"ERRO: {pasta} já tem uma busca. Use outra pasta.")
    chave = ler_chave()
    porque = {t.strip().lower(): b for b in buscas for t in b["buscas"]}
    por = max(b.get("por_busca", 6) for b in buscas)
    itens, custo = rodar(TIKTOK, {"keywords": list(porque), "maxItemsPerKeyword": por, "maxItems": por * len(porque),
                                  "downloadVideos": True, "videoQuality": "1080p", "includeSearchKeywords": True}, teto, chave)
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "resposta.json").write_text(json.dumps(itens, ensure_ascii=False), encoding="utf-8")
    linhas, faixas, falhas = [], {}, 0
    for i in itens:
        b, link = porque.get(str(i.get("keyword", "")).strip().lower()), endereco(i.get("videoFile"))
        if not b or not link:
            falhas += 1
            continue
        nome = b["nome"]
        n = len(faixas.setdefault(nome, [])) + 1
        destino = pasta / nome / f"{n:02d}.mp4"
        destino.parent.mkdir(exist_ok=True)
        try:
            # o arquivo fica no armazenamento da própria Apify; a chave só vai para lá
            cab = {"Authorization": f"Bearer {chave}"} if link.startswith("https://api.apify.com/") else {}
            with urllib.request.urlopen(urllib.request.Request(link, headers=cab), timeout=60) as r:
                bruto = r.read(MAX_BYTES + 1)
        except OSError:
            falhas += 1
            continue
        if len(bruto) > MAX_BYTES:
            falhas += 1
            continue
        destino.write_bytes(bruto)
        cap = cv2.VideoCapture(str(destino))
        larg, alt = int(cap.get(3)), int(cap.get(4))
        cap.release()
        if not larg:
            falhas += 1
            continue
        faixas[nome].append(faixa_de_quadros(destino, f"{nome} {n:02d}   {larg}x{alt}"))
        linhas.append([nome, n, i.get("postPage") or i.get("url") or "", larg, alt, destino.relative_to(pasta)])
    for nome, fs in faixas.items():
        if fs:
            ok, buf = cv2.imencode(".jpg", np.vstack(fs), [cv2.IMWRITE_JPEG_QUALITY, 85])
            (pasta / f"folha-{nome}.jpg").write_bytes(buf.tobytes())
    with (pasta / "cenas.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["nome", "numero", "link", "largura", "altura", "arquivo"])
        w.writerows(linhas)
    print(json.dumps({"ok": bool(linhas), "videos": {n: len(f) for n, f in faixas.items()}, "sem_video": falhas,
                      "custo_usd": round(custo, 4)}, ensure_ascii=False))


def recortar(video, trecho, caixa, destino):
    ini, fim = limites(trecho)
    if destino.exists():
        sys.exit(f"ERRO: já existe {destino}. Não gravo por cima.")
    filtro = []
    if caixa:
        x0, y0, x1, y1 = (int(float(v)) // 2 * 2 for v in caixa.split(","))
        filtro = ["-vf", f"crop={x1 - x0}:{y1 - y0}:{x0}:{y0}"]
    destino.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-ss", str(ini), "-t", str(fim - ini), "-i", str(video), *filtro, "-an",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p", str(destino)], check=True)
    lista, link = video.parent.parent / "cenas.csv", ""
    if lista.exists():
        link = next((d["link"] for d in csv.DictReader(lista.open(encoding="utf-8"))
                     if d["arquivo"] == str(video.relative_to(lista.parent))), "")
    registrar(destino, "TikTok" if link else "vídeo do Mac", f"{link or video} ({trecho})")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    acao = ap.add_mutually_exclusive_group(required=True)
    acao.add_argument("--procurar", metavar="TEXTO")
    acao.add_argument("--folha", metavar="LINK")
    acao.add_argument("--baixar", metavar="LINK")
    acao.add_argument("--tiktok", type=Path, metavar="BUSCAS.json")
    acao.add_argument("--recortar", type=Path, metavar="VIDEO")
    ap.add_argument("--teto", type=float, default=0.20, help="gasto máximo em dólares, no TikTok")
    ap.add_argument("--caixa", metavar="X0,Y0,X1,Y1")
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
    elif o.tiktok:
        tiktok(o.tiktok, o.destino, o.teto)
    elif not o.trecho:
        ap.error("falta o --trecho")
    elif o.recortar:
        recortar(o.recortar, o.trecho, o.caixa, o.destino)
    else:
        baixar(o.baixar, o.trecho, o.destino)
