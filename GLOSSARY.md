# Stylist pessoal

Bot que conhece o gosto de uma pessoa em moda, a partir do carrinho e do que ela diz, e sugere peças reais da Shein Brasil no tamanho dela.

## Pessoas e perfil

**Usuária**:
A dona de um Perfil, identificada pelo chat em que conversa com o bot. Só chats liberados são Usuárias.
_Avoid_: cliente, user, conta

**Perfil**:
Tudo o que o bot sabe sobre o gosto de uma Usuária: o Perfil global mais as Categorias.
_Avoid_: cadastro, memória

**Perfil global**:
A parte do Perfil que vale para qualquer Categoria: Tamanhos habituais, o que ela evita, Cartela e estado onde mora.
_Avoid_: dados gerais, preferências

**Categoria**:
Um rótulo livre, nas palavras da Usuária, que agrupa um gosto: pode ser ocasião ("praia") ou tipo de peça ("vestido de festa"). Nomes parecidos só se juntam com a confirmação dela.
_Avoid_: tag, estilo, pasta

**Resumo da Categoria**:
Um texto curto que destila o gosto da Usuária numa Categoria (gosta, evita, cores, Tamanho habitual), reescrito a cada Sinal novo.
_Avoid_: descrição, perfil da categoria

**Histórico de Sinais**:
Todos os Sinais de uma Usuária, com data e motivo, guardados para poder refazer um Resumo da Categoria.
_Avoid_: log, eventos

**Tamanho habitual**:
O tamanho que a Usuária costuma usar num tipo de peça ("M em vestido", "40 em calça").
_Avoid_: medida, numeração

**Cartela**:
As 8 a 12 cores que mais valorizam a Usuária, com a estação e as cores que brilham menos perto do rosto, tiradas da coloração: uma selfie e um quiz curto (/coloracao). É brincadeira: nas Sugestões é preferência leve, nunca filtro. O bot não guarda a selfie; fica só a Cartela, no Perfil global.
_Avoid_: paleta

## Sinais de gosto

**Sinal**:
Uma evidência do gosto da Usuária que alimenta o Perfil. Tem força: fraco ou forte.
_Avoid_: feedback, dado

**Sinal fraco**:
Um Sinal que mostra intenção, não aprovação: um item do carrinho que não foi cortado no Raio-X. Cortado é o item que o Raio-X manda tirar do carrinho (o repetido que não fica, o que não conversa com nada).
_Avoid_: palpite

**Sinal forte**:
Um Sinal que a Usuária deu de forma explícita: quando diz "esse é meu gosto pra..." ou reage com "amei" ou "não curti".
_Avoid_: confirmação

**Referência**:
Um exemplo concreto do gosto de uma Categoria: uma imagem com descrição em texto, ou só a descrição. Vem de uma foto, um print ou um link que a Usuária mandou, de uma Sugestão que ela amou, ou do recorte da foto de um item do carrinho que passou pelo Raio-X (recorte que não parece a foto da peça é descartado, e o item fica só como Sinal fraco). Um recorte do carrinho que ficou errado a Usuária apaga pelo botão no `/meusgostos` ou pedindo na conversa: só a imagem sai, o Sinal fraco fica.
_Avoid_: exemplo, inspiração

## Sugestões

**Sugestão**:
Um produto real da Shein, disponível no Tamanho habitual da Usuária, que o bot recomenda para uma Categoria.
_Avoid_: recomendação, resultado, produto

**Busca**:
Uma consulta ao scraper da Shein feita pelo bot: para achar Sugestões, já filtrada pelo Tamanho habitual e pelo orçamento, ou para abrir um link de produto que a Usuária colou. Cada Usuária tem até 8 por dia; um link já aberto antes não gasta outra.
_Avoid_: pesquisa, consulta, scraping

**Nota**:
A média de 0 a 5 que as compradoras deram a um produto na Shein, com o número de avaliações (a Shein para de contar em 1000+). Com avaliações suficientes, uma Nota baixa tira o produto das Sugestões. Não é Reação: a Reação é da Usuária.
_Avoid_: rating, estrelas

**Caimento**:
O que as compradoras relatam sobre o tamanho de um produto na Shein: veste no tamanho, pequeno ou grande. Quando muitas dizem que veste pequeno ou grande, a Sugestão avisa para pegar um número acima ou abaixo do Tamanho habitual.
_Avoid_: modelagem, fit

**Moodboard**:
Uma colagem de imagens: de Sugestões, com o preço em cada peça, ou das Referências de uma Categoria, no `/meusgostos` (numeradas quando alguma é recorte do carrinho, para o botão de apagar).
_Avoid_: colagem, grade, galeria

**Reação**:
O amei (❤️) ou não curti (👎) que a Usuária dá a uma Sugestão de um Moodboard, por botão ou em texto, com motivo opcional. Vira um Sinal forte na Categoria do Moodboard e, no amei, uma Referência com a imagem do produto.
_Avoid_: like, voto, avaliação

**Envio semanal**:
O Moodboard de Sugestões que o bot manda sem ser pedido, uma vez por semana, para uma Categoria de cada vez.
_Avoid_: newsletter, notificação

## Voz do bot

**Figurinha**:
Uma imagem com um significado ("perfeita", "chocada", "socorro") que o bot usa como vocabulário, no lugar de emoji.
_Avoid_: sticker, emoji, reação

## Carrinho

**Raio-X do carrinho**:
A análise dos prints do carrinho que aponta repetidos, o que cortar, Looks possíveis, o que comprar se for comprar só alguns itens e o total estimado com imposto.
_Avoid_: faxina, análise, limpeza, revisão

**Leitura de estilo**:
O texto curto que o bot manda depois do primeiro Raio-X do carrinho, dizendo o que o carrinho mostra do estilo da Usuária (cores, modelagens, ocasiões), junto do que foi anotado no Perfil.
_Avoid_: diagnóstico, análise de estilo

**Look**:
Uma combinação de dois ou mais itens do carrinho que funcionam juntos, com a ocasião em que cabem.
_Avoid_: conjunto, combinação, outfit

**Limite de isenção**:
O valor de US$ 50 por pedido, com frete, até o qual não há imposto federal de importação, só ICMS.
_Avoid_: teto, limite da taxa
