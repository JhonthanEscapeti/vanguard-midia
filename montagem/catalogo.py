#!/usr/bin/env python3
"""Catálogo do banco: acha uma cena que já temos antes de buscar outra.

  python catalogo.py --procurar "assalto arma caminhão"      as melhores cenas para esse momento
  python catalogo.py --faltam                                o que está no banco e ainda não tem ficha
  python catalogo.py --guardar fichas.json                   põe ou completa fichas
  python catalogo.py --nota aprovada cenas/ARQUIVO.mp4 --motivo "texto"
  python catalogo.py                                         só atualiza os usos e o catalogo.md

fichas.json é uma lista: [{"arquivo": "cenas/x.mp4", "obra": "Cidade de Deus", "mostra":
"três bandidos de lenço com as armas para o alto", "assuntos": ["assalto", "ameaça"]}].
Em `assuntos` vai a ideia da fala com que a cena combina, não só o que aparece nela.

A nota é aprovada ou recusada, e só o Jhonathan dá. A recusada nunca volta na procura.
Os usos saem sozinhos dos planos em videos/*/planos e continuam guardados depois que o
vídeo sai do Mac. A ficha mora em catalogo.csv; o catalogo.md é gerado a partir dela,
para ler. Este programa nunca apaga um arquivo do banco.
"""
import argparse
import csv
import datetime
import fcntl
import json
import os
import sys
import unicodedata
from pathlib import Path

import cv2

from guardar_imagens import BANCO, CENAS, FOTOS, fotos

CAMPOS = ["arquivo", "obra", "mostra", "assuntos", "nota", "motivo", "usos", "largura", "altura", "segundos", "nitidez", "data"]
NOTAS = ("aprovada", "recusada")
ABRIU = " (abertura)"
VAZIAS = set("a o as os e de da do das dos em no na nos nas um uma que com por para pra pro ele ela eu".split())


def simples(texto):
    return "".join(c for c in unicodedata.normalize("NFD", str(texto).lower()) if not unicodedata.combining(c))


def termos(texto):
    """Palavras sem acento e sem plural simples, para 'arma' achar 'armas'."""
    limpo = "".join(c if c.isalnum() else " " for c in simples(texto))
    return {p[:-1] if len(p) > 3 and p.endswith("s") else p for p in limpo.split() if p not in VAZIAS}


def ler(banco):
    arq = banco / "catalogo.csv"
    if not arq.exists():
        return {}
    with arq.open(encoding="utf-8", newline="") as f:
        return {d["arquivo"]: {c: d.get(c) or "" for c in CAMPOS} for d in csv.DictReader(f)}


def gravar(arq, texto):
    novo = arq.with_name(f".{arq.name}.novo")
    novo.write_text(texto, encoding="utf-8")
    os.replace(novo, arq)


def salvar(banco, fichas):
    novo = banco / ".catalogo.csv.novo"
    with novo.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, CAMPOS)
        w.writeheader()
        w.writerows(fichas[a] for a in sorted(fichas))
    os.replace(novo, banco / "catalogo.csv")
    gravar(banco / "catalogo.md", em_md(fichas))


def usos(ficha):
    return [u for u in ficha["usos"].split("; ") if u]


def cortes(ficha):
    return {u.removesuffix(ABRIU) for u in usos(ficha)}


def em_md(fichas):
    def limpo(t):
        return str(t).replace("|", "/").replace("\n", " ")

    por_obra = {}
    for f in fichas.values():
        por_obra.setdefault(f["obra"] or "Sem obra", []).append(f)
    s = ["# Catálogo de cenas", "",
         "Gerado por `catalogo.py`: não edite à mão. Procure aqui antes de buscar cena nova.", "",
         f"{len(fichas)} no banco, {sum(f['nota'] == 'aprovada' for f in fichas.values())} aprovadas pelo Jhonathan.", ""]
    for obra in sorted(por_obra, key=simples):
        s += [f"## {limpo(obra)}", "", "| O que mostra | Serve para falar de | Nota | Cortes | Arquivo |", "|---|---|---|---|---|"]
        for f in sorted(por_obra[obra], key=lambda f: (f["nota"] == "recusada", f["nota"] != "aprovada", f["arquivo"])):
            nota = f["nota"] + (f": {f['motivo']}" if f["motivo"] else "")
            s.append("| " + " | ".join(limpo(x) for x in (f["mostra"], f["assuntos"].replace(";", ","), nota,
                                                           len(cortes(f)) or "", f"`{f['arquivo']}`")) + " |")
        s.append("")
    return "\n".join(s)


def medir(arq):
    """Tamanho, duração e nitidez (a mediana de alguns quadros)."""
    if arq.suffix.lower() in CENAS:
        cap = cv2.VideoCapture(str(arq))
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        seg, quadros = total / (cap.get(cv2.CAP_PROP_FPS) or 30), []
        for k in range(5):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(total * (k + 0.5) / 5))
            ok, q = cap.read()
            if ok:
                quadros.append(q)
        cap.release()
    else:
        q = cv2.imread(str(arq))
        seg, quadros = 0, [] if q is None else [q]
    if not quadros:
        sys.exit(f"ERRO: não consegui abrir {arq}")
    alt, larg = quadros[0].shape[:2]
    nit = sorted(cv2.Laplacian(cv2.cvtColor(q, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var() for q in quadros)[len(quadros) // 2]
    return {"largura": str(larg), "altura": str(alt), "segundos": f"{seg:.1f}" if seg else "", "nitidez": f"{nit:.0f}"}


def atualizar_usos(banco, fichas):
    """Junta aos usos guardados os planos que estão no Mac agora."""
    for arq in sorted((banco.parent / "videos").glob("*/planos/corte-*.json")):
        try:
            versoes = json.loads(arq.read_text(encoding="utf-8")).get("versoes", [])
        except (json.JSONDecodeError, AttributeError):
            continue
        nome = f"{arq.parent.parent.name}/{arq.stem}"
        for v in versoes:
            for n, im in enumerate(v.get("imagens", [])):
                f = fichas.get(im.get("arquivo") or "")
                if f:
                    lista = usos(f)
                    for u in [nome] + ([nome + ABRIU] if n == 0 else []):
                        if u not in lista:
                            lista.append(u)
                    f["usos"] = "; ".join(lista)


def guardar(banco, fichas, novas):
    for n in novas:
        arq = n.get("arquivo", "")
        if not arq or Path(arq).is_absolute() or ".." in Path(arq).parts or not (banco / arq).is_file():
            sys.exit(f"ERRO: não está no banco: {arq or n}")
        if arq.startswith("a-escolher/"):
            sys.exit(f"ERRO: {arq} ainda espera a escolha do Jhonathan. Copie para a pasta do assunto antes.")
        velha = fichas.get(arq, dict.fromkeys(CAMPOS, ""))
        f = {**velha, "arquivo": arq, **medir(banco / arq), "data": velha["data"] or datetime.date.today().isoformat()}
        for c in ("obra", "mostra"):
            f[c] = str(n.get(c) or velha[c]).strip()
        temas = [t.strip() for t in velha["assuntos"].split(";") + list(n.get("assuntos", [])) if t.strip()]
        f["assuntos"] = "; ".join(dict.fromkeys(temas))
        if not f["mostra"] or not f["assuntos"]:
            sys.exit(f"ERRO: a ficha de {arq} precisa de `mostra` e `assuntos`")
        fichas[arq] = f


def procurar(fichas, texto, quantas):
    busca, achadas = termos(texto), []
    for f in fichas.values():
        if f["nota"] == "recusada":
            continue
        pontos = sum(3 * (t in termos(f["assuntos"])) + 2 * (t in termos(f["mostra"])) + 2 * (t in termos(f["obra"])) for t in busca)
        if pontos:
            achadas.append((-pontos - 2 * (f["nota"] == "aprovada"), len(cortes(f)), f["arquivo"], f))
    return [{"arquivo": f["arquivo"], "obra": f["obra"], "mostra": f["mostra"], "assuntos": f["assuntos"], "nota": f["nota"],
             "segundos": f["segundos"], "nitidez": f["nitidez"], "cortes": len(cortes(f)),
             "ja_abriu": [u.removesuffix(ABRIU) for u in usos(f) if u.endswith(ABRIU)]}
            for *_, f in sorted(achadas, key=lambda x: x[:3])[:quantas]]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    acao = ap.add_mutually_exclusive_group()
    acao.add_argument("--procurar", metavar="TEXTO")
    acao.add_argument("--faltam", action="store_true")
    acao.add_argument("--guardar", type=Path, metavar="FICHAS.json")
    acao.add_argument("--nota", choices=NOTAS)
    ap.add_argument("arquivos", nargs="*", help="para a --nota")
    ap.add_argument("--motivo", default="")
    ap.add_argument("--quantas", type=int, default=8)
    ap.add_argument("--banco", type=Path, default=BANCO)
    o = ap.parse_args()
    if not o.banco.is_dir():
        sys.exit(f"ERRO: o banco não existe: {o.banco}")
    if o.nota and not o.arquivos:
        ap.error("diga os arquivos da nota")
    with open(o.banco / ".catalogo.fila", "w") as fila:         # dois bots não gravam ao mesmo tempo
        fcntl.flock(fila, fcntl.LOCK_EX)
        fichas = ler(o.banco)
        if o.guardar:
            guardar(o.banco, fichas, json.loads(o.guardar.read_text(encoding="utf-8")))
        for a in o.arquivos if o.nota else []:
            if a not in fichas:
                sys.exit(f"ERRO: sem ficha no catálogo: {a}")
            fichas[a].update(nota=o.nota, motivo=o.motivo)
        atualizar_usos(o.banco, fichas)
        salvar(o.banco, fichas)
    r = {"ok": True, "no_catalogo": len(fichas)}
    if o.procurar:
        r["achadas"] = procurar(fichas, o.procurar, o.quantas)
    if o.faltam:
        todas = [str(a.relative_to(o.banco)) for a in fotos(o.banco, FOTOS | CENAS)]
        r["faltam"] = [a for a in todas if a not in fichas and not a.startswith("a-escolher/")]
    print(json.dumps(r, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
