#!/usr/bin/env python3
"""Transcreve um vídeo do YouTube palavra por palavra, pela Apify.

  python transcrever.py LINK_DO_YOUTUBE pasta/do/video [--exata] [--teto 1.00]
  python transcrever.py --converter resultado-da-apify.json pasta/do/video
  python transcrever.py --alinhar pasta/do/video     acerta uma transcrição já gravada
  python transcrever.py --juntar transcricao-barata.json pasta/do/video

Grava transcricao.json (usado na montagem) e transcricao.txt (para ler).
A chave fica em APIFY_TOKEN, no arquivo .env da raiz deste repositório.

Sem --exata (US$ 0,36 por hora, dez/2026): a Apify dá o tempo de cada frase curta
e o programa estima o de cada palavra. A legenda pode adiantar ou atrasar um pouco.
Com --exata (US$ 0,90 por hora): tempo medido de cada palavra e quem falou o quê.

O modo --exata pode marcar todas as palavras com um atraso fixo. Por isso, depois
de transcrever, o programa compara os tempos com o som de original/original.mp4 e
desconta o atraso. Baixe o vídeo antes de transcrever.

O modo barato escreve melhor (gíria, palavrão, nome de marca) e o --exata acerta
mais o tempo. O --juntar usa o texto do barato com os tempos do exato. A versão
de antes fica em transcricao-exata.json e transcricao-exata.txt.
"""
import argparse
import difflib
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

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


PASSO = 0.02          # segundos por ponto na comparação com o som
FOLGA = 3.0           # maior atraso procurado, para cada lado


def som_por_ponto(video):
    """Volume da fala (200 a 3400 Hz) a cada PASSO, entre 0 e 1."""
    cru = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "8000",
                          "-af", "highpass=f=200,lowpass=f=3400", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    n = int(8000 * PASSO)
    x = np.frombuffer(cru, np.int16)
    x = x[: len(x) // n * n].reshape(-1, n).astype(np.float32)
    db = 20 * np.log10(np.sqrt((x ** 2).mean(1)) + 1)
    baixo, alto = np.percentile(db, [5, 80])
    return np.clip((db - baixo) / max(alto - baixo, 1), 0, 1)


def achar_atraso(palavras, som):
    """Quanto as palavras estão atrasadas em relação ao som, em segundos, e a nota da comparação."""
    fala = np.zeros(len(som), np.float32)
    for p in palavras:
        fala[int(p["ini"] / PASSO): max(int(p["fim"] / PASSO), int(p["ini"] / PASSO) + 1)] = 1
    a, b = fala - fala.mean(), som - som.mean()
    k = int(FOLGA / PASSO)
    norma = float(np.linalg.norm(a) * np.linalg.norm(b)) or 1.0
    notas = [float(np.dot(a[k + d: len(a) - k + d], b[k: len(b) - k])) / norma for d in range(-k, k + 1)]
    i = int(np.argmax(notas))
    return (i - k) * PASSO, notas[i]


def alinhar(dados, linhas, pasta):
    """Desconta o atraso fixo da transcrição. Só mexe se o começo, o meio e o fim do vídeo concordarem."""
    video = pasta / "original" / "original.mp4"
    if not video.exists():
        return linhas, "não conferido: falta original/original.mp4"
    som = som_por_ponto(video)
    total = len(som) * PASSO
    partes = []
    for i in range(3):
        a, b = total * i / 3, total * (i + 1) / 3
        ps = [{"ini": p["ini"] - a, "fim": p["fim"] - a} for p in dados["palavras"] if a <= p["ini"] and p["fim"] < b]
        partes.append(achar_atraso(ps, som[int(a / PASSO): int(b / PASSO)]))
    atrasos = [round(t, 2) for t, _ in partes]
    if min(n for _, n in partes) < 0.15 or max(atrasos) - min(atrasos) > 0.25:
        return linhas, f"NÃO ALINHADO: os trechos discordam {atrasos}. Confira no áudio antes de montar."
    atraso = float(np.median(atrasos))
    if abs(atraso) < 0.1:
        return linhas, f"sem atraso {atrasos}"
    for p in dados["palavras"]:
        p["ini"], p["fim"] = round(max(p["ini"] - atraso, 0), 3), round(max(p["fim"] - atraso, 0), 3)
    dados["atraso_descontado"] = round(dados.get("atraso_descontado", 0) + atraso, 2)

    def mover(m):
        t = max(float(m[1]) - atraso, 0)
        return f"[{t:8.2f} | {int(t // 60):02d}:{int(t % 60):02d}]"
    return [re.sub(r"^\[\s*([\d.]+) \| \d+:\d+\]", mover, linha) for linha in linhas], f"descontado {atraso:.2f} s {atrasos}"


def realinhar(pasta):
    arq, txt = pasta / "transcricao.json", pasta / "transcricao.txt"
    dados, linhas = json.loads(arq.read_text(encoding="utf-8")), txt.read_text(encoding="utf-8").splitlines()
    linhas, relato = alinhar(dados, linhas, pasta)
    if relato.startswith("descontado"):
        arq.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
        txt.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    print(json.dumps({"alinhamento": relato}, ensure_ascii=False))


def chave_da_palavra(p):
    p = unicodedata.normalize("NFD", p.lower())
    return "".join(c for c in p if c.isalnum())


def repartir(palavras, ini, fim):
    """Divide o tempo entre as palavras, pelo tamanho de cada uma."""
    pesos = [len(p) + 2 for p in palavras]
    saida, t = [], ini
    for p, peso in zip(palavras, pesos):
        d = (fim - ini) * peso / sum(pesos)
        saida.append({"ini": round(t, 3), "fim": round(t + d, 3), "palavra": p})
        t += d
    return saida


def juntar(texto, tempo):
    """Palavras de `texto` com os tempos de `tempo`. Devolve também as trocas feitas."""
    a, b = [chave_da_palavra(p["palavra"]) for p in texto], [chave_da_palavra(p["palavra"]) for p in tempo]
    saida, trocas = [], []
    for tipo, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tipo == "equal":
            saida += [{**tempo[j], "palavra": texto[i]["palavra"]} for i, j in zip(range(i1, i2), range(j1, j2))]
            continue
        novas, velhas = [p["palavra"] for p in texto[i1:i2]], tempo[j1:j2]
        # o barato às vezes pula palavra, e o exato é quem acerta o nome dele
        if not novas or any(c in ("jonathan", "jhonathan") for c in b[j1:j2]):
            saida += velhas
            continue
        falante = {k: v for k, v in (velhas or saida[-1:] or tempo[j2: j2 + 1])[0].items() if k == "falante"} if tempo else {}
        ini = velhas[0]["ini"] if velhas else (saida[-1]["fim"] if saida else 0.0)
        fim = velhas[-1]["fim"] if velhas else (tempo[j2]["ini"] if j2 < len(tempo) else texto[i2 - 1]["fim"])
        if fim - ini < 0.1 * len(novas) and saida:      # sem espaço: divide também o tempo da palavra de antes
            antes = saida.pop()
            novas, ini = [antes["palavra"], *novas], antes["ini"]
            fim = max(fim, antes["fim"])
        saida += [{**p, **falante} for p in repartir(novas, ini, fim)]
        trocas.append((round(ini, 1), " ".join(p["palavra"] for p in velhas), " ".join(novas)))
    return saida, trocas


def juntar_textos(barata, pasta):
    arq, txt = pasta / "transcricao.json", pasta / "transcricao.txt"
    dados, outra = json.loads(arq.read_text(encoding="utf-8")), json.loads(barata.read_text(encoding="utf-8"))
    if dados["tempo_das_palavras"] != "medido" or dados.get("texto") == "juntado":
        sys.exit("ERRO: a pasta precisa ter uma transcrição --exata ainda não juntada")
    if dados.get("fonte") != outra.get("fonte"):
        sys.exit("ERRO: as duas transcrições são de vídeos diferentes")
    guardada = pasta / "transcricao-exata.json"
    if guardada.exists():
        sys.exit(f"ERRO: já existe {guardada}")
    palavras, trocas = juntar(outra["palavras"], dados["palavras"])
    guardada.write_bytes(arq.read_bytes())
    (pasta / "transcricao-exata.txt").write_bytes(txt.read_bytes())
    linhas, atual = [], []
    for k, p in enumerate(palavras):
        atual.append(p)
        prox = palavras[k + 1] if k + 1 < len(palavras) else None
        if (not prox or prox["ini"] - p["fim"] > 0.8 or prox.get("falante") != p.get("falante")
                or len(atual) > 40 or (len(atual) > 12 and p["palavra"][-1:] in ".?!")):
            t, quem = atual[0]["ini"], atual[0].get("falante")
            linhas.append(f"[{t:8.2f} | {int(t // 60):02d}:{int(t % 60):02d}]" + (f" {quem}:" if quem is not None else "")
                          + " " + " ".join(q["palavra"] for q in atual))
            atual = []
    dados.update(palavras=palavras, texto="juntado")
    arq.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    txt.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "palavras": len(palavras), "trechos_trocados": len(trocas)}, ensure_ascii=False))


def gravar(item, pasta):
    pasta.mkdir(parents=True, exist_ok=True)
    dados, linhas = converter(item)
    linhas, relato = alinhar(dados, linhas, pasta)
    (pasta / "transcricao.json").write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    (pasta / "transcricao.txt").write_text("\n".join(linhas) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "palavras": len(dados["palavras"]),
                      "tempo_das_palavras": dados["tempo_das_palavras"], "alinhamento": relato, "fim_em_segundos": dados["palavras"][-1]["fim"]}, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description="Transcreve um vídeo pela Apify.")
    ap.add_argument("link", nargs="?")
    ap.add_argument("pasta", type=Path, nargs="?")
    ap.add_argument("--alinhar", type=Path, metavar="PASTA", help="acerta o atraso de uma transcrição já gravada")
    ap.add_argument("--juntar", type=Path, metavar="JSON", help="usa o texto desta transcrição barata com os tempos da exata")
    ap.add_argument("--converter", type=Path, help="usa um resultado da Apify já baixado")
    ap.add_argument("--exata", action="store_true", help="tempo medido por palavra e quem falou (custa mais)")
    ap.add_argument("--teto", type=float, default=1.0, help="gasto máximo em dólares")
    o = ap.parse_args()
    if o.alinhar:
        return realinhar(o.alinhar)
    if o.juntar:
        return juntar_textos(o.juntar, o.pasta or Path(o.link or "."))
    if o.converter and not o.pasta:       # com um argumento só, ele é a pasta
        o.link, o.pasta = None, Path(o.link or ".")
    if o.converter:
        bruto = json.loads(o.converter.read_text(encoding="utf-8"))
        return gravar(bruto[0] if isinstance(bruto, list) else bruto, o.pasta)
    if not o.link or not o.pasta:
        ap.error("diga o link do YouTube e a pasta do vídeo")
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
