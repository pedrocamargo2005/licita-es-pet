# Varredura do BLL Compras (Radar Pet)

A busca do BLL tem reCAPTCHA, então não roda sozinha no GitHub. Quando o BLL estiver aberto no navegador
(Claude in Chrome ou navegador embutido do app, numa sessão ligada ao seu computador), peça: "abri o BLL, pode varrer para o radar pet".

Passos (mesmos do radar de obras, com os filtros pet):
1. Abrir `https://bllcompras.com/Process/ProcessSearchPublic?param1=0` (busca pública, sem login).
2. Listar os processos com situação "recepção de propostas" (`fkStatus` 4) de **todos os estados** (`fkState` vazio),
   usando a função `ExecSearch` da própria página, 100 por página.
3. Ficar só com as cidades a até 1000 km (o robô recalcula a distância pelo `municipios.csv`; a cidade vai no formato `CIDADE-UF`).
4. Para cada candidato com palavra pet ou de escritório no objeto e de escritório (ração, cães, cachorro, gato, coleira, canil, zoonoses, veterinário, material de escritório/expediente, papelaria, material escolar, caneta, toner…):
   abrir o `ProcessView`, pegar `ProductOrService` (objeto), `TotalBaseValue`, `IsMeExclusive`, `ContractKind`,
   `ProposalAnalysisStart` e os arquivos (`/Process/ProcessFiles`, links do blob).
   **Descartar registro de preços** (ContractKind = "REGISTRO DE PREÇO"): só compras diretas.
5. Gravar em `bll/varredura.json` no formato compacto:
   `{"data":"dd/mm/aaaa hh:mm","lidos":N,"itens":[{"p":promotor,"n":número,"m":modalidade,"c":"CIDADE-UF","o":objeto,"v":"R$ …","me":"SIM/NÃO","f":"dd/mm/aaaa hh:mm","t":ContractKind,"l":param1 do ProcessView,"a":["titulo~<id do blob>.pdf"]}]}`
6. Commit + push. O GitHub analisa só os novos, tira o que já veio pelo PNCP e publica com o selo **BLL**.
Roteiro completo para o Claude: `.claude/skills/varredura-bll-pet/SKILL.md`.
