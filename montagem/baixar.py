#!/usr/bin/env python3
"""Baixa um vídeo do YouTube na maior qualidade que ele tiver, até 4K.

  python baixar.py --login                 uma vez, rodado pelo Jhonathan no Terminal
  python baixar.py LINK pasta/do/video     grava pasta/do/video/original/original.mp4

O --login lê só o perfil do Chrome chamado "Cortes", que tem a conta secundária
do YouTube, e guarda o acesso em .youtube-cookies.txt. Esse arquivo vale como
senha dessa conta: não mostre, não copie e não suba para o GitHub.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ACESSO = RAIZ / ".youtube-cookies.txt"
CHROME = Path.home() / "Library/Application Support/Google/Chrome"
VIDEO_LOGIN = "https://www.youtube.com/watch?v=dbnOc1saN5k"


def ytdlp(*args):
    return subprocess.run([sys.executable, "-m", "yt_dlp", "--remote-components", "ejs:github",
                           "--no-playlist", *map(str, args)]).returncode


def achar_perfil(nome, chrome=CHROME):
    try:
        perfis = json.loads((chrome / "Local State").read_text(encoding="utf-8"))["profile"]["info_cache"]
    except (OSError, KeyError, ValueError):
        sys.exit("ERRO: não achei os perfis do Chrome neste Mac.")
    achados = [p for p, d in perfis.items() if d.get("name", "").strip().lower() == nome.lower()]
    if len(achados) != 1:
        sys.exit(f'ERRO: preciso de um perfil do Chrome chamado "{nome}", e achei {len(achados)}. '
                 "Não uso outro perfil, para não ler os teus logins.")
    return achados[0]


def entrar(nome):
    perfil = achar_perfil(nome)
    novo = ACESSO.with_suffix(".novo")
    novo.unlink(missing_ok=True)
    os.umask(0o077)
    cod = ytdlp("--cookies-from-browser", f"chrome:{perfil}", "--cookies", novo, "--simulate", "--quiet", VIDEO_LOGIN)
    logado = novo.exists() and "\tLOGIN_INFO\t" in novo.read_text(encoding="utf-8")
    if cod or not logado:
        novo.unlink(missing_ok=True)
        sys.exit("ERRO: o YouTube não liberou. " + ("Veja a mensagem acima." if logado
                 else f'Confira se a conta está logada no youtube.com, no perfil "{nome}".'))
    novo.replace(ACESSO)
    print("Pronto. O acesso da conta secundária está salvo e o YouTube liberou o vídeo de teste.")


def baixar(link, pasta):
    if not ACESSO.exists():
        sys.exit("ERRO: falta o login. O Jhonathan precisa rodar: baixar.py --login")
    destino = Path(pasta) / "original" / "original.mp4"
    if destino.exists():
        sys.exit(f"ERRO: já existe {destino}. Não baixo por cima.")
    destino.parent.mkdir(parents=True, exist_ok=True)
    # "lang" primeiro garante o áudio original, e não uma dublagem do YouTube.
    # VP9 antes de AV1: o chip M2 abre VP9 por hardware e AV1 não.
    if ytdlp("--cookies", ACESSO, "-f", "bv*+ba/b", "-S", "lang,res:2160,vcodec:vp9,acodec:aac",
             "--merge-output-format", "mp4", "--remux-video", "mp4", "-o", destino, link):
        sys.exit("ERRO: o download falhou. Se o YouTube pediu login, a conta precisa entrar de novo com --login.")
    info = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height,codec_name:format=duration,size", "-of", "json", str(destino)],
        capture_output=True, text=True, check=True).stdout)
    v, f = info["streams"][0], info["format"]
    print(json.dumps({"arquivo": str(destino), "largura": v["width"], "altura": v["height"], "codec": v["codec_name"],
                      "minutos": round(float(f["duration"]) / 60, 1), "gb": round(int(f["size"]) / 1e9, 2)},
                     ensure_ascii=False))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("link", nargs="?")
    ap.add_argument("pasta", nargs="?")
    ap.add_argument("--login", action="store_true")
    ap.add_argument("--perfil", default="Cortes", help="nome do perfil do Chrome com a conta secundária")
    o = ap.parse_args()
    if o.login:
        entrar(o.perfil)
    elif o.link and o.pasta:
        baixar(o.link, o.pasta)
    else:
        ap.error("diga o LINK e a pasta do vídeo, ou use --login")
