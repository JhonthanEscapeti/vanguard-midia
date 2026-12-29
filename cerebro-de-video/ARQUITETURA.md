# Arquitetura

Proposta de 29/12/2026. A estrutura já funciona; o que depende do ok do Jhonathan está marcado.

## A conta

Na primeira rodada foram 76 pedidos em 7 vídeos, quase 11 por vídeo. Com 22 vídeos por mês, são uns 240 pedidos por mês e perto de 2.900 no ano. Nesse volume, lista escrita à mão não funciona: ninguém relê. Por isso cada pedido é um registro que o programa procura, conta e liga a uma regra.

Desses 76 pedidos, 64 são sobre a escolha da imagem (regras 1 a 5), e não sobre corte, legenda ou som. A classificação por regra é leitura do Claude. O maior ganho está em entregar a lista de imagens **antes** de o editor começar.

## Onde cada coisa mora

| Lugar | Guarda | Por quê |
|---|---|---|
| GitHub, pasta `cerebro-de-video/` | Regras, pedidos, fala e imagem de cada trecho, resultados | Tem histórico de tudo, e qualquer Claude ou bot lê |
| GitHub, as outras pastas | A máquina de cortes de podcast | Já roda. Não mexer perto da estreia |
| Google Drive | Vídeos, quadros e banco de imagens | Arquivo pesado trava o GitHub |
| Mac, pasta do OpenBot | Só o que está em uso na semana | O espaço é pouco |

## As três camadas

1. **Registro:** tudo o que aconteceu. Cresce sempre e ninguém precisa ler inteiro.
2. **Regra:** o que se aprendeu. Fica curta, por volta de 15 itens, porque o editor precisa ler.
3. **Conferência:** a regra usada antes de o Jhonathan assistir. É esta camada que evita o erro; as outras duas só lembram dele.

## O papel do OpenBot (falta o ok)

O GitHub é a memória e o OpenBot é quem trabalha com ela. Dois bots bastam:

- **Head de Vídeo**, vermelho, o único que fala com o Jhonathan. Antes da edição, lê o roteiro e monta a lista de imagens. Depois, recebe o áudio com os ajustes, registra e monta o documento do editor.
- **Conferente de Vídeo.** Recebe a V1 e aponta o que quebra as regras antes de o Jhonathan assistir.

Quem edita continua sendo o editor. O bot Imagens, dos cortes, pode buscar as cenas depois, se o Jhonathan quiser juntar os dois bancos.

**Por que não criar agora:** a estreia é 04/01 e os bots de cortes têm prioridade até lá. Melhor criar o Head depois da estreia, testar com um vídeo e só então criar o Conferente.

**O que falta para eles funcionarem:** ler, eles já conseguem, com `git pull`. Para gravar no GitHub, o Mac precisa entrar uma vez com a conta do Jhonathan. Até lá, eles gravam na pasta do Mac e o Claude envia.

## O que ainda falta na memória

- **Resultado dos posts.** Sem ele, o cérebro aprende o gosto do Jhonathan, não o que dá alcance. Entra a partir do primeiro post.
- **Som.** A análise mede o volume, mas não ouve trilha nem efeito. A regra 13 espera a lista dele.
- **Banco de imagens dos famosos.** O banco dos cortes tem 461 itens e nenhum com Virgínia, Anitta, Malu Borges ou Kardashian, que estão entre as referências que ele mais pede.

## Etapas

| Quando | O quê |
|---|---|
| Agora | Pasta no `vanguard-midia` com os 8 vídeos, as regras e o placar inicial |
| Até a estreia | Cada vídeo novo entra pelo Claude, na conversa dos vídeos |
| Depois de 04/01 | Head de Vídeo no OpenBot, testado com um vídeo |
| Fim de janeiro | Primeiro placar do mês e regras novas para o Jhonathan aprovar |
| A partir de março | Cruzar os números dos posts com abertura, imagem e tema |

## Como saber se funciona

Pedidos por vídeo na V1. Hoje são 10,9. Se esse número não cair em fevereiro, o problema está na conferência, não na memória.
