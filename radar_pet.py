#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RADAR DE LICITAÇÕES - compras municipais e estaduais de produtos PET e de ESCRITÓRIO/PAPELARIA

O que faz (todo dia, pelo GitHub Actions):
  1. Consulta o PNCP (Portal Nacional de Contratações Públicas), onde todo órgão
     publica as licitações da Lei 14.133/2021: pregões e dispensas com proposta AINDA ABERTA.
  2. Mantém órgãos MUNICIPAIS e ESTADUAIS (esferas no perfil.json), até 1000 km da origem.
     Também junta a varredura do BLL feita no navegador (bll/varredura.json).
  3. Mantém só compras de produto pet: ração e petiscos, higiene, acessórios/contenção/canil,
     medicamentos e insumos veterinários. Descarta serviço (castração, clínica) e animais de produção.
  4. Calcula a distância por estrada (estimada) até a origem e descarta o que passa do raio.
  5. Lê os itens e o edital de cada uma (analise_edital.py) e diz se compensa.
  6. Dá uma nota de 0 a 100 e grava:
       docs/dados/radar.json   (o site lê)
       docs/dados/melhores.md  (as melhores do dia: vira uma issue no GitHub = aviso por e-mail)
       docs/dados/radar.csv    (abre no Excel)
       docs/dados/vistos.json  (para marcar o que é NOVO)

Rodar no computador (Python 3 + pypdf):
    python radar_pet.py --saida docs/dados
Tudo que é ajustável (raio, estados, valores, palavras) fica no perfil.json.
"""

import argparse
import concurrent.futures as cf
import csv
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

PASTA = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PASTA)
import analise_edital as ae  # noqa: E402

API = "https://pncp.gov.br/api/consulta/v1/contratacoes/proposta"
UA = {"Accept": "application/json", "User-Agent": "radar-licitacoes-pet/1.0"}
MODALIDADES = {4: "Concorrência eletrônica", 5: "Concorrência presencial", 6: "Pregão eletrônico",
               7: "Pregão presencial", 8: "Dispensa"}
ORDEM_VEREDITO = {"COMPENSA": 0, "AVALIAR": 1, "LER EDITAL": 2, "NÃO COMPENSA": 3}
ICONE = {"bloqueio": "❌", "alerta": "⚠️", "conferir": "❓", "ok": "✅", "info": "ℹ️"}
reais = ae.reais


def agora_br():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=-3))).replace(tzinfo=None)


def data_br(iso):
    try:
        return dt.datetime.fromisoformat((iso or "")[:19]).strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return iso or ""


def carregar_municipios():
    with open(os.path.join(PASTA, "municipios.csv"), encoding="utf-8") as f:
        return {r["codigo_ibge"]: r for r in csv.DictReader(f)}


def arrumar_link(u):
    u = (u or "").strip()
    if not u or " " in u:
        return ""
    return u if u.lower().startswith("http") else "https://" + u


# ------------------------------------------------------------------ consulta
def baixar_pagina(uf, modalidade, pagina, data_final, tentativas=6):
    q = urllib.parse.urlencode({"dataFinal": data_final, "codigoModalidadeContratacao": modalidade,
                                "uf": uf, "pagina": pagina, "tamanhoPagina": 50})
    req = urllib.request.Request(f"{API}?{q}", headers=UA)
    for t in range(tentativas):
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                if resp.status == 204:
                    return {"data": [], "totalPaginas": 0}
                corpo = resp.read()
                return json.loads(corpo) if corpo else {"data": [], "totalPaginas": 0}
        except urllib.error.HTTPError as e:
            espera = 30 * (t + 1) if e.code == 429 else 5 * (t + 1)
            print(f"   aviso: {uf}/{modalidade} pág. {pagina}: HTTP {e.code} - esperando {espera}s")
            time.sleep(espera)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as e:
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
                print(f"  {uf} | {MODALIDADES.get(mod, mod):<20} | página {pag}/{max(total, 1)}")
                pag += 1
                time.sleep(0.8)
    return registros


SEARCH = "https://pncp.gov.br/api/search/"


def consulta_compra(controle):
    """Registro completo de uma compra (mesmo formato da lista de propostas abertas)."""
    try:
        cnpj, _, resto = controle.split("-")
        seq, ano = resto.split("/")
    except ValueError:
        return None
    dados = ae.baixar(f"https://pncp.gov.br/api/consulta/v1/orgaos/{cnpj}/compras/{ano}/{int(seq)}", headers=UA)
    try:
        return json.loads(dados) if dados else None
    except ValueError:
        return None


def controle_de(hit):
    c = hit.get("numero_controle_pncp") or hit.get("numeroControlePNCP")
    if c:
        return c
    m = ae.re.search(r"/compras/(\d{14})/(\d{4})/(\d+)", hit.get("item_url") or "")
    if m:
        return f"{m.group(1)}-1-{int(m.group(3)):06d}/{m.group(2)}"
    return None


def sem_limite(cats, perfil):
    """Categorias marcadas como principais e sem limite de distância/estado (ex.: suplementos para cães e gatos)."""
    livres = {c["nome"] for c in perfil["categorias"] if c.get("sem_limite_km")}
    return any(c[1] in livres for c in cats)


def principal(cats, perfil):
    nomes = {c["nome"] for c in perfil["categorias"] if c.get("principal")}
    return any(c[1] in nomes for c in cats)


def texto_do_hit(h):
    for k in ("description", "descricao", "objeto", "objeto_compra", "title", "titulo"):
        v = h.get(k)
        if isinstance(v, str) and len(v) > 20:
            return v
    return ""


def filtrar_hit(h, perfil, cidades):
    """Descarta pelo próprio resultado do buscador (sem abrir a licitação): objeto, registro de preços, estado e distância.
    Suplementos para cães e gatos não têm limite de estado nem de distância."""
    tx = texto_do_hit(h)
    livre = False
    if tx:
        cats, motivo = ae.classificar(tx, perfil)
        if motivo:
            return motivo
        o = ae.norm_palavras(tx)
        if perfil.get("excluir_registro_de_precos") and (h.get("srp") is True or
                                                         ae.tem(o, ["registro de preco", "registro de precos"])):
            return "registro de preços"
        livre = sem_limite(cats, perfil)
    esf = (h.get("esfera_id") or h.get("esferaId") or "").upper()
    if esf and esf not in perfil["esferas"]:
        return "esfera fora"
    if livre:
        return None
    uf = (h.get("uf") or "").upper()
    if uf and uf not in set(perfil["ufs"]):
        return "fora dos estados"
    mun = h.get("municipio_nome") or h.get("municipioNome") or h.get("municipio") or ""
    if isinstance(mun, str) and mun and uf:
        m = cidades.get(ae.norm(mun).replace("'", "").upper() + "-" + uf)
        if m and float(m["km_linha_reta"]) * perfil["fator_estrada"] > perfil["raio_km"]:
            return "fora do raio"
    return None


def buscar_por_palavras(perfil):
    """Usa o buscador do PNCP (o mesmo do site pncp.gov.br) só com as palavras dos nossos produtos (pet e escritório): bem mais rápido
    que ler todas as licitações abertas. Já descarta pelo próprio resultado o que está fora do raio, é de outro
    produto ou é registro de preços, e só abre o resto (várias ao mesmo tempo). Devolve None se o buscador não responder."""
    cidades = indice_cidades()
    controles, falhas, respostas, previa = {}, 0, 0, {}
    mostrou = False
    for termo in perfil.get("palavras_busca", []):
        pag = 1
        while pag <= 30:
            q = urllib.parse.urlencode({"q": termo, "tipos_documento": "edital", "ordenacao": "-data",
                                        "pagina": pag, "tam_pagina": 100, "status": "recebendo_proposta"})
            dados = ae.baixar(f"{SEARCH}?{q}", headers=UA)
            try:
                resp = json.loads(dados) if dados else None
            except ValueError:
                resp = None
            if not isinstance(resp, dict):
                falhas += 1
                break
            respostas += 1
            itens = resp.get("items") or []
            if itens and not mostrou:
                print("   campos do buscador:", ", ".join(sorted(itens[0].keys())))
                mostrou = True
            for h in itens:
                c = controle_de(h)
                if not c or c in controles or c in previa:
                    continue
                motivo = filtrar_hit(h, perfil, cidades)
                if motivo:
                    previa[c] = motivo
                else:
                    controles[c] = h
            print(f"  busca '{termo}' pág. {pag}: {len(itens)} resultados (total {resp.get('total', '?')})")
            if len(itens) < 100:
                break
            pag += 1
            time.sleep(0.4)
    if not respostas:
        print("   o buscador do PNCP não respondeu")
        return None
    cont = {}
    for m in previa.values():
        cont[m] = cont.get(m, 0) + 1
    print(f"Buscador: {len(controles) + len(previa)} licitações achadas; {len(previa)} descartadas já no buscador "
          f"({', '.join(f'{k}: {v}' for k, v in sorted(cont.items(), key=lambda x: -x[1]))}).")
    print(f"Abrindo {len(controles)} licitações (4 ao mesmo tempo)...")
    registros, falhou = [], []
    with cf.ThreadPoolExecutor(max_workers=4) as ex:
        for n, (c, reg) in enumerate(zip(controles, ex.map(consulta_compra, controles)), 1):
            if reg:
                reg.setdefault("numeroControlePNCP", c)
                registros.append(reg)
            else:
                falhou.append(c)
            if n % 50 == 0:
                print(f"  {n}/{len(controles)}")
    # o PNCP às vezes recusa quando vê muitas consultas juntas: tenta de novo, uma por vez e com calma
    if falhou:
        print(f"  {len(falhou)} não abriram; tentando de novo uma por vez...")
        for c in falhou:
            time.sleep(1.5)
            reg = consulta_compra(c)
            if reg:
                reg.setdefault("numeroControlePNCP", c)
                registros.append(reg)
        print(f"  abertas: {len(registros)} de {len(controles)}")
    # só as que ainda recebem proposta
    agora = agora_br().isoformat()
    return [r for r in registros if (r.get("dataEncerramentoProposta") or "9999") >= agora]


PLATAFORMAS = [("gov.br/compras", "Compras.gov.br"), ("cnetmobile", "Compras.gov.br"), ("serpro.gov.br", "Compras.gov.br"),
               ("compras.gov", "Compras.gov.br"), ("comprasnet", "Compras.gov.br"), ("bll", "BLL Compras"),
               ("lanceeletronico", "BLL Compras"), ("licitanet", "Licitanet"),
               ("portaldecompraspublicas", "Portal de Compras Públicas"), ("bnc.org", "BNC"),
               ("bnccompras", "BNC"), ("licitacoes-e", "Licitações-e (BB)"), ("bbmnet", "BBMNet"),
               ("licitardigital", "Licitar Digital"), ("bolsadelicitacoes", "BLC"), ("ammlicita", "AMM Licita"),
               ("compraspublicas", "Compras Públicas"), ("bec.sp", "BEC/SP"), ("bec.fazenda", "BEC/SP"),
               ("compras.mg", "Compras MG"), ("portaldecompras.mg", "Compras MG"), ("comprasparana", "Compras Paraná"),
               ("siga.rj", "SIGA/RJ"), ("comprasnet.go", "ComprasNet GO"), ("e-lic.sc", "e-LIC/SC"),
               ("procergs", "Pregão RS"), ("compras.sp.gov.br", "Compras SP/BEC"), ("caufesp", "Compras SP/BEC"),
               ("compras.ms.gov.br", "Compras MS"), ("compras.es.gov.br", "Compras ES"), ("siga.es", "Compras ES"),
               ("seplag.mt.gov.br", "Compras MT"), ("aquisicoes.mt", "Compras MT"), ("compras.df.gov.br", "Compras DF"),
               ("compras.rj.gov.br", "SIGA/RJ"), ("portaldecompras.sc", "Compras SC"), ("compras.sc.gov.br", "Compras SC"),
               ("comprasnet.go.gov.br", "ComprasNet GO"), ("compras.pr.gov.br", "Compras Paraná"), ("licita", "Outra (Licita…)"), ("pncp.gov.br", "PNCP")]


def plataforma_de(link):
    l = (link or "").lower()
    if not l:
        return "não informada"
    for chave, nome in PLATAFORMAS:
        if chave in l:
            return nome
    dom = ae.re.sub(r"^https?://(www\.)?", "", l).split("/")[0]
    return dom or "não informada"


def buscar_arquivos(controle):
    """Documentos publicados no PNCP (edital, termo de referência, anexos)."""
    try:
        cnpj, _, resto = controle.split("-")
        seq, ano = resto.split("/")
    except ValueError:
        return None
    dados = ae.baixar(f"https://pncp.gov.br/api/pncp/v1/orgaos/{cnpj}/compras/{ano}/{int(seq)}/arquivos",
                      headers=UA)
    if dados is None:
        return None
    try:
        lista = json.loads(dados or b"[]")
    except ValueError:
        return None
    docs = [{"titulo": a.get("titulo") or a.get("tipoDocumentoNome") or "documento",
             "tipo": a.get("tipoDocumentoNome") or "", "url": a.get("url") or a.get("uri")}
            for a in lista or [] if a.get("statusAtivo") is not False]

    def peso(d):
        t = ae.norm(d["titulo"])
        return 0 if "edital" in t else 1 if "termo de referencia" in t else 2 if "aviso" in t else 3
    docs.sort(key=peso)
    return docs


# ------------------------------------------------------------------- filtro e nota
ESFERAS = {"M": "Municipal", "E": "Estadual", "F": "Federal", "D": "Distrital"}


def esfera_de(reg, perfil):
    org = reg.get("orgaoEntidade") or {}
    esfera = (org.get("esferaId") or "").upper()
    if esfera:
        return esfera
    nome = ae.norm_palavras(f'{org.get("razaoSocial", "")} {(reg.get("unidadeOrgao") or {}).get("nomeUnidade", "")}')
    if ae.tem(nome, perfil.get("palavras_orgao_estadual", [])):
        return "E"
    if ae.tem(nome, perfil["palavras_orgao_municipal"]):
        return "M"
    return ""


def pontos_distancia(km, perfil):
    return 20 if km <= perfil.get("km_entrega_ideal", 150) else 13 if km <= 400 else 7 if km <= 700 else 3


def nota_de(forca, km, valor, me, dispensa, dias, perfil):
    alertas = []
    nota = 40 if forca == "A" else 25
    nota += pontos_distancia(km, perfil)
    if valor <= 0:
        nota += 6
        alertas.append("valor sigiloso/não informado")
    elif valor < perfil["valor_min"]:
        nota += 3
        alertas.append("valor baixo")
    elif valor <= perfil["valor_ideal_max"]:
        nota += 15
    elif valor <= perfil["valor_grande"]:
        nota += 8
    else:
        alertas.append("compra grande (estoque/capital de giro)")
    if me:
        nota += 10
    if dispensa:
        nota += 5
        alertas.append("dispensa: prazo curto, proposta direta")
    if dias is not None and dias >= 3:
        nota += 5
    if dias is not None and dias < 3:
        alertas.append("ENCERRA EM MENOS DE 3 DIAS")
    return min(nota, 100), alertas


def prioridade(n):
    return "ALTA" if n >= 70 else "MÉDIA" if n >= 50 else "BAIXA"


def analisar(reg, perfil, municipios):
    uo = reg.get("unidadeOrgao") or {}
    objeto = " ".join((reg.get("objetoCompra") or "").split())
    texto = f'{objeto} {reg.get("informacaoComplementar") or ""}'
    cats, motivo = ae.classificar(texto, perfil)
    if motivo:
        return None, motivo
    livre = sem_limite(cats, perfil)  # suplementos: qualquer estado, qualquer distância
    m = municipios.get(str(uo.get("codigoIbge") or ""))
    if not m and livre:
        m = {"municipio": uo.get("municipioNome") or "?", "uf": uo.get("ufSigla") or "?", "km_linha_reta": "0", "_sem_km": True}
    if not m or (m["uf"] not in perfil["ufs"] and not livre):
        return None, "fora do raio"
    km = float(m["km_linha_reta"]) * perfil["fator_estrada"]
    if km > perfil["raio_km"] and not livre:
        return None, "fora do raio"
    esfera = esfera_de(reg, perfil)
    if esfera not in perfil["esferas"]:
        return None, "esfera fora (sem órgão)"
    o = ae.norm_palavras(objeto)
    if ae.tem(o, perfil["excluir_se_for_servico"]) and not ae.tem(
            o, ["aquisicao", "aquisicoes", "fornecimento", "compra", "racao", "racoes"]):
        return None, "serviço (não é compra)"
    if not ae.tem(ae.norm_palavras(texto), perfil["precisa_ser_compra"]):
        return None, "serviço (não é compra)"
    srp = bool(reg.get("srp")) or bool(ae.tem(o, ["registro de preco", "registro de precos"]))
    if srp and perfil.get("excluir_registro_de_precos"):
        return None, "registro de preços"

    forca = "A" if any(f == "A" for f, *_ in cats) else "B"
    valor = float(reg.get("valorTotalEstimado") or 0)
    enc = reg.get("dataEncerramentoProposta") or ""
    try:
        dias = (dt.datetime.fromisoformat(enc[:19]) - agora_br()).total_seconds() / 86400
    except ValueError:
        dias = None
    me = 0 < valor <= perfil["limite_exclusivo_me"]
    nota, alertas = nota_de(forca, km, valor, me, reg.get("modalidadeId") == 8, dias, perfil)
    eh_principal = principal(cats, perfil)
    if eh_principal:
        nota += 15
    if me:
        alertas.append("provável exclusiva ME/EPP (até R$ 80 mil)")
    cnpj = (reg.get("orgaoEntidade") or {}).get("cnpj", "")
    link_sis = arrumar_link(reg.get("linkSistemaOrigem") or reg.get("linkProcessoEletronico"))
    return {
        "nota": nota, "prioridade": prioridade(nota), "esfera": ESFERAS.get(esfera, esfera),
        "plataforma": plataforma_de(link_sis),
        "municipio": f'{m["municipio"]}/{m["uf"]}', "km_estrada": round(km),
        "orgao": (reg.get("orgaoEntidade") or {}).get("razaoSocial", ""),
        "unidade": uo.get("nomeUnidade") or "",
        "modalidade": reg.get("modalidadeNome") or MODALIDADES.get(reg.get("modalidadeId"), ""),
        "numero": f'{reg.get("numeroCompra", "")}/{reg.get("anoCompra", "")}',
        "objeto": objeto, "valor": valor, "srp": srp, "forca": forca, "principal": eh_principal,
        "categorias": "; ".join(sorted({c[1] for c in cats})),
        "segmento": " + ".join(sorted({c[3] for c in cats}, key=lambda x: x != "Pet")),
        "palavras": sorted({p for c in cats for p in c[2]})[:8],
        "abertura_iso": reg.get("dataAberturaProposta") or "", "encerramento_iso": enc,
        "alertas": "; ".join(alertas),
        "link_pncp": f'https://pncp.gov.br/app/editais/{cnpj}/{reg.get("anoCompra")}/{reg.get("sequencialCompra")}',
        "link_sistema": link_sis,
        "controle_pncp": reg.get("numeroControlePNCP", ""),
    }, "ok"


def renotar(a, perfil):
    """Recalcula a nota depois de ler os itens: usa o valor que é pet e o benefício ME/EPP real."""
    r = a.get("itens") or {}
    valor = float(a.get("valor_pet") or a.get("valor") or 0)
    me = bool(r.get("exclusivos_me")) or (0 < valor <= perfil["limite_exclusivo_me"])
    try:
        dias = (dt.datetime.fromisoformat(a["encerramento_iso"][:19]) - agora_br()).total_seconds() / 86400
    except (ValueError, KeyError):
        dias = None
    nota, alertas = nota_de(a.get("forca", "A"), a["km_estrada"], valor, me,
                            "dispensa" in (a.get("modalidade") or "").lower(), dias, perfil)
    if a.get("principal"):
        nota += 15
    if r.get("exclusivos_me"):
        alertas.append("itens exclusivos ME/EPP")
    elif me:
        alertas.append("provável exclusiva ME/EPP (até R$ 80 mil)")
    if r.get("valor_total") and r.get("valor_pet") and r["valor_pet"] / r["valor_total"] < 0.3:
        nota -= 10
        alertas.append("maior parte dos itens é de outros produtos")
    a["nota"] = max(0, min(nota, 100))
    a["prioridade"] = prioridade(a["nota"])
    a["alertas"] = "; ".join(alertas)


# ------------------------------------------------------------------- editais
def carregar_anterior(saida):
    p = os.path.join(saida, "radar.json")
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                return {it["controle_pncp"]: it for it in json.load(f).get("itens", [])}
        except (ValueError, OSError, KeyError):
            pass
    return {}


def ler_um_edital(a, perfil, anterior, forcar):
    ant = anterior.get(a["controle_pncp"]) or {}
    if a.get("fonte") == "BLL":
        a.setdefault("documentos", [])
    elif ant.get("documentos"):
        a["documentos"] = ant["documentos"]
    else:
        a["documentos"] = (buscar_arquivos(a["controle_pncp"]) or [])[:8]
    a["edital"] = a["documentos"][0]["url"] if a["documentos"] else ""
    if not forcar and ant.get("analise") and len(ant.get("documentos") or []) == len(a["documentos"]):
        a["analise"], a["itens"], a["valor_pet"] = ant["analise"], ant.get("itens"), ant.get("valor_pet")
        return False
    try:
        a["analise"] = ae.analisar_item(a, perfil)
    except Exception as e:  # um edital ruim não derruba a rodada
        print(f"   aviso: análise de {a['controle_pncp']} falhou: {e}")
        a["analise"] = {"veredito": "LER EDITAL", "lidos": [], "pontos": [
            {"nivel": "conferir", "texto": "A análise automática falhou; ler o edital.", "trecho": ""}]}
    return True


def ler_editais(achados, perfil, anterior, forcar=False, paralelo=4):
    """Lê itens e editais de várias licitações ao mesmo tempo; o que já foi analisado antes é reaproveitado."""
    print(f"Lendo itens e editais de {len(achados)} licitações ({paralelo} ao mesmo tempo)...")
    with cf.ThreadPoolExecutor(max_workers=paralelo) as ex:
        futuros = {ex.submit(ler_um_edital, a, perfil, anterior, forcar): a for a in achados}
        for n, fu in enumerate(cf.as_completed(futuros), 1):
            a = futuros[fu]
            if fu.result():
                print(f"  {n}/{len(achados)} {a['municipio']:<28} {a['analise']['veredito']}")
    for a in achados:
        renotar(a, perfil)


def tirar_registro_de_precos(achados, perfil, contagem):
    """Tira as licitações de registro de preços (pelo PNCP, pelo objeto ou pelo texto do edital):
    só queremos compra direta."""
    if not perfil.get("excluir_registro_de_precos"):
        return achados
    fica = []
    for a in achados:
        if a.get("srp") or (a.get("analise") or {}).get("srp_texto"):
            contagem["registro de preços"] = contagem.get("registro de preços", 0) + 1
        else:
            fica.append(a)
    return fica


def ordenar(achados):
    achados.sort(key=lambda a: (ORDEM_VEREDITO.get((a.get("analise") or {}).get("veredito"), 2),
                                -a["nota"], a.get("encerramento_iso") or ""))


def melhores(achados, n=8):
    """As melhores para participar, até n de cada segmento (Pet e Escritório):
    compensa/avaliar, com pelo menos 2 dias para preparar."""
    lim = (agora_br() + dt.timedelta(days=2)).isoformat()
    ok = [a for a in achados if (a.get("analise") or {}).get("veredito") in ("COMPENSA", "AVALIAR")
          and (a.get("encerramento_iso") or "") >= lim]
    ok.sort(key=lambda a: (-a["nota"] + (0 if a["analise"]["veredito"] == "COMPENSA" else 8),
                           a.get("encerramento_iso") or ""))
    escolha = [a for a in ok if a.get("principal")]  # suplementos para cães e gatos: todos, em primeiro
    for seg in ("Pet", "Escritório"):
        escolha += [a for a in ok if seg in (a.get("segmento") or "Pet") and a not in escolha][:n]
    escolha.sort(key=lambda a: (not a.get("principal"), ok.index(a)))
    return escolha


# ------------------------------------------------------------------- saídas
def gravar(achados, perfil, saida, novos, contagem, total_bruto):
    os.makedirs(saida, exist_ok=True)
    hoje = agora_br().strftime("%d/%m/%Y %H:%M")
    for a in achados:
        a["novo"] = a["controle_pncp"] in novos
    top = melhores(achados)
    plataformas = {}
    for a in achados:
        plataformas[a.get("plataforma") or "não informada"] = plataformas.get(a.get("plataforma") or "não informada", 0) + 1
    plataformas = dict(sorted(plataformas.items(), key=lambda x: -x[1]))
    top_ids = [a["controle_pncp"] for a in top]

    with open(os.path.join(saida, "radar.csv"), "w", newline="", encoding="utf-8-sig") as f:
        campos = ["novo", "veredito", "prioridade", "nota", "municipio", "km_estrada", "orgao", "modalidade",
                  "numero", "objeto", "valor", "valor_pet", "encerramento", "motivos", "edital", "link_sistema",
                  "link_pncp"]
        w = csv.DictWriter(f, fieldnames=campos, delimiter=";", extrasaction="ignore")
        w.writeheader()
        for a in achados:
            an = a.get("analise") or {}
            w.writerow({**a, "novo": "NOVO" if a["novo"] else "", "veredito": an.get("veredito", ""),
                        "encerramento": data_br(a.get("encerramento_iso")),
                        "motivos": " | ".join(p["texto"] for p in an.get("pontos", [])
                                              if p["nivel"] in ("bloqueio", "alerta", "conferir")),
                        "valor": f'{a["valor"]:.2f}'.replace(".", ","),
                        "valor_pet": f'{float(a.get("valor_pet") or 0):.2f}'.replace(".", ",")})

    # ---- melhores do dia (vira issue no GitHub)
    L = [f"Busca de **{hoje}** · PNCP · compras **municipais e estaduais** de produtos **pet e de escritório** em {', '.join(perfil['ufs'])} "
         f"a até **{perfil['raio_km']} km de {perfil['origem']['municipio']}**.", "",
         f"{total_bruto} licitações abertas lidas → **{len(achados)} de produtos nossos** "
         f"({sum(1 for a in achados if a['novo'])} novas).", ""]
    if top:
        L += [f"## 🏆 As {len(top)} melhores para participar", ""]
        for i, a in enumerate(top, 1):
            an = a["analise"]
            v = "✅ Compensa" if an["veredito"] == "COMPENSA" else "⚠️ Avaliar"
            L.append(f"### {i}. {'⭐ SUPLEMENTO · ' if a.get('principal') else ''}{a['municipio']} · {a.get('segmento', '')} · nota {a['nota']} · {v}{' · 🆕' if a['novo'] else ''}")
            L.append(f"**{a['objeto'][:220]}**")
            L.append(f"- {a['orgao']} ({a.get('esfera', '')}) · {a['modalidade']} {a['numero']} · plataforma: "
                     f"**{a.get('plataforma', '?')}**{' · registro de preços' if a.get('srp') else ''}")
            vp = a.get("valor_pet")
            L.append(f"- Valor estimado: {reais(a['valor'])}" + (f" (pet: {reais(vp)})" if vp and vp != a['valor'] else "")
                     + f" · {a['km_estrada']} km · encerra **{data_br(a['encerramento_iso'])}**")
            itens = (a.get("itens") or {}).get("itens_pet") or []
            if itens:
                L.append("- Itens: " + "; ".join(f"{x['desc'][:60]} ({ae.fmt_q(x['qtd'])} {x['un']})" for x in itens[:4]))
            mot = [ICONE[p["nivel"]] + " " + p["texto"] for p in an.get("pontos", [])
                   if p["nivel"] in ("bloqueio", "alerta", "conferir")][:3]
            if mot:
                L.append("- " + " · ".join(mot))
            links = [f"[PNCP]({a['link_pncp']})"]
            if a.get("edital"):
                links.append(f"[edital]({a['edital']})")
            if a.get("link_sistema"):
                links.append(f"[plataforma da disputa]({a['link_sistema']})")
            L += ["- " + " · ".join(links), ""]
    else:
        L += ["Nenhuma licitação pet aberta que compense hoje (com pelo menos 2 dias de prazo).", ""]
    if plataformas:
        L += ["## Onde as disputas acontecem", "", " · ".join(f"{k}: {v}" for k, v in plataformas.items()), ""]
    L.append("_Triagem automática: confira sempre o edital antes de participar._")
    with open(os.path.join(saida, "melhores.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")

    campos_site = ("nota", "prioridade", "municipio", "km_estrada", "orgao", "unidade", "modalidade", "numero",
                   "objeto", "valor", "valor_pet", "srp", "categorias", "palavras", "encerramento_iso", "alertas",
                   "link_pncp", "link_sistema", "edital", "documentos", "controle_pncp", "analise", "itens", "novo",
                   "esfera", "plataforma", "fonte", "segmento", "principal")
    site = {"atualizado": hoje, "raio_km": perfil["raio_km"], "ufs": perfil["ufs"],
            "origem": perfil["origem"]["municipio"], "analisadas": total_bruto, "contagem": contagem,
            "melhores": top_ids, "plataformas": plataformas, "itens": [{k: a.get(k) for k in campos_site} for a in achados]}
    with open(os.path.join(saida, "radar.json"), "w", encoding="utf-8") as f:
        json.dump(site, f, ensure_ascii=False)


# ------------------------------------------------------------------- BLL
BLL_BLOB = "https://lanceeletronico.blob.core.windows.net/processfiles/"
BLL_VIEW = "https://bllcompras.com/Process/ProcessView?param1="


def chave_dup(municipio, numero):
    """Mesma licitação vinda do PNCP e do BLL (município + número sem o ano)."""
    m = ae.re.split(r"[/-]", ae.norm(municipio))[0].strip()
    n = [int(x) for x in ae.re.findall(r"\d+", numero or "") if not 2020 <= int(x) <= 2035]
    return f"{m}|{n[0] if n else ''}"


def mesmo_objeto(a, b):
    comuns = {"aquisicao", "contratacao", "empresa", "fornecimento", "para", "municipio", "secretaria",
              "municipal", "futura", "eventual", "registro", "precos", "conforme"}
    pal = lambda t: set(ae.re.findall(r"[a-z]{4,}", ae.norm(t))) - comuns
    x, y = pal(a), pal(b)
    return bool(x and y) and len(x & y) / min(len(x), len(y)) >= 0.6


def expandir_bll(it):
    """Formato compacto da varredura (chaves curtas) -> formato longo."""
    if "obj" in it:
        return it
    return {"promotor": it.get("p", ""), "numero": it.get("n", ""), "modalidade": it.get("m", ""),
            "cidade": it.get("c", ""), "km": it.get("km", 0), "obj": it.get("o", ""), "valor": it.get("v", ""),
            "me": it.get("me", ""), "fim": it.get("f", ""), "tipo": it.get("t", ""),
            "link": BLL_VIEW + it.get("l", "") if it.get("l") else "",
            "arquivos": [{"titulo": x.split("~")[0], "url": BLL_BLOB + x.split("~")[1]}
                         for x in it.get("a", []) if "~" in x]}


def indice_cidades():
    idx = {}
    with open(os.path.join(PASTA, "municipios.csv"), encoding="utf-8") as f:
        for r in csv.DictReader(f):
            idx[ae.norm(r["municipio"]).replace("'", "").upper() + "-" + r["uf"]] = r
    return idx


def converter_bll(item, perfil, cidades):
    """Processo coletado no BLL (varredura no navegador) -> formato do radar."""
    objeto = " ".join((item.get("obj") or "").split())
    if not objeto:
        return None, "sem objeto"
    cats, motivo = ae.classificar(objeto, perfil)
    if motivo:
        return None, motivo
    o = ae.norm_palavras(objeto)
    if ae.tem(o, perfil["excluir_se_for_servico"]) and not ae.tem(o, ["aquisicao", "fornecimento", "compra", "racao"]):
        return None, "serviço (não é compra)"
    cid = ae.norm(item.get("cidade", "")).replace("'", "").upper().replace("/", "-").replace(" - ", "-")
    m = cidades.get(cid)
    km = float(m["km_linha_reta"]) * perfil["fator_estrada"] if m else float(item.get("km") or 0)
    if not m and not item.get("km"):
        return None, "cidade não reconhecida"
    if km > perfil["raio_km"]:
        return None, "fora do raio"
    nome = f'{m["municipio"]}/{m["uf"]}' if m else item.get("cidade", "")
    try:
        valor = float(ae.re.sub(r"[^\d,]", "", item.get("valor") or "0").replace(",", ".") or 0)
    except ValueError:
        valor = 0.0
    srp = "registro de preco" in ae.norm(item.get("tipo", "") + " " + objeto)
    if srp and perfil.get("excluir_registro_de_precos"):
        return None, "registro de preços"
    forca = "A" if any(f == "A" for f, *_ in cats) else "B"
    fim = item.get("fim") or ""
    try:
        enc = dt.datetime.strptime(fim.strip()[:16], "%d/%m/%Y %H:%M").isoformat()
    except ValueError:
        enc = ""
    me = (item.get("me") or "").upper().startswith("SIM") or 0 < valor <= perfil["limite_exclusivo_me"]
    dias = (dt.datetime.fromisoformat(enc) - agora_br()).total_seconds() / 86400 if enc else None
    nota, alertas = nota_de(forca, km, valor, me, "dispensa" in ae.norm(item.get("modalidade", "")), dias, perfil)
    promotor = item.get("promotor", "")
    esfera = "Estadual" if ae.tem(ae.norm_palavras(promotor), perfil.get("palavras_orgao_estadual", [])) else "Municipal"
    docs = [{"titulo": d.get("titulo", "arquivo"), "tipo": "", "url": d["url"]} for d in item.get("arquivos") or []]
    docs.sort(key=lambda d: 0 if "edital" in ae.norm(d["titulo"]) else 1)
    mod = (item.get("modalidade") or "").title()
    return {
        "nota": nota, "prioridade": prioridade(nota), "esfera": esfera, "plataforma": "BLL Compras",
        "municipio": nome, "km_estrada": round(km), "orgao": promotor, "unidade": "",
        "modalidade": mod + " (BLL)", "numero": item.get("numero", ""), "objeto": objeto, "valor": valor,
        "srp": srp, "forca": forca, "categorias": "; ".join(sorted({c[1] for c in cats})),
        "segmento": " + ".join(sorted({c[3] for c in cats}, key=lambda x: x != "Pet")),
        "palavras": sorted({p for c in cats for p in c[2]})[:8], "encerramento_iso": enc,
        "alertas": "; ".join(alertas), "link_pncp": "", "link_sistema": item.get("link", ""),
        "documentos": docs[:8], "edital": docs[0]["url"] if docs else "", "fonte": "BLL",
        "controle_pncp": "BLL|" + chave_dup(nome, item.get("numero", "")) + "|" + ae.norm(mod),
    }, "ok"


def juntar_bll(achados, caminho, perfil, contagem):
    """Acrescenta os processos da varredura do BLL que ainda não vieram pelo PNCP."""
    if not caminho or not os.path.exists(caminho):
        return achados
    with open(caminho, encoding="utf-8") as f:
        brutos = json.load(f)
    if isinstance(brutos, dict):
        brutos = brutos.get("itens", [])
    cidades = indice_cidades()
    ja = {chave_dup(a["municipio"], a["numero"]) for a in achados} | {a["controle_pncp"] for a in achados}
    agora, novos = agora_br().isoformat(), 0
    for it in map(expandir_bll, brutos):
        res, motivo = converter_bll(it, perfil, cidades)
        contagem["BLL " + motivo] = contagem.get("BLL " + motivo, 0) + 1
        if not res or (res["encerramento_iso"] and res["encerramento_iso"] < agora):
            continue
        if res["controle_pncp"] in ja or chave_dup(res["municipio"], res["numero"]) in ja:
            continue
        mun = ae.norm(res["municipio"]).split("/")[0]
        if any(a.get("fonte") != "BLL" and ae.norm(a["municipio"]).split("/")[0] == mun
               and mesmo_objeto(a["objeto"], res["objeto"]) for a in achados):
            contagem["BLL já no PNCP"] = contagem.get("BLL já no PNCP", 0) + 1
            continue
        ja.add(res["controle_pncp"])
        achados.append(res)
        novos += 1
    print(f"BLL: {len(brutos)} processos lidos, {novos} novos que não estavam no PNCP.")
    return achados


def manter_bll_anteriores(achados, anterior):
    """Na busca diária (PNCP), mantém os achados do BLL ainda abertos da última varredura."""
    agora = agora_br().isoformat()
    ja = {chave_dup(a["municipio"], a["numero"]) for a in achados}
    for a in anterior.values():
        if a.get("fonte") == "BLL" and (a.get("encerramento_iso") or "9999") > agora and \
                chave_dup(a["municipio"], a["numero"]) not in ja:
            achados.append(a)
    return achados


# ------------------------------------------------------------------- principal
def main():
    ap = argparse.ArgumentParser(description="Radar de licitações pet e escritório")
    ap.add_argument("--saida", default=os.path.join(PASTA, "docs", "dados"))
    ap.add_argument("--entrada", help="(teste) JSON com registros do PNCP já baixados")
    ap.add_argument("--sem-editais", action="store_true", help="(teste) não baixa itens nem editais")
    ap.add_argument("--reanalisar", action="store_true",
                    help="refaz só a análise das licitações da última busca (não consulta a lista do PNCP)")
    ap.add_argument("--so-novos", action="store_true", help="com --reanalisar: só analisa o que entrou agora")
    ap.add_argument("--bll", help="JSON da varredura do BLL (feita no navegador) para juntar à lista")
    ap.add_argument("--varredura", action="store_true", help="força a varredura completa em vez do buscador")
    args = ap.parse_args()

    with open(os.path.join(PASTA, "perfil.json"), encoding="utf-8") as f:
        perfil = json.load(f)
    municipios = carregar_municipios()
    anterior = carregar_anterior(args.saida)
    print("Radar de licitações pet e escritório - compras municipais e estaduais")

    if args.reanalisar:
        with open(os.path.join(args.saida, "radar.json"), encoding="utf-8") as f:
            dados = json.load(f)
        agora = agora_br().isoformat()
        achados = [a for a in dados["itens"] if (a.get("encerramento_iso") or "9999") >= agora]
        contagem = dict(dados.get("contagem") or {})
        if not args.so_novos:
            for a in achados:
                a.pop("itens", None)
        achados = juntar_bll(achados, args.bll, perfil, contagem)
        achados = tirar_registro_de_precos(achados, perfil, contagem)
        ler_editais(achados, perfil, {} if not args.so_novos else anterior, forcar=not args.so_novos)
        achados = tirar_registro_de_precos(achados, perfil, contagem)
        ordenar(achados)
        gravar(achados, perfil, args.saida, {a["controle_pncp"] for a in achados if a.get("novo") or
                                             a["controle_pncp"] not in anterior},
               contagem, dados.get("analisadas", 0))
        print(f"Reanálise concluída: {len(achados)} licitações.")
        return

    if args.entrada:
        with open(args.entrada, encoding="utf-8") as f:
            brutos = json.load(f)
    else:
        brutos = None
        if perfil.get("busca", "palavras") == "palavras" and not args.varredura:
            print("Consultando o buscador do PNCP pelas palavras pet e de escritório...")
            brutos = buscar_por_palavras(perfil)
        if brutos is None:
            print("Varredura completa do PNCP (lenta)...")
            brutos = buscar_pncp(perfil)

    vistos_arq = os.path.join(args.saida, "vistos.json")
    vistos = set()
    if os.path.exists(vistos_arq):
        with open(vistos_arq, encoding="utf-8") as f:
            vistos = set(json.load(f))

    unicos = {r.get("numeroControlePNCP") or id(r): r for r in brutos}
    achados, contagem = [], {}
    for r in unicos.values():
        res, motivo = analisar(r, perfil, municipios)
        contagem[motivo] = contagem.get(motivo, 0) + 1
        if res:
            achados.append(res)
    achados = manter_bll_anteriores(achados, anterior)
    achados = juntar_bll(achados, args.bll, perfil, contagem)
    novos = {a["controle_pncp"] for a in achados} - vistos

    if args.sem_editais:
        for a in achados:
            a.setdefault("documentos", [])
            a.setdefault("edital", "")
    else:
        ler_editais(achados, perfil, anterior)
        achados = tirar_registro_de_precos(achados, perfil, contagem)
    ordenar(achados)
    gravar(achados, perfil, args.saida, novos, contagem, len(unicos))
    os.makedirs(args.saida, exist_ok=True)
    with open(vistos_arq, "w", encoding="utf-8") as f:
        json.dump(sorted(vistos | {a["controle_pncp"] for a in achados}), f)

    print(f"\n{len(unicos)} licitações abertas lidas -> {len(achados)} de produtos pet/escritório ({len(novos)} novas).")
    print("Descartes:", ", ".join(f"{k}: {v}" for k, v in sorted(contagem.items(), key=lambda x: -x[1])))
    for a in achados[:10]:
        v = (a.get("analise") or {}).get("veredito", "-")
        print(f'  [{a["nota"]:>3}] {v:<13} {a["municipio"]:<28} {reais(a["valor"]):>16}  {a["objeto"][:60]}')


if __name__ == "__main__":
    sys.exit(main())
