# Radar de licitações · Construtora Esquadro

Este repositório é o **robô + site** que procura licitações de obras compatíveis com a Construtora Esquadro (ME, Barretos/SP).
Site: https://pedrocamargo2005.github.io/radar-licita-o/ · usuário: Pedro (iniciante em Git/GitHub — explicar comandos em linguagem simples, em português).

> Repositório PÚBLICO: nunca gravar aqui CPF, RG, contas bancárias, contratos ou dados de clientes. Dados da empresa e das licitações ficam na pasta local `Downloads\EMPRESA - TAYNARA CAMARGO DA SILVA` (lá existe outro CLAUDE.md com o contexto completo).

## Como funciona
| Peça | O que faz |
|---|---|
| `radar_licitacoes.py` | Busca no PNCP (concorrência, pregão, dispensa com proposta aberta em SP e MG), filtra por distância (≤ 300 km de Barretos por estrada ≈ linha reta × 1,25, via `municipios_raio.csv`), tipo de serviço do acervo e **descarta registro de preços**; junta a varredura do BLL; grava `docs/dados/radar.json`, `radar.csv`, `Radar de licitações.md` e `vistos.json`. |
| `analise_edital.py` | Baixa edital/TR (PDF, ZIP, DOCX) e decide **✅ Compensa / ⚠️ Avaliar / 📄 Ler edital / ❌ Não compensa**: capital/PL mínimo × R$ 150 mil; índices × balanço 2025 (LG = LC = SG ≈ 75,7; GE ≈ 0,01); parcelas de maior relevância × soma das CATs (`acervo_quantidades`); CAO sem alternativa; profissional de outra modalidade; visita técnica obrigatória longe; garantia de proposta; prazo × capacidade mensal; obra > R$ 500 mil; obra pequena e longe. Cada ponto traz o trecho do edital. |
| `perfil.json` | Todas as regras ajustáveis: raio, UFs, modalidades, valores, palavras de categoria/exclusão, `acervo_quantidades`, índices, capacidade mensal. **Mudou a regra → mude aqui, não no código.** |
| `docs/index.html` | O site (lê `docs/dados/radar.json`; filtros, selo compensa?, análise, botões edital/plataforma, selo BLL, aviso quando o PNCP cai). |
| `bll/varredura.json` | Resultado da varredura do BLL feita no navegador (formato compacto). |
| `.github/workflows/radar.yml` | GitHub Actions. |
| `.claude/skills/varredura-bll/` | Passo a passo da varredura do BLL (skill). |

## Quando o GitHub roda
- **Todo dia 06h17 (Brasília)**: busca completa no PNCP + análise (≈ 45 min). Commit do bot "Radar dd/mm/aaaa hh:mm".
- **Push mudando `radar_licitacoes.py`, `analise_edital.py` ou `perfil.json`**: refaz a análise dos itens já no site (`--reanalisar`).
- **Push mudando `bll/varredura.json`**: analisa só os novos do BLL (`--reanalisar --so-novos --bll bll/varredura.json`).
- **Push mudando `.rodar-busca`** (ex.: `date > .rodar-busca`): busca completa na hora.
- Botão manual: Actions → Radar de licitações → Run workflow.
- Se o PNCP não responder (> metade das consultas falha), o robô **mantém a lista anterior** e o site mostra um aviso — não apaga o site.

## Como conferir uma rodada
```bash
git fetch origin main && git log --oneline origin/main | head    # procurar o commit do radar-bot
git pull && tail -20 docs/dados/log.txt                          # resumo e erros
python -c "import json,collections;d=json.load(open('docs/dados/radar.json',encoding='utf-8'));print(len(d['itens']),collections.Counter(i['analise']['veredito'] for i in d['itens']))"
```
Rodar local: `pip install pypdf` e `python radar_licitacoes.py --saida docs/dados` (lento, ~45 min) ou `--reanalisar`.

## BLL Compras
A busca do BLL tem reCAPTCHA → **não roda no GitHub**. Só fazer quando o Pedro **abrir o BLL e pedir** ("pode varrer o BLL"); seguir a skill `varredura-bll`. Os arquivos dos editais do BLL ficam em blob público (`lanceeletronico.blob.core.windows.net/processfiles/`), então o GitHub baixa e analisa. Não mexer em login nem contornar captcha.

## Regras da empresa que o robô segue
- **Não participa de registro de preços (SRP)** — PNCP campo `srp`, BLL "tipo de contrato" = REGISTRO DE PREÇO, objeto e texto do edital.
- Capital social R$ 150 mil (atende exigência de 10% até R$ 1,5 mi).
- Acervo: 3 CATs do Eng. Murilo (galpão 160 m² Bebedouro; obra comercial 120 m² Barretos; reforma 145 m² Barretos) — somas em `perfil.json`.

## Cuidado ao mexer
- Depois de mudar a análise, testar com trechos reais antes do push (o push dispara reanálise de ~30 min).
- Histórico de falsos positivos já corrigidos: "perda da garantia de proposta" (penalidade, não exigência), "atestado OU CAO" (não bloqueia), índice "0, 50" com espaço, valor de lote lido como capital, códigos "af_08/2022" lidos como quantidade, número antes do serviço ("1.129 m² de reboco"), "NÃO for exclusiva ME".
- Commits: `git -c push.negotiate=true push origin main`.
