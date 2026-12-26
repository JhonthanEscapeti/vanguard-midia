#!/usr/bin/env python3
"""Transcreve um vídeo do YouTube palavra por palavra, pela Apify.

  python transcrever.py LINK_DO_YOUTUBE pasta/do/video [--exata] [--teto 1.00]
  python transcrever.py --converter resultado-da-apify.json pasta/do/video

Grava transcricao.json (usado na montagem) e transcricao.txt (para ler).
A chave fica em APIFY_TOKEN, no arquivo .env da raiz deste repositório.

Sem --exata (US$ 0,36 por hora, dez/2026): a Apify dá o tempo de cada frase curta
e o programa estima o de cada palavra. A legenda pode adiantar ou atrasar um pouco.
Com --exata (US$ 0,90 por hora): tempo medido de cada palavra e quem falou o quê.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
API = "https://api.apify.com/v2"
ATOR = "tidytools~audio-transcriber"
VOCABULARIO = "Jhonathan Escapeti, Vanguard, Founder Led Growth, Alfredo Soares, G4, André Esteves"


def ler_chave():
    if os.environ.get("APIFY_TOKEN"):
        return os.environ["APIFY_TOKEN"]
    env = RAIZ / ".env"
    if env.exists():
        for linha in env.read_text(encoding="utf-8").splitlines():
            nome, _, valor = linha.partition("=")
            if nome.strip() == "APIFY_TOKEN" and valor.strip():
                return valor.strip().strip("\"'")
    sys.exit(f"ERRO: falta a chave da Apify. Abra {env} e preencha APIFY_TOKEN=")


def chamar(caminho, chave, corpo=None):
    req = urllib.request.Request(
        API + caminho, data=json.dumps(corpo).encode() if corpo is not None else None,
        headers={"Authorization": f"Bearer {chave}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"ERRO da Apify ({e.code}): {e.read().decode(errors='replace')[:400]}")


def estimar_palavras(s):
    """Divide o tempo da frase entre as palavras, pelo tamanho de cada uma."""
    ini, fim = float(s["start"]), float(s["end"])
    ps = s["text"].split()
    pesos = [len(p) + 2 for p in ps]
    passo = (fim - ini) / max(sum(pesos), 1)
    saida, t = [], ini
    for p, peso in zip(ps, pesos):
        saida.append({"word": p, "start": t, "end": t + peso * passo})
        t += peso * passo
    return saida


def converter(item):
    palavras, linhas, estimado = [], [], False
    for s in item.get("segments") or []:
        falante = s.get("speaker")
        ws = s.get("words")
        if not ws:
            ws, estimado = estimar_palavras(s), True
        for w in ws:
            palavras.append({"ini": round(float(w["start"]), 3), "fim": round(float(w["end"]), 3),
                             "palavra": w["word"].strip(), **({"falante": falante} if falante is not None else {})})
        t = float(s["start"])
        quem = f" {falante}:" if falante is not None else ""
        linhas.append(f"[{t:8.2f} | {int(t // 60):02d}:{int(t % 60):02d}]{quem} {s['text'].strip()}")
    if not palavras:
        sys.exit("ERRO: a transcrição veio vazia.")
    palavras.sort(key=lambda p: p["ini"])
    return {"fonte": item.get("url") or item.get("sourceUrl"), "tempo_das_palavras": "estimado" if estimado else "medido",
            "palavras": palavras}, linhas


def gravar(item, pasta):
    pasta.mkdir(parents=True, exist_ok=True)
    dados, linhas = converter(item)
    (pasta / "transcricao.json").write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    (pasta / "transcricao.txt").write_text("\n".join(linhas) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "palavras": len(dados["palavras"]),
                      "tempo_das_palavras": dados["tempo_das_palavras"], "fim_em_segundos": dados["palavras"][-1]["fim"]}))


def main():
    ap = argparse.ArgumentParser(description="Transcreve um vídeo pela Apify.")
    ap.add_argument("link", nargs="?")
    ap.add_argument("pasta", type=Path)
    ap.add_argument("--converter", type=Path, help="usa um resultado da Apify já baixado")
    ap.add_argument("--exata", action="store_true", help="tempo medido por palavra e quem falou (custa mais)")
    ap.add_argument("--teto", type=float, default=1.0, help="gasto máximo em dólares")
    o = ap.parse_args()
    if o.converter:
        bruto = json.loads(o.converter.read_text(encoding="utf-8"))
        return gravar(bruto[0] if isinstance(bruto, list) else bruto, o.pasta)
    if not o.link:
        ap.error("falta o link do YouTube")
    if (o.pasta / "transcricao.json").exists():
        sys.exit("ERRO: este vídeo já tem transcricao.json. Apague ou renomeie para pagar outra.")
    chave = ler_chave()
    entrada = {"urls": [o.link], "language": "pt", "wordTimestamps": True, "saveSubtitles": False,
               "saveTranscriptFiles": False}
    if o.exata:  # este modo recusa a lista de nomes (vocabulary)
        entrada.update(speakerLabels=True, speakerQuality="accurate")
    else:
        entrada["vocabulary"] = VOCABULARIO
    run = chamar(f"/acts/{ATOR}/runs?maxTotalChargeUsd={o.teto}", chave, entrada)["data"]
    print(f"transcrevendo (execução {run['id']})...", flush=True)
    while run["status"] in ("READY", "RUNNING"):
        time.sleep(15)
        run = chamar(f"/actor-runs/{run['id']}", chave)["data"]
    itens = chamar(f"/datasets/{run['defaultDatasetId']}/items", chave)
    if run["status"] != "SUCCEEDED" or not itens or not itens[0].get("segments"):
        sys.exit(f"ERRO: a transcrição falhou ({run['status']}): {json.dumps(itens[:1], ensure_ascii=False)[:400]}")
    gravar(itens[0], o.pasta)


if __name__ == "__main__":
    main()
