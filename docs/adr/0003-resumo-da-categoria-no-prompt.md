# Resumo da Categoria no prompt, Histórico de Sinais fora dele

O prompt leva sempre o Perfil global e os nomes das Categorias, mais nada do Perfil. As ferramentas `buscar_sugestoes` e `fazer_faxina` carregam por conta própria o Resumo da Categoria e as Referências de que precisam. O Histórico de Sinais completo fica no banco (SQLite) e só chega ao modelo pelas ferramentas `ver_categoria` e `buscar_sinais`. A cada Sinal novo, o Resumo da Categoria é reescrito. Assim o prompt fica de tamanho constante por mais que a Usuária use o bot, e o fluxo de escolher peças não depende de o modelo lembrar de consultar o Perfil.

## Considered Options

- **Perfil inteiro no prompt:** cresce a cada uso e enche o prompt de Categorias irrelevantes para o pedido.
- **Embeddings ou busca vetorial:** exagero para duas Usuárias.
- **Só ferramentas de consulta:** cada consulta acrescenta uma volta ao modelo, e ele às vezes não consulta e inventa o gosto da Usuária.
