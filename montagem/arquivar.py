#!/usr/bin/env python3
"""Leva um vídeo terminado para o Google Drive e, só depois de conferir, libera espaço no Mac.

  python arquivar.py pasta/do/video "pasta/do/Drive/Cortes"            copia e confere
  python arquivar.py pasta/do/video "pasta/do/Drive/Cortes" --apagar   confere de novo e apaga do Mac

No Drive fica: Prontos/<video>/ com os aprovados e Arquivo/<video>/ com o
original, a transcrição, os planos e as imagens. As versões que não foram
aprovadas não sobem.

A conferência compara o conteúdo de cada arquivo com a cópia na pasta do Drive.
Ela não enxerga se o Google já terminou de enviar para a nuvem: antes de usar
--apagar, confirme no app do Drive que a sincronização acabou.
"""
import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

DESTINOS = {"aprovados": "Prontos", "original": "Arquivo", "imagens": "Arquivo", "planos": "Arquivo"}
SOLTOS = ("transcricao.json", "transcricao.txt", "lista-de-cortes.md", "andamento.md")


def soma(arq):
    h = hashlib.sha256()
    with open(arq, "rb") as f:
        while bloco := f.read(1 << 20):
            h.update(bloco)
    return h.hexdigest()


def pares(video, drive):
    for sub, area in DESTINOS.items():
        for a in sorted((video / sub).rglob("*")):
            if a.is_file() and not a.name.startswith("."):
                rel = a.relative_to(video / sub)
                base = drive / area / video.name
                yield a, (base / rel if area == "Prontos" else base / sub / rel)
    for nome in SOLTOS:
        if (video / nome).is_file():
            yield video / nome, drive / "Arquivo" / video.name / nome


def main():
    ap = argparse.ArgumentParser(description="Arquiva um vídeo terminado no Google Drive.")
    ap.add_argument("video", type=Path)
    ap.add_argument("drive", type=Path)
    ap.add_argument("--apagar", action="store_true")
    o = ap.parse_args()
    video, drive = o.video.expanduser().resolve(), o.drive.expanduser().resolve()
    if not (video / "aprovados").is_dir():
        sys.exit(f"ERRO: {video} não parece a pasta de um vídeo (falta 'aprovados')")
    if not drive.is_dir():
        sys.exit(f"ERRO: a pasta do Drive não existe: {drive}")
    if drive == video or video in drive.parents:
        sys.exit("ERRO: a pasta do Drive está dentro da pasta do vídeo")
    lista = list(pares(video, drive))
    if not any(a.is_relative_to(video / "aprovados") for a, _ in lista):
        sys.exit("ERRO: nenhum corte em 'aprovados'. Nada foi copiado.")
    diferentes, bytes_ = [], 0
    for a, b in lista:
        if not o.apagar and not (b.exists() and b.stat().st_size == a.stat().st_size and soma(a) == soma(b)):
            b.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(a, b)
        if not b.exists() or soma(a) != soma(b):
            diferentes.append(str(a))
        bytes_ += a.stat().st_size
    if diferentes:
        sys.exit("ERRO: a cópia não bate com o original, nada foi apagado:\n" + "\n".join(diferentes))
    if o.apagar:
        shutil.rmtree(video)
    print(json.dumps({"ok": True, "arquivos": len(lista), "MB": round(bytes_ / 1e6, 1), "apagado_do_mac": o.apagar}))


if __name__ == "__main__":
    main()
