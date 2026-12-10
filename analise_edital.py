# -*- coding: utf-8 -*-
"""
ANÁLISE AUTOMÁTICA DO EDITAL - "compensa participar?"

Baixa os documentos publicados no PNCP (edital, termo de referência; PDF, ZIP ou DOCX),
extrai o texto e confere, com base no perfil da Construtora Esquadro:

  - se é REGISTRO DE PREÇOS (descartado - a empresa não participa de SRP)
  - capital social / patrimônio líquido mínimo exigido x capital da empresa
  - índices contábeis exigidos x índices do balanço
  - parcelas de maior relevância (quantidades) x soma das CATs
  - exigências que pesam: visita técnica obrigatória, garantia de proposta,
    certidão de acervo operacional (CAO), profissional de outra modalidade
  - exclusividade ME/EPP
  - prazo de execução x ritmo que a equipe aguenta
  - distância x tamanho da obra; sessão presencial longe

Resultado: veredito "COMPENSA", "AVALIAR" ou "NÃO COMPENSA" + lista de pontos com o
trecho do edital que justifica cada um. É uma triagem: confira sempre no edital.
"""

import io
import re
import unicodedata
import urllib.error
import urllib.request
import zipfile
import time

UA = {"User-Agent": "radar-licitacoes-esquadro/1.0"}
LIMITE_BYTES = 30 * 1024 * 1024
MAX_PAGINAS = 200


# ----------------------------------------------------------------- texto
def norm(txt):
    txt = unicodedata.normalize("NFKD", txt or "")          # m² -> m2, acentos fora
    txt = "".join(c for c in txt if not unicodedata.combining(c))
    txt = txt.replace("≥", ">=").replace("≤", "<=")
    return re.sub(r"\s+", " ", txt.lower())


def baixar(url, tentativas=3):
    req = urllib.request.Request(url, headers=UA)
    for t in range(tentativas):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                dados = r.read(LIMITE_BYTES + 1)
                return dados if len(dados) <= LIMITE_BYTES else None
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                return None
            time.sleep(20 if e.code == 429 else 5)
        except Exception:
            time.sleep(5)
    return None


def texto_pdf(dados):
    try:
        from pypdf import PdfReader
    except ImportError:
        return ""
    try:
        leitor = PdfReader(io.BytesIO(dados))
        partes = []
        for i, pg in enumerate(leitor.pages):
            if i >= MAX_PAGINAS:
                break
            try:
                partes.append(pg.extract_text() or "")
            except Exception:
                continue
        return "\n".join(partes)
    except Exception:
        return ""


def texto_docx(dados):
    try:
        with zipfile.ZipFile(io.BytesIO(dados)) as z:
            xml = z.read("word/document.xml").decode("utf-8", "ignore")
        xml = re.sub(r"</w:p>", "\n", xml)
        return re.sub(r"<[^>]+>", "", xml)
    except Exception:
        return ""


def texto_de(dados, nome=""):
    """Texto de um arquivo qualquer (PDF, DOCX, ZIP com PDFs dentro)."""
    if not dados:
        return ""
    if dados[:4] == b"%PDF":
        return texto_pdf(dados)
    if dados[:2] == b"PK":
        try:
            z = zipfile.ZipFile(io.BytesIO(dados))
        except zipfile.BadZipFile:
            return ""
        nomes = z.namelist()
        if "word/document.xml" in nomes:
            return texto_docx(dados)
        # dentro do ZIP: edital e termo de referência primeiro
        def peso(n):
            t = norm(n)
            return 0 if "edital" in t else 1 if "termo" in t or "referencia" in t else 2
        alvo = sorted([n for n in nomes if n.lower().endswith((".pdf", ".docx"))], key=peso)[:4]
        out = []
        for n in alvo:
            try:
                out.append(texto_de(z.read(n), n))
            except Exception:
                continue
        return "\n".join(out)
    return ""


# ----------------------------------------------------------------- helpers
def num_br(s):
    s = s.strip()
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif s.count(".") == 1 and len(s.split(".")[1]) == 3:   # 1.500 = mil e quinhentos
        s = s.replace(".", "")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


def trecho(t, i, j, antes=120, depois=220):
    a, b = max(0, i - antes), min(len(t), j + depois)
    return ("…" if a > 0 else "") + t[a:b].strip() + ("…" if b < len(t) else "")


def fmt_q(v):
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".").rstrip("0").rstrip(",")


def reais(v):
    return "R$ " + f"{v:,.0f}".replace(",", ".")


UNIDADES = [
    (r"metros? quadrados?|m2", "m2"),
    (r"metros? cubicos?|m3", "m3"),
    (r"metros? lineares?|metros?|ml|m", "m"),
    (r"quilogramas?|kg", "kg"),
    (r"toneladas?|ton|t", "t"),
    (r"unidades?|unid|und|un", "un"),
]
RE_QTD = re.compile(
    r"(?<![\d/_.,])(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?)\s*(" + "|".join(u for u, _ in UNIDADES) + r")(?![a-z0-9])")


def unidade(u):
    for padrao, nome in UNIDADES:
        if re.fullmatch(padrao, u):
            return nome
    return u


def palavra_mais_proxima(antes, depois, u, acervo):
    """Serviço do acervo cuja palavra-chave está mais perto da quantidade."""
    melhor, dist = None, 10 ** 6
    if re.match(r"\s*(de|em)\s", depois):          # "1.129,49 m2 de reboco": o serviço vem depois
        for s in acervo:
            if s["unidade"] != u:
                continue
            for p in s["palavras"]:
                j = depois.find(p)
                if 0 <= j < 45 and j < dist:
                    melhor, dist = s, j
        if melhor:
            return melhor
    for s in acervo:
        if s["unidade"] != u:
            continue
        for p in s["palavras"]:
            i = antes.rfind(p)
            if i >= 0 and len(antes) - i < dist:
                melhor, dist = s, len(antes) - i
            j = depois.find(p)
            if j >= 0 and j + 1000 < dist:          # "150 m2 de cobertura": vale menos que o texto anterior
                melhor, dist = s, j + 1000
    return melhor


# ----------------------------------------------------------------- análise
def analisar_texto(t, item, perfil):
    """t = texto normalizado do edital/TR. Devolve (veredito, pontos, srp_no_texto)."""
    pontos = []       # (nivel, texto, trecho)  nivel: ok | info | alerta | bloqueio | conferir

    def add(nivel, txt, tr=""):
        pontos.append({"nivel": nivel, "texto": txt, "trecho": tr})

    valor = float(item.get("valor") or 0)
    km = item.get("km_estrada") or 0

    # --- registro de preços no texto (complementa o campo srp do PNCP)
    srp_texto = len(re.findall(r"ata de registro de precos", t)) >= 3 or \
        bool(re.search(r"(?<!nao )(?<!nao se trata de )sistema de registro de precos", t))

    # --- exclusiva ME/EPP
    m = re.search(r"(exclusiva\w*|exclusivamente)\s+(a|as|para|de)\s+(participacao\s+de\s+)?"
                  r"(me|mes|microempresas?|micro\s?empresas?)\b", t)
    if m and not re.search(r"\bnao\b", t[max(0, m.start() - 25):m.start()]):
        add("ok", "Participação exclusiva para ME/EPP (concorrência menor).", trecho(t, m.start(), m.end()))

    # --- capital social / patrimônio líquido mínimo
    cap = float(perfil["capital_social"])
    exig = []
    for m in re.finditer(r"(capital social|patrimonio liquido)", t):
        janela = t[m.start(): m.start() + 260]
        p = re.search(r"(\d{1,2}(?:,\d+)?)\s*%", janela)
        r = re.search(r"r\$\s*(\d{1,3}(?:\.\d{3})*(?:,\d{2})?)", janela)
        if p:
            pct = num_br(p.group(1))
            if pct and 0 < pct <= 10:
                exig.append(("pct", pct, trecho(t, m.start(), m.start() + p.end(), 60, 120)))
        elif r and re.search(r"minim|nao inferior|igual ou superior", janela[:r.start()]):
            v = num_br(r.group(1))
            colado = re.search(r"(minim[oa]|nao inferior|igual ou superior)\s*(a|de)?\s*$", janela[:r.start()])
            if v and v >= 1000:
                exig.append(("valor" if colado else "valor?", v, trecho(t, m.start(), m.start() + r.end(), 60, 120)))
    if exig and not any(e[0] in ("pct", "valor") for e in exig):
        e = max(exig, key=lambda e: e[1])
        if e[1] > cap:
            add("conferir", f"Pode exigir capital/PL de {reais(e[1])} (tabela do edital não ficou clara); "
                            f"a empresa tem {reais(cap)}.", e[2])
        exig = []
    if exig:
        if any(e[0] == "pct" for e in exig):
            exig = [e for e in exig if e[0] == "pct"]
        if any(e[0] == "valor" for e in exig):
            req = max(e[1] for e in exig if e[0] == "valor")
            tr = next(e[2] for e in exig if e[0] == "valor" and e[1] == req)
        else:
            pct = max(e[1] for e in exig)
            tr = next(e[2] for e in exig if e[1] == pct)
            req = valor * pct / 100 if valor else None
            if req is None:
                add("conferir", f"Exige capital/PL de {fmt_q(pct)}% do valor estimado, mas o valor é sigiloso.", tr)
        if req is not None:
            if req > cap:
                add("bloqueio", f"Exige capital ou patrimônio líquido mínimo de {reais(req)}; a empresa tem {reais(cap)}.", tr)
            else:
                add("ok", f"Capital/PL mínimo exigido ({reais(req)}) é atendido pelos {reais(cap)} da empresa.", tr)

    # --- índices contábeis
    ind = perfil.get("indices", {})
    achou_ind = []
    for m in re.finditer(r"\b(liquidez geral|liquidez corrente|solvencia geral|grau de endividamento|"
                         r"ilg|ilc|isg|lg|lc|sg|ge)\b[^0-9]{0,60}?(\d+(?:,\s?\d+)?)", t):
        nome = m.group(1)
        lim = num_br(m.group(2).replace(" ", ""))
        if lim is None or lim > 10:
            continue
        chave = {"liquidez geral": "LG", "ilg": "LG", "lg": "LG", "liquidez corrente": "LC", "ilc": "LC",
                 "lc": "LC", "solvencia geral": "SG", "isg": "SG", "sg": "SG",
                 "grau de endividamento": "GE", "ge": "GE"}[nome]
        achou_ind.append((chave, lim, trecho(t, m.start(), m.end(), 40, 80)))
    if achou_ind:
        falha = [a for a in achou_ind if a[0] in ind and
                 ((a[0] == "GE" and ind["GE"] > a[1]) or (a[0] != "GE" and ind[a[0]] < a[1]))]
        if falha:
            a = falha[0]
            add("bloqueio", f"Índice {a[0]} exigido ({fmt_q(a[1])}) não é atendido pelo balanço.", a[2])
        else:
            nomes = ", ".join(sorted({f"{a[0]} {fmt_q(a[1])}" for a in achou_ind}))
            add("ok", f"Índices contábeis exigidos ({nomes}) atendidos: balanço 2025 com LG/LC/SG ≈ 75 e endividamento ≈ 0,01.",
                achou_ind[0][2])

    # --- parcelas de maior relevância x acervo
    acervo = perfil.get("acervo_quantidades", [])
    vistos = set()
    regs_relev = list(re.finditer(r"(parcelas? de maior relevancia|maior relevancia tecnica|"
                                  r"(quantitativos? minimos?|quantidades? minimas?)\s*(:|exigid|a seguir|abaixo))", t))
    for m in regs_relev[:6]:
        janela = t[m.end(): m.end() + 1400]
        corte = re.search(r"\b(\d{1,2}\.\d{1,2}\.?\s|qualificacao economic|habilitacao fiscal|"
                          r"declaracao|dos? documentos? de)", janela[200:])
        if corte:
            janela = janela[: 200 + corte.start()]
        if "exigid" in janela[:400]:
            for q in re.finditer(r"(?<![a-z])(m2|m3|kg|m|un)\s+(\d{1,3}(?:\.\d{3})*,\d+|\d+,\d+)\s+"
                                 r"(\d{1,3}(?:\.\d{3})*,\d+|\d+,\d+)", janela):
                v, u = num_br(q.group(3)), q.group(1)
                if not v or (round(v, 2), u) in vistos:
                    continue
                vistos.add((round(v, 2), u))
                antes_t = janela[max(0, q.start() - 120): q.start()]
                antes_t = re.split(r"\d+,\d+%?", antes_t)[-1]       # só a descrição desta linha
                servico = palavra_mais_proxima(antes_t, "", u, acervo)
                tr = "…" + janela[max(0, q.start() - 100): q.end() + 10].strip() + "…"
                if servico and servico["quantidade"] >= v:
                    add("ok", f"Parcela exigida: {servico['servico']} {fmt_q(v)} {u} — as CATs somam "
                              f"{fmt_q(servico['quantidade'])} {u}.", tr)
                elif servico:
                    add("bloqueio", f"Parcela exigida: {servico['servico']} {fmt_q(v)} {u} — as CATs somam só "
                                    f"{fmt_q(servico['quantidade'])} {u}.", tr)
                else:
                    add("conferir", f"Parcela exigida de {fmt_q(v)} {u} de serviço que não identifiquei no acervo.", tr)
        fim_anterior = 0
        for q in RE_QTD.finditer(janela):
            ini_ctx = max(fim_anterior, q.start() - 140)
            fim_anterior = q.end()
            if re.search(r"%\s*(de|do|da)\s*$", janela[max(0, q.start() - 12): q.start()]):
                continue
            v = num_br(q.group(1))
            u = unidade(q.group(2))
            if not v or v < 1 or u in ("un",) and v > 500:
                continue
            ctx = janela[max(0, q.start() - 140): q.end() + 60]
            chave = (round(v, 2), u)
            if chave in vistos:
                continue
            vistos.add(chave)
            servico = palavra_mais_proxima(janela[ini_ctx: q.start()],
                                           janela[q.end(): q.end() + 60], u, acervo)
            tr = "…" + ctx.strip() + "…"
            if servico:
                if servico["quantidade"] >= v:
                    add("ok", f"Parcela exigida: {servico['servico']} {fmt_q(v)} {u} — as CATs somam "
                              f"{fmt_q(servico['quantidade'])} {u}.", tr)
                else:
                    add("bloqueio", f"Parcela exigida: {servico['servico']} {fmt_q(v)} {u} — as CATs somam só "
                                    f"{fmt_q(servico['quantidade'])} {u}.", tr)
            else:
                add("conferir", f"Parcela exigida de {fmt_q(v)} {u} de serviço que não identifiquei no acervo.", tr)
    if regs_relev and not vistos:
        # parcelas sem quantidade: basta experiência no tipo de serviço
        jan = " ".join(t[m.end(): m.end() + 700] for m in regs_relev[:3])
        servs = []
        for s_ in acervo:
            if any(p in jan for p in s_["palavras"]) and s_["servico"] not in servs:
                servs.append(s_["servico"].split(" (")[0])
        servs = list(dict.fromkeys(servs))
        tr = trecho(t, regs_relev[0].start(), regs_relev[0].end(), 40, 400)
        if servs:
            add("ok", "Parcelas de maior relevância sem quantidade mínima legível; os serviços citados constam nas "
                      f"CATs ({', '.join(servs[:5])}). Confira se há quantidade no termo de referência.", tr)
        elif re.search(r"vedadas? (as )?limitacoes[^.]{0,40}quantidade|compativeis com as parcelas|"
                       r"nao sera exigida identidade", jan):
            add("info", "O edital não fixa quantidade mínima: basta experiência em serviço semelhante.", tr)
        else:
            add("conferir", "O edital fala em parcela de maior relevância, mas não consegui ler quais serviços/"
                            "quantidades: ver no termo de referência.", tr)
    if not regs_relev and re.search(r"atestado|acervo tecnico", t):
        add("info", "Não achei parcelas de maior relevância com quantidade: deve bastar atestado/CAT de serviço semelhante.")

    # --- CAO (acervo operacional da empresa)
    m = re.search(r"certidao de acervo operacional|atestados? de acervo operacional", t)
    if m:
        jan = t[max(0, m.start() - 300): m.end() + 300]
        if re.search(r"\bou\b[^.]{0,80}(acervo operacional|cao)|atestado[^.]{0,200}\bou\b|juntamente com o atestado", jan):
            add("info", "Aceita atestado de capacidade técnica ou CAO: os atestados das CATs servem.",
                trecho(t, m.start(), m.end()))
        else:
            add("alerta", "Exige Certidão de Acervo Operacional (CAO) da empresa, que ela ainda não tem.",
                trecho(t, m.start(), m.end()))

    # --- profissional de outra modalidade
    for prof in ("engenheiro eletricista", "engenheiro mecanico", "engenheiro de seguranca do trabalho",
                 "engenheiro ambiental", "arquiteto e urbanista"):
        m = re.search(prof, t)
        if m and re.search(r"(exig|devera|comprovar|possuir|vinculo|quadro)", t[max(0, m.start() - 250): m.end() + 150]):
            add("alerta", f"Pede {prof.replace('arquiteto e urbanista', 'arquiteto')} no quadro técnico; "
                          "a empresa tem só engenheiro civil.", trecho(t, m.start(), m.end()))
            break

    # --- visita técnica
    for m in re.finditer(r"visita tecnica|vistoria (tecnica|previa|ao local)", t):
        jan = t[max(0, m.start() - 150): m.end() + 250]
        if re.search(r"facultativ|nao (sera |e )?obrigatori|opcional", jan):
            add("info", "Visita técnica facultativa (pode substituir por declaração).", trecho(t, m.start(), m.end()))
            break
        if re.search(r"obrigatori", jan):
            add("alerta" if km > 60 else "info",
                f"Visita técnica OBRIGATÓRIA ao local — {km} km de Barretos (ida e volta ≈ {2 * km} km).",
                trecho(t, m.start(), m.end()))
            break

    # --- garantias
    for m in re.finditer(r"garantia (de|da) proposta", t):
        antes, depois = t[max(0, m.start() - 120): m.start()], t[m.end(): m.end() + 200]
        if re.search(r"perda d[ae]|execucao d[ae]|devolu|liberad|restituid", antes[-40:]) or \
                re.search(r"nao (sera|e|serao) exigid|dispensad", antes + depois[:80]):
            continue
        p = re.search(r"(\d(?:,\d+)?)\s*%", depois)
        if p or re.search(r"(sera|serao) exigid|devera(o)? (apresentar|prestar|recolher)|exigencia", antes + depois[:120]):
            add("alerta", "Exige garantia de proposta" + (f" de {p.group(1)}% do valor" if p else "") +
                " (caução, seguro-garantia ou fiança antes da disputa).", trecho(t, m.start(), m.end()))
            break
    m = re.search(r"garantia (contratual|de execucao|da execucao|do contrato)", t)
    if m:
        p = re.search(r"(\d{1,2}(?:,\d+)?)\s*%", t[m.end(): m.end() + 300])
        if p:
            add("info", f"Garantia contratual de {p.group(1)}% do contrato (custo de seguro-garantia a pôr no preço).",
                trecho(t, m.start(), m.end()))

    # --- prazo de execução x ritmo
    m = re.search(r"prazo (maximo )?(de|para) (execucao|conclusao|entrega)[^.]{0,120}?(\d{1,3})\s*\(?[a-z ]*\)?\s*"
                  r"(dias|meses)", t)
    if m:
        n = int(m.group(4))
        meses = n if m.group(5) == "meses" else n / 30
        if meses > 0:
            txt = f"Prazo de execução: {n} {m.group(5)}"
            if valor and meses >= 0.5:
                ritmo = valor / meses
                cap_m = perfil.get("capacidade_mensal", 150000)
                if ritmo > cap_m:
                    add("alerta", txt + f" → {reais(ritmo)}/mês, acima do que a equipe atual costuma tocar "
                                         f"(≈ {reais(cap_m)}/mês).", trecho(t, m.start(), m.end()))
                else:
                    add("info", txt + f" → {reais(ritmo)}/mês.", trecho(t, m.start(), m.end()))
            else:
                add("info", txt + ".", trecho(t, m.start(), m.end()))

    return srp_texto, pontos


def pontos_gerais(item, perfil):
    """Pontos que não dependem do texto do edital."""
    pts = []
    valor = float(item.get("valor") or 0)
    km = item.get("km_estrada") or 0
    if "presencial" in (item.get("modalidade") or "").lower() and km > 100:
        pts.append({"nivel": "alerta", "texto": f"Sessão PRESENCIAL a {km} km: precisa ir até lá no dia da disputa.",
                    "trecho": ""})
    if valor and km > 150 and valor < 60000:
        pts.append({"nivel": "alerta", "texto": f"Obra pequena ({reais(valor)}) e longe ({km} km): "
                                                "deslocamento e estadia comem a margem.", "trecho": ""})
    teto = perfil["capital_social"] / perfil["pct_capital_exigivel"]
    if perfil.get("valor_ideal_max") and perfil["valor_ideal_max"] < valor <= teto:
        pts.append({"nivel": "alerta", "texto": f"Obra de {reais(valor)}: acima de {reais(perfil['valor_ideal_max'])}, "
                                                "grande para a equipe atual (mestre + 2 pedreiros).", "trecho": ""})
    if valor > teto:
        pts.append({"nivel": "alerta", "texto": f"Valor acima de {reais(teto)}: se o edital pedir 10% de capital/PL, "
                                                "a empresa não alcança.", "trecho": ""})
    return pts


def veredito(pontos, leu_texto):
    niveis = [p["nivel"] for p in pontos]
    if "bloqueio" in niveis:
        return "NÃO COMPENSA"
    if not leu_texto:
        return "LER EDITAL"
    if "alerta" in niveis or niveis.count("conferir") >= 1:
        return "AVALIAR"
    return "COMPENSA"


def analisar_item(item, perfil):
    """Baixa os documentos do item e devolve o dicionário 'analise'."""
    docs = item.get("documentos") or []
    textos, lidos = [], []
    for d in docs[:3]:
        dados = baixar(d["url"])
        tx = texto_de(dados, d.get("titulo", ""))
        if len(tx.strip()) > 500:
            textos.append(tx)
            lidos.append(d.get("titulo", "documento"))
        time.sleep(0.5)
    t = norm("\n".join(textos))
    leu = len(t) > 2000
    srp_texto, pontos = analisar_texto(t, item, perfil) if leu else (False, [])
    pontos = pontos_gerais(item, perfil) + pontos
    if not leu:
        pontos.append({"nivel": "conferir", "texto": "Não consegui ler o texto do edital (arquivo escaneado, "
                                                     "compactado em RAR ou fora do PNCP). Ler manualmente.",
                       "trecho": ""})
    ordem = {"bloqueio": 0, "alerta": 1, "conferir": 2, "ok": 3, "info": 4}
    pontos.sort(key=lambda p: ordem.get(p["nivel"], 9))
    return {"veredito": veredito(pontos, leu), "srp_texto": srp_texto, "lidos": lidos, "pontos": pontos[:14]}
