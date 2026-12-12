# 🐾 Radar de licitações Pet · compras municipais

Site que mostra, todo dia, as licitações **abertas** de prefeituras (e fundos, autarquias e consórcios municipais) para **compra de produtos pet**, e aponta **as melhores para participar**. Cada licitação tem botão para **baixar o edital** e para **ir direto à plataforma** da disputa (BLL, Licitanet, Compras.gov, Portal de Compras Públicas etc.).

**Site:** https://pedrocamargo2005.github.io/licita-es-pet/

## Como funciona
1. Todo dia às 6h07 (Brasília) o GitHub roda o `radar_pet.py` sozinho (aba **Actions**).
2. O robô consulta o **PNCP**: pregões e dispensas com proposta aberta em SP, MG, GO, MS e PR.
3. Filtra por:
   - **órgão municipal** (campo esfera do PNCP);
   - **distância**: até 500 km de Barretos por estrada (estimada) — produto vai por frete, o raio é maior que o de obra;
   - **produto pet**: ração e petiscos, higiene (areia, tapete, shampoo), acessórios/contenção/canil (coleira, caixa de transporte, cambão, comedouro…), medicamentos e insumos veterinários (vacina, vermífugo, antipulgas, microchip).
   - Descarta serviço (castração, clínica, recolhimento), ração para gado/peixe/frango e falsos positivos como "garrafa PET" e "PET-Saúde".
4. **Registro de preços NÃO é descartado** (em compra de produto é o normal); aparece com selo.
5. **Lê os itens e o edital** (`analise_edital.py`):
   - itens do PNCP: quanto do valor é pet, itens exclusivos ME/EPP, quantidades e preço estimado;
   - edital/TR: exclusiva ME/EPP, amostra, laudo da ração, prazo e forma de entrega, atestado de capacidade técnica, licença sanitária, registro no MAPA, responsável técnico veterinário, capital/PL, índices, garantia de proposta, "não aceita similar".
   Resultado: ✅ **Compensa**, ⚠️ **Avaliar**, 📄 **Ler edital** ou ❌ **Não compensa**, com o trecho do edital que justifica cada ponto.
6. Dá uma nota de 0 a 100 e escolhe as **10 melhores do dia** (compensa/avaliar, com pelo menos 2 dias de prazo).

## Aviso das melhores
Toda manhã o robô abre uma **issue** no repositório ("🐾 Melhores licitações pet · dd/mm/aaaa") com as 10 melhores e fecha a do dia anterior. O GitHub manda essa issue por **e-mail** (e notificação no app do GitHub) para quem acompanha o repositório. A lista também fica no topo do site e em `docs/dados/melhores.md`.

## Rodar na hora
Aba **Actions** → **Radar Pet** → **Run workflow**. A busca completa leva de 20 a 60 minutos (o PNCP é lento e limita pedidos). Ao alterar `perfil.json` ou o robô, o GitHub refaz sozinho a análise.

## Ajustar (`perfil.json`)
- `raio_km`, `ufs`, `origem`: até onde e de onde.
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
