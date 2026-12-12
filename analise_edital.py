# -*- coding: utf-8 -*-
"""
ANÁLISE AUTOMÁTICA - "compensa participar?" (Radar Pet)

Para cada licitação encontrada:
  1. Baixa a LISTA DE ITENS publicada no PNCP e separa o que é produto pet
     (ração, higiene, acessórios, medicamento veterinário): quantidade, valor unitário,
     se o item é exclusivo ME/EPP e quanto do valor total é produto nosso (pet ou escritório).
  2. Baixa o edital / termo de referência (PDF, ZIP ou DOCX), lê o texto e confere:
       - exclusiva ME/EPP
       - amostra obrigatória, laudo de análise da ração
       - prazo e local de entrega (entrega parcelada, distância)
       - atestado de capacidade técnica, licença sanitária, registro no MAPA,
         responsável técnico veterinário (x o que a empresa já tem, no perfil.json)
       - capital/patrimônio líquido mínimo, índices contábeis, garantia de proposta
       - registro de preços (informativo: é o normal em compra de produto)
Resultado: "COMPENSA", "AVALIAR", "LER EDITAL" ou "NÃO COMPENSA", com o trecho do edital
que justifica cada ponto. É triagem: confira sempre no edital.
"""

import io
import json
import re
import time
import unicodedata
import urllib.error
import urllib.request
import zipfile

UA = {"User-Agent": "radar-licitacoes-pet/1.0", "Accept": "application/json"}
LIMITE_BYTES = 30 * 1024 * 1024
MAX_PAGINAS = 200


# ----------------------------------------------------------------- texto
def norm(txt):
    """minúsculas, sem acento, pontuação vira espaço (para casar palavras inteiras)."""
    txt = unicodedata.normalize("NFKD", txt or "")
    txt = "".join(c for c in txt if not unicodedata.combining(c))
    txt = txt.replace("≥", ">=").replace("≤", "<=")
    return re.sub(r"\s+", " ", txt.lower())


def norm_palavras(txt):
    t = norm(txt)
    t = re.sub(r"[^a-z0-9$%,.]+", " ", t)
    return " " + re.sub(r"\s+", " ", t).strip() + " "


_RE_CACHE = {}


def tem(texto, lista):
    """Quais palavras/expressões da lista aparecem INTEIRAS no texto (texto já passado em norm_palavras)."""
    achou = []
    for p in lista:
        rx = _RE_CACHE.get(p)
        if rx is None:
            alvo = norm_palavras(p).strip()
            rx = _RE_CACHE[p] = re.compile(r"(?<![a-z0-9])" + re.escape(alvo) + r"(?![a-z0-9])")
        if rx.search(texto):
            achou.append(p)
    return achou


def classificar(texto_bruto, perfil):
    """Categorias de produto de interesse (pet e escritório) no texto.
    Devolve (categorias [(forca, nome, palavras, segmento)], motivo_descarte ou None)."""
    t = norm_palavras(texto_bruto)
    if tem(t, perfil["excluir_sempre"]):
        return [], "descartado (leilão/credenciamento)"
    for exp in perfil.get("ignorar_expressoes", []):
        t = re.sub(r"(?<![a-z0-9])" + re.escape(norm_palavras(exp).strip()) + r"(?![a-z0-9])", " ", t)
    contextos = {"Pet": tem(t, perfil.get("contexto_pet", [])),
                 "Escritório": tem(t, perfil.get("contexto_escritorio", []))}
    cats = []
    for c in perfil["categorias"]:
        seg = c.get("segmento", "Pet")
        hits = tem(t, c.get("palavras") or c.get("palavras_pet") or [])
        if contextos.get(seg):
            hits += tem(t, c.get("palavras_com_contexto", []))
        if hits:
            cats.append((c["forca"], c["nome"], hits, seg))
    if any(c[3] == "Pet" for c in cats):
        genericos = {"animais", "animal", "fauna", "animais silvestres", "castracao", "castracoes", "esterilizacao",
                     "hospital veterinario", "clinica veterinaria", "semovente", "semoventes"}
        caes_gatos = tem(t, [p for p in perfil["contexto_pet"]
                             if p not in genericos and not p.startswith(("veterinari", "uso veterinario"))])
        if tem(t, perfil.get("animais_de_producao", [])) and not caes_gatos:
            cats = [c for c in cats if c[3] != "Pet"]
            if not cats:
                return [], "animais de produção"
    if not cats:
        return [], "sem produto de interesse"
    return cats, None


classificar_pet = classificar  # nome antigo


def baixar(url, tentativas=3, headers=None):
    req = urllib.request.Request(url, headers=headers or {"User-Agent": UA["User-Agent"]})
    for t in range(tentativas):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                if r.status == 204:
                    return b""
                dados = r.read(LIMITE_BYTES + 1)
                return dados if len(dados) <= LIMITE_BYTES else None
        except urllib.error.HTTPError as e:
            if e.code in (400, 404, 410):
                return None
            time.sleep(25 if e.code == 429 else 5 * (t + 1))
        except Exception:
            time.sleep(5 * (t + 1))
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
    elif s.count(".") == 1 and len(s.split(".")[1]) == 3:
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


def reais(v):
    if not v:
        return "não informado"
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_q(v):
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".").rstrip("0").rstrip(",")


# ----------------------------------------------------------------- itens do PNCP
def buscar_itens(controle):
    """Lista de itens da compra no PNCP (descrição, quantidade, valor, benefício ME/EPP)."""
    try:
        cnpj, _, resto = controle.split("-")
        seq, ano = resto.split("/")
    except ValueError:
        return None
    itens, pag = [], 1
    while pag <= 20:
        url = (f"https://pncp.gov.br/api/pncp/v1/orgaos/{cnpj}/compras/{ano}/{int(seq)}/itens"
               f"?pagina={pag}&tamanhoPagina=100")
        dados = baixar(url, headers=UA)
        if dados is None:
            return itens or None
        try:
            lote = json.loads(dados or b"[]")
        except ValueError:
            break
        if isinstance(lote, dict):
            lote = lote.get("data") or lote.get("itens") or []
        itens.extend(lote)
        if len(lote) < 100:
            break
        pag += 1
        time.sleep(0.4)
    return itens


def resumir_itens(itens, perfil):
    """Separa os itens pet. Devolve dicionário com totais e a lista (para o site)."""
    total, pet_total, pet, exclusivos_me, n_pet = 0.0, 0.0, [], 0, 0
    for it in itens or []:
        desc = " ".join(str(it.get("descricao") or "").split())
        qtd = float(it.get("quantidade") or 0)
        vu = float(it.get("valorUnitarioEstimado") or 0)
        vt = float(it.get("valorTotal") or 0) or qtd * vu
        total += vt
        cats, _ = classificar(desc + " " + str(it.get("informacaoComplementar") or ""), perfil)
        if not cats:
            # item genérico ("ração 15 kg", "caneta azul") dentro de compra que já é do segmento
            cats, _ = classificar("caes gatos material de expediente escolar " + desc, perfil)
            cats = [c for c in cats if c[0] == "A"]       # só ração/higiene/acessório genérico
            if not cats or (it.get("materialOuServico") == "S"):
                continue
        n_pet += 1
        pet_total += vt
        benef = it.get("tipoBeneficioNome") or ""
        if re.search(r"exclusiv", norm(benef)):
            exclusivos_me += 1
        pet.append({"n": it.get("numeroItem"), "desc": desc[:160], "qtd": qtd,
                    "un": it.get("unidadeMedida") or "", "vu": vu, "vt": vt, "me": benef,
                    "sit": it.get("situacaoCompraItemNome") or ""})
    pet.sort(key=lambda x: -x["vt"])
    return {"n_itens": len(itens or []), "n_pet": n_pet, "valor_total": round(total, 2),
            "valor_pet": round(pet_total, 2), "exclusivos_me": exclusivos_me, "itens_pet": pet[:25]}


# ----------------------------------------------------------------- análise do texto
def eh_registro_de_precos(t):
    """O edital é mesmo de registro de preços? Citar a expressão num trecho padrão não basta
    ("contrato ou ata de registro de preços", tabela de taxas do BLL etc.)."""
    if re.search(r"sem (a )?adocao do (sistema de )?registro de precos|"
                 r"registro de precos( ?[-–] ?srp)? ?[?:] ?(\( ?\) ?sim ?\( ?x ?\) ?nao|nao\b)", t):
        return False
    if "registro de precos" in t[:4000]:  # capa e objeto
        return True
    if re.search(r"minuta d[ae] ata de registro de precos", t):
        return True
    firmes = re.findall(r"(?<!contrato ou )(?<!contrato ou da )(?<!contrato ou a )"
                        r"ata de registro de precos(?! ?/ ?contrato)", t)
    return len(firmes) >= 4


def analisar_texto(t, item, perfil):
    pontos = []

    def add(nivel, txt, tr=""):
        pontos.append({"nivel": nivel, "texto": txt, "trecho": tr})

    tem_ = perfil.get("empresa_possui", {})
    valor = float(item.get("valor_pet") or item.get("valor") or 0)
    km = item.get("km_estrada") or 0

    # --- exclusiva ME/EPP
    m = re.search(r"(exclusiva\w*|exclusivamente)\s+(a|as|para|de)\s+(participacao\s+de\s+)?"
                  r"(me|mes|microempresas?|micro\s?empresas?)\b", t)
    if m and not re.search(r"\bnao\b", t[max(0, m.start() - 25):m.start()]):
        if tem_.get("me_epp", True):
            add("ok", "Participação exclusiva para ME/EPP (concorrência menor).", trecho(t, m.start(), m.end()))
        else:
            add("bloqueio", "Exclusiva para ME/EPP e a empresa não está enquadrada.", trecho(t, m.start(), m.end()))
    elif re.search(r"cota (reservada|de ate 25)", t):
        m = re.search(r"cota (reservada|de ate 25)", t)
        add("ok", "Tem cota reservada (até 25%) para ME/EPP.", trecho(t, m.start(), m.end()))

    # --- amostra
    for m in re.finditer(r"\bamostras?\b", t):
        jan = t[max(0, m.start() - 200): m.end() + 300]
        if re.search(r"nao (sera|serao) (exigid|solicitad)|dispensad", jan):
            continue
        if re.search(r"devera|deverao|obrigatori|apresentar|exigid|sera solicitad|poder[aã] ser solicitad", jan):
            d = re.search(r"(\d{1,2})\s*\(?[a-z ]*\)?\s*dias? (uteis|corridos)?", t[m.end(): m.end() + 300])
            add("alerta", "Pede AMOSTRA do produto" + (f" (prazo de {d.group(1)} dias)" if d else "") +
                " — custo de envio e risco de desclassificação.", trecho(t, m.start(), m.end()))
            break

    # --- laudo de análise da ração
    m = re.search(r"laudo (de analise|bromatologic|tecnico)|analise bromatologica|ficha tecnica", t)
    if m:
        nivel = "alerta" if "bromatolog" in m.group(0) or "laudo" in m.group(0) else "info"
        add(nivel, "Pede laudo/ficha técnica do produto (peça ao fabricante antes da disputa).",
            trecho(t, m.start(), m.end()))

    # --- prazo de entrega
    m = re.search(r"prazo (maximo )?(de|para) (a )?entrega[^.;]{0,120}?(\d{1,3})\s*\(?[a-z ]*\)?\s*"
                  r"(dias|horas)", t)
    if m:
        n, u = int(m.group(4)), m.group(5)
        dias_ = n / 24 if u == "horas" else n
        txt = f"Prazo de entrega: {n} {u} após o pedido"
        if dias_ <= 5 and km > 400:
            add("alerta", txt + f" — curto para {km} km (precisa de estoque ou transportadora rápida).",
                trecho(t, m.start(), m.end()))
        else:
            add("info", txt + ".", trecho(t, m.start(), m.end()))
    m = re.search(r"entregas?( serao| sera| deverao ser| devera ser| de forma| ocorrera de forma)? "
                  r"(parcelad|fracionad)|entregas? conforme (a )?(necessidade|demanda)|"
                  r"parcelad[ao]s? conforme (a )?(necessidade|demanda)", t)
    if m:
        add("info" if km <= 500 else "alerta",
            "Entrega parcelada conforme a demanda" + (f": várias viagens de {km} km ao longo do contrato."
                                                      if km > 500 else "."),
            trecho(t, m.start(), m.end()))

    # --- atestado de capacidade técnica
    m = re.search(r"atestados? de capacidade tecnica|atestados? de (desempenho|fornecimento)", t)
    if m:
        jan = t[max(0, m.start() - 200): m.end() + 200]
        if re.search(r"nao (sera|serao) exigid|dispensad|facultativ", jan):
            add("info", "Atestado de capacidade técnica dispensado.", trecho(t, m.start(), m.end()))
        elif tem_.get("atestado_capacidade_tecnica"):
            add("ok", "Exige atestado de capacidade técnica: a empresa já tem.", trecho(t, m.start(), m.end()))
        else:
            add("alerta", "Exige atestado de capacidade técnica (fornecimento anterior de produto parecido); "
                          "a empresa ainda não tem.", trecho(t, m.start(), m.end()))

    # --- licença sanitária / alvará
    m = re.search(r"licenca sanitaria|alvara sanitario|alvara de vigilancia|licenca de funcionamento sanitari|"
                  r"autorizacao de funcionamento|\bafe\b", t)
    if m:
        if tem_.get("licenca_sanitaria"):
            add("ok", "Pede licença sanitária: a empresa tem.", trecho(t, m.start(), m.end()))
        else:
            add("alerta", "Pede licença sanitária / autorização de funcionamento que a empresa não tem "
                          "(pode valer só para parte dos itens).", trecho(t, m.start(), m.end()))

    # --- registro no MAPA
    m = re.search(r"(registro|cadastro) (do estabelecimento |da empresa |da licitante )?(junto )?(ao|no) "
                  r"(mapa|ministerio da agricultura)", t)
    if m:
        do_estab = re.search(r"estabelecimento|empresa|licitante", m.group(0))
        if do_estab and not tem_.get("registro_mapa_estabelecimento"):
            add("bloqueio" if re.search(r"medicament|vacina|farmac", t[max(0, m.start() - 400): m.end() + 400])
                else "alerta",
                "Pede registro do ESTABELECIMENTO no MAPA (distribuidor de produto veterinário); a empresa não tem.",
                trecho(t, m.start(), m.end()))
        else:
            add("info", "Os produtos precisam ter registro no MAPA (o fabricante tem: peça o número/rótulo).",
                trecho(t, m.start(), m.end()))

    # --- responsável técnico veterinário
    m = re.search(r"responsavel tecnico[^.]{0,80}(veterinari|crmv)|crmv|medico veterinario responsavel", t)
    if m and re.search(r"exig|devera|apresentar|comprovar", t[max(0, m.start() - 200): m.end() + 150]):
        if tem_.get("responsavel_tecnico_veterinario"):
            add("ok", "Pede responsável técnico veterinário: a empresa tem.", trecho(t, m.start(), m.end()))
        else:
            add("alerta", "Pede responsável técnico veterinário (CRMV) da empresa.", trecho(t, m.start(), m.end()))

    # --- capital social / patrimônio líquido
    cap = float(tem_.get("capital_social") or 0)
    for m in re.finditer(r"(capital social|patrimonio liquido)", t):
        jan = t[m.start(): m.start() + 260]
        p = re.search(r"(\d{1,2}(?:,\d+)?)\s*%", jan)
        if p and re.search(r"minim|nao inferior|igual ou superior", jan[:p.start()] + " "):
            pct = num_br(p.group(1))
            if pct and 0 < pct <= 10 and valor:
                req = valor * pct / 100
                tr = trecho(t, m.start(), m.start() + p.end(), 60, 120)
                if cap and req > cap:
                    add("bloqueio", f"Exige capital/PL mínimo de {fmt_q(pct)}% (≈ {reais(req)}); "
                                    f"a empresa tem {reais(cap)}.", tr)
                else:
                    add("ok" if cap else "conferir",
                        f"Exige capital/PL mínimo de {fmt_q(pct)}% (≈ {reais(req)}).", tr)
                break

    # --- índices contábeis
    ind = perfil.get("indices", {})
    achou = []
    for m in re.finditer(r"\b(liquidez geral|liquidez corrente|solvencia geral|grau de endividamento|"
                         r"ilg|ilc|isg|lg|lc|sg)\b[^0-9]{0,60}?(\d+(?:,\s?\d+)?)", t):
        lim = num_br(m.group(2).replace(" ", ""))
        if lim is None or lim > 10:
            continue
        chave = {"liquidez geral": "LG", "ilg": "LG", "lg": "LG", "liquidez corrente": "LC", "ilc": "LC",
                 "lc": "LC", "solvencia geral": "SG", "isg": "SG", "sg": "SG",
                 "grau de endividamento": "GE"}[m.group(1)]
        achou.append((chave, lim, trecho(t, m.start(), m.end(), 40, 80)))
    if achou:
        falha = [a for a in achou if a[0] in ind and
                 ((a[0] == "GE" and ind["GE"] > a[1]) or (a[0] != "GE" and ind[a[0]] < a[1]))]
        if falha:
            a = falha[0]
            add("alerta", f"Índice {a[0]} exigido ({fmt_q(a[1])}) acima do informado no perfil — confira o balanço.",
                a[2])
        else:
            add("ok", "Índices contábeis exigidos (" + ", ".join(sorted({f"{a[0]} {fmt_q(a[1])}" for a in achou})) +
                ") dentro do balanço informado.", achou[0][2])

    # --- garantia de proposta
    for m in re.finditer(r"garantia (de|da) proposta", t):
        antes, depois = t[max(0, m.start() - 120): m.start()], t[m.end(): m.end() + 200]
        if re.search(r"nao (sera|e|serao) exigid|dispensad", antes + depois[:80]):
            continue
        if re.search(r"(sera|serao) exigid|devera(o)? (apresentar|prestar|recolher)|\d\s*%", depois[:150]):
            add("alerta", "Exige garantia de proposta antes da disputa.", trecho(t, m.start(), m.end()))
            break

    # --- registro de preços (informativo)
    srp = eh_registro_de_precos(t)
    if srp:
        add("info", "Registro de preços: a prefeitura compra aos poucos durante a validade da ata (12 meses), "
                    "sem obrigação de comprar tudo.")

    # --- marca / similar
    m = re.search(r"nao (serao|sera) aceit[ao]s? (produtos? )?similar", t)
    if m:
        add("alerta", "Não aceita similar: só a marca indicada.", trecho(t, m.start(), m.end()))

    return srp, pontos


def pontos_gerais(item, perfil):
    """Pontos que não dependem do texto do edital (itens, distância, valor)."""
    pts = []
    km = item.get("km_estrada") or 0
    valor = float(item.get("valor_pet") or item.get("valor") or 0)
    if "presencial" in (item.get("modalidade") or "").lower() and km > 100:
        pts.append({"nivel": "alerta", "texto": f"Sessão PRESENCIAL a {km} km: precisa ir até lá no dia da disputa.",
                    "trecho": ""})
    if valor and km > 500 and valor < perfil.get("frete_minimo_para_longe", 30000):
        pts.append({"nivel": "alerta", "texto": f"Valor pequeno ({reais(valor)}) para entregar a {km} km: "
                                                "o frete come a margem.", "trecho": ""})
    if valor > perfil.get("valor_grande", 1e12):
        pts.append({"nivel": "alerta", "texto": f"Compra grande ({reais(valor)}): exige estoque e capital de giro.",
                    "trecho": ""})
    r = item.get("itens") or {}
    if r.get("n_itens"):
        share = (r["valor_pet"] / r["valor_total"]) if r.get("valor_total") else (r["n_pet"] / r["n_itens"])
        txt = (f"{r['n_pet']} de {r['n_itens']} itens são dos nossos produtos"
               + (f" ({reais(r['valor_pet'])}, {round(share * 100)}% do valor)" if r.get("valor_total") else "") + ".")
        if r["n_pet"] == 0:
            pts.append({"nivel": "bloqueio", "texto": "Nenhum item da lista do PNCP é produto pet ou de escritório.", "trecho": ""})
        elif share < 0.3:
            pts.append({"nivel": "alerta", "texto": txt + " A maior parte é de outros produtos: só compensa se der para cotar "
                                                          "por item/lote.", "trecho": ""})
        else:
            pts.append({"nivel": "ok", "texto": txt, "trecho": ""})
        if r.get("exclusivos_me"):
            pts.append({"nivel": "ok", "texto": f"{r['exclusivos_me']} item(ns) nosso(s) exclusivo(s) para ME/EPP.",
                        "trecho": ""})
    return pts


def veredito(pontos, leu_texto):
    niveis = [p["nivel"] for p in pontos]
    if "bloqueio" in niveis:
        return "NÃO COMPENSA"
    if not leu_texto:
        return "LER EDITAL"
    if "alerta" in niveis or "conferir" in niveis:
        return "AVALIAR"
    return "COMPENSA"


def analisar_item(item, perfil, baixar_itens=True):
    """Lê os itens (PNCP) e os documentos da licitação e devolve o dicionário 'analise'."""
    if baixar_itens and item.get("controle_pncp") and not item.get("itens"):
        lista = buscar_itens(item["controle_pncp"])
        if lista is not None:
            item["itens"] = resumir_itens(lista, perfil)
            if item["itens"]["valor_pet"]:
                item["valor_pet"] = item["itens"]["valor_pet"]
    docs = item.get("documentos") or []
    textos, lidos = [], []
    # só o que interessa (edital e termo de referência), no máximo 2 documentos; para quando já tem texto bastante
    pular = ["planilha", "mapa de preco", "cotacao", "orcamento", "estudo tecnico", "etp", "publicacao", "extrato",
             "parecer", "portaria", "minuta de contrato", "contrato", "ata ", "recibo", "comprovante",
             "pesquisa de preco", "dfd", "documento de formalizacao"]
    def serve(d):
        t = norm(d.get("titulo", "")) + " "
        return "edital" in t or "termo de referencia" in t or not any(p in t for p in pular)
    escolhidos = [d for d in docs if serve(d)] or docs[:1]
    for d in escolhidos[:2]:
        dados = baixar(d["url"])
        tx = texto_de(dados, d.get("titulo", ""))
        if len(tx.strip()) > 500:
            textos.append(tx)
            lidos.append(d.get("titulo", "documento"))
        if sum(len(x) for x in textos) > 60000:
            break
    t = norm("\n".join(textos))
    leu = len(t) > 2000
    srp, pontos = analisar_texto(t, item, perfil) if leu else (False, [])
    pontos = pontos_gerais(item, perfil) + pontos
    if not leu:
        pontos.append({"nivel": "conferir", "texto": "Não consegui ler o texto do edital (escaneado, RAR ou fora "
                                                     "do PNCP). Ler manualmente.", "trecho": ""})
    ordem = {"bloqueio": 0, "alerta": 1, "conferir": 2, "ok": 3, "info": 4}
    pontos.sort(key=lambda p: ordem.get(p["nivel"], 9))
    return {"veredito": veredito(pontos, leu), "srp_texto": srp, "lidos": lidos, "pontos": pontos[:14]}
