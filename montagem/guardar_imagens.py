#!/usr/bin/env python3
"""Guarda no banco todas as opções de uma busca e copia o banco para o Google Drive.

  python guardar_imagens.py --opcoes PASTA_DO_VIDEO/opcoes/corte-NN     põe as opções no banco
  python guardar_imagens.py --drive "pasta/do/Drive/Cortes/Imagens"     copia o que falta no Drive

Os dois podem ir na mesma linha. As opções entram em imagens/a-escolher/ASSUNTO/, e
cada uma ganha uma linha em origem.csv com o link e a licença. Nada em a-escolher/
vai para um corte antes de o Jhonathan escolher; a escolhida é copiada para a pasta
do assunto. A mesma imagem não entra duas vezes. Este programa nunca apaga nada.
"""
import argparse
import csv
import datetime
import json
import shutil
import sys
from pathlib import Path

from arquivar import soma

BANCO = Path("~/OpenBot/Shared/Cortes/imagens").expanduser()
CAMPOS = ["arquivo", "origem", "link", "licença", "data"]
FOTOS = {".jpg", ".jpeg", ".png", ".webp"}
CENAS = {".mp4", ".mov", ".webm", ".mkv"}
FICHAS = ("origem.csv", "catalogo.csv", "catalogo.md")     # mudam sempre: são copiadas toda vez


def fotos(pasta, tipos=FOTOS):
    return [a for a in sorted(pasta.rglob("*")) if a.is_file() and a.suffix.lower() in tipos and not a.name.startswith(".")]


def guardar(opcoes, banco):
    lista = opcoes / "opcoes.csv"
    if not lista.exists():
        sys.exit(f"ERRO: falta {lista}")
    origem = banco / "origem.csv"
    campos = CAMPOS
    if origem.exists():
        texto = origem.read_text(encoding="utf-8-sig")
        campos = next(csv.reader(texto.splitlines()), CAMPOS)
        if len(campos) != len(CAMPOS):
            sys.exit(f"ERRO: origem.csv tem {len(campos)} colunas e o programa espera {len(CAMPOS)}: {campos}")
    ja = {soma(a) for a in fotos(banco)}
    video, linhas, repetidas = opcoes.resolve().parent.parent.name, [], 0
    for op in csv.DictReader(lista.open(encoding="utf-8")):
        de = opcoes / op["arquivo"]
        h = soma(de)
        if h in ja:
            repetidas += 1
            continue
        ja.add(h)
        rel = Path("a-escolher") / op["imagem"] / f"{video}-{opcoes.name}-{de.name}"
        (banco / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(de, banco / rel)
        linhas.append([str(rel), f"{op['lugar']}, {op['autor']}", op["pagina"], op["licenca"], datetime.date.today().isoformat()])
    novo = not origem.exists()
    falta_quebra = not novo and texto and not texto.endswith("\n")
    with origem.open("a", newline="", encoding="utf-8") as f:
        if falta_quebra:
            f.write("\n")
        w = csv.writer(f)
        if novo:
            w.writerow(campos)
        w.writerows(linhas)
    return {"guardadas": len(linhas), "repetidas": repetidas}


def copiar(banco, drive):
    if not drive.parent.is_dir():
        sys.exit(f"ERRO: a pasta do Drive não existe: {drive.parent}")
    copiadas, diferentes = 0, []
    for a in [*fotos(banco, FOTOS | CENAS), *(banco / n for n in FICHAS if (banco / n).exists())]:
        b = drive / a.relative_to(banco)
        if b.exists() and b.stat().st_size == a.stat().st_size and a.name not in FICHAS:
            continue
        b.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(a, b)
        copiadas += 1
        if soma(a) != soma(b):
            diferentes.append(str(a))
    if diferentes:
        sys.exit("ERRO: a cópia não bate com o original:\n" + "\n".join(diferentes))
    return {"copiadas_para_o_drive": copiadas}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--opcoes", type=Path)
    ap.add_argument("--drive", type=Path)
    ap.add_argument("--banco", type=Path, default=BANCO)
    o = ap.parse_args()
    if not o.opcoes and not o.drive:
        ap.error("diga --opcoes, --drive ou os dois")
    if not o.banco.is_dir():
        sys.exit(f"ERRO: o banco de imagens não existe: {o.banco}")
    r = {"ok": True}
    if o.opcoes:
        r.update(guardar(o.opcoes, o.banco))
    if o.drive:
        r.update(copiar(o.banco, o.drive.expanduser()))
    print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
