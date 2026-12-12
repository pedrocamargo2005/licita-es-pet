#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RADAR DE LICITAÇÕES PET - compras municipais de produtos para pets

O que faz (todo dia, pelo GitHub Actions):
  1. Consulta o PNCP (Portal Nacional de Contratações Públicas), onde todo órgão
     publica as licitações da Lei 14.133/2021: pregões e dispensas com proposta AINDA ABERTA.
  2. Mantém só órgãos MUNICIPAIS (prefeituras, fundos, autarquias, consórcios).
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
def e_municipal(reg, perfil):
    org = reg.get("orgaoEntidade") or {}
    esfera = (org.get("esferaId") or "").upper()
    if esfera:
        return esfera in perfil["esferas"]
    nome = ae.norm_palavras(f'{org.get("razaoSocial", "")} {(reg.get("unidadeOrgao") or {}).get("nomeUnidade", "")}')
    return bool(ae.tem(nome, perfil["palavras_orgao_municipal"]))


def nota_de(forca, km, valor, me, dispensa, dias, perfil):
    alertas = []
    nota = 40 if forca == "A" else 25
    nota += 20 if km <= perfil.get("km_entrega_ideal", 150) else 13 if km <= 300 else 6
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
    m = municipios.get(str(uo.get("codigoIbge") or ""))
    if not m or m["uf"] not in perfil["ufs"]:
        return None, "fora do raio"
    km = float(m["km_linha_reta"]) * perfil["fator_estrada"]
    if km > perfil["raio_km"]:
        return None, "fora do raio"
    if not e_municipal(reg, perfil):
        return None, "não é municipal"

    objeto = " ".join((reg.get("objetoCompra") or "").split())
    texto = f'{objeto} {reg.get("informacaoComplementar") or ""}'
    cats, motivo = ae.classificar_pet(texto, perfil)
    if motivo:
        return None, motivo
    o = ae.norm_palavras(objeto)
    if ae.tem(o, perfil["excluir_se_for_servico"]) and not ae.tem(
            o, ["aquisicao", "aquisicoes", "fornecimento", "compra", "racao", "racoes"]):
        return None, "serviço (não é compra)"
    if not ae.tem(ae.norm_palavras(texto), perfil["precisa_ser_compra"]):
        return None, "serviço (não é compra)"
    srp = bool(reg.get("srp")) or bool(ae.tem(o, ["registro de preco", "registro de precos"]))
    if srp and perfil.get("excluir_registro_de_precos"):
        return None, "registro de preços"

    forca = "A" if any(f == "A" for f, _, _ in cats) else "B"
    valor = float(reg.get("valorTotalEstimado") or 0)
    enc = reg.get("dataEncerramentoProposta") or ""
    try:
        dias = (dt.datetime.fromisoformat(enc[:19]) - agora_br()).total_seconds() / 86400
    except ValueError:
        dias = None
    me = 0 < valor <= perfil["limite_exclusivo_me"]
    nota, alertas = nota_de(forca, km, valor, me, reg.get("modalidadeId") == 8, dias, perfil)
    if me:
        alertas.append("provável exclusiva ME/EPP (até R$ 80 mil)")
    cnpj = (reg.get("orgaoEntidade") or {}).get("cnpj", "")
    return {
        "nota": nota, "prioridade": prioridade(nota),
        "municipio": f'{m["municipio"]}/{m["uf"]}', "km_estrada": round(km),
        "orgao": (reg.get("orgaoEntidade") or {}).get("razaoSocial", ""),
        "unidade": uo.get("nomeUnidade") or "",
        "modalidade": reg.get("modalidadeNome") or MODALIDADES.get(reg.get("modalidadeId"), ""),
        "numero": f'{reg.get("numeroCompra", "")}/{reg.get("anoCompra", "")}',
        "objeto": objeto, "valor": valor, "srp": srp, "forca": forca,
        "categorias": "; ".join(sorted({n for _, n, _ in cats})),
        "palavras": sorted({p for _, _, ps in cats for p in ps})[:8],
        "abertura_iso": reg.get("dataAberturaProposta") or "", "encerramento_iso": enc,
        "alertas": "; ".join(alertas),
        "link_pncp": f'https://pncp.gov.br/app/editais/{cnpj}/{reg.get("anoCompra")}/{reg.get("sequencialCompra")}',
        "link_sistema": arrumar_link(reg.get("linkSistemaOrigem") or reg.get("linkProcessoEletronico")),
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
    if r.get("exclusivos_me"):
        alertas.append("itens exclusivos ME/EPP")
    elif me:
        alertas.append("provável exclusiva ME/EPP (até R$ 80 mil)")
    if r.get("valor_total") and r.get("valor_pet") and r["valor_pet"] / r["valor_total"] < 0.3:
        nota -= 10
        alertas.append("maior parte dos itens não é pet")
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


def ler_editais(achados, perfil, anterior, forcar=False):
    print(f"Lendo itens e editais de {len(achados)} licitações...")
    for n, a in enumerate(achados, 1):
        ant = anterior.get(a["controle_pncp"]) or {}
        if ant.get("documentos"):
            a["documentos"] = ant["documentos"]
        else:
            a["documentos"] = (buscar_arquivos(a["controle_pncp"]) or [])[:8]
            time.sleep(0.4)
        a["edital"] = a["documentos"][0]["url"] if a["documentos"] else ""
        if not forcar and ant.get("analise") and len(ant.get("documentos") or []) == len(a["documentos"]):
            a["analise"], a["itens"], a["valor_pet"] = ant["analise"], ant.get("itens"), ant.get("valor_pet")
        else:
            try:
                a["analise"] = ae.analisar_item(a, perfil)
            except Exception as e:  # um edital ruim não derruba a rodada
                print(f"   aviso: análise de {a['controle_pncp']} falhou: {e}")
                a["analise"] = {"veredito": "LER EDITAL", "lidos": [], "pontos": [
                    {"nivel": "conferir", "texto": "A análise automática falhou; ler o edital.", "trecho": ""}]}
            print(f"  {n}/{len(achados)} {a['municipio']:<28} {a['analise']['veredito']}")
        renotar(a, perfil)


def ordenar(achados):
    achados.sort(key=lambda a: (ORDEM_VEREDITO.get((a.get("analise") or {}).get("veredito"), 2),
                                -a["nota"], a.get("encerramento_iso") or ""))


def melhores(achados, n=10):
    """As melhores para participar: compensa/avaliar, com pelo menos 2 dias para preparar."""
    lim = (agora_br() + dt.timedelta(days=2)).isoformat()
    ok = [a for a in achados if (a.get("analise") or {}).get("veredito") in ("COMPENSA", "AVALIAR")
          and (a.get("encerramento_iso") or "") >= lim]
    ok.sort(key=lambda a: (-a["nota"] + (0 if a["analise"]["veredito"] == "COMPENSA" else 8),
                           a.get("encerramento_iso") or ""))
    return ok[:n]


# ------------------------------------------------------------------- saídas
def gravar(achados, perfil, saida, novos, contagem, total_bruto):
    os.makedirs(saida, exist_ok=True)
    hoje = agora_br().strftime("%d/%m/%Y %H:%M")
    for a in achados:
        a["novo"] = a["controle_pncp"] in novos
    top = melhores(achados)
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
    L = [f"Busca de **{hoje}** · PNCP · compras **municipais** de produtos pet em {', '.join(perfil['ufs'])} "
         f"a até **{perfil['raio_km']} km de {perfil['origem']['municipio']}**.", "",
         f"{total_bruto} licitações abertas lidas → **{len(achados)} de produtos pet** "
         f"({sum(1 for a in achados if a['novo'])} novas).", ""]
    if top:
        L += [f"## 🏆 As {len(top)} melhores para participar", ""]
        for i, a in enumerate(top, 1):
            an = a["analise"]
            v = "✅ Compensa" if an["veredito"] == "COMPENSA" else "⚠️ Avaliar"
            L.append(f"### {i}. {a['municipio']} · nota {a['nota']} · {v}{' · 🆕' if a['novo'] else ''}")
            L.append(f"**{a['objeto'][:220]}**")
            L.append(f"- {a['orgao']} · {a['modalidade']} {a['numero']}{' · registro de preços' if a.get('srp') else ''}")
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
    L.append("_Triagem automática: confira sempre o edital antes de participar._")
    with open(os.path.join(saida, "melhores.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")

    campos_site = ("nota", "prioridade", "municipio", "km_estrada", "orgao", "unidade", "modalidade", "numero",
                   "objeto", "valor", "valor_pet", "srp", "categorias", "palavras", "encerramento_iso", "alertas",
                   "link_pncp", "link_sistema", "edital", "documentos", "controle_pncp", "analise", "itens", "novo")
    site = {"atualizado": hoje, "raio_km": perfil["raio_km"], "ufs": perfil["ufs"],
            "origem": perfil["origem"]["municipio"], "analisadas": total_bruto, "contagem": contagem,
            "melhores": top_ids, "itens": [{k: a.get(k) for k in campos_site} for a in achados]}
    with open(os.path.join(saida, "radar.json"), "w", encoding="utf-8") as f:
        json.dump(site, f, ensure_ascii=False)


# ------------------------------------------------------------------- principal
def main():
    ap = argparse.ArgumentParser(description="Radar de licitações pet (compras municipais)")
    ap.add_argument("--saida", default=os.path.join(PASTA, "docs", "dados"))
    ap.add_argument("--entrada", help="(teste) JSON com registros do PNCP já baixados")
    ap.add_argument("--sem-editais", action="store_true", help="(teste) não baixa itens nem editais")
    ap.add_argument("--reanalisar", action="store_true",
                    help="refaz só a análise das licitações da última busca (não consulta a lista do PNCP)")
    args = ap.parse_args()

    with open(os.path.join(PASTA, "perfil.json"), encoding="utf-8") as f:
        perfil = json.load(f)
    municipios = carregar_municipios()
    anterior = carregar_anterior(args.saida)
    print("Radar de licitações pet - compras municipais")

    if args.reanalisar:
        with open(os.path.join(args.saida, "radar.json"), encoding="utf-8") as f:
            dados = json.load(f)
        agora = agora_br().isoformat()
        achados = [a for a in dados["itens"] if (a.get("encerramento_iso") or "9999") >= agora]
        for a in achados:
            a.pop("itens", None)
        ler_editais(achados, perfil, {}, forcar=True)
        ordenar(achados)
        gravar(achados, perfil, args.saida, {a["controle_pncp"] for a in achados if a.get("novo")},
               dados.get("contagem") or {}, dados.get("analisadas", 0))
        print(f"Reanálise concluída: {len(achados)} licitações.")
        return

    if args.entrada:
        with open(args.entrada, encoding="utf-8") as f:
            brutos = json.load(f)
    else:
        print("Consultando o PNCP (leva de 20 a 60 minutos)...")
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
    novos = {a["controle_pncp"] for a in achados} - vistos

    if args.sem_editais:
        for a in achados:
            a.setdefault("documentos", [])
            a.setdefault("edital", "")
    else:
        ler_editais(achados, perfil, anterior)
    ordenar(achados)
    gravar(achados, perfil, args.saida, novos, contagem, len(unicos))
    os.makedirs(args.saida, exist_ok=True)
    with open(vistos_arq, "w", encoding="utf-8") as f:
        json.dump(sorted(vistos | {a["controle_pncp"] for a in achados}), f)

    print(f"\n{len(unicos)} licitações abertas lidas -> {len(achados)} de produtos pet ({len(novos)} novas).")
    print("Descartes:", ", ".join(f"{k}: {v}" for k, v in sorted(contagem.items(), key=lambda x: -x[1])))
    for a in achados[:10]:
        v = (a.get("analise") or {}).get("veredito", "-")
        print(f'  [{a["nota"]:>3}] {v:<13} {a["municipio"]:<28} {reais(a["valor"]):>16}  {a["objeto"][:60]}')


if __name__ == "__main__":
    sys.exit(main())
