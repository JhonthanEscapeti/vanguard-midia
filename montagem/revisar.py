#!/usr/bin/env python3
"""Confere as versões prontas de um corte (seção 12 do caderno).

  python revisar.py plano.json [--versoes 1,3]

Para cada versão, mede o que dá para medir e grava uma folha de quadros para
o Revisor olhar. "reprovado" = tem defeito técnico, volta para o Montador ou
para o bot de Imagens. "avisos" = o Revisor decide.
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

DUR_MIN, DUR_MAX = 30, 60
LUFS_FOLGA = 1.5
PICO_MAX = -0.1
ROSTO_MIN = 75        # brilho médio do rosto, de 0 a 255
IMAGEM_MIN = 45       # brilho médio da imagem de baixo
IMAGEM_NITIDEZ_MIN = 25
IMAGEM_LARGURA_MIN = 1080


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
        r["avisos"].append(f"duração de {dur:.0f}s, fora da regra de {DUR_MIN} a {DUR_MAX}s")

    vol, pico = medir_audio(str(arq))
    r["volume_lufs"], r["pico_db"] = vol, pico
    if abs(vol - m.LUFS) > LUFS_FOLGA:
        r["reprovado"].append(f"volume em {vol} LUFS (o certo é perto de {m.LUFS})")
    if pico > PICO_MAX:
        r["reprovado"].append(f"áudio estourando (pico {pico} dB)")

    v = m.tempos_da_versao(plano, v, float(plano.get("velocidade", 1.25)))[-1]     # o `em` de verdade, sem o respiro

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
            quadros, largura = [fonte.quadro(t) for t in np.linspace(0, 3, 7)], fonte.largura
        else:
            quadros = [fonte.quadro(0)]
            with m.Image.open(im["arquivo"]) as orig:
                largura = orig.width
        cinzas = [cv2.cvtColor(q, cv2.COLOR_BGR2GRAY) for q in quadros]
        brilho = float(np.median([c.mean() for c in cinzas]))
        if brilho < IMAGEM_MIN:
            r["reprovado"].append(f"imagem escura: {nome} (brilho {brilho:.0f}, mínimo {IMAGEM_MIN})")
        if max(cv2.Laplacian(c, cv2.CV_64F).var() for c in cinzas) < IMAGEM_NITIDEZ_MIN:
            r["avisos"].append(f"imagem pouco nítida: {nome}")
        if largura < IMAGEM_LARGURA_MIN:
            r["avisos"].append(f"imagem pequena: {nome} ({largura}px de largura)")
    limites = ems + [dur]
    maior = max(b - a for a, b in zip(limites, limites[1:]))
    if dur >= 30 and maior > 15:
        r["avisos"].append(f"mesma imagem de baixo por {maior:.0f}s (a regra é trocar a cada 10s)")
    if dur >= 30 and len(set(im["arquivo"] for im in v["imagens"])) < 3:
        r["avisos"].append("menos de 3 imagens de baixo diferentes")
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


def repeticoes(plano):
    """Regras entre versões: primeira imagem diferente e sequência nunca igual."""
    avisos, primeiras, sequencias = [], {}, {}
    for v in plano["versoes"]:
        seq = tuple(Path(im["arquivo"]).name for im in v["imagens"])
        if seq[0] in primeiras:
            avisos.append(f"versões {primeiras[seq[0]]} e {v['numero']} abrem com a mesma imagem ({seq[0]})")
        primeiras.setdefault(seq[0], v["numero"])
        if seq in sequencias:
            avisos.append(f"versões {sequencias[seq]} e {v['numero']} usam a mesma sequência de imagens")
        sequencias.setdefault(seq, v["numero"])
    return avisos


def main():
    ap = argparse.ArgumentParser(description="Confere as versões prontas.")
    ap.add_argument("plano")
    ap.add_argument("--versoes")
    o = ap.parse_args()
    plano = m.carregar_plano(o.plano)
    quais = {int(x) for x in o.versoes.split(",")} if o.versoes else None
    res = [revisar(plano, v) for v in plano["versoes"] if quais is None or v["numero"] in quais]
    print(json.dumps({"versoes": res, "avisos_do_corte": repeticoes(plano)}, ensure_ascii=False, indent=2))
    sys.exit(1 if any(r["reprovado"] for r in res) else 0)


if __name__ == "__main__":
    main()
