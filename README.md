# GovTech-Agent

US Department of Health & Child Welfare IT Opportunity Research Agent built from scratch using the **Google Antigravity (AGY) SDK** (`google-antigravity`), **FastAPI**, and **SQLite**.

## Capabilities

- **Incremental Research Site Registry**: Pre-seeded with official portals for **GA**, **TX**, **FL**, **OH**, and **US Federal (SAM.gov)**, plus a 1-click **20-state expansion template** (`data/states_50_template.csv`) to scale incrementally across all 50 states.
- **Incremental Keyword & Noise Management**: Add/toggle include keywords (`Child Welfare`, `Case Management`, `CCWIS`, `Department of Health`, `Medicaid Eligibility`) and exclude filters (`janitorial`, `medical supplies`, `building construction`).
- **Organizational Qualifications & Highlighting**:
  - Pre-populated with your **2 completed CCWIS implementations**, Child Welfare experience, compliance toggles (HIPAA, SOC 2, FedRAMP), state registrations, and socio-economic designations (WOSB/WBE, MBE, DBE, SBE, 8(a), HUBZone, SDVOSB).
  - Keeps **all** relevant IT & Software RFPs / RFQs / RFIs visible and highlights qualification gaps with **Fit Score (0–100)**, semantic badges (`MANDATORY GAP`, `VERIFY IN PDF`, `GOAL / PREFERENCE`, `QUALIFIED MATCH`, `MANUAL PORTAL`), and **verbatim quoted clauses + PDF page citations**.
  - Updating any qualification in the UI immediately re-scores existing opportunities.
- **Google Antigravity SDK Multi-Agent Pipeline**:
  - **Discovery Agent**: Uses `BuiltinTools.SEARCH_WEB`, `BuiltinTools.READ_URL_CONTENT`, `BuiltinTools.VIEW_FILE`, and custom `SAM.gov` + HTML/PDF fetcher tools with `response_schema=DiscoveredSolicitationBatch` and token/call `BudgetConfig`.
  - **Qualification Evaluator Agent**: Evaluates scraped pages and downloaded PDF RFPs using `response_schema=QualificationEvaluationResult`, paired with deterministic profile reconciliation in `govtech_agent.scoring`.
  - **Interactive Research Assistant**: Ad-hoc chat backed by `Agent` + custom SQLite context tools.

## Quick Start

1. **Create your `.env` file in the repository root** (next to `pyproject.toml` and `.env.example`) and add your Gemini API key from [Google AI Studio](https://aistudio.google.com/app/api-keys):

   ```bash
   # From the GovTech-Agent/ root directory:
   cp .env.example .env
   # Edit .env and set GEMINI_API_KEY=...
   # Optional: set SAM_GOV_API_KEY=... for direct SAM.gov v2 API queries
   ```

2. **Install dependencies** (Python 3.11+):

   ```bash
   uv venv .venv
   source .venv/bin/activate
   uv pip install -e ".[dev]"
   ```

3. **Run the Web Dashboard**:

   ```bash
   govtech-agent serve
   ```

   Then open `http://127.0.0.1:8000` in your browser.

4. **Or run a scan from the CLI**:

   ```bash
   govtech-agent scan --state GA --state TX
   ```

## Running Tests

```bash
.venv/bin/pytest
```
