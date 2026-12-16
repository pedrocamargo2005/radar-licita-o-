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
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

PASTA = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PASTA)
import analise_edital  # noqa: E402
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
    return {"data": [], "totalPaginas": 0, "falhou": True}


def buscar_pncp(perfil):
    data_final = (dt.date.today() + dt.timedelta(days=perfil["dias_a_frente"])).strftime("%Y%m%d")
    registros = []
    buscar_pncp.falhas, buscar_pncp.pedidos = 0, 0
    for uf in perfil["ufs"]:
        for mod in perfil["modalidades"]:
            pag, total = 1, 1
            while pag <= total:
                resp = baixar_pagina(uf, mod, pag, data_final)
                buscar_pncp.pedidos += 1
                buscar_pncp.falhas += 1 if resp.get("falhou") else 0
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

    if perfil.get("excluir_registro_de_precos") and (reg.get("srp") or "registro de preco" in
                                                      normalizar(reg.get("objetoCompra", ""))):
        return None, "registro de preços"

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
    elif valor <= teto_capital:
        nota += 20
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
ORDEM_VEREDITO = {"COMPENSA": 0, "AVALIAR": 1, "LER EDITAL": 2, "NÃO COMPENSA": 3}
ICONE = {"bloqueio": "❌", "alerta": "⚠️", "conferir": "❓", "ok": "✅", "info": "ℹ️"}


def consulta_compra(controle):
    """Dados atualizados de uma licitação (inclui o campo srp = registro de preços)."""
    try:
        cnpj, _, resto = controle.split("-")
        seq, ano = resto.split("/")
        url = f"https://pncp.gov.br/api/consulta/v1/orgaos/{cnpj}/compras/{ano}/{int(seq)}"
        req = urllib.request.Request(url, headers={"Accept": "application/json",
                                                   "User-Agent": "radar-licitacoes-esquadro/1.0"})
        for t in range(3):
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    return json.loads(r.read() or b"{}")
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                time.sleep(20 if e.code == 429 else 5)
            except Exception:
                time.sleep(5)
    except ValueError:
        pass
    return None


def analisar_editais(achados, perfil, saida, forcar=False):
    """Lê o edital de cada licitação e decide se compensa. Reaproveita a análise anterior
    quando os documentos não mudaram. Tira da lista o que for registro de preços."""
    cache = {}
    anterior = os.path.join(saida, "radar.json")
    if os.path.exists(anterior) and not forcar:
        try:
            with open(anterior, encoding="utf-8") as f:
                for it in json.load(f).get("itens", []):
                    if it.get("analise"):
                        cache[it["controle_pncp"]] = (len(it.get("documentos") or []), it["analise"])
        except (ValueError, OSError):
            pass
    print(f"Analisando os editais de {len(achados)} licitações...")
    ficam = []
    for n, a in enumerate(achados, 1):
        c = cache.get(a["controle_pncp"])
        if c and c[0] == len(a.get("documentos") or []):
            an = c[1]
        else:
            try:
                an = analise_edital.analisar_item(a, perfil)
            except Exception as e:  # um edital ruim não derruba a rodada
                print(f"   aviso: análise de {a['controle_pncp']} falhou: {e}")
                an = {"veredito": "LER EDITAL", "srp_texto": False, "lidos": [],
                      "pontos": [{"nivel": "conferir", "texto": "A análise automática falhou; ler o edital.",
                                  "trecho": ""}]}
            print(f"  {n}/{len(achados)} {a['municipio']:<26} {an['veredito']}")
        if an.get("srp_texto") and perfil.get("excluir_registro_de_precos"):
            print(f"   descartado (registro de preços no edital): {a['objeto'][:70]}")
            continue
        a["analise"] = an
        ficam.append(a)
    return ficam


def ordenar(achados):
    achados.sort(key=lambda a: (ORDEM_VEREDITO.get((a.get("analise") or {}).get("veredito"), 2),
                                -a["nota"], a.get("encerramento_iso") or ""))


# ------------------------------------------------------------------- saídas
def gravar(achados, perfil, saida, novos, contagem, total_bruto):
    os.makedirs(saida, exist_ok=True)
    hoje = dt.datetime.now().strftime("%d/%m/%Y %H:%M")

    with open(os.path.join(saida, "radar.csv"), "w", newline="", encoding="utf-8-sig") as f:
        campos = ["novo", "veredito", "prioridade", "nota", "municipio", "km_estrada", "orgao", "modalidade",
                  "numero", "objeto", "valor", "encerramento", "motivos", "edital", "link_sistema", "link_pncp",
                  "controle_pncp"]
        w = csv.DictWriter(f, fieldnames=campos, delimiter=";", extrasaction="ignore")
        w.writeheader()
        for a in achados:
            an = a.get("analise") or {}
            w.writerow({**a, "novo": "NOVO" if a["controle_pncp"] in novos else "",
                        "veredito": an.get("veredito", ""),
                        "motivos": " | ".join(p["texto"] for p in an.get("pontos", [])
                                              if p["nivel"] in ("bloqueio", "alerta", "conferir")),
                        "valor": f'{a["valor"]:.2f}'.replace(".", ",")})

    def celula(s):
        return str(s).replace("|", "/").replace("\n", " ")

    teto = perfil["capital_social"] / perfil["pct_capital_exigivel"]
    L = ["---", "tipo: nota", 'projeto: "[[Licitações]]"', f"atualizado: {dt.date.today().isoformat()}",
         "tags: [licitacao, radar]", "---", "", "# Radar de licitações", "",
         f"Rodado em **{hoje}** · fonte: PNCP · propostas abertas em {', '.join(perfil['ufs'])} a até "
         f"**{perfil['raio_km']} km de Barretos** · sem registro de preços · cada edital foi lido e analisado.", ""]
    cont = {}
    for a in achados:
        v = (a.get("analise") or {}).get("veredito", "LER EDITAL")
        cont[v] = cont.get(v, 0) + 1
    L.append(f"> [!info] {len(achados)} licitações · ✅ {cont.get('COMPENSA', 0)} compensam · "
             f"⚠️ {cont.get('AVALIAR', 0)} para avaliar · 📄 {cont.get('LER EDITAL', 0)} sem leitura automática · "
             f"❌ {cont.get('NÃO COMPENSA', 0)} não compensam")
    L.append(f"> {total_bruto} licitações abertas analisadas · {contagem.get('registro de preços', 0)} registros de "
             f"preços descartados · {contagem.get('fora do raio', 0)} fora do raio.")
    L.append("")
    for ver, titulo in (("COMPENSA", "✅ Compensa"), ("AVALIAR", "⚠️ Avaliar"),
                        ("LER EDITAL", "📄 Ler o edital (sem leitura automática)"), ("NÃO COMPENSA", "❌ Não compensa")):
        grupo = [a for a in achados if (a.get("analise") or {}).get("veredito", "LER EDITAL") == ver]
        if not grupo:
            continue
        L += [f"## {titulo} ({len(grupo)})", "",
              "| | Nota | Município | km | Objeto | Valor | Encerra | Motivos | Links |",
              "|---|---|---|---|---|---|---|---|---|"]
        for a in grupo:
            an = a.get("analise") or {}
            mot = "; ".join(ICONE[p["nivel"]] + " " + p["texto"] for p in an.get("pontos", [])
                            if p["nivel"] in ("bloqueio", "alerta", "conferir"))[:400] or "—"
            obj = a["objeto"][:140] + ("…" if len(a["objeto"]) > 140 else "")
            links = f"[PNCP]({a['link_pncp']})" + (f" · [edital]({a['edital']})" if a.get("edital") else "") + \
                    (f" · [plataforma]({a['link_sistema']})" if a.get("link_sistema") else "")
            L.append(f"| {'🆕' if a['controle_pncp'] in novos else ''} | {a['nota']} | {celula(a['municipio'])} | "
                     f"{a['km_estrada']} | **{celula(a['orgao'])}** · {celula(obj)} | {reais(a['valor'])} | "
                     f"{data_br(a.get('encerramento_iso'))} | {celula(mot)} | {links} |")
        L.append("")
    L += ["## Como é feita a análise",
          "O robô baixa o edital (e o termo de referência) do PNCP, lê o texto e confere: registro de preços "
          "(descarta), capital/PL mínimo × R$ 150 mil, índices × balanço 2025, parcelas de maior relevância × soma das "
          "[[Acervo técnico - CATs|CATs]], CAO, profissional de outra modalidade, visita técnica obrigatória, garantia "
          "de proposta, prazo de execução e distância × tamanho da obra. É triagem: confira no edital.", ""]
    with open(os.path.join(saida, "Radar de licitações.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))

    campos_site = ("nota", "prioridade", "municipio", "km_estrada", "orgao", "modalidade", "numero", "objeto",
                   "valor", "categorias", "encerramento_iso", "alertas", "link_pncp", "link_sistema", "edital",
                   "documentos", "controle_pncp", "analise", "fonte")
    site = {
        "atualizado": hoje, "raio_km": perfil["raio_km"], "ufs": perfil["ufs"], "teto_capital": teto,
        "analisadas": total_bruto, "contagem": contagem,
        "itens": [{**{k: a.get(k) for k in campos_site}, "novo": a["controle_pncp"] in novos} for a in achados],
    }
    with open(os.path.join(saida, "radar.json"), "w", encoding="utf-8") as f:
        json.dump(site, f, ensure_ascii=False)


# ------------------------------------------------------------------- BLL
def chave_dup(municipio, numero):
    """Chave para achar a mesma licitação vinda do PNCP e do BLL (ignora o ano no número)."""
    m = re.split(r"[/-]", normalizar(municipio))[0].strip()
    n = [int(x) for x in re.findall(r"\d+", numero or "") if not 2020 <= int(x) <= 2035]
    return f"{m}|{n[0] if n else ''}"


def mesmo_objeto(a, b):
    """Objetos parecidos (palavras em comum) - pega a mesma obra publicada com números diferentes."""
    pal = lambda t: {w for w in re.findall(r"[a-z]{4,}", normalizar(t))} - {
        "contratacao", "empresa", "especializada", "execucao", "servicos", "para", "municipio", "obra", "obras",
        "engenharia", "fornecimento", "materiais", "localizado", "localizada", "conforme"}
    x, y = pal(a), pal(b)
    return bool(x and y) and len(x & y) / min(len(x), len(y)) >= 0.6


BLL_BLOB = "https://lanceeletronico.blob.core.windows.net/processfiles/"
BLL_VIEW = "https://bllcompras.com/Process/ProcessView?param1="


def expandir_bll(it):
    """Aceita o formato compacto da varredura (chaves curtas) e devolve o formato longo."""
    if "obj" in it:
        return it
    return {"promotor": it.get("p", ""), "numero": it.get("n", ""), "modalidade": it.get("m", ""),
            "cidade": it.get("c", ""), "km": it.get("km", 0), "obj": it.get("o", ""), "valor": it.get("v", ""),
            "me": it.get("me", ""), "fim": it.get("f", ""), "link": BLL_VIEW + it.get("l", ""),
            "arquivos": [{"titulo": x.split("~")[0], "url": BLL_BLOB + x.split("~")[1]} for x in it.get("a", [])
                         if "~" in x]}


def data_iso_br(txt):
    try:
        return dt.datetime.strptime(txt.strip()[:16], "%d/%m/%Y %H:%M").isoformat()
    except (ValueError, AttributeError):
        return ""


def converter_bll(item, perfil, nomes):
    """Transforma um processo coletado no BLL (varredura no navegador) no formato do radar."""
    objeto = " ".join((item.get("obj") or "").split())
    o = normalizar(objeto)
    if not objeto:
        return None, "sem objeto"
    if perfil.get("excluir_registro_de_precos") and ("registro de preco" in o or
                                                     "registro de preco" in normalizar(item.get("tipo", ""))):
        return None, "registro de preços"
    if tem(o, perfil["excluir_sempre"]):
        return None, "não é obra"
    if tem(o, perfil["excluir_se_nao_for_execucao"]) and not tem(o, perfil["palavras_de_execucao"]):
        return None, "não é obra"
    if not tem(o, perfil["precisa_ser_obra"]):
        return None, "não é obra"
    if tem(o, perfil["fora_do_acervo"]):
        return None, "fora do acervo"
    cats = [(c["forca"], c["nome"]) for c in perfil["categorias"] if tem(o, c["palavras"])]
    if not cats:
        return None, "sem categoria"
    forca = "A" if any(f == "A" for f, _ in cats) else "B"
    km = int(item.get("km") or 0)
    try:
        valor = float(re.sub(r"[^\d,]", "", item.get("valor") or "0").replace(",", ".") or 0)
    except ValueError:
        valor = 0.0
    teto = perfil["capital_social"] / perfil["pct_capital_exigivel"]
    alertas = []
    nota = (45 if forca == "A" else 25) + (20 if km <= 100 else 13 if km <= 200 else 6)
    if valor <= 0:
        nota += 8
        alertas.append("valor sigiloso/não informado")
    elif valor < perfil["valor_min"]:
        nota += 3
    elif valor <= teto:
        nota += 20
    if 0 < valor <= perfil["limite_exclusivo_me"] or (item.get("me") or "").upper().startswith("SIM"):
        nota += 8
        alertas.append("exclusiva ME/EPP" if (item.get("me") or "").upper().startswith("SIM")
                       else "pode ser exclusiva ME/EPP (até R$ 80 mil)")
    cidade = item.get("cidade", "")
    nome = nomes.get(normalizar(cidade).replace("'", "").upper(), cidade.title().replace("-", "/"))
    docs = [{"titulo": d.get("titulo", "arquivo"), "tipo": "", "url": d["url"]} for d in item.get("arquivos") or []]
    docs.sort(key=lambda d: 0 if "edital" in normalizar(d["titulo"]) else 1)
    enc = data_iso_br(item.get("fim") or "") or data_iso_br(item.get("disputa") or "")
    mod = (item.get("modalidade") or "").title()
    return {
        "nota": min(nota, 100), "prioridade": "ALTA" if nota >= 70 else "MÉDIA" if nota >= 50 else "BAIXA",
        "municipio": nome, "km_estrada": km, "orgao": item.get("promotor", ""),
        "modalidade": mod + " (BLL)", "numero": item.get("numero", ""), "objeto": objeto, "valor": valor,
        "capital": "OK" if valor <= teto else "atenção", "categorias": "; ".join(sorted({n for _, n in cats})),
        "encerramento": data_br(enc), "encerramento_iso": enc, "alertas": "; ".join(alertas),
        "link_pncp": "", "link_sistema": item.get("link", ""), "documentos": docs[:8],
        "edital": docs[0]["url"] if docs else "", "fonte": "BLL",
        "controle_pncp": "BLL|" + chave_dup(nome, item.get("numero", "")) + "|" + normalizar(mod),
    }, "ok"


def juntar_bll(achados, caminho, perfil, contagem):
    """Acrescenta os processos da varredura do BLL que ainda não estão na lista (vindos do PNCP)."""
    if not caminho or not os.path.exists(caminho):
        return achados
    with open(caminho, encoding="utf-8") as f:
        brutos = json.load(f)
    if isinstance(brutos, dict):
        brutos = brutos.get("itens", [])
    brutos = [expandir_bll(b) for b in brutos]
    nomes = {}
    with open(os.path.join(PASTA, "municipios_raio.csv"), encoding="utf-8") as f:
        for r in csv.DictReader(f):
            nomes[normalizar(r["municipio"]).replace("'", "").upper() + "-" + r["uf"]] = f'{r["municipio"]}/{r["uf"]}'
    ja = {chave_dup(a["municipio"], a["numero"]) for a in achados} | {a["controle_pncp"] for a in achados}
    agora = dt.datetime.now().isoformat()
    novos = 0
    for it in brutos:
        res, motivo = converter_bll(it, perfil, nomes)
        contagem["BLL " + motivo] = contagem.get("BLL " + motivo, 0) + 1
        if not res or (res["encerramento_iso"] and res["encerramento_iso"] < agora):
            continue
        if res["controle_pncp"] in ja or chave_dup(res["municipio"], res["numero"]) in ja:
            continue
        mun = normalizar(res["municipio"]).split("/")[0]
        if any(a.get("fonte") != "BLL" and normalizar(a["municipio"]).split("/")[0] == mun
               and mesmo_objeto(a["objeto"], res["objeto"]) for a in achados):
            contagem["BLL já no PNCP"] = contagem.get("BLL já no PNCP", 0) + 1
            continue
        ja.add(res["controle_pncp"])
        achados.append(res)
        novos += 1
    print(f"BLL: {len(brutos)} processos lidos, {novos} novos que não estavam no PNCP.")
    return achados


def manter_bll_anteriores(achados, saida):
    """Na busca diária (PNCP), mantém os achados do BLL ainda abertos da última varredura."""
    p = os.path.join(saida, "radar.json")
    if not os.path.exists(p):
        return achados
    with open(p, encoding="utf-8") as f:
        ant = json.load(f).get("itens", [])
    agora = dt.datetime.now().isoformat()
    ja = {chave_dup(a["municipio"], a["numero"]) for a in achados}
    for a in ant:
        if a.get("fonte") == "BLL" and (a.get("encerramento_iso") or "9999") > agora and \
                chave_dup(a["municipio"], a["numero"]) not in ja:
            achados.append(a)
    return achados


def renotar(a, novo):
    """Atualiza nota, prioridade e alertas de um achado com o cálculo atual (mantém a análise do edital)."""
    if novo:
        for k in ("nota", "prioridade", "alertas", "capital"):
            if k in novo:
                a[k] = novo[k]


def bll_recalculado(caminho, perfil):
    """Recalcula, com o perfil atual, os itens da varredura do BLL (chave: controle_pncp)."""
    if not caminho or not os.path.exists(caminho):
        return {}
    with open(caminho, encoding="utf-8") as f:
        brutos = json.load(f)
    if isinstance(brutos, dict):
        brutos = brutos.get("itens", [])
    nomes = {}
    with open(os.path.join(PASTA, "municipios_raio.csv"), encoding="utf-8") as f:
        for r in csv.DictReader(f):
            nomes[normalizar(r["municipio"]).replace("'", "").upper() + "-" + r["uf"]] = f'{r["municipio"]}/{r["uf"]}'
    out = {}
    for b in brutos:
        res, _ = converter_bll(expandir_bll(b), perfil, nomes)
        if res:
            out[res["controle_pncp"]] = res
    return out


def reanalisar(perfil, saida, bll=None, forcar=True):
    """Refaz só a análise dos editais da última busca (rápido; não consulta a lista inteira do PNCP)."""
    with open(os.path.join(saida, "radar.json"), encoding="utf-8") as f:
        dados = json.load(f)
    agora = dt.datetime.now().isoformat()
    achados, contagem = [], dict(dados.get("contagem") or {})
    municipios = carregar_municipios() if forcar else {}
    bll_atual = bll_recalculado(bll, perfil) if forcar else {}
    for a in dados["itens"]:
        if (a.get("encerramento_iso") or "9999") < agora:
            continue
        if a.get("fonte") == "BLL":
            renotar(a, bll_atual.get(a["controle_pncp"]))
            achados.append(a)
            continue
        info = consulta_compra(a["controle_pncp"]) if forcar else None
        time.sleep(0.3)
        if info and perfil.get("excluir_registro_de_precos") and info.get("srp"):
            contagem["registro de preços"] = contagem.get("registro de preços", 0) + 1
            print(f"   descartado (registro de preços): {a['municipio']} - {a['objeto'][:60]}")
            continue
        if info and not a.get("link_sistema"):
            a["link_sistema"] = arrumar_link(info.get("linkSistemaOrigem") or info.get("linkProcessoEletronico"))
        if info:
            # refaz a nota e os alertas com o perfil.json atual
            renotar(a, analisar(info, perfil, municipios)[0])
        achados.append(a)
    achados = juntar_bll(achados, bll, perfil, contagem)
    sem_docs = [a for a in achados if not a.get("documentos") and a.get("fonte") != "BLL"]
    if sem_docs:
        anexar_editais(sem_docs, saida)
    achados = analisar_editais(achados, perfil, saida, forcar=forcar)
    ordenar(achados)
    novos = {a["controle_pncp"] for a in achados if a.get("novo")}
    gravar(achados, perfil, saida, novos, contagem, dados.get("analisadas", 0))
    return achados


def main():
    ap = argparse.ArgumentParser(description="Radar de licitações - Construtora Esquadro")
    ap.add_argument("--saida", default=os.path.join(PASTA, "saida"),
                    help="pasta onde gravar o relatório (pode ser a pasta do cofre do Obsidian)")
    ap.add_argument("--entrada", help="(teste) arquivo JSON com registros do PNCP já baixados")
    ap.add_argument("--com-editais", action="store_true", help="(teste) buscar e analisar os editais com --entrada")
    ap.add_argument("--reanalisar", action="store_true",
                    help="só refaz a análise dos editais da última busca (não consulta a lista do PNCP)")
    ap.add_argument("--bll", help="JSON da varredura do BLL (feita no navegador) para juntar à lista")
    ap.add_argument("--so-novos", action="store_true",
                    help="com --reanalisar: não refaz a análise de quem já tem (só dos que entraram agora)")
    args = ap.parse_args()

    with open(os.path.join(PASTA, "perfil.json"), encoding="utf-8") as f:
        perfil = json.load(f)
    municipios = carregar_municipios()

    print("Radar de licitações - Construtora Esquadro")
    if args.reanalisar:
        achados = reanalisar(perfil, args.saida, bll=args.bll, forcar=not args.so_novos)
        print(f"\nReanálise concluída: {len(achados)} licitações.")
        return

    if args.entrada:
        with open(args.entrada, encoding="utf-8") as f:
            brutos = json.load(f)
    else:
        print("Consultando o PNCP (leva alguns minutos)...")
        brutos = buscar_pncp(perfil)
        if not brutos or buscar_pncp.falhas > buscar_pncp.pedidos / 2:
            # PNCP fora do ar: não apaga o site; mantém a lista anterior (sem as encerradas)
            print(f"\nPNCP não respondeu ({buscar_pncp.falhas} de {buscar_pncp.pedidos} consultas falharam). "
                  "Mantendo a lista da última busca.")
            p = os.path.join(args.saida, "radar.json")
            with open(p, encoding="utf-8") as f:
                ant = json.load(f)
            agora = dt.datetime.now().isoformat()
            ant["itens"] = [a for a in ant["itens"] if (a.get("encerramento_iso") or "9999") > agora]
            ant["aviso"] = (f"O PNCP não respondeu na busca de {dt.datetime.now().strftime('%d/%m/%Y %H:%M')}; "
                            f"a lista abaixo é a da busca de {ant.get('atualizado', '')} (sem as já encerradas).")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(ant, f, ensure_ascii=False)
            return 1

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
    achados = manter_bll_anteriores(achados, args.saida)
    novos = {a["controle_pncp"] for a in achados} - vistos
    if not args.entrada or args.com_editais:
        anexar_editais([a for a in achados if a.get("fonte") != "BLL"], args.saida)
        achados = analisar_editais(achados, perfil, args.saida)
    else:
        for a in achados:
            a.setdefault("documentos", [])
            a.setdefault("edital", "")
    ordenar(achados)

    gravar(achados, perfil, args.saida, novos, contagem, len(unicos))
    with open(vistos_arq, "w", encoding="utf-8") as f:
        json.dump(sorted(vistos | {a["controle_pncp"] for a in achados}), f)

    print(f"\n{len(unicos)} licitações abertas analisadas -> {len(achados)} oportunidades "
          f"({len(novos)} novas). Relatório em: {args.saida}")
    for a in achados[:10]:
        v = (a.get("analise") or {}).get("veredito", "-")
        print(f'  [{a["nota"]:>3}] {v:<13} {a["municipio"]:<26} {reais(a["valor"]):>16}  {a["objeto"][:60]}')


if __name__ == "__main__":
    sys.exit(main())
