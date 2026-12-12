# 🐾✏️ Radar de licitações · Pet e Escritório · prefeituras e estados

Site que mostra, todo dia, as licitações **abertas** de prefeituras (e fundos, autarquias e consórcios) e de **órgãos estaduais** para **compra de produtos pet e de escritório/papelaria**, a até **1000 km de Barretos**,, e aponta **as melhores para participar**. Cada licitação tem botão para **baixar o edital** e para **ir direto à plataforma** da disputa (BLL, Licitanet, Compras.gov, Portal de Compras Públicas etc.).

**Site:** https://pedrocamargo2005.github.io/licita-es-pet/

## Como funciona
1. Todo dia às 6h07 (Brasília) o GitHub roda o `radar_pet.py` sozinho (aba **Actions**).
2. O robô pergunta ao **buscador do PNCP** pelas palavras dos nossos produtos (pet: ração, cães, gatos, coleira, canil, zoonoses, veterinário…; escritório: material de expediente, papelaria, material escolar, caneta, lápis, papel A4, toner…) nas licitações recebendo proposta em SP, MG, PR, GO, SC, RJ, MS, ES, MT e DF. Todas as plataformas (Compras.gov, BLL, Licitanet, Portal de Compras Públicas, BNC…) publicam no PNCP, então uma busca cobre todas. Se o buscador falhar, o robô cai sozinho na varredura completa (lenta).
3. Filtra por:
   - **órgão municipal ou estadual** (campo esfera do PNCP; federal fica fora — mude `esferas` no perfil);
   - **distância**: até 1000 km de Barretos por estrada (estimada);
   - **produto pet**: ração e petiscos, higiene (areia, tapete, shampoo), acessórios/contenção/canil (coleira, caixa de transporte, cambão, comedouro…), medicamentos e insumos veterinários (vacina, vermífugo, antipulgas, microchip).
   - Descarta serviço (castração, clínica, recolhimento), ração para gado/peixe/frango e falsos positivos como "garrafa PET" e "PET-Saúde".
3b. **⭐ Suplementos para cães e gatos são a prioridade**: entram de qualquer estado e qualquer distância, ganham +15 na nota e vêm primeiro nas melhores (categoria com `principal` e `sem_limite_km` no `perfil.json`).
3c. **Órgãos**: municipais, estaduais, distritais e federais (`esferas` no `perfil.json`; tire `"F"` para não ver federais).
4. **Registro de preços é descartado**: só entram compras diretas (o radar olha o PNCP, o objeto e o texto do edital). Para voltar a aceitar, mude `excluir_registro_de_precos` para `false` no `perfil.json`.
5. **Lê os itens e o edital** (`analise_edital.py`):
   - itens do PNCP: quanto do valor é pet, itens exclusivos ME/EPP, quantidades e preço estimado;
   - edital/TR: exclusiva ME/EPP, amostra, laudo da ração, prazo e forma de entrega, atestado de capacidade técnica, licença sanitária, registro no MAPA, responsável técnico veterinário, capital/PL, índices, garantia de proposta, "não aceita similar".
   Resultado: ✅ **Compensa**, ⚠️ **Avaliar**, 📄 **Ler edital** ou ❌ **Não compensa**, com o trecho do edital que justifica cada ponto.
6. Dá uma nota de 0 a 100 e escolhe as **melhores do dia** (até 8 pet + 8 escritório) (compensa/avaliar, com pelo menos 2 dias de prazo).

## Produtos de escritório
Além de pet, o robô busca **material de escritório/expediente** (caneta, lápis, borracha, papel A4, grampeador, pastas, envelopes, fita, cola…), **material escolar** (kits, cadernos, lápis de cor, giz de cera…) e **toner/cartuchos**. Cada licitação tem o selo 🐾 Pet ou ✏️ Escritório, e o site tem filtro por segmento. As melhores do dia trazem até 8 de cada segmento.
Expressões como "papel higiênico", "caneta de insulina", "borracha de vedação" e "garrafa PET" são ignoradas (não fazem a compra entrar), mas uma compra mista ("expediente e limpeza") continua valendo — veja a lista de itens nossos no site.

## Plataformas
Cada licitação mostra a **plataforma da disputa** (pelo link do PNCP), e o site conta quantas licitações pet abertas há em cada uma ("Onde as disputas acontecem"). Assim você vê na prática onde vale manter cadastro.

## BLL Compras (varredura sob demanda)
A busca do BLL tem reCAPTCHA. Com o BLL aberto no navegador, peça a varredura: o Claude grava `bll/varredura.json`, o GitHub analisa só os novos e publica com o selo **BLL** (passo a passo em `bll/COMO_VARRER.md`).

## Aviso das melhores
Toda manhã o robô abre uma **issue** no repositório ("🐾 Melhores licitações pet · dd/mm/aaaa") com as melhores e fecha a do dia anterior. O GitHub manda essa issue por **e-mail** (e notificação no app do GitHub) para quem acompanha o repositório. A lista também fica no topo do site e em `docs/dados/melhores.md`.

## Rodar na hora
Aba **Actions** → **Radar Pet** → **Run workflow**. Com o buscador, a rodada leva alguns minutos; a varredura completa (reserva) pode levar horas. Ao alterar `perfil.json` ou o robô, o GitHub refaz sozinho a análise.

## Ajustar (`perfil.json`)
- `raio_km`, `ufs`, `origem`, `esferas`: até onde, de onde, municipal/estadual.
- `busca` e `palavras_busca`: modo de busca e palavras perguntadas ao PNCP.
- `empresa_possui`: o que a empresa já tem (atestado de capacidade técnica, licença sanitária, registro no MAPA, responsável técnico, capital social). **Atualize** quando conseguir algo: a análise passa a considerar.
- `indices`: índices do balanço.
- `valor_min`, `valor_ideal_max`, `valor_grande`: faixa de valor boa.
- `categorias`, `contexto_pet`, `excluir_*`: palavras de busca e de descarte.

## Rodar no computador (opcional)
```
pip install pypdf
python radar_pet.py --saida docs/dados
```

## Cuidados
- A cidade é a do **órgão**: confira no edital o local de entrega.
- Em compras mistas (ex.: materiais do CCZ), veja a lista de itens pet no site; só compensa se der para cotar por item/lote.
- É triagem automática: leia o edital antes de participar.
