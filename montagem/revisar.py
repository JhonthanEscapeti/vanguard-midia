#!/usr/bin/env python3
"""Confere as versões prontas de um corte (seção 12 do caderno).

  python revisar.py plano.json [--versoes 1,3]

Para cada versão, mede o que dá para medir e grava uma folha de quadros para
o Revisor olhar, e escreve em `legenda` tudo o que aparece na tela, na ordem.
"reprovado" = volta para o Head, que manda para quem corrige. "avisos" = o
Revisor decide.
Sai com código 1 se alguma versão foi reprovada.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

import montar as m

DUR_MIN, DUR_MAX = 30, 60      # referência: quem manda é a história completa (seção 5)
LUFS_FOLGA = 1.5
PICO_MAX = -0.1
ROSTO_MIN = 75        # brilho médio do rosto, de 0 a 255
IMAGEM_MIN = 45       # brilho médio da imagem de baixo
IMAGEM_NITIDEZ_MIN = 25
IMAGEM_LARGURA_MIN = 1080
CENA_LARGURA_MIN = 720     # cena em vídeo


def medir_audio(arquivo):
    saida = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", arquivo, "-af",
         "aformat=channel_layouts=stereo,ebur128=peak=true,aformat=channel_layouts=stereo", "-f", "null", "-"],
        capture_output=True, text=True)
    if saida.returncode:
        raise RuntimeError(f"não consegui medir o áudio: {saida.stderr[-300:]}")
    log = saida.stderr
    i = re.findall(r"I:\s+(-?[\d.]+|-inf) LUFS", log)
    p = re.findall(r"Peak:\s+(-?[\d.]+|-inf) dBFS", log)
    return (float(i[-1]) if i else float("-inf")), (float(p[-1]) if p else 0.0)


def duracao_do_audio(arquivo):
    s = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=duration",
                        "-of", "csv=p=0", arquivo], capture_output=True, text=True).stdout.strip()
    try:
        return float(s)
    except ValueError:
        return 0.0


def revisar(plano, v):
    arq = Path(plano["saida"]) / f"{m.nome_da_versao(plano, v)}.mp4"
    r = {"versao": v["numero"], "arquivo": str(arq), "reprovado": [], "avisos": []}
    if not arq.exists():
        r["reprovado"].append("o arquivo não existe")
        return r
    cap = cv2.VideoCapture(str(arq))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    tam = (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
    dur = n / fps
    d_audio = duracao_do_audio(str(arq))
    if abs(d_audio - dur) > 0.15:
        r["reprovado"].append(f"áudio e vídeo com durações diferentes ({d_audio:.1f}s e {dur:.1f}s)")
    r["duracao"] = round(dur, 1)
    if tam != (m.W, m.H) or abs(fps - m.FPS) > 0.1:
        r["reprovado"].append(f"formato errado: {tam[0]}x{tam[1]} a {fps:.0f} quadros")
        return r
    if not DUR_MIN <= dur <= DUR_MAX:
        r["avisos"].append(f"duração de {dur:.0f}s, fora da referência de {DUR_MIN} a {DUR_MAX}s: a história pede isso?")

    vol, pico = medir_audio(str(arq))
    r["volume_lufs"], r["pico_db"] = vol, pico
    if abs(vol - m.LUFS) > LUFS_FOLGA:
        r["reprovado"].append(f"volume em {vol} LUFS (o certo é perto de {m.LUFS})")
    if pico > PICO_MAX:
        r["reprovado"].append(f"áudio estourando (pico {pico} dB)")

    vel = float(plano.get("velocidade", 1.25))
    palavras, _, trechos, pedidos, v = m.tempos_da_versao(plano, v, vel)     # o `em` de verdade, sem o respiro
    r["legenda"] = " ".join(t for _, _, t in m.legendas(palavras, trechos, vel, pedidos))

    # quadros: 24 pontos do corte, mais o meio de cada imagem de baixo
    ems = [im.get("em", 0) for im in v["imagens"]]
    for im in v["imagens"]:
        if im.get("em", 0) >= dur:
            r["avisos"].append(f"a imagem {Path(im['arquivo']).name} entra depois do fim do corte")
    det = m.Rostos(m.W, m.H)
    brilhos, folha, pretos, sem_rosto = [], [], 0, 0
    pontos = np.linspace(0.2, dur - 0.3, 24)
    for k, t in enumerate(pontos):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * fps))
        ok, q = cap.read()
        if not ok:
            r["reprovado"].append(f"quadro ilegível em {t:.1f}s")
            continue
        topo = q.copy()
        topo[m.TOPO_H - m.FADE:] = 0
        if topo[: m.TOPO_H - m.FADE].mean() < 4:
            pretos += 1
        rostos = det.achar(topo)
        if rostos:
            x, y, w, h = (int(max(c, 0)) for c in max(rostos, key=lambda c: c[2]))
            brilhos.append(float(cv2.cvtColor(q[y: y + h, x: x + w], cv2.COLOR_BGR2GRAY).mean()))
        else:
            sem_rosto += 1
        if k % 2 == 0:
            mini = cv2.resize(q, (270, 480), interpolation=cv2.INTER_AREA)
            cv2.putText(mini, f"{t:.1f}s", (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 255, 255), 2)
            folha.append(mini)
    cap.release()
    if pretos:
        r["reprovado"].append(f"vídeo de cima preto em {pretos} de 24 pontos")
    if brilhos:
        r["brilho_rosto"] = round(float(np.median(brilhos)))
        if r["brilho_rosto"] < ROSTO_MIN:
            r["reprovado"].append(f"rosto escuro (brilho {r['brilho_rosto']}, mínimo {ROSTO_MIN})")
    if sem_rosto > 8:
        r["avisos"].append(f"nenhum rosto encontrado em {sem_rosto} de 24 pontos")

    for im in v["imagens"]:
        nome = Path(im["arquivo"]).name
        fonte = m.abrir_de_baixo(im)
        if isinstance(fonte, m.CenaDeBaixo):
            # numa cena vale o conjunto: um quadro escuro ou borrado entre dois planos é normal
            largura_min = CENA_LARGURA_MIN
            quadros, largura = [fonte.quadro(t) for t in np.linspace(0, 3, 7)], fonte.largura
        else:
            largura_min = IMAGEM_LARGURA_MIN
            quadros = [fonte.quadro(0)]
            with m.Image.open(im["arquivo"]) as orig:
                largura = orig.width
        cinzas = [cv2.cvtColor(q, cv2.COLOR_BGR2GRAY) for q in quadros]
        brilho = float(np.median([c.mean() for c in cinzas]))
        if brilho < IMAGEM_MIN:
            r["reprovado"].append(f"imagem escura: {nome} (brilho {brilho:.0f}, mínimo {IMAGEM_MIN})")
        if max(cv2.Laplacian(c, cv2.CV_64F).var() for c in cinzas) < IMAGEM_NITIDEZ_MIN:
            r["avisos"].append(f"imagem pouco nítida: {nome}")
        if largura < largura_min:
            r["avisos"].append(f"imagem pequena: {nome} ({largura}px de largura)")
    limites = ems + [dur]
    maior = max(b - a for a, b in zip(limites, limites[1:]))
    # ritmo da seção 10: cena em vídeo troca a cada 3 a 6 s (8 a 14 por corte); só com foto, a cada 10 s
    com_cena = any(isinstance(m.abrir_de_baixo(im), m.CenaDeBaixo) for im in v["imagens"])
    limite, minimo, regra = (8, 8, "3 a 6s") if com_cena else (15, 3, "10s")
    if maior > limite:
        r["avisos"].append(f"mesma imagem de baixo por {maior:.0f}s (a regra é trocar a cada {regra})")
    diferentes = len(set(im["arquivo"] for im in v["imagens"]))
    if diferentes < minimo:
        r["avisos"].append(f"{diferentes} imagens de baixo diferentes (o mínimo é {minimo})")
    palavras = " ".join(v["headline"]).replace("*", "").split()
    if not 6 <= len(palavras) <= 11:
        r["avisos"].append(f"headline com {len(palavras)} palavras (a regra é de 6 a 11)")
    if m.desenhar_headline(v["headline"]).width > m.W - 2 * m.MARGEM_TEXTO:
        r["reprovado"].append("headline não cabe na tela")

    if folha:
        folha += [np.zeros_like(folha[0])] * (12 - len(folha))
        destino = arq.with_name(arq.stem + " - revisao.jpg")
        destino.write_bytes(cv2.imencode(".jpg", np.vstack([np.hstack(folha[:6]), np.hstack(folha[6:])]))[1].tobytes())
        r["folha"] = str(destino)
    return r


def repetidas(plano):
    """{versão: [motivos]} de quem repete a cena de abertura ou a headline de uma versão anterior.

    O miolo pode repetir.
    """
    cenas, headlines, motivos = {}, {}, {}
    for v in plano["versoes"]:
        n = v["numero"]
        cena = Path(v["imagens"][0]["arquivo"]).name
        texto = " ".join(re.findall(r"\w+", " ".join(v["headline"]).lower()))
        if cena in cenas:
            motivos.setdefault(n, []).append(f"abre com a mesma cena da versão {cenas[cena]} ({cena})")
        if texto in headlines:
            motivos.setdefault(n, []).append(f"headline igual à da versão {headlines[texto]}")
        cenas.setdefault(cena, n)
        headlines.setdefault(texto, n)
    return motivos


def main():
    ap = argparse.ArgumentParser(description="Confere as versões prontas.")
    ap.add_argument("plano")
    ap.add_argument("--versoes")
    o = ap.parse_args()
    plano = m.carregar_plano(o.plano)
    quais = {int(x) for x in o.versoes.split(",")} if o.versoes else None
    res = [revisar(plano, v) for v in plano["versoes"] if quais is None or v["numero"] in quais]
    motivos = repetidas(plano)
    for r in res:
        r["reprovado"] += motivos.get(r["versao"], [])
    print(json.dumps({"versoes": res}, ensure_ascii=False, indent=2))
    sys.exit(1 if any(r["reprovado"] for r in res) else 0)


if __name__ == "__main__":
    main()
