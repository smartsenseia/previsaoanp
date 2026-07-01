import os
import re
import io
import zipfile
import unicodedata
from urllib.parse import urljoin

import numpy as np
import pandas as pd
import requests
from bs4 import BeautifulSoup


# ============================================================
# CONFIGURAÇÕES
# ============================================================

ANO_ANALISE = 2026

# Janela de projetos: apenas projetos iniciados a partir deste ano
# são considerados como comprometendo orçamento do período 2024-2026.
ANO_JANELA_PROJETOS = 2024

URL_ANP = (
    "https://www.gov.br/anp/pt-br/centrais-de-conteudo/dados-abertos/"
    "dados-abertos-pesquisa-e-desenvolvimento-e-inovacao-pd-i"
)

PASTA_DOWNLOADS = "downloads_anp"
PASTA_SAIDA     = "resultados_anp"

# Obrigações extraídas do Painel Dinâmico ANP — período 2024 a 2026 (1º tri)
# Total geral: R$ 9.834.543.507,21
# Esses valores representam o total acumulado que cada empresa deve investir
# no período, cobrindo todos os contratos ativos entre 2024 e 2026.
OBRIGACOES_MANUAIS_2026 = {
    "CNOOC Petroleum":    310_834_314.48,
    "CNPC Brasil":        225_129_498.06,
    "Enauta":              13_903_034.70,
    "Eneva":                1_564_003.54,
    "Equinor":            121_750_149.74,
    "Karoon Brasil":       42_356_623.62,
    "Petrobras":        6_473_354_049.69,
    "Petrogal":           308_681_792.55,
    "Petronas":           126_865_106.84,
    "PetroRio":           181_983_545.74,
    "Qatar Energy":        60_236_580.97,
    "Repsol Sinopec":     139_052_471.16,
    "Shell":            1_265_423_398.08,
    "Total Energies":     550_493_368.00,
    "Westlawn Energia":     3_475_758.67,
}

# Mapeamento: nome normalizado na planilha de PROJETOS → nome na planilha de OBRIGAÇÕES
MAPA_NOMES_EMPRESA = {
    "EQUINOR BRASIL":   "EQUINOR",
    "EQUINOR ENERGY":   "EQUINOR",
    "TOTAL":            "TOTAL ENERGIES",
    "REPSOL":           "REPSOL SINOPEC",
    "PETRO RIO":        "PETRORIO",
    "PRIO BRAVO":       "PETRORIO",
    "PRIO FORTE":       "PETRORIO",
    "PETRO RIO CORAL":  "PETRORIO",
    "PETRO RIO JAGUAR": "PETRORIO",
    "CNOOC":            "CNOOC PETROLEUM",
    "CNODC":            "CNOOC PETROLEUM",
    "KAROON":           "KAROON BRASIL",
}


# ============================================================
# FUNÇÕES AUXILIARES
# ============================================================

def normalizar_texto(txt):
    if pd.isna(txt):
        return ""
    txt = str(txt).strip().upper()
    txt = unicodedata.normalize("NFKD", txt)
    txt = "".join(c for c in txt if not unicodedata.combining(c))
    txt = re.sub(r"\s+", " ", txt)
    return txt


def limpar_coluna(col):
    col = normalizar_texto(col).lower()
    col = re.sub(r"[^a-z0-9]+", "_", col)
    col = re.sub(r"_+", "_", col).strip("_")
    return col


def limpar_valor(valor):
    if pd.isna(valor):
        return np.nan
    if isinstance(valor, (int, float)):
        return float(valor)
    valor = str(valor).replace("R$", "").strip()
    valor = valor.replace("\xa0", "")
    valor = valor.replace(".", "").replace(",", ".")
    valor = re.sub(r"[^0-9.\-]", "", valor)
    try:
        return float(valor)
    except ValueError:
        return np.nan


def achar_coluna(df, opcoes):
    colunas = list(df.columns)
    for opcao in opcoes:
        opcao_limpa = limpar_coluna(opcao)
        for col in colunas:
            if col == opcao_limpa:
                return col
    for opcao in opcoes:
        opcao_limpa = limpar_coluna(opcao)
        for col in colunas:
            if opcao_limpa in col or col in opcao_limpa:
                return col
    return None


def mapear_empresa(nome_normalizado):
    if nome_normalizado in MAPA_NOMES_EMPRESA:
        return MAPA_NOMES_EMPRESA[nome_normalizado]
    for chave, valor in MAPA_NOMES_EMPRESA.items():
        if nome_normalizado.startswith(chave):
            return valor
    return nome_normalizado


def criar_pastas():
    os.makedirs(PASTA_DOWNLOADS, exist_ok=True)
    os.makedirs(PASTA_SAIDA, exist_ok=True)


# ============================================================
# DOWNLOAD DAS PLANILHAS DA ANP
# ============================================================

def buscar_links_planilhas():
    resposta = requests.get(URL_ANP, timeout=60)
    resposta.raise_for_status()

    soup  = BeautifulSoup(resposta.text, "html.parser")
    links = []
    for a in soup.find_all("a", href=True):
        texto = a.get_text(" ", strip=True)
        href  = urljoin(URL_ANP, a["href"])
        links.append({
            "texto":      texto,
            "url":        href,
            "texto_norm": normalizar_texto(texto),
            "href_norm":  normalizar_texto(href),
        })

    df_links = pd.DataFrame(links)

    obrigacoes = df_links[
        df_links["texto_norm"].str.contains("OBRIGACAO", na=False)
        & df_links["texto_norm"].str.contains("EMPRESA PETROLIFERA", na=False)
        & df_links["texto_norm"].str.contains("ATE 2025|ATÉ 2025", na=False)
    ]
    if obrigacoes.empty:
        obrigacoes = df_links[
            df_links["texto_norm"].str.contains("OBRIGACAO", na=False)
            & df_links["texto_norm"].str.contains("EMPRESA PETROLIFERA", na=False)
        ]

    projetos = df_links[
        df_links["texto_norm"].str.contains("RT 3", na=False)
        & df_links["texto_norm"].str.contains("PROJETOS INICIADOS", na=False)
    ]
    if projetos.empty:
        projetos = df_links[
            df_links["texto_norm"].str.contains("PROJETOS", na=False)
            & df_links["texto_norm"].str.contains("RT 3", na=False)
        ]

    if obrigacoes.empty:
        raise RuntimeError("Não encontrei a planilha de obrigações na página da ANP.")
    if projetos.empty:
        raise RuntimeError("Não encontrei a planilha RT 3 - 2015 na página da ANP.")

    return obrigacoes.iloc[-1]["url"], projetos.iloc[-1]["url"]


def baixar_arquivo(url, nome_base):
    resposta = requests.get(url, timeout=120)
    resposta.raise_for_status()

    content_type = resposta.headers.get("content-type", "").lower()
    extensao = ".bin"
    if ".xlsx" in url.lower() or "spreadsheet" in content_type:
        extensao = ".xlsx"
    elif ".xls" in url.lower():
        extensao = ".xls"
    elif ".csv" in url.lower():
        extensao = ".csv"
    elif ".zip" in url.lower() or "zip" in content_type:
        extensao = ".zip"

    caminho = os.path.join(PASTA_DOWNLOADS, nome_base + extensao)
    with open(caminho, "wb") as f:
        f.write(resposta.content)
    return caminho


def ler_arquivo(caminho):
    with open(caminho, "rb") as f:
        conteudo = f.read()

    if zipfile.is_zipfile(io.BytesIO(conteudo)):
        with zipfile.ZipFile(io.BytesIO(conteudo)) as z:
            arquivos = [n for n in z.namelist()
                        if n.lower().endswith((".xlsx", ".xls", ".csv"))]
            if not arquivos:
                raise RuntimeError("ZIP não contém Excel ou CSV.")
            nome  = arquivos[0]
            dados = z.read(nome)
            temp  = os.path.join(PASTA_DOWNLOADS, os.path.basename(nome))
            with open(temp, "wb") as f:
                f.write(dados)
            return ler_arquivo(temp)

    if caminho.lower().endswith((".xlsx", ".xls")):
        return pd.read_excel(caminho)

    for sep in [";", ",", "\t"]:
        for enc in ["utf-8", "latin1", "cp1252"]:
            try:
                df = pd.read_csv(caminho, sep=sep, encoding=enc)
                if df.shape[1] > 1:
                    return df
            except Exception:
                pass

    try:
        return pd.read_excel(io.BytesIO(conteudo))
    except Exception as e:
        raise RuntimeError(f"Não consegui ler o arquivo: {caminho}") from e


# ============================================================
# TRATAMENTO DAS OBRIGAÇÕES
# ============================================================

def tratar_obrigacoes(df_obrig):
    df = df_obrig.copy()
    df.columns = [limpar_coluna(c) for c in df.columns]

    col_empresa = achar_coluna(df, [
        "grupo economico", "grupo_economico",
        "empresa petrolifera", "empresa",
        "concessionario", "operador",
    ])
    col_ano   = achar_coluna(df, ["ano", "ano referencia", "ano de referencia"])
    col_valor = achar_coluna(df, [
        "valor da obrigacao", "valor_da_obrigacao",
        "obrigacao", "valor obrigacao", "valor",
    ])

    if not all([col_empresa, col_ano, col_valor]):
        raise RuntimeError(
            "Não consegui identificar colunas da planilha de obrigações.\n"
            f"Colunas: {df.columns.tolist()}"
        )

    obrigacoes = pd.DataFrame({
        "empresa":         df[col_empresa].apply(normalizar_texto),
        "ano":             pd.to_numeric(df[col_ano], errors="coerce"),
        "obrigacao_anual": df[col_valor].apply(limpar_valor),
    })

    obrigacoes = obrigacoes.dropna(subset=["empresa", "ano", "obrigacao_anual"])
    obrigacoes["ano"] = obrigacoes["ano"].astype(int)
    obrigacoes = (
        obrigacoes
        .groupby(["empresa", "ano"], as_index=False)["obrigacao_anual"]
        .sum()
    )
    return obrigacoes


# ============================================================
# TRATAMENTO DOS PROJETOS
# ============================================================

def tratar_projetos(df_proj):
    df = df_proj.copy()
    df.columns = [limpar_coluna(c) for c in df.columns]

    col_numero  = achar_coluna(df, ["no_anp", "n_anp", "numero_anp", "codigo_anp"])
    col_titulo  = achar_coluna(df, ["titulo", "titulo_do_projeto"])
    col_empresa = achar_coluna(df, [
        "empresa_responsavel", "empresa responsavel",
        "empresa_petrolifera_executora", "empresa petrolifera executora",
        "empresa_petrolifera", "empresa",
    ])
    col_tipo   = achar_coluna(df, ["qualificacao", "tipo_de_projeto", "tipo projeto", "tipo"])
    col_prazo  = achar_coluna(df, ["prazo", "prazo_meses", "duracao"])
    col_inicio = achar_coluna(df, ["data_inicio", "data de inicio", "data inicio", "inicio"])
    col_valor  = achar_coluna(df, [
        "valor_clausula", "valor clausula",
        "valor_da_clausula", "valor da clausula",
        "valor_investimento", "valor",
    ])

    if not all([col_empresa, col_tipo, col_prazo, col_inicio, col_valor]):
        raise RuntimeError(
            "Não consegui identificar colunas da planilha de projetos.\n"
            f"Colunas: {df.columns.tolist()}"
        )

    empresa_raw    = df[col_empresa].apply(normalizar_texto)
    empresa_mapped = empresa_raw.apply(mapear_empresa)

    projetos = pd.DataFrame({
        "numero_anp":       df[col_numero] if col_numero else "",
        "titulo":           df[col_titulo]  if col_titulo  else "",
        "empresa":          empresa_mapped,
        "empresa_original": empresa_raw,
        "tipo_projeto":     df[col_tipo].apply(normalizar_texto),
        "prazo_meses":      pd.to_numeric(df[col_prazo], errors="coerce"),
        "data_inicio":      pd.to_datetime(df[col_inicio], errors="coerce", dayfirst=True),
        "valor_clausula":   df[col_valor].apply(limpar_valor),
    })

    projetos = projetos.dropna(subset=["empresa", "prazo_meses", "data_inicio"])
    projetos["prazo_meses"] = projetos["prazo_meses"].astype(int)
    projetos["ano_inicio"]  = projetos["data_inicio"].dt.year
    projetos["data_fim"]    = projetos.apply(
        lambda row: row["data_inicio"] + pd.DateOffset(months=int(row["prazo_meses"])),
        axis=1,
    )
    return projetos


# ============================================================
# ESTIMATIVA DE VALORES FALTANTES
# ============================================================

def estimar_valores_faltantes(projetos):
    projetos = projetos.copy()
    projetos["valor_estimado"] = projetos["valor_clausula"]

    for idx, row in projetos[projetos["valor_estimado"].isna()].iterrows():
        empresa = row["empresa"]
        tipo    = row["tipo_projeto"]

        media_empresa_tipo = projetos[
            (projetos["empresa"] == empresa)
            & (projetos["tipo_projeto"] == tipo)
            & (projetos["valor_clausula"].notna())
        ]["valor_clausula"].mean()

        media_tipo = projetos[
            (projetos["tipo_projeto"] == tipo)
            & (projetos["valor_clausula"].notna())
        ]["valor_clausula"].mean()

        media_empresa = projetos[
            (projetos["empresa"] == empresa)
            & (projetos["valor_clausula"].notna())
        ]["valor_clausula"].mean()

        if pd.notna(media_empresa_tipo):
            valor = media_empresa_tipo
        elif pd.notna(media_tipo):
            valor = media_tipo
        elif pd.notna(media_empresa):
            valor = media_empresa
        else:
            valor = 1_000_000

        projetos.loc[idx, "valor_estimado"] = valor

    projetos["valor_foi_estimado"] = projetos["valor_clausula"].isna()
    return projetos


# ============================================================
# VALOR COMPROMETIDO NO PERÍODO
# ============================================================

def calcular_valor_comprometido_no_periodo(projetos, ano_inicio_periodo, ano_fim_periodo):
    """
    Para projetos iniciados a partir de ano_inicio_periodo:
    soma o valor TOTAL do projeto como comprometimento do período.

    Justificativa: a obrigação do painel é acumulada (2024-2026),
    então o valor total de cada projeto iniciado nesse período
    já está contido nessa obrigação acumulada.
    """
    projetos = projetos.copy()
    projetos["no_periodo"] = (
        (projetos["ano_inicio"] >= ano_inicio_periodo)
        & (projetos["ano_inicio"] <= ano_fim_periodo)
    )
    projetos["valor_comprometido_periodo"] = np.where(
        projetos["no_periodo"],
        projetos["valor_estimado"],
        0.0,
    )
    return projetos


# ============================================================
# OBRIGAÇÃO DO ANO
# ============================================================

def obter_obrigacoes_do_ano(obrigacoes, ano):
    if ano <= 2025:
        return obrigacoes[obrigacoes["ano"] == ano].copy()

    obrigacoes_manuais = pd.DataFrame([
        {
            "empresa":         normalizar_texto(empresa),
            "ano":             ano,
            "obrigacao_anual": valor,
        }
        for empresa, valor in OBRIGACOES_MANUAIS_2026.items()
    ])
    return obrigacoes_manuais


# ============================================================
# DIAGNÓSTICO DE NOMES
# ============================================================

def diagnosticar_nomes(obrigacoes_ano, projetos):
    empresas_obrig = set(obrigacoes_ano["empresa"].unique())
    empresas_proj  = set(projetos["empresa"].unique())

    so_obrig = empresas_obrig - empresas_proj
    so_proj  = empresas_proj  - empresas_obrig
    em_ambos = empresas_obrig & empresas_proj

    print("\n=== DIAGNÓSTICO DE NOMES ===")
    print(f"Em AMBAS ({len(em_ambos)}):          {sorted(em_ambos)}")
    print(f"Só nas OBRIGAÇÕES ({len(so_obrig)}): {sorted(so_obrig)}")
    print(f"Só nos PROJETOS ({len(so_proj)}):    {sorted(so_proj)}")


# ============================================================
# CÁLCULO DA CARTEIRA E ICC
# ============================================================

def calcular_carteira(obrigacoes_ano, projetos, ano, ano_janela):
    ano_fim_periodo = ano

    projetos = projetos.copy()
    projetos = calcular_valor_comprometido_no_periodo(projetos, ano_janela, ano_fim_periodo)

    # Projetos do período
    projetos_periodo = projetos[projetos["no_periodo"]].copy()

    comprometido = (
        projetos_periodo
        .groupby("empresa", as_index=False)
        .agg(
            valor_ja_comprometido   =("valor_comprometido_periodo", "sum"),
            numero_projetos_periodo =("numero_anp", "count"),
            valores_estimados_periodo=("valor_foi_estimado", "sum"),
        )
    )

    # Valor médio histórico por empresa (base para ICC)
    estatisticas = (
        projetos
        .groupby("empresa", as_index=False)
        .agg(
            valor_medio_projeto    =("valor_estimado", "mean"),
            numero_total_projetos  =("numero_anp", "count"),
            total_valores_estimados=("valor_foi_estimado", "sum"),
        )
    )

    resultado = obrigacoes_ano.merge(comprometido, on="empresa", how="left")
    resultado = resultado.merge(estatisticas,      on="empresa", how="left")

    for col in ["valor_ja_comprometido", "numero_projetos_periodo",
                "valores_estimados_periodo", "numero_total_projetos",
                "total_valores_estimados"]:
        resultado[col] = resultado[col].fillna(0)

    resultado["carteira_potencial"] = (
        resultado["obrigacao_anual"] - resultado["valor_ja_comprometido"]
    ).clip(lower=0)

    resultado["percentual_comprometido"] = np.where(
        resultado["obrigacao_anual"] > 0,
        resultado["valor_ja_comprometido"] / resultado["obrigacao_anual"],
        np.nan,
    )

    resultado["icc"] = np.where(
        resultado["valor_medio_projeto"] > 0,
        resultado["carteira_potencial"] / resultado["valor_medio_projeto"],
        np.nan,
    )

    resultado = resultado.sort_values("carteira_potencial", ascending=False)
    return resultado, projetos_periodo, projetos


# ============================================================
# EXECUÇÃO PRINCIPAL
# ============================================================

def main():
    criar_pastas()

    print("Buscando links na página da ANP...")
    link_obrigacoes, link_projetos = buscar_links_planilhas()
    print(f"\nLink de obrigações: {link_obrigacoes}")
    print(f"Link de projetos RT 3: {link_projetos}")

    print("\nBaixando planilhas...")
    arquivo_obrigacoes = baixar_arquivo(link_obrigacoes, "obrigacoes_pdi_anp")
    arquivo_projetos   = baixar_arquivo(link_projetos,   "projetos_rt3_anp")
    print(f"  {arquivo_obrigacoes}\n  {arquivo_projetos}")

    print("\nLendo planilhas...")
    df_obrig_raw = ler_arquivo(arquivo_obrigacoes)
    df_proj_raw  = ler_arquivo(arquivo_projetos)

    print("\nTratando bases...")
    obrigacoes = tratar_obrigacoes(df_obrig_raw)
    projetos   = tratar_projetos(df_proj_raw)
    projetos   = estimar_valores_faltantes(projetos)

    obrigacoes_ano = obter_obrigacoes_do_ano(obrigacoes, ANO_ANALISE)
    if obrigacoes_ano.empty:
        raise RuntimeError(
            f"Sem obrigações para {ANO_ANALISE}. "
            "Preencha OBRIGACOES_MANUAIS_2026 se necessário."
        )

    diagnosticar_nomes(obrigacoes_ano, projetos)

    resultado, projetos_periodo, projetos_tratados = calcular_carteira(
        obrigacoes_ano=obrigacoes_ano,
        projetos=projetos,
        ano=ANO_ANALISE,
        ano_janela=ANO_JANELA_PROJETOS,
    )

    saida_excel = os.path.join(PASTA_SAIDA, f"carteira_pdi_anp_{ANO_ANALISE}.xlsx")
    with pd.ExcelWriter(saida_excel, engine="openpyxl") as writer:
        resultado.to_excel(writer,          sheet_name="carteira_potencial",      index=False)
        projetos_periodo.to_excel(writer,   sheet_name="projetos_periodo",        index=False)
        projetos_tratados.to_excel(writer,  sheet_name="base_projetos_tratada",   index=False)
        obrigacoes.to_excel(writer,         sheet_name="base_obrigacoes_tratada", index=False)

    pd.set_option("display.float_format", lambda x: f"{x:,.2f}")

    print(f"\n=== CARTEIRA POTENCIAL DE PD&I — período {ANO_JANELA_PROJETOS}-{ANO_ANALISE} ===\n")
    print(
        resultado[[
            "empresa", "ano", "obrigacao_anual",
            "valor_ja_comprometido", "carteira_potencial",
            "percentual_comprometido", "valor_medio_projeto",
            "icc", "numero_projetos_periodo",
        ]].to_string(index=False)
    )
    print(f"\nArquivo gerado: {saida_excel}")


if __name__ == "__main__":
    main()