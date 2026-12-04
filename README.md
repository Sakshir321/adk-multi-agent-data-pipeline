# ADK Multi-Agent Data Pipeline

A multi-agent system built with **Google Agent Development Kit (ADK)** that takes any SQLite database, cleans it, analyses it and produces a business report with charts, with no manual steps.

Four specialised agents run one after another:

```
User request
     │
     ▼
┌────────────────┐   ┌────────────────┐   ┌─────────────────────┐   ┌────────────────┐
│ cleaning_agent │ → │ analysis_agent │ → │ visualization_agent │ → │  report_agent  │
└────────────────┘   └────────────────┘   └─────────────────────┘   └────────────────┘
  finds & fixes        computes metrics      creates charts from       writes a 2-page
  data issues          with SQL              SQL queries (SVG)         HTML + Markdown report
```

## Features

- **Database-agnostic:** no table or column names are hard-coded. The agents inspect the schema first (`list_tables`) and adapt to whatever data they find. Just name the file in your message, e.g. *"Clean sales.db and create a report"*.
- **Automatic data cleaning:** removes duplicate rows, trims whitespace, unifies inconsistent spellings (`upi` → `UPI`, `DELIVERED` → `Delivered`) and nulls out invalid negative values. The original tables are never modified; cleaned data is written to new `<table>_clean` tables.
- **Accurate numbers:** every count, total and average is computed by SQL, never by the LLM, so there are no hallucinated figures. The LLM only decides which tool to call and explains the results.
- **Charts:** bar and line charts are generated as SVG directly from SQL queries.
- **Professional report:** a two-page report (executive summary, data quality, key metrics, analysis per chart, insights, recommendations, limitations), saved as Markdown and as a self-contained HTML file that can be printed to PDF.
- **Safe by design:** the analysis tool only accepts read-only `SELECT` queries, and table names are validated to prevent SQL injection.
- **Resilient:** automatic retries with back-off on `429` (quota) and `503` (high demand) API errors.
- **No heavy dependencies:** the tools use only the Python standard library (`sqlite3`, `re`, `pathlib`, …), so the only requirement is `google-adk`.

## How it works

| Concept | How it is used |
|---|---|
| `Agent` | Each step is an `Agent` with its own instruction and only the tools it needs. |
| `SequentialAgent` | The `root_agent` runs the four sub-agents in a fixed order. |
| `output_key` + session state | Each agent saves its result in session state (`cleaning_summary`, `analysis_results`, `charts`), and the next agent reads it through `{placeholders}` in its instruction. |
| Function tools | Plain Python functions in `tools.py`; ADK reads their docstrings to tell the model what each tool does. |

### Tools

| Tool | Used by | Purpose |
|---|---|---|
| `list_tables` | cleaning, analysis, visualization | Lists tables, columns, types and row counts |
| `data_quality_report` | cleaning | Detects duplicates, nulls, inconsistent text and negative numbers |
| `clean_table` | cleaning | Writes a cleaned copy of a table to `<table>_clean` |
| `run_sql_query` | analysis | Runs a read-only `SELECT` query |
| `create_chart` | visualization | Builds a bar/line chart (SVG) from a SQL query |
| `save_report` | report | Saves the report as `.md` and `.html` |

## Project structure

```
├── ecommerce_agent/
│   ├── __init__.py
│   ├── agent.py              # the four agents and the SequentialAgent pipeline
│   └── tools.py              # the Python tools the agents call
├── create_sample_db.py       # generates the sample e-commerce database
├── ecommerce.db              # sample SQLite database (synthetic data)
├── sample_report.html        # example of a generated report
├── requirements.txt
└── README.md
```

## Sample data

`ecommerce.db` contains **synthetic** e-commerce data in three related tables:

- `customers`: 200 customers (name, email, city, signup date)
- `products`: 23 products across 5 categories, with prices
- `orders`: 1,015 orders from 2026 (customer, product, quantity, discount, amount, payment method, status)

Data quality issues were injected on purpose so the cleaning step has work to do: 15 duplicate orders, missing amounts and emails, invalid negative quantities, and inconsistent case and whitespace in cities, statuses and payment methods.

Regenerate it at any time with:

```bash
python create_sample_db.py
```

## Getting started

**1. Clone and set up a virtual environment**

```bash
git clone https://github.com/<your-username>/adk-multi-agent-data-pipeline.git
cd adk-multi-agent-data-pipeline
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

**2. Add your Gemini API key**

Get a free key from [Google AI Studio](https://aistudio.google.com/apikey), then create `ecommerce_agent/.env`:

```
GOOGLE_GENAI_USE_VERTEXAI=FALSE
GOOGLE_API_KEY=your-api-key-here
```

> Never commit the `.env` file. It is listed in `.gitignore`.

**3. Run the agent**

```bash
adk web
```

Open http://127.0.0.1:8000, select `ecommerce_agent`, and send:

```
Clean ecommerce.db and create a sales report with charts
```

The report is saved in the `reports/` folder. Open the `.html` file in a browser (and use *Print → Save as PDF* if you need a PDF).

**Using your own data:** copy any SQLite `.db` file into the project folder and mention it in your message, e.g. *"Clean school.db and create a report"*.

## Configuration

- **Model:** change `MODEL_NAME` in `ecommerce_agent/agent.py` (default: `gemini-flash-lite-latest`).
- **Free-tier limits:** the pipeline makes several model calls per run. If you hit `429 RESOURCE_EXHAUSTED`, wait for the quota to reset or enable billing in Google AI Studio.

## Tech stack

Python · Google ADK · Gemini · SQLite · SQL · SVG
