# Cérebro de vídeo

A memória dos vídeos do perfil do Jhonathan Escapeti: o que apareceu em cada fala, o que ele pediu para mudar, que imagem ele prefere e o que deu resultado. Serve para o mesmo erro não voltar no vídeo seguinte.

Esta pasta guarda só texto. Vídeo, imagem e quadro ficam no Drive. **O repositório é público:** nada de senha, dado de cliente ou número interno.

| Pasta | O que tem | Quem escreve |
|---|---|---|
| `videos/C01-R02/` | `ficha.md`: cada fala e o que apareceu nela. `registro.json`: o que o Jhonathan pediu, o que aprovou e o resultado do post | Claude, a cada vídeo |
| `regras/pedidos-ao-editor.md` | As regras curtas que vão para o editor | Só muda com o ok do Jhonathan |
| `regras/` (os outros) | Como o editor edita hoje e que imagem combina com cada tipo de frase | Claude |
| `indice/` | Placar de erros, referências preferidas e lista de vídeos | O programa. Não editar à mão |
| `historico/` | As palavras dele em cada rodada | Claude |
| `ferramentas/` | A busca, o placar e a medição do vídeo | Claude |

## O ciclo de cada vídeo

1. **Antes de editar:** para cada frase do roteiro, procurar o que ele já pediu ou aprovou e entregar a lista de imagens ao editor.
2. **Chegou a V1:** conferir as regras antes de o Jhonathan assistir. O que quebra regra volta para o editor.
3. **Ele assiste e dita:** cada pedido vira um registro, ligado à regra que foi quebrada.
4. **Chegou a V2:** marcar o que foi resolvido.
5. **Publicou:** guardar os números do post com 7 e com 30 dias.
6. **Uma vez por mês:** ver o placar. Pedido que se repete vira regra nova, se ele aprovar.

Os comandos rodam de dentro desta pasta. O programa e as instruções estão em `AGENTS.md`. O desenho completo, com o OpenBot, está em `ARQUITETURA.md`.
