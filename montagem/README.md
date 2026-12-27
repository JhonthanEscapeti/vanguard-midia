# Montagem

Rode sempre com o Python da instalação: `~/OpenBot/Shared/vanguard-midia/.venv/bin/python`.

| Programa | Para quê |
|---|---|
| `transcrever.py LINK PASTA_DO_VIDEO` | Transcrição pela Apify (US$ 0,36 por hora). Com `--exata` (US$ 0,90 por hora), mede o tempo de cada palavra e diz quem falou. Compara os tempos com o som do vídeo e desconta o atraso fixo, se houver. `--alinhar PASTA` faz só essa correção, sem gastar. `--juntar BARATA.json PASTA` usa o texto da barata, que escreve melhor, com os tempos da exata |
| `buscar_imagens.py BUSCAS.json PASTA_DE_OPCOES [--teto 1.00]` | Traz opções do Google, Instagram e TikTok, pela Apify, numeradas para o Jhonathan escolher |
| `buscar_cenas.py --procurar TEXTO`, `--folha LINK PASTA`, `--baixar LINK --trecho 1:02-1:10 ARQUIVO.mp4` | Acha cenas no YouTube, mostra os quadros com o tempo e baixa só os segundos escolhidos, sem som. De graça. Com `--tiktok` e `--recortar`, faz o mesmo no TikTok, por centavos |
| `catalogo.py --procurar "assalto arma"`, `--guardar FICHAS.json`, `--faltam`, `--nota aprovada ARQUIVO` | Acha uma cena que já está no banco antes de buscar outra. Anota sozinho em quais cortes cada uma entrou e gera o `catalogo.md` |
| `guardar_imagens.py --opcoes PASTA_DE_OPCOES --drive PASTA_DO_DRIVE` | Guarda todas as opções no banco e copia o banco para o Drive |
| `montar.py PLANO [PLANO...] [--previa] [--versoes 1,3] [--faltam] [--paralelo 2]` | Monta as versões em `versoes/`. Aceita vários planos de uma vez. O 4K é aberto uma vez só, e a parte de cima serve para as 5 versões (fica em `versoes/.analise/`). `--faltam` pula o que já está montado: se cair no meio, rode o mesmo comando de novo. Roda com prioridade baixa e não deixa o Mac dormir |
| `revisar.py PLANO` | Mede volume, brilho, duração e formato, e gera a folha de quadros |
| `arquivar.py PASTA_DO_VIDEO PASTA_DO_DRIVE [--apagar]` | Copia para o Drive, confere e só então libera o Mac |

Baixar do YouTube (quando não houver o arquivo original), na maior qualidade que o vídeo tiver, até 4K:

```
.venv/bin/python montagem/baixar.py LINK PASTA_DO_VIDEO
```

Antes da primeira vez, o Jhonathan roda `baixar.py --login` no Terminal. Ele lê só o perfil do Chrome chamado "Cortes", que tem a conta secundária do YouTube. O acesso fica em `.youtube-cookies.txt`, que vale como senha.

## O plano de um corte

`planos/corte-04.json`. Os tempos são segundos do vídeo original.

```json
{
  "video": "../original/original.mp4",
  "transcricao": "../transcricao.json",
  "banco_de_imagens": "../../../imagens",
  "saida": "../versoes",
  "velocidade": 1.25,
  "corte": 4,
  "assunto": "Pinterest",
  "correcoes": {"milias": "milhões"},
  "trechos": [[1964.6, 1979.5], [2028.6, 2043.95]],
  "versoes": [
    {
      "numero": 1,
      "headline": ["ELE FATUROU *R$ 15 MILHÕES*", "COM UMA BUSCA NO *PINTEREST*"],
      "imagens": [
        {"arquivo": "favela-rio.jpg", "em": 0},
        {"arquivo": "moveis-palha.jpg", "em": 12, "descricao": "móveis de palha indiana"}
      ]
    },
    {
      "numero": 2,
      "abertura": [2071.0, 2076.5],
      "headline": ["...", "..."],
      "imagens": [{"arquivo": "...", "em": 0}]
    }
  ]
}
```

- `trechos`: o miolo, na ordem em que toca. `abertura` toca antes do miolo.
- `correcoes`: palavra que a transcrição errou e como ela deve sair na legenda.
- `trechos` dentro de uma versão troca o miolo só dela.
- `respiro`: maior pausa que sobra na fala, em segundos. Sem o campo, vale 0.15, que tira uns 10% do corte. `0` deixa as pausas como na gravação. As imagens acompanham sozinhas: `em` continua contado no corte com as pausas.
- `headline`: sempre 2 linhas. O que está entre `*asteriscos*` sai em amarelo. A ☠️ entra sozinha.
- `em`: segundo do **corte pronto** (já acelerado) em que a imagem entra. A primeira é sempre 0.
- `arquivo` também pode ser uma cena em vídeo (`cenas/coringa-queima-dinheiro.mp4`). Ela toca sem som e recomeça se acabar. `inicio` diz o segundo da cena em que ela começa, e `foco` (0 a 1) escolhe o lado, quando o corte automático no rosto errar. As tarjas pretas saem sozinhas.
- As imagens são procuradas na pasta `imagens/` do vídeo e depois no banco.
- O programa ajusta cada ponto de corte em até 0,3 s para cair no silêncio. Com a transcrição `--exata`, ele não sai do vão entre duas palavras.
