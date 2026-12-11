# Recomendação de tamanho sem medidas do corpo

O tamanho recomendado vem do Tamanho habitual da Usuária em cada tipo de peça, deduzido dos tamanhos que aparecem nos prints do carrinho e corrigível por ela. Produtos sem esse tamanho disponível ficam fora das Sugestões, filtrados já na busca. Não usamos as medidas do corpo dela contra o guia de tamanhos de cada produto, porque nenhum scraper com vitrine BR devolve esse guia, e raspar a página de cada produto não cabia no prazo.

## Consequences

O bot não percebe que a modelagem de um produto específico é menor ou maior. Se isso fizer falta, o caminho é raspar o guia de tamanhos da página do produto e guardar as medidas no Perfil global.
