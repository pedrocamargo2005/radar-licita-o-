# Radar de licitações · Construtora Esquadro

Site que mostra, todo dia, as licitações **abertas** de obras e serviços de engenharia que combinam com o acervo técnico da empresa, a até 300 km de Barretos/SP. Cada licitação tem botão para **baixar o edital** e para **ir direto à plataforma** onde a disputa acontece (BLL, Licitanet, Compras.gov, Portal de Compras Públicas etc.).

**Site:** https://pedrocamargo2005.github.io/radar-licita-o-/

## Como funciona
1. Todo dia às 6h17 (horário de Brasília) o GitHub roda o `radar_licitacoes.py` sozinho (aba **Actions**).
2. O robô consulta o **PNCP**, onde os órgãos têm de publicar as licitações da Lei 14.133: concorrências, pregões e dispensas com proposta aberta em SP e MG.
3. Filtra por:
   - **distância**: até 300 km de Barretos por estrada (estimada);
   - **tipo de serviço**: o que está nas CATs (cobertura e estrutura metálica, galpão, reforma, construção pequena, pintura, acabamentos; instalações e urbanização leve com peso menor). Descarta asfalto, redes de água e esgoto, pontes, drenagem, compra de material, projeto e serviços que não são obra;
   - **capital social** de R$ 150 mil: atende exigência de capital/PL mínimo (até 10% do valor, art. 69, § 4º) em licitações de até R$ 1,5 milhão.
4. Dá uma nota de 0 a 100, busca os documentos do edital no PNCP e publica tudo em `docs/dados/radar.json`, que o site lê.

A busca inteira leva de 30 a 60 minutos, porque o PNCP é lento e limita pedidos seguidos.

## Rodar na hora
Aba **Actions** → **Radar de licitações** → **Run workflow**.

## Ajustar
Tudo fica no `perfil.json`: raio (`raio_km`), estados (`ufs`), faixa de valor, palavras de cada tipo de serviço e o que descartar. Mudou e salvou: vale na próxima rodada.

## Rodar no computador (opcional)
Com Python 3 instalado:
```
python radar_licitacoes.py --saida docs/dados
```

## Cuidados
- A cidade é a do **órgão**. Para USP, UNESP, Exército e Secretarias do Estado, confira no edital onde é a obra.
- O PNCP não traz a parcela de maior relevância nem os quantitativos: conferir no edital contra as CATs (o edital só pode exigir até 50% da quantidade, art. 67, § 2º).
