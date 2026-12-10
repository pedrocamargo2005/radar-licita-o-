#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RADAR DE LICITAÇÕES - Construtora Esquadro (Taynara Camargo da Silva - ME)

O que faz:
  1. Consulta o PNCP (Portal Nacional de Contratações Públicas), onde todo órgão
     é obrigado a publicar suas licitações pela Lei 14.133/2021.
  2. Pega só as licitações com proposta AINDA ABERTA, em SP e MG.
  3. Mantém só as que ficam a até 300 km de Barretos (distância por estrada estimada).
  4. Mantém só obras e serviços de engenharia parecidos com o que está nas CATs.
  5. Confere o valor contra o capital social (regra dos 10% do art. 69, § 4º).
  6. Dá uma nota de 0 a 100 e gera:
       - "Radar de licitações.md"  (nota do Obsidian com a tabela)
       - radar.csv                 (abre no Excel)
       - vistos.json               (para marcar o que é NOVO na próxima rodada)

Como rodar (precisa só do Python 3 instalado, sem bibliotecas extras):
    python radar_licitacoes.py
    python radar_licitacoes.py --saida "C:\\Users\\escri\\Downloads\\Cofre - 1\\Licitações"

Tudo que é ajustável (raio, valores, palavras) fica no perfil.json.
"""

import argparse
import csv
import datetime as dt
import json
import math
import os
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

PASTA = os.path.dirname(os.path.abspath(__file__))
API = "https://pncp.gov.br/api/consulta/v1/contratacoes/proposta"
MODALIDADES = {4: "Concorrência eletrônica", 5: "Concorrência presencial",
               6: "Pregão eletrônico", 7: "Pregão presencial", 8: "Dispensa"}


# ----------------------------------------------------------------- utilidades
def normalizar(txt):
    """minúsculas e sem acento, para comparar palavras."""
    txt = unicodedata.normalize("NFKD", txt or "")
    txt = "".join(c for c in txt if not unicodedata.combining(c))
    return " ".join(txt.lower().split())


def km_linha_reta(lat1, lon1, lat2, lon2):
    r = 6371.0
    p = math.radians
    a = (math.sin(p(lat2 - lat1) / 2) ** 2
         + math.cos(p(lat1)) * math.cos(p(lat2)) * math.sin(p(lon2 - lon1) / 2) ** 2)
    return 2 * r * math.asin(math.sqrt(a))


def reais(v):
    if not v:
        return "não informado"
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def data_br(iso):
    if not iso:
        return ""
    try:
        d = dt.datetime.fromisoformat(iso[:19])
        return d.strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return iso


def carregar_municipios():
    caminho = os.path.join(PASTA, "municipios_raio.csv")
    mun = {}
    with open(caminho, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            mun[r["codigo_ibge"]] = r
    return mun


# ------------------------------------------------------------------ consulta
def baixar_pagina(uf, modalidade, pagina, data_final, tentativas=6):
    q = urllib.parse.urlencode({
        "dataFinal": data_final, "codigoModalidadeContratacao": modalidade,
        "uf": uf, "pagina": pagina, "tamanhoPagina": 50})
    req = urllib.request.Request(f"{API}?{q}", headers={
        "Accept": "application/json", "User-Agent": "radar-licitacoes-esquadro/1.0"})
    for t in range(tentativas):
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                if resp.status == 204:
                    return {"data": [], "totalPaginas": 0}
                corpo = resp.read()
                return json.loads(corpo) if corpo else {"data": [], "totalPaginas": 0}
        except urllib.error.HTTPError as e:
            # 429 = o PNCP pediu para ir mais devagar
            espera = 30 * (t + 1) if e.code == 429 else 5 * (t + 1)
            print(f"   aviso: {uf}/{modalidade} pág. {pagina}: HTTP {e.code} - esperando {espera}s")
            time.sleep(espera)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            espera = 5 * (t + 1)
            print(f"   aviso: {uf}/{modalidade} pág. {pagina}: {e} - tentando de novo em {espera}s")
            time.sleep(espera)
    print(f"   ERRO: desisti de {uf}/{modalidade} pág. {pagina}")
    return {"data": [], "totalPaginas": 0}


def buscar_pncp(perfil):
    data_final = (dt.date.today() + dt.timedelta(days=perfil["dias_a_frente"])).strftime("%Y%m%d")
    registros = []
    for uf in perfil["ufs"]:
        for mod in perfil["modalidades"]:
            pag, total = 1, 1
            while pag <= total:
                resp = baixar_pagina(uf, mod, pag, data_final)
                total = resp.get("totalPaginas") or 0
                registros.extend(resp.get("data") or [])
                print(f"  {uf} | {MODALIDADES.get(mod, mod):<24} | página {pag}/{max(total, 1)}")
                pag += 1
                time.sleep(1.0)
    return registros


def buscar_arquivos(controle):
    """Lista os documentos publicados no PNCP (edital, termo de referência, anexos)."""
    try:
        cnpj, _, resto = controle.split("-")
        seq, ano = resto.split("/")
        url = f"https://pncp.gov.br/api/pncp/v1/orgaos/{cnpj}/compras/{ano}/{int(seq)}/arquivos"
        req = urllib.request.Request(url, headers={"Accept": "application/json",
                                                   "User-Agent": "radar-licitacoes-esquadro/1.0"})
        for t in range(3):
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    lista = json.loads(resp.read() or b"[]")
                    break
            except urllib.error.HTTPError as e:
                time.sleep(30 if e.code == 429 else 5)
        else:
            return None
    except Exception as e:  # não derruba a rodada por causa de um anexo
        print(f"   aviso: arquivos de {controle}: {e}")
        return None
    docs = []
    for a in lista or []:
        if a.get("statusAtivo") is False:
            continue
        docs.append({"titulo": a.get("titulo") or a.get("tipoDocumentoNome") or "documento",
                     "tipo": a.get("tipoDocumentoNome") or "", "url": a.get("url") or a.get("uri")})

    def peso(d):  # o arquivo cujo título diz "edital" primeiro; depois a ordem do PNCP
        t = normalizar(d["titulo"])
        return 0 if "edital" in t else 1 if "aviso" in t else 2 if "termo de referencia" in t else 3
    docs.sort(key=peso)
    return docs


def anexar_editais(achados, saida):
    """Busca os documentos de cada licitação; reaproveita o que já foi achado na rodada anterior."""
    cache = {}
    anterior = os.path.join(saida, "radar.json")
    if os.path.exists(anterior):
        try:
            with open(anterior, encoding="utf-8") as f:
                for it in json.load(f).get("itens", []):
                    if it.get("documentos"):
                        cache[it["controle_pncp"]] = it["documentos"]
        except (ValueError, OSError):
            pass
    print(f"Buscando os editais de {len(achados)} licitações...")
    for a in achados:
        docs = cache.get(a["controle_pncp"])
        if docs is None:
            docs = buscar_arquivos(a["controle_pncp"]) or []
            time.sleep(0.5)
        a["documentos"] = docs[:8]
        a["edital"] = docs[0]["url"] if docs else ""


def arrumar_link(u):
    u = (u or "").strip()
    if not u or " " in u:
        return ""
    return u if u.lower().startswith("http") else "https://" + u


# ------------------------------------------------------------------- análise
def tem(texto, lista):
    return [p for p in lista if normalizar(p) in texto]


def analisar(reg, perfil, municipios):
    uo = reg.get("unidadeOrgao") or {}
    ibge = str(uo.get("codigoIbge") or "")
    m = municipios.get(ibge)
    if not m:
        return None, "fora do raio"
    linha = float(m["km_linha_reta"])
    estrada = linha * perfil["fator_estrada"]
    if estrada > perfil["raio_km"]:
        return None, "fora do raio"

    texto = normalizar(f'{reg.get("objetoCompra", "")} {reg.get("informacaoComplementar", "")}')
    objeto = normalizar(reg.get("objetoCompra", ""))

    if tem(objeto, perfil["excluir_sempre"]):
        return None, "não é obra"
    if tem(objeto, perfil["excluir_se_nao_for_execucao"]) and not tem(objeto, perfil["palavras_de_execucao"]):
        return None, "não é obra"
    if not tem(texto, perfil["precisa_ser_obra"]):
        return None, "não é obra"
    fora = tem(objeto, perfil["fora_do_acervo"])
    if fora:
        return None, "fora do acervo"

    cats = []
    for c in perfil["categorias"]:
        achou = tem(objeto, c["palavras"])
        if achou:
            cats.append((c["forca"], c["nome"]))
    if not cats:
        return None, "sem categoria"
    forca = "A" if any(f == "A" for f, _ in cats) else "B"

    valor = float(reg.get("valorTotalEstimado") or 0)
    teto_capital = perfil["capital_social"] / perfil["pct_capital_exigivel"]
    alertas = []

    # ---- nota
    nota = 45 if forca == "A" else 25
    nota += 20 if estrada <= 100 else 13 if estrada <= 200 else 6
    if valor <= 0:
        nota += 8
        alertas.append("valor sigiloso/não informado")
    elif valor < perfil["valor_min"]:
        nota += 3
        alertas.append("valor muito baixo")
    elif valor <= perfil["valor_ideal_max"]:
        nota += 20
    elif valor <= teto_capital:
        nota += 8
        alertas.append("obra grande para a equipe atual")
    else:
        alertas.append(f"acima de {reais(teto_capital)}: capital pode não bastar se o edital exigir 10%")
    if 0 < valor <= perfil["limite_exclusivo_me"]:
        nota += 8
        alertas.append("pode ser exclusiva ME/EPP (até R$ 80 mil)")
    if reg.get("modalidadeId") == 8:
        alertas.append("dispensa: prazo curto, proposta direta")

    enc = reg.get("dataEncerramentoProposta") or ""
    try:
        dias = (dt.datetime.fromisoformat(enc[:19]) - dt.datetime.now()).days
        if dias < 3:
            alertas.append("ENCERRA EM MENOS DE 3 DIAS")
    except ValueError:
        dias = None

    cnpj = (reg.get("orgaoEntidade") or {}).get("cnpj", "")
    link = f'https://pncp.gov.br/app/editais/{cnpj}/{reg.get("anoCompra")}/{reg.get("sequencialCompra")}'
    if valor > teto_capital:
        capital = "atenção"
    else:
        capital = "OK"

    return {
        "nota": min(nota, 100),
        "prioridade": "ALTA" if nota >= 70 else "MÉDIA" if nota >= 50 else "BAIXA",
        "municipio": f'{m["municipio"]}/{m["uf"]}',
        "km_estrada": round(estrada),
        "orgao": (reg.get("orgaoEntidade") or {}).get("razaoSocial", ""),
        "modalidade": reg.get("modalidadeNome") or MODALIDADES.get(reg.get("modalidadeId"), ""),
        "numero": f'{reg.get("numeroCompra", "")}/{reg.get("anoCompra", "")}',
        "objeto": " ".join((reg.get("objetoCompra") or "").split()),
        "valor": valor,
        "capital": capital,
        "categorias": "; ".join(sorted({n for _, n in cats})),
        "abertura": data_br(reg.get("dataAberturaProposta")),
        "encerramento": data_br(enc),
        "encerramento_iso": enc,
        "dias": dias,
        "alertas": "; ".join(alertas),
        "link_pncp": link,
        "link_sistema": arrumar_link(reg.get("linkSistemaOrigem") or reg.get("linkProcessoEletronico")),
        "controle_pncp": reg.get("numeroControlePNCP", ""),
    }, "ok"


# ------------------------------------------------------------------- saídas
def gravar(achados, perfil, saida, novos, contagem, total_bruto):
    os.makedirs(saida, exist_ok=True)
    hoje = dt.datetime.now().strftime("%d/%m/%Y %H:%M")

    with open(os.path.join(saida, "radar.csv"), "w", newline="", encoding="utf-8-sig") as f:
        campos = ["novo", "prioridade", "nota", "municipio", "km_estrada", "orgao", "modalidade", "numero",
                  "objeto", "valor", "capital", "categorias", "abertura", "encerramento", "alertas",
                  "link_pncp", "link_sistema", "controle_pncp"]
        w = csv.DictWriter(f, fieldnames=campos, delimiter=";", extrasaction="ignore")
        w.writeheader()
        for a in achados:
            w.writerow({**a, "novo": "NOVO" if a["controle_pncp"] in novos else "",
                        "valor": f'{a["valor"]:.2f}'.replace(".", ",")})

    def celula(s):
        return str(s).replace("|", "/").replace("\n", " ")

    teto = perfil["capital_social"] / perfil["pct_capital_exigivel"]
    L = []
    L.append("---")
    L.append("tipo: nota")
    L.append('projeto: "[[Licitações]]"')
    L.append(f"atualizado: {dt.date.today().isoformat()}")
    L.append("tags: [licitacao, radar]")
    L.append("---")
    L.append("")
    L.append("# Radar de licitações")
    L.append("")
    L.append(f"Rodado em **{hoje}** · fonte: PNCP · licitações com proposta aberta em {', '.join(perfil['ufs'])} "
             f"a até **{perfil['raio_km']} km de Barretos** (estrada estimada) · "
             f"capital social {reais(perfil['capital_social'])} → atende exigência de capital até **{reais(teto)}**.")
    L.append("")
    L.append(f"> [!info] {len(achados)} oportunidades · {len(novos)} novas desde a última rodada")
    L.append(f"> Analisadas {total_bruto} licitações abertas: {contagem.get('fora do raio', 0)} fora do raio, "
             f"{contagem.get('não é obra', 0) + contagem.get('sem categoria', 0)} não são obra do nosso tipo, "
             f"{contagem.get('fora do acervo', 0)} são obra fora do acervo (asfalto, rede, ponte etc.).")
    L.append("")
    for prio in ("ALTA", "MÉDIA", "BAIXA"):
        grupo = [a for a in achados if a["prioridade"] == prio]
        if not grupo:
            continue
        L.append(f"## Prioridade {prio.lower()} ({len(grupo)})")
        L.append("")
        L.append("| | Nota | Município | km | Objeto | Valor estimado | Encerra | Alertas | Edital |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for a in grupo:
            obj = a["objeto"][:160] + ("…" if len(a["objeto"]) > 160 else "")
            marca = "🆕" if a["controle_pncp"] in novos else ""
            L.append(f"| {marca} | {a['nota']} | {celula(a['municipio'])} | {a['km_estrada']} | "
                     f"**{celula(a['orgao'])}** · {celula(a['modalidade'])} {celula(a['numero'])} · {celula(obj)} | "
                     f"{reais(a['valor'])} | {a['encerramento']} | {celula(a['alertas'])} | "
                     f"[PNCP]({a['link_pncp']})"
                     + (f" · [edital]({a['edital']})" if a.get("edital") else "")
                     + (f" · [plataforma]({a['link_sistema']})" if a.get("link_sistema") else "") + " |")
        L.append("")
    L.append("## Como ler a nota")
    L.append("- **Aderência às CATs** (45 se o serviço é do tipo forte do acervo: cobertura/galpão, reforma, "
             "construção pequena, pintura e acabamentos; 25 se é instalação ou urbanização leve)")
    L.append("- **Distância** (20 até 100 km · 13 até 200 km · 6 até 300 km)")
    L.append(f"- **Valor** (20 entre {reais(perfil['valor_min'])} e {reais(perfil['valor_ideal_max'])} · "
             f"8 até {reais(teto)} · 0 acima) + 8 se cabe na cota exclusiva ME (até R$ 80 mil)")
    L.append("")
    L.append("## Antes de entrar em qualquer uma")
    L.append("1. Abrir o edital e achar a **parcela de maior relevância** e a quantidade exigida.")
    L.append("2. Comparar com [[Acervo técnico - CATs]]: o edital só pode pedir até **50%** da quantidade "
             "da parcela (art. 67, § 2º); a soma das CATs tem de chegar lá.")
    L.append("3. Ver se pede **capital/PL mínimo** ou índices (art. 69) e se é **exclusiva ME/EPP**.")
    L.append("4. Gostou? Criar a nota do certame com o [[Modelo - Certame]] e seguir o [[Checklist de habilitação]].")
    L.append("")
    with open(os.path.join(saida, "Radar de licitações.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))

    # dados para o site (docs/index.html lê este arquivo)
    site = {
        "atualizado": dt.datetime.now().strftime("%d/%m/%Y %H:%M"),
        "raio_km": perfil["raio_km"], "ufs": perfil["ufs"],
        "teto_capital": teto, "analisadas": total_bruto, "contagem": contagem,
        "itens": [{**{k: a[k] for k in ("nota", "prioridade", "municipio", "km_estrada", "orgao", "modalidade",
                                         "numero", "objeto", "valor", "capital", "categorias", "encerramento",
                                         "encerramento_iso", "alertas", "link_pncp", "link_sistema",
                                         "edital", "documentos", "controle_pncp")},
                   "novo": a["controle_pncp"] in novos} for a in achados],
    }
    with open(os.path.join(saida, "radar.json"), "w", encoding="utf-8") as f:
        json.dump(site, f, ensure_ascii=False)


def main():
    ap = argparse.ArgumentParser(description="Radar de licitações - Construtora Esquadro")
    ap.add_argument("--saida", default=os.path.join(PASTA, "saida"),
                    help="pasta onde gravar o relatório (pode ser a pasta do cofre do Obsidian)")
    ap.add_argument("--entrada", help="(teste) arquivo JSON com registros do PNCP já baixados")
    ap.add_argument("--com-editais", action="store_true", help="(teste) buscar os editais mesmo com --entrada")
    args = ap.parse_args()

    with open(os.path.join(PASTA, "perfil.json"), encoding="utf-8") as f:
        perfil = json.load(f)
    municipios = carregar_municipios()

    print("Radar de licitações - Construtora Esquadro")
    if args.entrada:
        with open(args.entrada, encoding="utf-8") as f:
            brutos = json.load(f)
    else:
        print("Consultando o PNCP (leva alguns minutos)...")
        brutos = buscar_pncp(perfil)

    vistos_arq = os.path.join(args.saida, "vistos.json")
    vistos = set()
    if os.path.exists(vistos_arq):
        with open(vistos_arq, encoding="utf-8") as f:
            vistos = set(json.load(f))

    achados, contagem, unicos = [], {}, {}
    for r in brutos:
        unicos[r.get("numeroControlePNCP") or id(r)] = r
    for r in unicos.values():
        res, motivo = analisar(r, perfil, municipios)
        contagem[motivo] = contagem.get(motivo, 0) + 1
        if res:
            achados.append(res)
    achados.sort(key=lambda a: (-a["nota"], a["encerramento_iso"]))
    novos = {a["controle_pncp"] for a in achados} - vistos
    if not args.entrada or args.com_editais:
        anexar_editais(achados, args.saida)
    else:
        for a in achados:
            a.setdefault("documentos", []); a.setdefault("edital", "")

    gravar(achados, perfil, args.saida, novos, contagem, len(unicos))
    with open(vistos_arq, "w", encoding="utf-8") as f:
        json.dump(sorted(vistos | {a["controle_pncp"] for a in achados}), f)

    print(f"\n{len(unicos)} licitações abertas analisadas -> {len(achados)} oportunidades "
          f"({len(novos)} novas). Relatório em: {args.saida}")
    for a in achados[:10]:
        print(f'  [{a["nota"]:>3}] {a["municipio"]:<28} {reais(a["valor"]):>18}  {a["objeto"][:70]}')


if __name__ == "__main__":
    sys.exit(main())
