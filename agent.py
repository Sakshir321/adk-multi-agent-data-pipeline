"""
Multi-agent data pipeline: Cleaning -> Analysis -> Visualization -> Report.

The four agents are chained with a SequentialAgent, so they run one after
another. Each agent stores its final answer in session state under its
`output_key`, and the next agents read it through {placeholders} in their
instructions.

The pipeline is database-agnostic: it uses whichever SQLite file the user
names in their message, and falls back to "ecommerce.db".
"""
from google.adk.agents import Agent, SequentialAgent
from google.adk.models import Gemini
from google.genai import types

from .tools import (
    clean_table,
    create_chart,
    data_quality_report,
    list_tables,
    run_sql_query,
    save_report,
)

# Change the model name here. If you get 503 (high demand) errors, try another Gemini model.
MODEL_NAME = "gemini-flash-lite-latest"

# Automatically retry when the API is busy (503) or the per-minute quota is hit (429),
# waiting a little longer before each new attempt.
MODEL = Gemini(
    model=MODEL_NAME,
    retry_options=types.HttpRetryOptions(
        attempts=5,
        initial_delay=10,
        max_delay=60,
        http_status_codes=[429, 503],
    ),
)

DB_RULE = (
    "Use the SQLite database file the user mentions in their message (for example "
    "sales.db) as db_path. If no file is mentioned, use 'ecommerce.db'."
)

# --------------------------------------------------------------------------- #
# 1. Cleaning agent
# --------------------------------------------------------------------------- #
cleaning_agent = Agent(
    name="cleaning_agent",
    model=MODEL,
    description="Inspects every table in the database and cleans it.",
    instruction=f"""You are a data cleaning specialist.
{DB_RULE}

Steps:
1. Call list_tables to see which tables the database contains.
2. Call data_quality_report on every original table (any table whose name
   does NOT end in '_clean').
3. Call clean_table on every table where issues were found.
4. Write a short summary: what issues each table had, what was fixed, and
   what still remains (for example missing values, or two names for the same
   city such as Bombay/Mumbai, which the tool cannot detect on its own).

Only report numbers that come from tool results. Never make up numbers.""",
    tools=[list_tables, data_quality_report, clean_table],
    output_key="cleaning_summary",
)

# --------------------------------------------------------------------------- #
# 2. Analysis agent
# --------------------------------------------------------------------------- #
analysis_agent = Agent(
    name="analysis_agent",
    model=MODEL,
    description="Analyses the cleaned data using SQL.",
    instruction=f"""You are a data analyst.
{DB_RULE}

Cleaning summary:
{{cleaning_summary?}}

Steps:
1. Call list_tables. Wherever a '<table>_clean' table exists, use it instead
   of the original.
2. Look at the columns and decide which questions are worth answering for
   this data. If the user asked a specific question, answer that first.
   For e-commerce style data, for example: total revenue and order count,
   average order value, revenue by category, top 10 products, revenue by city,
   monthly revenue trend, order status breakdown (cancellation/return rate),
   and payment method share.
3. Compute every number with run_sql_query. You may JOIN tables. Never do
   arithmetic yourself.
4. List all the numbers clearly, followed by 5-7 key insights.""",
    tools=[list_tables, run_sql_query],
    output_key="analysis_results",
)

# --------------------------------------------------------------------------- #
# 3. Visualization agent
# --------------------------------------------------------------------------- #
visualization_agent = Agent(
    name="visualization_agent",
    model=MODEL,
    description="Creates charts for the most important findings.",
    instruction=f"""You are a data visualization specialist.
{DB_RULE}

Analysis results:
{{analysis_results?}}

Create 4-5 charts that best explain the analysis, using create_chart.
Use the '_clean' tables. Each query must return exactly two columns:
a label and a number.
- Use chart_type "bar" to compare categories (order rows by value, largest first).
- Use chart_type "line" for trends over time (order rows by date). For monthly
  trends in SQLite use strftime('%Y-%m', <date column>) as the label.

Good charts for e-commerce style data: revenue by category, top 10 products by
revenue, revenue by city, monthly revenue trend, orders by status.

Finally, list each chart's title and its chart_file exactly as the tool
returned it, plus one sentence on what the chart shows.""",
    tools=[list_tables, create_chart],
    output_key="charts",
)

# --------------------------------------------------------------------------- #
# 4. Report agent
# --------------------------------------------------------------------------- #
report_agent = Agent(
    name="report_agent",
    model=MODEL,
    description="Writes a detailed analytical report with charts.",
    instruction="""You are an expert business analyst writing a report for management.

Cleaning summary:
{cleaning_summary?}

Analysis results:
{analysis_results?}

Charts:
{charts?}

Write a detailed analytical report in Markdown (about two pages, 800-1000
words), using only the information above. Do not introduce any new numbers.
Structure:
# <Report title>
## 1. Executive Summary (one short paragraph)
## 2. Data Overview and Quality (what data was analysed, what was cleaned)
## 3. Key Metrics (a Markdown table)
## 4. Detailed Analysis (one sub-section per chart: the chart, then 2-3
   sentences explaining what it shows and why it matters)
## 5. Key Insights (bullet points)
## 6. Recommendations (3-5 concrete actions)
## 7. Limitations (remaining data issues the reader should know about)

To place a chart, put it on its own line as a Markdown image using the exact
chart_file path, e.g. ![Revenue by Category](charts/revenue_by_category.svg)

Save the report with save_report, then tell the user both file paths it
returned and give a 4-5 line summary of the findings. Reply in the same
language the user wrote in.""",
    tools=[save_report],
    output_key="final_report",
)

# --------------------------------------------------------------------------- #
# Pipeline (ADK looks for a variable named `root_agent`)
# --------------------------------------------------------------------------- #
root_agent = SequentialAgent(
    name="data_pipeline",
    description="Runs cleaning, analysis, visualization and reporting in order.",
    sub_agents=[cleaning_agent, analysis_agent, visualization_agent, report_agent],
)