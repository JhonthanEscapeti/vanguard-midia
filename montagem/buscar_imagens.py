#!/usr/bin/env python3
"""Busca opções de imagem no Google, Instagram e TikTok, pela Apify, para o Jhonathan escolher.

  python buscar_imagens.py buscas.json PASTA_DO_VIDEO/opcoes/corte-NN [--teto 1.00] [--onde google,instagram,tiktok]
  python buscar_imagens.py --melhores "favela-noite:3,8 homem-armado:1" PASTA_DO_VIDEO/opcoes/corte-NN

buscas.json, com uma entrada para cada imagem do plano:
  [{"nome": "favela-noite", "descricao": "...", "google": "favela rio noite",
    "instagram": "favela rio", "tiktok": "favela rio noite", "por_lugar": 8}]
Cada lugar aceita uma busca ou uma lista delas: ["roubo de carga caminhão", "caminhão cercado polícia"].

--melhores junta só as fortes em melhores.jpg, numeradas de 1 em diante, para o
Jhonathan escolher numa folha só. melhores.csv diz de onde veio cada número.

Grava uma pasta por imagem com as opções numeradas, uma folha para olhar
(folha-NOME.jpg) e opcoes.csv com o link de origem de cada uma.

Nada daqui entra sozinho em um corte. Foto sem licença livre só entra
no corte quando o Jhonathan escolher o número dela. A coluna "licenca" do Google
é a etiqueta do próprio Google, não uma garantia: confira na página de origem.
"""
import argparse
import csv
import json
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from transcrever import chamar, ler_chave

GOOGLE = "simple.actor~google-images"
INSTAGRAM = "apify~instagram-hashtag-scraper"
TIKTOK = "deepmine~tiktok-search-api"
REUSAR = {}                  # ator -> execução já paga, para ler de novo sem gastar
SEM_MARCA = " ".join(f"-site:{x}" for x in ("shutterstock.com", "istockphoto.com", "gettyimages.com", "alamy.com",
                                          "dreamstime.com", "depositphotos.com", "123rf.com"))   # só mostram foto com marca d'água
LARGURA_MIN = 700            # abaixo disso a imagem fica borrada na tela
MAX_BYTES = 25_000_000


def rodar(ator, entrada, teto, chave):
    """Executa um ator e devolve (itens, custo em dólares)."""
    if ator in REUSAR:
        return chamar(f"/actor-runs/{REUSAR[ator]}/dataset/items?clean=true", chave), 0.0
    run = chamar(f"/acts/{ator}/runs?maxTotalChargeUsd={teto:.2f}", chave, entrada)["data"]
    while run["status"] in ("READY", "RUNNING"):
        time.sleep(6)
        run = chamar(f"/actor-runs/{run['id']}", chave)["data"]
    if run["status"] != "SUCCEEDED":
        print(f"AVISO: {ator} terminou como {run['status']}", file=sys.stderr)
    itens = chamar(f"/datasets/{run['defaultDatasetId']}/items?clean=true", chave)
    return itens, float(run.get("usageTotalUsd") or 0)


def termos(buscas, lugar):
    """{termo: busca}. Cada lugar aceita um texto ou uma lista de textos."""
    saida = {}
    for b in buscas:
        t = b.get(lugar) or []
        for x in [t] if isinstance(t, str) else t:
            saida[x.strip()] = b
    return saida


def quantas(buscas):
    return max(b.get("por_lugar", 8) for b in buscas)


def do_google(buscas, chave, teto, so_livre=False):
    porque = {f"{t} {SEM_MARCA}": b for t, b in termos(buscas, "google").items()}
    if not porque:
        return [], 0.0
    itens, custo = rodar(GOOGLE, {"queries": list(porque), "maxItems": quantas(buscas), "imageSize": "large", "imageType": "photo",
                                  "usageRights": "creativeCommons" if so_livre else "any", "minWidth": 1000,
                                  "country": "BR", "language": "pt-BR"}, teto, chave)
    return [{"nome": porque[i["query"]]["nome"], "lugar": "Google", "imagem": i["imageUrl"], "pagina": i.get("pageUrl"),
             "licenca": "livre, segundo o Google" if so_livre else "sem licença livre", "autor": i.get("domain")}
            for i in itens if i.get("type") == "image" and i.get("query") in porque and i.get("imageUrl")], custo


def do_instagram(buscas, chave, teto):
    porque = {t.lower(): b for t, b in termos(buscas, "instagram").items()}
    if not porque:
        return [], 0.0
    itens, custo = rodar(INSTAGRAM, {"hashtags": list(porque), "keywordSearch": True, "resultsType": "posts",
                                     "resultsLimit": quantas(buscas)}, teto, chave)
    saida = []
    for i in itens:
        # o termo pode vir em campos diferentes; sem ele não dá para saber de qual imagem é
        # (em dez/2026 vinha só em inputUrl: .../keyword/?q=churrasco%20na%20laje)
        termo = urllib.parse.unquote_plus(str(i.get("searchTerm") or i.get("inputUrl") or "")).lower()
        b = porque.get(termo) or porque.get(termo.rpartition("q=")[2].strip())
        if b and i.get("displayUrl"):
            saida.append({"nome": b["nome"], "lugar": "Instagram", "licenca": "sem licença livre",
                          "imagem": i["displayUrl"], "pagina": i.get("url"), "autor": i.get("ownerUsername")})
    return saida, custo


def do_tiktok(buscas, chave, teto):
    porque = termos(buscas, "tiktok")
    if not porque:
        return [], 0.0
    por = quantas(buscas)
    itens, custo = rodar(TIKTOK, {"keywords": list(porque), "maxVideosPerKeyword": por, "includePhotoPosts": True,
                                  "maxVideosTotal": por * len(porque)}, teto, chave)
    saida = []
    for i in itens:
        b = porque.get(i.get("keyword"))
        foto = (i.get("photos") or [None])[0] or i.get("cover")
        if b and foto:
            saida.append({"nome": b["nome"], "lugar": "TikTok", "licenca": "sem licença livre",
                          "imagem": foto, "pagina": i.get("url"), "autor": i.get("author")})
    return saida, custo


def baixar(op):
    """Baixa e abre a imagem. Devolve None se não for imagem ou for pequena demais."""
    if not str(op["imagem"]).startswith("https://"):
        return None
    try:
        req = urllib.request.Request(op["imagem"], headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=25) as r:
            bruto = r.read(MAX_BYTES + 1)
        im = cv2.imdecode(np.frombuffer(bruto, np.uint8), cv2.IMREAD_COLOR) if len(bruto) <= MAX_BYTES else None
    except Exception:                    # site fora do ar, bloqueio, arquivo quebrado
        return None
    return im if im is not None and im.shape[1] >= LARGURA_MIN else None


def folha(titulo, ops, destino):
    """Opções numeradas, 5 por linha, com o lugar e a licença embaixo."""
    L, A, R = 380, 317, 46               # mesma proporção da imagem no corte (1080 x 900)
    linhas = -(-len(ops) // 5)
    tela = np.full((60 + linhas * (A + R + 10), 5 * (L + 10) + 10, 3), 24, np.uint8)
    cv2.putText(tela, titulo.encode("ascii", "ignore").decode(), (14, 40), cv2.FONT_HERSHEY_DUPLEX, 1, (255, 255, 255), 1, cv2.LINE_AA)
    for k, (op, im) in enumerate(ops):
        x, y = 10 + (k % 5) * (L + 10), 60 + (k // 5) * (A + R + 10)
        h, w = im.shape[:2]
        e = max(L / w, A / h)
        m = cv2.resize(im, (max(L, round(w * e)), max(A, round(h * e))), interpolation=cv2.INTER_AREA)
        x0, y0 = (m.shape[1] - L) // 2, int((m.shape[0] - A) * 0.35)
        tela[y:y + A, x:x + L] = m[y0:y0 + A, x0:x0 + L]
        op["livre"] = op["licenca"].startswith("livre")
        cv2.rectangle(tela, (x, y), (x + 62, y + 44), (0, 0, 0), -1)
        cv2.putText(tela, str(op["numero"]), (x + 8, y + 34), cv2.FONT_HERSHEY_DUPLEX, 1.1, (0, 220, 255), 2, cv2.LINE_AA)
        cv2.putText(tela, op.get("rotulo") or f"{op['lugar']} - {'licenca livre' if op['livre'] else 'sem licenca livre'}", (x + 2, y + A + 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.62, (120, 230, 120) if op["livre"] else (190, 190, 190), 1, cv2.LINE_AA)
    cv2.imwrite(str(destino), tela, [cv2.IMWRITE_JPEG_QUALITY, 88])


def melhores(pedido, destino):
    """Uma folha só com as escolhidas pelo bot, na ordem pedida."""
    ops = {(l["imagem"], l["numero"]): l for l in csv.DictReader((destino / "opcoes.csv").open(encoding="utf-8"))}
    saida = []
    for parte in pedido.split():
        nome, _, numeros = parte.partition(":")
        for n in filter(None, numeros.split(",")):
            if (nome, n) not in ops:
                sys.exit(f"ERRO: não existe a opção {n} em {nome}")
            op = dict(ops[(nome, n)], numero=len(saida) + 1)
            op["rotulo"] = f"{nome} - {op['lugar']}"
            saida.append((op, cv2.imread(str(destino / op["arquivo"]))))
    if not saida:
        sys.exit("ERRO: nenhuma opção pedida")
    folha("Escolhe pelos numeros", saida, destino / "melhores.jpg")
    with open(destino / "melhores.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["numero", "imagem", "lugar", "licenca", "pagina", "arquivo"])
        w.writerows([op["numero"], op["imagem"], op["lugar"], op["licenca"], op["pagina"], op["arquivo"]] for op, _ in saida)
    print(json.dumps({"ok": True, "melhores": len(saida), "folha": str(destino / "melhores.jpg")}, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("buscas", type=Path, nargs="?")
    ap.add_argument("destino", type=Path)
    ap.add_argument("--teto", type=float, default=1.0, help="gasto máximo em dólares, somando os três lugares")
    ap.add_argument("--onde", default="google,instagram,tiktok")
    ap.add_argument("--reusar", metavar="EXECUCAO", help="lê uma execução já paga do Instagram ou do TikTok, sem gastar; use com --onde")
    ap.add_argument("--so-livre", action="store_true", help="no Google, só fotos com licença livre")
    ap.add_argument("--melhores", metavar="LISTA", help='monta melhores.jpg, por exemplo "favela-noite:3,8 homem-armado:1"')
    o = ap.parse_args()
    if o.melhores:
        return melhores(o.melhores, o.destino)
    if not o.buscas:
        ap.error("falta o arquivo de buscas")
    buscas = json.loads(o.buscas.read_text(encoding="utf-8"))
    nomes = [b["nome"] for b in buscas]
    if len(set(nomes)) != len(nomes) or any(not n.replace("-", "").isalnum() for n in nomes):
        sys.exit("ERRO: cada busca precisa de um nome diferente, só com letras, números e hífen")
    if (o.destino / "opcoes.csv").exists():
        sys.exit("ERRO: esta pasta já tem opções. Use outra pasta para não pagar de novo por engano.")
    fontes = {"google": lambda b, c, t: do_google(b, c, t, o.so_livre), "instagram": do_instagram, "tiktok": do_tiktok}
    onde = [x.strip() for x in o.onde.split(",") if x.strip()]
    if not onde or set(onde) - set(fontes):
        sys.exit("ERRO: --onde aceita google, instagram e tiktok")
    if o.reusar:
        if onde not in (["instagram"], ["tiktok"]):
            sys.exit("ERRO: --reusar pede --onde instagram ou --onde tiktok")
        REUSAR[INSTAGRAM if onde == ["instagram"] else TIKTOK] = o.reusar
    chave = ler_chave()
    o.destino.mkdir(parents=True, exist_ok=True)

    achadas, custos = [], {}
    for lugar in onde:
        novas, custos[lugar] = fontes[lugar](buscas, chave, o.teto / len(onde))
        if not novas:
            print(f"AVISO: {lugar} não trouxe nenhuma opção", file=sys.stderr)
        achadas += novas
    vistas, unicas = set(), []
    for op in achadas:
        if op["imagem"] not in vistas:
            vistas.add(op["imagem"])
            unicas.append(op)
    with ThreadPoolExecutor(8) as ex:
        imagens = list(ex.map(baixar, unicas))

    linhas, resumo = [], {}
    for b in buscas:
        ops = [(op, im) for op, im in zip(unicas, imagens) if op["nome"] == b["nome"] and im is not None]
        pasta = o.destino / b["nome"]
        pasta.mkdir(exist_ok=True)
        for n, (op, im) in enumerate(ops, 1):
            op["numero"] = n
            arq = pasta / f"{n:02d}-{op['lugar'].lower()}.jpg"
            cv2.imwrite(str(arq), im, [cv2.IMWRITE_JPEG_QUALITY, 93])
            linhas.append([b["nome"], n, op["lugar"], op["licenca"], f"{im.shape[1]}x{im.shape[0]}", op["autor"], op["pagina"],
                           str(arq.relative_to(o.destino))])
        if ops:
            folha(b["nome"], ops, o.destino / f"folha-{b['nome']}.jpg")
        resumo[b["nome"]] = {x: sum(op["lugar"].lower() == x for op, _ in ops) for x in onde}
    with open(o.destino / "opcoes.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["imagem", "numero", "lugar", "licenca", "tamanho", "autor", "pagina", "arquivo"])
        w.writerows(linhas)
    print(json.dumps({"ok": bool(linhas), "opcoes": resumo, "achadas": len(unicas), "baixadas": len(linhas),
                      "custo_usd": {k: round(v, 3) for k, v in custos.items()}, "total_usd": round(sum(custos.values()), 3)},
                     ensure_ascii=False))
    sys.exit(0 if linhas else 1)


if __name__ == "__main__":
    main()
