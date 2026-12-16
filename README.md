# AI Workbench + Lahore Day-Trip Planner

A two-project course prototype with one simple web page and one Langflow agent:

- **Sales Analysis Workbench** reads an uploaded CSV, calculates shipped-sales trends or product-line changes, and draws a chart. An optional Exa search adds public retail context without changing the CSV calculations.
- **Lahore Day-Trip Planner** proposes a timed, budget-aware route from six saved venue cards. Optional web search can look for current public visiting information.

The browser sends form data to the FastAPI backend. The backend forwards one JSON request to Langflow. On the Langflow canvas, one custom component retrieves reference excerpts, makes exactly one Gemini call to select an action, runs the relevant deterministic project tool, and optionally makes at most one Exa search. The tool result and reference titles are returned as JSON.

> **Important:** Venue hours, entry fees, and travel estimates are fictional demo data, not current visitor advice. Verify current details before travelling. The sample sales CSV is fictional.

## Run locally

1. Install Python 3.10+ and [Langflow](https://docs.langflow.org/).
2. Copy `.env.example` to `.env`. Add a Gemini API key and, if using search, an Exa API key. Keep `.env` private.
3. Start Langflow with the custom component directory loaded and the provider keys available to its process:

   ```bash
   set -a; . ./.env; set +a
   LANGFLOW_COMPONENTS_PATH=./flow_components langflow run
   ```

   In PowerShell, set `$env:GOOGLE_API_KEY` and `$env:EXA_API_KEY` (if using search), then `$env:LANGFLOW_COMPONENTS_PATH="./flow_components"` before running `langflow run`. The backend automatically reads the root `.env` file.
4. On the Langflow canvas, create a flow with **Chat Input → Project Agent → Chat Output**. Select **Project Agent** from the custom components list. Set Chat Output to accept the component's Message output. Save the flow, then copy its flow ID and a Langflow API key into `.env` as `LANGFLOW_FLOW_ID` and `LANGFLOW_API_KEY`.
5. In Langflow's environment/settings, configure `GOOGLE_API_KEY` and (for search) `EXA_API_KEY`. The component uses Gemini Flash-Lite and Exa's lite search endpoint.
6. In a second terminal:

   ```bash
   cd backend
   python -m venv .venv
   source .venv/bin/activate       # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   uvicorn main:app --reload
   ```

7. Open <http://127.0.0.1:8000>. Try the included sample CSV, ask for a monthly trend or product-line decline, and then try the itinerary tab. Turn on web search only when public context is needed.

## Environment

| Variable | Used by | Purpose |
|---|---|---|
| `LANGFLOW_URL` | Backend | Langflow server base URL, default `http://127.0.0.1:7860` |
| `LANGFLOW_FLOW_ID` | Backend | Saved flow ID |
| `LANGFLOW_API_KEY` | Backend | Langflow API access key |
| `GOOGLE_API_KEY` | Langflow | One Gemini generation per submission |
| `EXA_API_KEY` | Langflow | Optional single Exa search per submission |

The backend sends `input_value` as a JSON-encoded string, as required by the Langflow v1 API. It supports the documented `outputs[0].outputs[0].results.message.text` response path and surfaces configuration, network, and flow errors rather than fabricating a result.

## Project files

- `backend/` — FastAPI endpoint and accessible single-page UI.
- `flow_components/project_agent.py` — Langflow custom component (RAG, one model action choice, tools, optional search).
- `flow_components/references/` — source notes used by keyword-based retrieval; returned titles appear in the UI.
- `flow_components/data/venues.json` — six fictionalized demo venue cards and saved-estimate routing assumptions.
- `sample_data/sales_demo.csv` — fictional multi-month CSV including a cancelled order.
- `tests/` — focused tests for request validation and CSV calculations.

## Submission and safety notes

This repository is public as required by the course. Never commit API keys, `.env`, or real customer sales data. The app does not send CSV rows to Gemini or Exa; rows are sent only to your configured Langflow instance, where the deterministic sales tool calculates the chart data. Search queries are intended for public information only.
