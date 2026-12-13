# Produtos da Shein via scraper de terceiros; carrinho via prints

A Shein não tem API para quem compra: a SHEIN Open Platform é só para vendedores, e o programa de afiliados BR gera links num painel, sem API. Por isso, a busca de produtos usa um actor do Apify (`lentic_clockss/shein-scraper`, região `br`) em volume baixo, que é uma zona cinzenta nos termos de uso e um risco aceito para um protótipo pessoal. O carrinho da Usuária fica atrás do login, então ela manda prints e um modelo com visão extrai os itens. O bot nunca pede login nem senha dela.

## Considered Options

- **Scraper próprio:** descartado, porque o anti-bot da Shein consumiria o prazo.
- **`axlymxp/shein-scraper`:** fica como reserva. Declara BRL explicitamente, mas custa US$ 0,05 por item, cerca de 15 vezes mais.
- **`native_emblem` e SearchApi.io:** são mais confiáveis ou mais rápidos, mas não atendem a vitrine do Brasil.

## Consequences

A busca depende de um terceiro que pode quebrar ou mudar de preço a qualquer momento. O acesso ao scraper fica num único adaptador (`VitrineApify`), para que trocar de actor afete só esse ponto. Ele atende a Busca, que passa por `sugestoes.garimpar` tanto na ferramenta `buscar_sugestoes` quanto no Envio semanal, e a leitura de um produto pelo id quando a Usuária cola um link da Shein (ferramenta `guardar_referencia`, modo `productDetail` do mesmo actor). Os links curtos do app são seguidos só pelo cabeçalho de redirecionamento, sem abrir a página da Shein.
