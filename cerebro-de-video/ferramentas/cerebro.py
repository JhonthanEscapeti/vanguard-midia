#!/usr/bin/env python3
"""O segundo cérebro dos vídeos. Só precisa do Python, sem instalar nada.

  python3 ferramentas/cerebro.py procurar "luxo bolsa"   o que o Jhonathan já pediu, aprovou ou viu para essa ideia
  python3 ferramentas/cerebro.py placar                  quantos pedidos por vídeo e que regra mais se repete
  python3 ferramentas/cerebro.py novo C04-R01 "Título"   abre a pasta de um vídeo novo
  python3 ferramentas/cerebro.py atualizar               confere tudo e refaz a pasta indice/

A fonte é videos/*/registro.json (pedidos e aprovações), videos/*/ficha.md (o que aparece
em cada fala) e regras/pedidos-ao-editor.md. A pasta indice/ é gerada: nunca edite à mão.
"""
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
VIDEOS, REGRAS, INDICE = RAIZ / "videos", RAIZ / "regras/pedidos-ao-editor.md", RAIZ / "indice"
VAZIAS = set("a o as os e de da do das dos em no na nos nas um uma que com por para pra pro ele ela eu se ou".split())
CAMPOS = ("id", "rodada", "data", "tempo", "fala", "estava", "quer", "regras", "referencias", "resolvido")


def termos(texto):
    """Palavras sem acento e sem plural simples, para 'bolsas' achar 'bolsa'."""
    t = "".join(c for c in unicodedata.normalize("NFD", str(texto).lower()) if not unicodedata.combining(c))
    return {p[:-1] if len(p) > 3 and p.endswith("s") else p for p in re.findall(r"[a-z0-9]+", t) if p not in VAZIAS}


def ler_regras():
    return {int(n): t for n, t in re.findall(r"^\*\*(\d+)\. (.+?)\.?\*\*", REGRAS.read_text(encoding="utf-8"), re.M)}


def ler_videos():
    lista = []
    for arq in sorted(VIDEOS.glob("*/registro.json")):
        try:
            lista.append(json.loads(arq.read_text(encoding="utf-8")))
        except json.JSONDecodeError as e:
            sys.exit(f"{arq.relative_to(RAIZ)} está com erro de escrita: {e}")
    return lista


def conferir(videos, regras):
    erros, vistos = [], set()
    for v in videos:
        c = v.get("codigo", "?")
        if not (VIDEOS / c / "registro.json").exists():
            erros.append(f"{c}: o código não bate com o nome da pasta")
        if (v.get("pedidos") or v.get("aprovados")) and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v.get("avaliado_em", "")):
            erros.append(f"{c}: falta avaliado_em, no formato 2027-01-04")
        for p in v.get("pedidos", []):
            i = p.get("id", f"{c} (pedido sem id)")
            erros += [f"{i}: falta o campo {k}" for k in CAMPOS if k not in p]
            if i in vistos:
                erros.append(f"{i}: id repetido")
            vistos.add(i)
            erros += [f"{i}: a regra {r} não existe" for r in p.get("regras", []) if r not in regras]
    return erros


def cenas(codigo):
    """Linhas da tabela 'Fala e inserção' da ficha: o que apareceu em cada fala."""
    arq = VIDEOS / codigo / "ficha.md"
    if not arq.exists():
        return
    bloco = re.search(r"## Fala e inser.*?\n(.*?)(?=\n## |\Z)", arq.read_text(encoding="utf-8"), re.S)
    for linha in (bloco[1].splitlines() if bloco else []):
        c = [x.strip() for x in linha.strip("|").split("|")]
        if linha.startswith("|") and len(c) >= 3 and c[0] != "Tempo" and not c[0].startswith("---"):
            yield c


def procurar(texto, videos, limite=15):
    busca, achados = termos(texto), []
    for v in videos:
        for p in v["pedidos"]:
            linha = f"PEDIU    {p['id']} {p['tempo']} | {p['fala']} | {p['quer']} (antes: {p['estava']})"
            achados.append((3, linha, [p["fala"], p["quer"], *p["referencias"]]))
        for a in v["aprovados"]:
            achados.append((2, f"APROVOU  {v['codigo']} {a['tempo']} | {a['fala']} | {a['imagem']}", [a["fala"], a["imagem"], *a["referencias"]]))
        for c in cenas(v["codigo"]):
            achados.append((1, f"SÓ VISTO {v['codigo']} {c[0]} | {c[1]} | {c[2]}", c[1:]))
    pontos = [(len(busca & termos(" ".join(t))), peso, linha) for peso, linha, t in achados]
    return [l for n, _, l in sorted((x for x in pontos if x[0]), key=lambda x: (-x[0], -x[1]))[:limite]]


def placar(videos, regras):
    avaliados = [v for v in videos if v["pedidos"] or v["aprovados"]]
    if not avaliados:
        return "Nenhum vídeo avaliado ainda.\n"
    rodadas, por_regra, onde, soltos, abertos = defaultdict(dict), Counter(), defaultdict(set), [], 0
    for v in avaliados:
        mes = v["avaliado_em"][:7]
        rodadas[mes, "V1"].setdefault(v["codigo"], 0)
        for p in v["pedidos"]:
            r = rodadas[mes, p["rodada"]]
            r[v["codigo"]] = r.get(v["codigo"], 0) + 1
            abertos += not p["resolvido"]
            if not p["regras"]:
                soltos.append(p["id"])
            for r in p["regras"]:
                por_regra[r] += 1
                onde[r].add(v["codigo"])
    total = sum(len(v["pedidos"]) for v in avaliados)
    t = ["# Placar", "", "Gerado por `cerebro.py atualizar`. Não editar à mão.", "",
         f"**{total} pedidos em {len(avaliados)} vídeos avaliados. Ainda sem resolver: {abertos}.**", "",
         "A meta é este número cair a cada mês: menos pedidos por vídeo na primeira versão.", "",
         "| Mês | Rodada | Vídeos | Pedidos | Pedidos por vídeo |", "|---|---|---|---|---|"]
    for (mes, r), d in sorted(rodadas.items()):
        t.append(f"| {mes} | {r} | {len(d)} | {sum(d.values())} | {sum(d.values()) / len(d):.1f} |".replace(".", ","))
    t += ["", "## Regras que mais aparecem nos pedidos", "", "Um pedido pode bater em duas regras.", "",
          "| Regra | Pedidos | Vídeos |", "|---|---|---|"]
    t += [f"| {r}. {regras[r]} | {n} | {len(onde[r])} |" for r, n in por_regra.most_common()]
    if soltos:
        t += ["", "## Pedidos sem regra", "", "Três parecidos viram proposta de regra nova.", "", ", ".join(soltos)]
    return "\n".join(t) + "\n"


def referencias(videos):
    usos = defaultdict(lambda: {"pediu": [], "aprovou": []})
    for v in videos:
        for p in v["pedidos"]:
            for r in p["referencias"]:
                usos[r]["pediu"].append(f"{p['fala']} ({p['id']})")
        for a in v["aprovados"]:
            for r in a["referencias"]:
                usos[r]["aprovou"].append(f"{a['fala']} ({v['codigo']})")
    t = ["# Referências do Jhonathan", "", "Quem e o que ele pede ou aprova, e em que fala. Gerado por `cerebro.py atualizar`. Não editar à mão.", "",
         "| Referência | Vezes | Pediu em | Aprovou em |", "|---|---|---|---|"]
    for nome, u in sorted(usos.items(), key=lambda x: (-len(x[1]["pediu"]) - len(x[1]["aprovou"]), x[0])):
        t.append(f"| {nome} | {len(u['pediu']) + len(u['aprovou'])} | {'; '.join(u['pediu'])} | {'; '.join(u['aprovou'])} |")
    return "\n".join(t) + "\n"


def lista(videos):
    t = ["# Vídeos", "", "Gerado por `cerebro.py atualizar`. Não editar à mão.", "",
         "| Vídeo | Versão | Situação | Pedidos | Publicado | Resultado |", "|---|---|---|---|---|---|"]
    for v in videos:
        res = ", ".join(f"{k}: {x}" for k, x in v["resultado"].items())
        t.append(f"| [{v['codigo']} {v['titulo']}](../videos/{v['codigo']}/ficha.md) | {v['versao_atual']} | {v['situacao']} | {len(v['pedidos'])} | {v['publicado_em']} | {res} |")
    return "\n".join(t) + "\n"


def novo(codigo, titulo):
    if not re.fullmatch(r"C\d{2}-R\d{2}", codigo):
        sys.exit("O código é o do roteiro, no formato C04-R01.")
    pasta = VIDEOS / codigo
    if pasta.exists():
        sys.exit(f"{codigo} já existe.")
    pasta.mkdir()
    d = dict(codigo=codigo, titulo=titulo, versao_atual="V1", situacao="esperando avaliação", avaliado_em="", publicado_em="", link="", resultado={}, pedidos=[], aprovados=[])
    (pasta / "registro.json").write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (pasta / "ficha.md").write_text((VIDEOS / "_modelo.md").read_text(encoding="utf-8").replace("CODIGO", codigo).replace("TITULO", titulo), encoding="utf-8")
    print(f"Criado: videos/{codigo}/")


def main():
    acao, resto = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if acao == "novo" and len(resto) == 2:
        return novo(*resto)
    if acao not in ("procurar", "placar", "atualizar") or (acao == "procurar") != bool(resto):
        sys.exit(__doc__)
    videos, regras = ler_videos(), ler_regras()
    erros = conferir(videos, regras)
    if erros:
        sys.exit("Conserte antes de seguir:\n- " + "\n- ".join(erros))
    if acao == "procurar":
        print("\n".join(procurar(" ".join(resto), videos)) or "Nada parecido ainda. É referência nova.")
    elif acao == "placar":
        print(placar(videos, regras))
    else:
        INDICE.mkdir(exist_ok=True)
        for nome, texto in (("placar", placar(videos, regras)), ("referencias", referencias(videos)), ("videos", lista(videos))):
            (INDICE / f"{nome}.md").write_text(texto, encoding="utf-8")
        print(f"Tudo certo: {len(videos)} vídeos, {sum(len(v['pedidos']) for v in videos)} pedidos.")


if __name__ == "__main__":
    main()
