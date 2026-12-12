---
name: varredura-bll-pet
description: Varredura do BLL Compras para o Radar de licitações Pet e Escritório (repo licita-es-pet). Use quando o usuário abrir o BLL no navegador e pedir para varrer/pesquisar lá para o radar pet ou de material de escritório.
---

# Varredura do BLL Compras → Radar Pet e Escritório

O radar (repo `pedrocamargo2005/licita-es-pet`, site https://pedrocamargo2005.github.io/licita-es-pet/) busca o PNCP sozinho todo dia.
O BLL tem reCAPTCHA na busca, então a varredura é feita **no navegador (Claude in Chrome ou navegador embutido do app), só quando o usuário pedir**.
Os arquivos dos editais ficam em blob público (`lanceeletronico.blob.core.windows.net/processfiles/`); quem baixa e analisa é o GitHub Actions.

Diferenças para a skill do radar de obras: **todos os estados** (não só SP/MG), **raio de 1000 km**, filtros de **produtos pet e de escritório** (não de obra) e **registro de preços descartado** (só compra direta).

## Passo a passo

1. Abrir `https://bllcompras.com/Process/ProcessSearchPublic?param1=0` (busca pública, sem login).

2. Listar os processos em recepção de propostas de **todos os estados** (`fkState` vazio), com a função da própria página:
   ```js
   window.B={rows:[],done:false};
   $('#advFields').show(); $('#HasButtonClick').val('True'); $('#fkStatus').val('4'); $('#fkModality').val(''); $('#fkState').val('');
   function parse(html){const tb=document.createElement('tbody');tb.innerHTML=html;return [...tb.querySelectorAll('tr')].map(r=>{const td=[...r.querySelectorAll('td')].map(x=>x.innerText.trim());const a=r.querySelector('a[href*="ProcessView"]');return {promotor:td[1],numero:td[2],modalidade:td[3],cidade:td[4],disputa:td[7],link:a?a.href:''}}).filter(x=>x.link);}
   function run(off){return new Promise(res=>{ExecSearch(off,d=>{$('#loadingModal').modal('hide');res(parse(d.html||''));});});}
   (async()=>{for(let off=0;off<80;off++){const r=await run(off);B.rows.push(...r);if(r.length<100)break;await new Promise(z=>setTimeout(z,800));}B.done=true;})();
   ```
   Esperar `B.done` em chamadas curtas (o JS do navegador expira em 45 s).

3. **Estados e raio**: ficar só com SP, MG, PR, GO, SC, RJ, MS, ES, MT, DF (lista `ufs` do `perfil.json`) e cidades a até 1000 km de Barretos
   (`municipios.csv` do repo: `km_linha_reta × 1,25 ≤ 1000`; chave `NOME SEM ACENTO-UF`, sem apóstrofo). Tirar LEILÃO, CREDENCIAMENTO, ALIENAÇÃO.

4. **Pré-filtro pelo objeto da lista** antes de abrir cada processo: só seguir com o que tem palavra de `palavras_busca` do `perfil.json`
   (ração, cães, cachorro, gato, coleira, canil, zoonoses, veterinário, material de escritório/expediente, papelaria, material escolar, caneta, lápis, papel A4, toner…).
   Na dúvida, abrir: o robô reclassifica tudo depois.

5. **Objeto, valor e arquivos** de cada candidato: `fetch(link)` → `DOMParser` → campos por id: `ProductOrService` (objeto), `TotalBaseValue`,
   `IsMeExclusive`, `ContractKind`, `ProposalAnalysisStart` (fim do recebimento). Parâmetro dos arquivos: `/ProcessFiles', \['([^']+)'\]/`. Pausa de ~250 ms.
   **Descartar `ContractKind` = "REGISTRO DE PREÇO"** e contar quantos foram.

6. **Arquivos**: `fetch('/Process/ProcessFiles?param1='+encodeURIComponent(fp))` → JSON com `html` → links `a[href*="blob.core.windows.net"]`
   (título em `download`). Só .pdf/.zip/.docx, no máximo 3, edital primeiro.

7. **Tirar o que o site já tem**: `fetch('https://pedrocamargo2005.github.io/licita-es-pet/dados/radar.json')`, comparar município + número sem o ano.

8. **Gravar `bll/varredura.json`** no formato compacto:
   `{"data":"dd/mm/aaaa hh:mm","lidos":N,"no_raio":N,"registro_de_precos":N,"itens":[{"p":promotor,"n":número,"m":modalidade,"c":"CIDADE-UF","km":km,"o":objeto,"v":"R$ …","me":"SIM/NÃO","f":"dd/mm/aaaa hh:mm","t":ContractKind,"l":param1 do ProcessView,"a":["titulo~<id do blob>.pdf"]}]}`
   Antes de gravar, revisar e tirar o que claramente não é produto nosso (garrafa PET, serviço veterinário/castração, gado, papel higiênico, material de limpeza…).
   Padrão novo de falso positivo → acrescentar em `ignorar_expressoes` ou `excluir_sempre` do `perfil.json`.

9. **Commit + push** em `main`. O workflow `radar.yml` vê a mudança em `bll/varredura.json` e roda `--reanalisar --so-novos --bll bll/varredura.json`:
   analisa só os novos e publica com o selo **BLL**. Acompanhar com `gh run list -R pedrocamargo2005/licita-es-pet`, depois `git pull`
   e conferir `docs/dados/log.txt` e os itens com `fonte: "BLL"` no `radar.json`.

10. **Responder em português**: quantos processos o BLL tinha, quantos nos estados/raio, quantos registros de preços descartados,
    quantos novos entraram no site (pet e escritório) e quais compensam.

## Cuidados
- Não mexer em conta nem em login do BLL; usar só a busca pública.
- Se aparecer captcha visível ou erro, avisar o usuário e parar; não contornar.
- Só quando o usuário abrir o BLL e pedir. Não agendar.
