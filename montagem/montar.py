#!/usr/bin/env python3
"""Monta as versões de um corte a partir de um plano.json.

  python montar.py plano.json                  monta todas as versões do plano
  python montar.py plano.json --versoes 1,3    monta só algumas
  python montar.py plano.json --previa         gera só uma folha de quadros por versão
  python montar.py plano.json --paralelo 2     monta duas versões ao mesmo tempo

O formato do plano está em montagem/README.md. As medidas visuais seguem a
seção 9 de cadernos/caderno-de-cortes.md: se mudar lá, muda aqui.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unicodedata
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

AQUI = Path(__file__).resolve().parent
FONTE = str(AQUI / "fontes" / "Bangers-Regular.ttf")
CAVEIRA = AQUI / "fontes" / "caveira.png"
MODELO_ROSTO = str(AQUI / "modelos" / "face_detection_yunet_2023mar.onnx")

W, H, FPS = 1080, 1920, 30
TOPO_H = 1150                      # fim do vídeo de cima
FADE = 130                         # a imagem de baixo entra por cima destes px
FAIXA_Y = TOPO_H - FADE // 2       # meio da transição = meio da headline
LEGENDA_Y = 900                    # centro da legenda
ZOOM_MAX, ZOOM_SEG = 1.16, 3.5     # 100% a 116%, reabre a cada 3,5 s
DUPLA_Y, DUPLA_H = 160, 745        # janela do plano com duas pessoas
VERMELHO, AMARELO, BRANCO = (240, 18, 18), (255, 236, 0), (255, 255, 255)
LUFS = -11
MARGEM_TEXTO = 40
RESPIRO = 0.15                     # maior pausa que sobra na fala, em segundos
ANALISE = ".analise"                # dentro da pasta de saída; pode apagar, ele refaz
PASSO = 12                         # a análise procura rosto a cada 12 quadros
NOMES = {"Jonathan": "Jhonathan", "Jonatan": "Jhonathan", "Jhonatan": "Jhonathan"}   # valem em todo corte

# Curva de luz: clareia o rosto e mantém o preto do fundo.
CURVA = np.interp(
    np.arange(256),
    [0, 4, 16, 32, 64, 96, 128, 160, 200, 230, 255],
    [0, 2, 18, 44, 83, 118, 149, 181, 216, 240, 255],
).astype(np.uint8)


class ErroDePlano(Exception):
    pass


# ---------------------------------------------------------------- plano

def carregar_plano(caminho):
    caminho = Path(caminho).resolve()
    plano = json.loads(caminho.read_text(encoding="utf-8"))
    base = caminho.parent

    def achar(p, *pastas):
        p = Path(p).expanduser()
        for c in [p] if p.is_absolute() else [base / p, *[Path(x).expanduser() / p for x in pastas]]:
            if c.exists():
                return str(c)
        raise ErroDePlano(f"arquivo não encontrado: {p}")

    plano["video"] = achar(plano["video"])
    plano["transcricao"] = achar(plano["transcricao"])
    banco = plano.get("banco_de_imagens")
    pastas = [base / "imagens", base.parent / "imagens"]
    if banco:
        b = Path(banco).expanduser()
        pastas.append(b if b.is_absolute() else base / b)
    for v in plano["versoes"]:
        if not v.get("imagens"):
            raise ErroDePlano(f"versão {v['numero']} está sem imagens")
        for im in v["imagens"]:
            im["arquivo"] = achar(im["arquivo"], *pastas)
        v["imagens"].sort(key=lambda im: im.get("em", 0))
        if v["imagens"][0].get("em", 0) != 0:
            raise ErroDePlano(f"versão {v['numero']}: a primeira imagem precisa ter \"em\": 0")
        if len(v["headline"]) != 2:
            raise ErroDePlano(f"versão {v['numero']}: a headline precisa ter 2 linhas")
    saida = Path(plano.get("saida", "versoes")).expanduser()
    plano["saida"] = str(saida if saida.is_absolute() else base / saida)
    return plano


def nome_da_versao(plano, v):
    assunto = re.sub(r'[\\/:*?"<>|]', "", plano["assunto"]).strip()
    return f"{plano['corte']:02d} - {assunto} - Versao {v['numero']}"


def carregar_palavras(caminho, correcoes=None):
    dados = json.loads(Path(caminho).read_text(encoding="utf-8"))
    trocas = {limpar_palavra(k): v for k, v in {**NOMES, **(correcoes or {})}.items()}
    return [(p["ini"], p["fim"], trocas.get(limpar_palavra(p["palavra"]), p["palavra"])) for p in dados["palavras"]]


def tempo_medido(caminho):
    return json.loads(Path(caminho).read_text(encoding="utf-8")).get("tempo_das_palavras") == "medido"


# ---------------------------------------------------------------- áudio

def encaixar_no_silencio(video, t, palavras=(), janela=0.3):
    """Move o ponto de corte para o instante mais quieto por perto.

    Com `palavras` (tempos medidos), o ponto não sai do vão entre a palavra de
    antes e a de depois. Sem isso ele pode engolir ou incluir uma palavra.
    """
    ini, fim = t - janela, t + janela
    antes = [f for i, f, _ in palavras if (i + f) / 2 < t]
    depois = [i for i, f, _ in palavras if (i + f) / 2 >= t]
    if antes:
        ini = max(ini, min(antes[-1], t))
    if depois:
        fim = min(fim, max(depois[0], t))
    # 0,05 s de sobra para cada lado: a média abaixo precisa de 5 pontos
    ini, fim = max(ini - 0.05, 0), fim + 0.05
    bruto = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{ini:.3f}", "-t", f"{fim - ini:.3f}", "-i", video,
         "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
        check=True, capture_output=True).stdout
    a = np.frombuffer(bruto, np.int16).astype(np.float32)
    n = len(a) // 160
    if n < 8:
        return t
    rms = np.sqrt((a[: n * 160].reshape(n, 160) ** 2).mean(1))
    k = 5
    media = np.convolve(rms, np.ones(k) / k, "valid")
    return ini + (int(np.argmin(media)) + k / 2) * 0.01


def pausas(video, a, b, minima):
    """[(ini, fim)] dos silêncios entre a e b que passam de `minima` segundos."""
    bruto = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", video,
         "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
        check=True, capture_output=True).stdout
    som = np.frombuffer(bruto, np.int16).astype(np.float32)
    n = len(som) // 160
    db = 20 * np.log10(np.sqrt((som[: n * 160].reshape(n, 160) ** 2).mean(1)) + 1)
    # 26 dB abaixo da fala alta: respiração e chiado contam como pausa, fala baixa não
    quieto = np.concatenate([[False], db < np.percentile(db, 90) - 26, [False]])
    muda = np.flatnonzero(quieto[1:] != quieto[:-1])
    return [(a + i / 100, a + f / 100) for i, f in zip(muda[::2], muda[1::2]) if (f - i) / 100 > minima]


def tirar_respiro(video, trechos, pedidos, maximo):
    """Encurta para `maximo` segundos cada pausa que passa disso.

    Só tira do meio do silêncio, e a sobra fica nos dois lados, para não comer
    o começo nem o fim de palavra. Devolve os trechos e os pedidos já divididos.
    """
    novos, novos_pedidos = [], []
    for (a, b), (pa, pb) in zip(trechos, pedidos):
        for i, f in pausas(video, a, b, maximo + 0.08):     # menos que isso nem se nota
            corte_a, corte_b = i + maximo * 0.6, f - maximo * 0.4
            if corte_a - a < 0.3 or b - corte_b < 0.3:
                continue
            meio = (corte_a + corte_b) / 2
            novos.append((a, corte_a))
            novos_pedidos.append((pa, meio))
            a, pa = corte_b, meio
        novos.append((a, b))
        novos_pedidos.append((pa, pb))
    return novos, novos_pedidos


def adiantar(em, antes, depois, vel):
    """Passa o `em` de uma imagem, contado no corte com respiro, para o corte sem ele."""
    resta, novo, d = em * vel, 0.0, list(depois)
    for a, b in antes:
        t = a + min(resta, b - a)
        while d and d[0][0] >= a - 1e-6 and d[0][1] <= b + 1e-6:
            a1, b1 = d.pop(0)
            novo += min(max(t - a1, 0), b1 - a1)
            if b1 >= b - 1e-6:
                break
        resta -= b - a
        if resta < 0:
            break
    return novo / vel


def montar_audio(video, trechos, vel, destino):
    entradas, filtros = [], []
    for i, (a, b) in enumerate(trechos):
        d = b - a
        entradas += ["-ss", f"{a:.3f}", "-t", f"{d:.3f}", "-i", video]
        filtros.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo,afade=t=in:d=0.02,"
                       f"afade=t=out:st={max(d - 0.03, 0):.3f}:d=0.03[a{i}]")
    base = (";".join(filtros) + ";" + "".join(f"[a{i}]" for i in range(len(trechos)))
            + f"concat=n={len(trechos)}:v=0:a=1,atempo={vel},"
              "acompressor=threshold=-20dB:ratio=3:attack=5:release=80:makeup=2")
    alvo = f"loudnorm=I={LUFS}:TP=-1.5:LRA=7"
    log = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", *entradas, "-filter_complex",
         f"{base},{alvo}:print_format=json[o]", "-map", "[o]", "-f", "null", "-"],
        check=True, capture_output=True, text=True).stderr
    m = json.loads(log[log.rindex("{"): log.rindex("}") + 1])
    medido = (f"{alvo}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
              f":measured_thresh={m['input_thresh']}:offset={m['target_offset']}")
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", *entradas, "-filter_complex",
         f"{base},{medido},aresample=48000,aformat=channel_layouts=stereo[o]", "-map", "[o]", "-c:a", "aac", "-b:a", "192k", destino],
        check=True)


# ---------------------------------------------------------------- textos

def fonte(tam):
    return ImageFont.truetype(FONTE, tam)


def separar_destaques(linha):
    """'ELE FATUROU *R$ 15 MILHÕES*' -> [('ELE FATUROU ', branco), ('R$ 15 MILHÕES', amarelo)]"""
    return [(t, AMARELO if i % 2 else BRANCO) for i, t in enumerate(linha.upper().split("*")) if t]


def desenhar_headline(linhas):
    linhas = [separar_destaques(l) for l in linhas]
    tam = 64
    while True:
        f = fonte(tam)
        cav = int(tam * 0.86)
        larguras = [sum(f.getlength(t) for t, _ in l) for l in linhas]
        larguras[1] += cav + 6
        bw = int(max(larguras)) + 44
        if bw <= W - 2 * MARGEM_TEXTO or tam <= 40:
            break
        tam -= 2
    passo = int(tam * 0.96)
    bh = passo * 2 + 20
    im = Image.new("RGBA", (bw, bh + 24))          # sobra para acento e sombra
    d = ImageDraw.Draw(im)
    d.rectangle([0, 12, bw, 12 + bh], fill=VERMELHO + (255,))
    for n, (linha, larg) in enumerate(zip(linhas, larguras)):
        y = 12 + 10 + passo * n + passo // 2
        x = (bw - larg) / 2
        for camada in ("sombra", "texto"):
            cx = x
            for t, cor in linha:
                if camada == "sombra":
                    d.text((cx + 4, y + 4), t, font=f, fill=(0, 0, 0), anchor="lm",
                           stroke_width=4, stroke_fill=(0, 0, 0))
                else:
                    d.text((cx, y), t, font=f, fill=cor, anchor="lm",
                           stroke_width=4, stroke_fill=(0, 0, 0))
                cx += f.getlength(t)
        if n == 1:
            sk = Image.open(CAVEIRA).convert("RGBA").resize((cav, cav), Image.LANCZOS)
            im.alpha_composite(sk, (int(cx + 6), int(y - cav / 2)))
    return im


def desenhar_legenda(palavra):
    f = fonte(66)
    while f.getlength(palavra) > W - 2 * MARGEM_TEXTO - 20:
        f = fonte(f.size - 4)
    im = Image.new("RGBA", (int(f.getlength(palavra)) + 36, 110))
    ImageDraw.Draw(im).text((im.width / 2, 55), palavra, font=f, fill=BRANCO, anchor="mm",
                            stroke_width=6, stroke_fill=(0, 0, 0))
    return im


def limpar_palavra(p):
    p = unicodedata.normalize("NFC", p).strip()
    p = re.sub(r"^[^\w$]+|[^\w%$]+$", "", p)
    return p.upper()


def legendas(palavras, trechos, vel, pedidos=None):
    """[(ini, fim, texto)] no tempo do corte pronto.

    As palavras saem dos trechos pedidos no plano. O ajuste ao silêncio só move o
    som, e por isso não traz para a legenda uma palavra vizinha que ficou de fora.
    """
    saida, base = [], 0.0
    for (a, b), (pa, pb) in zip(trechos, pedidos or trechos):
        ws = [(i, f, limpar_palavra(p)) for i, f, p in palavras if pa <= (i + f) / 2 < pb and i < b and f > a]
        ws = [w for w in ws if w[2]]
        juntas = []
        for w in ws:                                # "R$" gruda no número
            if juntas and juntas[-1][2] == "R$":
                juntas[-1] = (juntas[-1][0], w[1], "R$ " + w[2])
            else:
                juntas.append(w)
        for k, (i, f, t) in enumerate(juntas):
            prox = juntas[k + 1][0] if k + 1 < len(juntas) else b
            fim = min(prox, max(f, i) + 0.6, b)
            saida.append((base + (max(i, a) - a) / vel, base + (fim - a) / vel, t))
        base += (b - a) / vel
    return saida


# ---------------------------------------------------------------- enquadramento

class Rostos:
    LARG = 640

    def __init__(self, larg, alt):
        self.esc = larg / self.LARG
        self.tam = (self.LARG, int(alt / self.esc))
        self.det = cv2.FaceDetectorYN.create(MODELO_ROSTO, "", self.tam, 0.55)

    def achar(self, quadro):
        _, r = self.det.detect(cv2.resize(quadro, self.tam, interpolation=cv2.INTER_AREA))
        if r is None:
            return []
        rs = [tuple(float(v) * self.esc for v in x[:4]) for x in r]
        maior = max(x[2] for x in rs)
        return [x for x in rs if x[2] > maior * 0.45]   # ignora gente no fundo


def ir_para(cap, fps, t):
    cap.set(cv2.CAP_PROP_POS_FRAMES, max(int(round(t * fps)), 0))


def abrir_analise(video, pasta):
    """O que já se sabe do vídeo: {"info", "dif": {quadro: mudança}, "rostos": {quadro: rostos}}."""
    st = Path(video).stat()
    selo = [st.st_size, int(st.st_mtime)]
    arquivo = Path(pasta) / "analise.json"
    try:
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
        if dados["selo"] == selo:
            for k in ("dif", "rostos"):
                dados[k] = {int(q): v for q, v in dados[k].items()}
            return dados
    except (OSError, ValueError, KeyError):
        pass
    return {"selo": selo, "info": None, "dif": {}, "rostos": {}}


def analisar(video, trechos, pasta):
    """Lê uma vez só os trechos que as versões usam e guarda o resultado em `pasta`.

    As 5 versões repetem quase os mesmos trechos, e abrir o 4K inteiro é o que
    mais demora. Fica guardada também uma cópia pequena de um quadro a cada
    PASSO, e é dela que sai a prévia.
    """
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    dados = abrir_analise(video, pasta)
    cap = cv2.VideoCapture(video)
    fps = cap.get(cv2.CAP_PROP_FPS)
    vw, vh = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    dados["info"] = [vw, vh, fps]
    inicios = {int(round(a * fps)) for a, _ in trechos} - dados["rostos"].keys()
    faltam = sorted({q for a, b in trechos for q in range(int(round(a * fps)), int(round(b * fps)) + 1)}
                    - dados["dif"].keys() | inicios)
    blocos = []
    for q in faltam:
        if blocos and q - blocos[-1][1] <= PASSO:       # buraco pequeno: lê junto
            blocos[-1][1] = q
        else:
            blocos.append([q, q])
    det = Rostos(vw, vh) if blocos else None
    for ini, fim in blocos:
        cap.set(cv2.CAP_PROP_POS_FRAMES, max(ini - 1, 0))      # um antes, para medir a mudança do primeiro
        ant, dif_ant = None, 0.0
        for n in range(max(ini - 1, 0), fim + 1):
            ok, q = cap.read()
            if not ok:
                break
            mini = cv2.cvtColor(cv2.resize(q, (64, 36)), cv2.COLOR_BGR2GRAY).astype(np.int16)
            dif = 0.0 if ant is None else float(np.abs(mini - ant).mean())
            troca = trocou_de_camera(dif, dif_ant)
            ant, dif_ant = mini, dif
            if n < ini:
                continue
            dados["dif"][n] = round(dif, 3)
            if n % PASSO == 0 or n in inicios or troca:
                dados["rostos"][n] = det.achar(q)
                cv2.imwrite(str(pasta / f"{n}.jpg"), cv2.resize(q, (vw * 720 // vh, 720), interpolation=cv2.INTER_AREA))
    cap.release()
    if blocos:
        tmp = pasta / f"analise.{os.getpid()}.tmp"
        tmp.write_text(json.dumps(dados), encoding="utf-8")
        tmp.replace(pasta / "analise.json")
    return dados


def analisar_cenas(versoes, pasta):
    """Põe em cada cena do plano a `medida` dela. As versões repetem quase todas as cenas."""
    arquivo = Path(pasta) / "cenas.json"
    try:
        sabidas = json.loads(arquivo.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        sabidas = {}
    antes = len(sabidas)
    for v in versoes:
        for im in filter(eh_cena, v["imagens"]):
            st = Path(im["arquivo"]).stat()
            chave = f"{im['arquivo']}|{st.st_size}|{int(st.st_mtime)}|{im.get('inicio', 0)}|{im.get('foco')}"
            if chave not in sabidas:
                c = CenaDeBaixo(im["arquivo"], im.get("inicio", 0), im.get("foco"))
                sabidas[chave] = [c.fps, c.largura, c.m.tolist()]
            im["medida"] = sabidas[chave]
    if len(sabidas) > antes:
        tmp = Path(pasta) / f"cenas.{os.getpid()}.tmp"
        tmp.write_text(json.dumps(sabidas), encoding="utf-8")
        tmp.replace(arquivo)


def trocou_de_camera(dif, dif_ant):
    # troca de câmera é um pico isolado; movimento na cena sobe aos poucos
    return dif > 10 and dif > 3 * dif_ant


def planejar_planos(dados, trechos):
    """Divide cada trecho nas trocas de câmera e decide o enquadramento de cada plano."""
    vw, vh, fps = dados["info"]
    planos = []
    for a, b in trechos:
        primeiro = int(round(a * fps))
        dif_ant = 0.0
        for i in range(int((b - a) * fps)):
            n, t = primeiro + i, a + i / fps
            if n not in dados["dif"]:       # o vídeo acabou
                break
            dif = dados["dif"][n] if i else 0.0
            if i == 0 or trocou_de_camera(dif, dif_ant):
                if i:
                    planos[-1]["fim"] = t
                planos.append({"ini": t, "fim": b, "rostos": []})
            dif_ant = dif
            if n in dados["rostos"]:
                planos[-1]["rostos"].append(dados["rostos"][n])

    anterior = None
    for p in planos:
        am = [r for r in p.pop("rostos") if r]
        dupla = [r for r in am if len(r) >= 2]
        if am and len(dupla) >= max(2, len(am) * 0.25):   # rosto de lado nem sempre é detectado
            esq = float(np.median([min(x for x, *_ in r) for r in dupla]))
            dir_ = float(np.median([max(x + w for x, _, w, _ in r) for r in dupla]))
            esc = min(DUPLA_H / vh, W / min(dir_ - esq + 0.12 * vw, vw))
            p.update(modo="dupla", cx=(esq + dir_) / 2, esc=esc)
        elif am:
            maiores = [max(r, key=lambda x: x[2]) for r in am]
            p.update(modo="solo",
                     cx=float(np.median([x + w / 2 for x, _, w, _ in maiores])),
                     cy=float(np.median([y + h / 2 for _, y, _, h in maiores])))
        elif anterior:
            p.update({k: anterior[k] for k in ("modo", "cx", "cy", "esc") if k in anterior})
        else:
            p.update(modo="solo", cx=vw / 2, cy=vh * 0.4)
        anterior = p
    return planos


def tratar(img):
    """Curva de luz, um pouco mais de cor e nitidez leve."""
    img = cv2.LUT(img, CURVA)
    cinza = cv2.cvtColor(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    img = cv2.addWeighted(img, 1.10, cinza, -0.10, 0)
    return cv2.addWeighted(img, 1.35, cv2.GaussianBlur(img, (0, 0), 1.6), -0.35, 0)


def enquadrar(q, p, t, vw, vh):
    if p["modo"] == "solo":
        base = max(TOPO_H / vh, W / vw)
        z = 1 + (ZOOM_MAX - 1) * (((t - p["ini"]) % ZOOM_SEG) / ZOOM_SEG)
        s = base * z
        lw, lh = W / s, TOPO_H / s
        x0 = np.clip(p["cx"] - lw / 2, 0, vw - lw)
        y0_aberto = np.clip(p["cy"] - 0.36 * TOPO_H / base, 0, vh - TOPO_H / base)
        # o zoom fecha em direção ao rosto
        y0 = np.clip(p["cy"] - (p["cy"] - y0_aberto) / z, 0, vh - lh)
        m = np.float32([[s, 0, -x0 * s], [0, s, -y0 * s]])
        return tratar(cv2.warpAffine(q, m, (W, TOPO_H), flags=cv2.INTER_LINEAR,
                                     borderMode=cv2.BORDER_REPLICATE))
    s = p["esc"]
    lw = W / s
    x0 = float(np.clip(p["cx"] - lw / 2, 0, max(vw - lw, 0)))
    alt = min(int(round(vh * s)), TOPO_H)
    y = DUPLA_Y + (DUPLA_H - alt) // 2
    frente = tratar(cv2.warpAffine(q, np.float32([[s, 0, -x0 * s], [0, s, 0]]), (W, alt),
                                   flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REPLICATE))
    r = TOPO_H / vh
    xb = int((vw * r - W) / 2)
    fundo = cv2.resize(q, (int(vw * r) // 8, TOPO_H // 8), interpolation=cv2.INTER_AREA)
    fundo = cv2.GaussianBlur(fundo[:, xb // 8: xb // 8 + W // 8], (0, 0), 5)
    topo = cv2.convertScaleAbs(cv2.resize(fundo, (W, TOPO_H)), alpha=0.45)
    topo[y: y + alt] = frente
    return topo


# ---------------------------------------------------------------- composição

def imagem_de_baixo(arquivo):
    alt = H - (TOPO_H - FADE)
    im = ImageOps.exif_transpose(Image.open(arquivo)).convert("RGB")
    im = ImageOps.fit(im, (W, alt), Image.LANCZOS, centering=(0.5, 0.35))
    return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)


class CenaDeBaixo:
    """Vídeo na parte de baixo: toca sem som, em velocidade normal, e recomeça se acabar.

    `inicio` é o segundo da cena em que ele começa. As tarjas pretas de filme saem,
    e o corte fica centralizado no rosto, quando há um. `foco` (0 a 1) manda no lugar dele.
    """

    def __init__(self, arquivo, inicio=0.0, foco=None, medida=None):
        self.arquivo, self.inicio = arquivo, float(inicio)
        self.alt = H - (TOPO_H - FADE)
        self.fps, self.largura, m = medida or self.medir(foco)
        self.m = np.float32(m)
        self.cap, self.lido, self.atual, self.volta = None, -1, None, 0

    def medir(self, foco):
        """[qps, largura útil, enquadramento]. Demora 1 s, e por isso `analisar_cenas` guarda."""
        arquivo = self.arquivo
        cap = cv2.VideoCapture(arquivo)
        fps = cap.get(cv2.CAP_PROP_FPS) or 30
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        primeiro = int(self.inicio * fps)
        if total - primeiro < fps:
            raise ErroDePlano(f"a cena tem menos de 1 segundo a partir do início pedido: {arquivo}")
        amostras = []
        for i in np.linspace(primeiro, min(total - 1, primeiro + int(6 * fps)), 9).astype(int):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(i))
            ok, q = cap.read()
            if ok:
                amostras.append(q)
        cap.release()
        if not amostras:
            raise ErroDePlano(f"não consegui ler a cena: {arquivo}")
        luz = np.max([a.max(2) for a in amostras], 0)
        linhas = np.flatnonzero(np.percentile(luz, 97, 1) > 12)
        colunas = np.flatnonzero(np.percentile(luz, 97, 0) > 12)
        alt, larg = luz.shape
        y0, y1, x0, x1 = 0, alt, 0, larg
        if len(linhas) > alt * 0.4 and len(colunas) > larg * 0.3:
            y0, y1, x0, x1 = linhas[0], linhas[-1] + 1, colunas[0], colunas[-1] + 1
            # a compressão mancha a borda da tarja: entra 4 px onde havia uma
            y0, y1 = y0 + 4 * (y0 > 0), y1 - 4 * (y1 < alt)
            x0, x1 = x0 + 4 * (x0 > 0), x1 - 4 * (x1 < larg)
        esc = max(W / (x1 - x0), self.alt / (y1 - y0))
        if foco is None:
            det = Rostos(larg, alt)
            rostos = [max(r, key=lambda x: x[2]) for r in map(det.achar, amostras) if r]
            centro = float(np.median([x + w / 2 for x, _, w, _ in rostos])) if rostos else (x0 + x1) / 2
        else:
            centro = x0 + float(foco) * (x1 - x0)
        vx = float(np.clip(centro - W / esc / 2, x0, x1 - W / esc))
        vy = (y0 + y1) / 2 - self.alt / esc / 2
        return [float(fps), int(x1 - x0), [[float(esc), 0, float(-vx * esc)], [0, float(esc), float(-vy * esc)]]]

    def quadro(self, t):
        alvo = int((self.inicio + max(t, 0)) * self.fps) - self.volta
        if self.cap is None:
            self.cap = cv2.VideoCapture(self.arquivo)
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, alvo)
            self.lido = alvo - 1
        while self.lido < alvo:
            ok, q = self.cap.read()
            if not ok:                              # acabou: volta para o início pedido
                comeco = int(self.inicio * self.fps)
                self.volta += self.lido + 1 - comeco
                alvo = comeco
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, comeco)
                self.lido = comeco - 1
                continue
            self.lido += 1
            if self.lido == alvo:
                self.atual = cv2.warpAffine(q, self.m, (W, self.alt), flags=cv2.INTER_LINEAR,
                                            borderMode=cv2.BORDER_REPLICATE)
        return self.atual


class FotoDeBaixo:
    def __init__(self, arquivo):
        self.img = imagem_de_baixo(arquivo)

    def quadro(self, t):
        return self.img


def eh_cena(im):
    return Path(im["arquivo"]).suffix.lower() in (".mp4", ".mov", ".webm", ".mkv")


def abrir_de_baixo(im):
    if eh_cena(im):
        return CenaDeBaixo(im["arquivo"], im.get("inicio", 0), im.get("foco"), im.get("medida"))
    return FotoDeBaixo(im["arquivo"])


class Camada:
    """Texto com transparência, pronto para colar num quadro."""

    def __init__(self, im, cx, cy):
        a = np.asarray(im)
        self.img = cv2.cvtColor(a[..., :3], cv2.COLOR_RGB2BGR)
        self.a = a[..., 3].astype(np.float32) / 255
        self.b = 1 - self.a
        self.x, self.y = int(cx - im.width / 2), int(cy - im.height / 2)

    def colar(self, q):
        h, w = self.a.shape
        alvo = q[self.y: self.y + h, self.x: self.x + w]
        alvo[:] = cv2.blendLinear(alvo.copy(), self.img, self.b, self.a)


class Compositor:
    def __init__(self, versao, legs, info):
        self.vw, self.vh, _ = info
        self.imagens = [(im.get("em", 0), abrir_de_baixo(im)) for im in versao["imagens"]]
        self.legs = legs
        self.cache = {}
        self.headline = Camada(desenhar_headline(versao["headline"]), W / 2, FAIXA_Y)
        rampa = np.linspace(0, 1, FADE, dtype=np.float32)
        rampa = rampa * rampa * (3 - 2 * rampa)
        self.sobe = np.repeat(rampa[:, None], W, 1)
        self.desce = 1 - self.sobe

    def quadro(self, q, plano, t_fonte, t_corte):
        out = np.empty((H, W, 3), np.uint8)
        out[:TOPO_H] = enquadrar(q, plano, t_fonte, self.vw, self.vh)
        em, cena = [x for x in self.imagens if x[0] <= t_corte + 1e-6][-1]
        baixo = cena.quadro(t_corte - em)
        ini = TOPO_H - FADE
        out[ini:TOPO_H] = cv2.blendLinear(out[ini:TOPO_H].copy(), baixo[:FADE].copy(), self.desce, self.sobe)
        out[TOPO_H:] = baixo[FADE:]
        self.headline.colar(out)
        for i, f, t in self.legs:
            if i <= t_corte < f:
                if t not in self.cache:
                    self.cache[t] = Camada(desenhar_legenda(t), W / 2, LEGENDA_Y)
                self.cache[t].colar(out)
                break
        return out


def quadros(video, trechos, vel, planos, fps):
    """Gera (quadro, plano, tempo na fonte, tempo no corte) a 30 qps, já acelerado."""
    cap = cv2.VideoCapture(video)
    base = 0.0
    n = 0
    for a, b in trechos:
        ir_para(cap, fps, a)
        primeiro = int(round(a * fps))
        lido, q = primeiro - 1, None
        fim = base + (b - a) / vel
        while n / FPS < fim - 1e-6:
            t_corte = n / FPS
            t = a + (t_corte - base) * vel
            alvo = max(int(t * fps + 0.5), primeiro)
            while lido < alvo:
                if not cap.grab():
                    break
                lido += 1
                if lido == alvo:
                    q = cap.retrieve()[1]
            if q is None:
                raise ErroDePlano(f"o vídeo acabou antes do trecho {a:.1f}-{b:.1f}")
            servem = [p for p in planos if p["ini"] - 0.02 <= alvo / fps < p["fim"] - 0.02]
            p = next((p for p in servem if a - 0.05 <= p["ini"] <= b), servem[0] if servem else None)
            yield q, p or min(planos, key=lambda p: abs(p["ini"] - t)), t, t_corte
            n += 1
        base = fim
    cap.release()


def quadros_da_previa(dados, pasta, trechos, vel, planos, quantos=12):
    """Como `quadros`, mas só `quantos` deles, tirados da cópia pequena e não do 4K."""
    vw, vh, fps = dados["info"]
    guardados = np.array(sorted(dados["rostos"]))
    dur = sum(b - a for a, b in trechos) / vel
    for t_corte in np.linspace(0.3, dur - 0.5, quantos):
        base = 0.0
        for a, b in trechos:
            if t_corte < base + (b - a) / vel:
                break
            base += (b - a) / vel
        t = min(a + (t_corte - base) * vel, b)
        p = next((p for p in planos if p["ini"] - 0.02 <= t < p["fim"]), None) or min(planos, key=lambda p: abs(p["ini"] - t))
        # o quadro guardado mais perto, sem sair do mesmo plano de câmera
        servem = guardados[(guardados >= p["ini"] * fps - 0.5) & (guardados < p["fim"] * fps - 0.5)]
        servem = servem if len(servem) else guardados
        n = int(servem[np.argmin(np.abs(servem - t * fps))])
        q = cv2.imread(str(Path(pasta) / f"{n}.jpg"))
        yield cv2.resize(q, (vw, vh)), p, t, float(t_corte)


def tempos_da_versao(plano, v, vel):
    """Encaixa os trechos no silêncio, tira o respiro e acerta o `em` das imagens.

    Devolve (palavras, trechos com respiro, trechos finais, pedidos, versão com o `em` final).
    """
    pedidos = [list(map(float, x)) for x in (v.get("trechos") or plano["trechos"])]
    if v.get("abertura"):
        pedidos.insert(0, list(map(float, v["abertura"])))
    for a, b in pedidos:
        if b <= a:
            raise ErroDePlano(f"trecho invertido: {a}-{b}")
    palavras = carregar_palavras(plano["transcricao"], plano.get("correcoes"))
    medidas = palavras if tempo_medido(plano["transcricao"]) else ()
    inteiros = [(encaixar_no_silencio(plano["video"], a, medidas), encaixar_no_silencio(plano["video"], b, medidas))
                for a, b in pedidos]
    trechos = inteiros
    respiro = v.get("respiro", plano.get("respiro", RESPIRO))
    if respiro:
        trechos, pedidos = tirar_respiro(plano["video"], inteiros, pedidos, float(respiro))
        v = {**v, "imagens": [{**im, "em": adiantar(im.get("em", 0), inteiros, trechos, vel)} for im in v["imagens"]]}
    return palavras, inteiros, trechos, pedidos, v


def montar_versao(plano, v, dados, tempos, previa=False):
    t0 = time.time()
    vel = float(plano.get("velocidade", 1.25))
    palavras, inteiros, trechos, pedidos, v = tempos
    planos, info = planejar_planos(dados, inteiros), dados["info"]
    legs = legendas(palavras, trechos, vel, pedidos)
    comp = Compositor(v, legs, info)
    dur = sum(b - a for a, b in trechos) / vel
    saida = Path(plano["saida"])
    saida.mkdir(parents=True, exist_ok=True)
    nome = nome_da_versao(plano, v)

    if previa:
        folha = [cv2.resize(comp.quadro(*x), (270, 480), interpolation=cv2.INTER_AREA)
                 for x in quadros_da_previa(dados, saida / ANALISE, trechos, vel, planos)]
        destino = saida / f"{nome} - previa.jpg"
        ok, buf = cv2.imencode(".jpg", np.vstack([np.hstack(folha[:6]), np.hstack(folha[6:])]))
        destino.write_bytes(buf.tobytes())
        return {"arquivo": str(destino), "duracao": round(dur, 1), "segundos_de_maquina": round(time.time() - t0, 1)}

    destino = saida / f"{nome}.mp4"
    with tempfile.TemporaryDirectory() as tmp:
        audio = f"{tmp}/audio.m4a"
        montar_audio(plano["video"], trechos, vel, audio)
        parcial = f"{tmp}/video.mp4"
        p = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}",
             "-r", str(FPS), "-i", "-", "-i", audio, "-map", "0:v", "-map", "1:a",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
             "-c:a", "copy", "-movflags", "+faststart", parcial],
            stdin=subprocess.PIPE)
        try:
            for x in quadros(plano["video"], trechos, vel, planos, info[2]):
                p.stdin.write(comp.quadro(*x).data)
        finally:
            p.stdin.close()
            codigo = p.wait()
        if codigo:
            raise RuntimeError("o ffmpeg falhou ao gravar o vídeo")
        # só aparece na pasta de saída quando está completo
        pronto = destino.with_suffix(".parcial")
        pronto.write_bytes(Path(parcial).read_bytes())
        pronto.replace(destino)
    return {"arquivo": str(destino), "duracao": round(dur, 1), "segundos_de_maquina": round(time.time() - t0, 1)}


def main():
    ap = argparse.ArgumentParser(description="Monta as versões de um corte.")
    ap.add_argument("plano")
    ap.add_argument("--versoes", help="ex.: 1,3")
    ap.add_argument("--previa", action="store_true")
    ap.add_argument("--paralelo", type=int, default=1)
    o = ap.parse_args()
    try:
        plano = carregar_plano(o.plano)
    except (ErroDePlano, KeyError, json.JSONDecodeError) as e:
        sys.exit(f"ERRO no plano: {e!r}")
    quais = {int(x) for x in o.versoes.split(",")} if o.versoes else None
    fila = [v for v in plano["versoes"] if quais is None or v["numero"] in quais]
    if not fila:
        sys.exit("ERRO: nenhuma versão do plano bate com --versoes")
    t0 = time.time()
    vel = float(plano.get("velocidade", 1.25))
    falhas = 0
    tempos = []
    for v in fila:
        try:
            tempos.append((v, tempos_da_versao(plano, v, vel)))
        except Exception as e:
            falhas += 1
            print(json.dumps({"versao": v["numero"], "ok": False, "erro": str(e)}, ensure_ascii=False), flush=True)
    dados = analisar(plano["video"], [x for _, t in tempos for x in t[1]], Path(plano["saida"]) / ANALISE)
    analisar_cenas([t[-1] for _, t in tempos], Path(plano["saida"]) / ANALISE)
    print(json.dumps({"analise": "ok", "segundos_de_maquina": round(time.time() - t0, 1)}), flush=True)
    with ProcessPoolExecutor(max(o.paralelo, 1)) as ex:
        tarefas = [(v, ex.submit(montar_versao, plano, v, dados, t, o.previa)) for v, t in tempos]
        for v, tarefa in tarefas:
            try:
                print(json.dumps({"versao": v["numero"], "ok": True, **tarefa.result()}, ensure_ascii=False), flush=True)
            except Exception as e:
                falhas += 1
                print(json.dumps({"versao": v["numero"], "ok": False, "erro": str(e)}, ensure_ascii=False), flush=True)
    sys.exit(1 if falhas else 0)


if __name__ == "__main__":
    main()
