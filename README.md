# Vanguard Mídia

Regras, bots e programas da operação de mídia da Vanguard. Vídeos, imagens e cortes prontos **não** ficam aqui: ficam no Mac durante a semana e no Google Drive depois.

| Pasta | O que tem |
|---|---|
| `cadernos/` | As regras de cada conteúdo. Hoje: caderno de cortes. |
| `bots/cortes/` | As instruções dos 4 bots de cortes no OpenBot. |
| `montagem/` | Os programas: transcrever, montar, revisar e arquivar. |
| `cerebro-de-video/` | A memória dos vídeos do perfil do Jhonathan: o que ele pediu, aprovou e as regras para o editor. Separado dos cortes. |
| `aprendizados/` | O caderno de aprendizados até 27/12/2026. O vivo fica no Mac, em `~/OpenBot/Shared/Cortes/aprendizados.md`. |

## Instalar num Mac

```
git clone https://github.com/JhonthanEscapeti/vanguard-midia.git ~/OpenBot/Shared/vanguard-midia
bash ~/OpenBot/Shared/vanguard-midia/instalar.sh
```

Depois, abra `~/OpenBot/Shared/vanguard-midia/.env` e cole a chave da Apify.

## Onde os vídeos ficam no Mac

```
~/OpenBot/Shared/Cortes/
  imagens/                      banco central, por assunto (dinheiro, favela, famosos...)
  videos/2026-12-25-tribocast/
    original/                   o vídeo cru
    transcricao.json / .txt
    lista-de-cortes.md          a lista que o Jhonathan aprova
    planos/corte-04.json        um plano por corte
    imagens/                    imagens usadas neste vídeo
    versoes/                    o que o Montador entrega
    aprovados/                  o que o Revisor aprovou
```
