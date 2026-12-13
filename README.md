# ANP R&D obligations vs committed projects

Python script that estimates how much of the **mandatory R&D investment (PD&I clause)** each oil company owes the Brazilian regulator **ANP** is already committed to projects, and how much remains available in a given period.

## How it works

1. **Downloads** the public ANP spreadsheets (scraping with `requests` + `BeautifulSoup`) into `downloads_anp/`
2. **Cleans** and normalizes company names and columns
3. **Processes**:
   - R&D obligations per company and year (ANP Dynamic Panel, 2024 to Q1 2026)
   - Projects authorized under ANP Technical Regulation 3 (RT3), with estimates for missing values
4. **Computes** the value committed in the period (only projects started from the start year count) and compares it with each company's obligations
5. **Saves** the R&D portfolio to `resultados_anp/carteira_pdi_anp_2026.xlsx`, along with a diagnostic of company names that did not match between sources

## Usage

```bash
pip install pandas numpy requests beautifulsoup4 openpyxl
python previsao.py
```

Settings such as the period and the reference totals are at the top of `previsao.py`.

## Repository layout

| Path | Content |
|---|---|
| `previsao.py` | Whole pipeline |
| `downloads_anp/` | Downloaded source data (obligations and RT3 projects) |
| `resultados_anp/` | Results spreadsheet |

## Author

Ramon de Paoli Mendes
