---
name: "varredura-bll"
description: "Varredura do BLL Compras para o Radar de licitações da Construtora Esquadro: use quando o usuário abrir o BLL e pedir para pesquisar/varrer licitações lá."
---

# Varredura do BLL Compras → Radar de licitações

O radar (repo `pedrocamargo2005/radar-licita-o-`, site https://pedrocamargo2005.github.io/radar-licita-o/) busca o PNCP sozinho todo dia. O BLL tem reCAPTCHA na busca, então a varredura é feita **no navegador, só quando o usuário pedir** ("abri o BLL, pode varrer"). Os arquivos dos editais do BLL ficam em blob público (`lanceeletronico.blob.core.windows.net/processfiles/`), e quem baixa e analisa é o GitHub Actions.

## Passo a passo

1. **Abrir a busca pública** no navegador embutido: `https://bllcompras.com/Process/ProcessSearchPublic?param1=0`. Não precisa de login.

2. **Listar os processos abertos em SP (fkState 24) e MG (27)** usando a função da própria página (o captcha v3 roda dentro dela):
   ```js
   window.B={rows:[],done:false};
   $('#advFields').show(); $('#HasButtonClick').val('True'); $('#fkStatus').val('4'); $('#fkModality').val('');
   function parse(html){const tb=document.createElement('tbody');tb.innerHTML=html;return [...tb.querySelectorAll('tr')].map(r=>{const td=[...r.querySelectorAll('td')].map(x=>x.innerText.trim());const a=r.querySelector('a[href*="ProcessView"]');return {promotor:td[1],numero:td[2],modalidade:td[3],cidade:td[4],disputa:td[7],link:a?a.href:''}}).filter(x=>x.link);}
   function run(uf,off){return new Promise(res=>{$('#fkState').val(uf);ExecSearch(off,d=>{$('#loadingModal').modal('hide');res(parse(d.html||''));});});}
   (async()=>{for(const uf of ['24','27'])for(let off=0;off<40;off++){const r=await run(uf,off);B.rows.push(...r);if(r.length<100)break;await new Promise(z=>setTimeout(z,800));}B.done=true;})();
   ```
   Esperar `B.done` em chamadas curtas (o JS do navegador expira em 45 s).

3. **Raio de 300 km**: gerar a lista de cidades a partir de `municipios_raio.csv` do repo (km linha reta × 1,25 ≤ 300; chave `NOME SEM ACENTO-UF`, sem apóstrofo), injetar como `KMB` e filtrar `B.rows` (tirar LEILÃO, CREDENCIAMENTO, SELEÇÃO). Guardar `km`.

4. **Objeto, valor e arquivos** de cada candidato: `fetch(link)` → `DOMParser` → campos por id: `ProductOrService` (objeto), `TotalBaseValue`, `IsMeExclusive`, `ContractKind`, `ProposalAnalysisStart` (fim do recebimento). O parâmetro dos arquivos vem do HTML: `/ProcessFiles', \['([^']+)'\]/`. Pausa de ~250 ms entre fetches.

5. **Filtros do perfil** (copiar as listas atuais do `perfil.json`: `excluir_sempre`, `excluir_se_nao_for_execucao`, `palavras_de_execucao`, `fora_do_acervo`, `precisa_ser_obra`, palavras das `categorias`). **Descartar `ContractKind` = "REGISTRO DE PREÇO"**: a empresa não participa de SRP.

6. **Arquivos** dos que passaram: `fetch('/Process/ProcessFiles?param1='+encodeURIComponent(fp))` → JSON com `html` → links `a[href*="blob.core.windows.net"]` (título em `download`). Manter só .pdf/.zip/.docx, no máximo 4, com o edital primeiro.

7. **Tirar o que o site já tem**: `fetch('https://pedrocamargo2005.github.io/radar-licita-o/dados/radar.json')` e comparar município + número sem o ano. O robô também deduplica por objeto parecido.

8. **Exportar no formato compacto** e gravar em `bll/varredura.json` no repo:
   `{"data":"dd/mm/aaaa hh:mm","lidos":N,"no_raio":N,"registro_de_precos":N,"itens":[{"p","n","m","c","km","o","v","me","f","l":<param1 do ProcessView>,"a":["titulo~<id do blob>.pdf"]}]}`
   Antes de gravar, revisar a lista e tirar o que claramente não é obra (seleção de famílias, elaboração de projetos etc.); se aparecer um padrão novo, acrescentar em `excluir_sempre`.

9. **Commit + push** (`git -c push.negotiate=true push origin main`). O workflow `radar.yml` detecta a mudança em `bll/varredura.json` e roda `--reanalisar --so-novos --bll bll/varredura.json`: baixa e analisa só os editais novos e publica com o selo **BLL**. Acompanhar com `git ls-remote origin main` até aparecer o commit "Radar …" do bot, depois `git pull` e conferir `docs/dados/log.txt` e o `radar.json` (vereditos dos itens com `fonte: "BLL"`).

10. **Responder ao usuário** com: quantos processos o BLL tinha (SP/MG), quantos no raio, quantos registros de preços descartados, quantos novos entraram no site e quais compensam.

## Cuidados
- Não mexer em conta nem em login do BLL; usar só a busca pública.
- Se a busca pedir captcha visível ou der erro, avisar o usuário e parar; não contornar.
- A varredura só vale quando o usuário abrir o BLL e pedir. Não agendar.