import json
import os
import re
import sys
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request

from langflow.custom import Component
from langflow.io import MessageTextInput, Output
from langflow.schema import Message

COMPONENT_DIR = str(Path(__file__).resolve().parent)
if COMPONENT_DIR not in sys.path:
    sys.path.insert(0, COMPONENT_DIR)

from project_tools import retrieve_excerpts, sales_tool, trip_tool


class ProjectAgent(Component):
    display_name = "Project Agent (one model call)"
    description = "Retrieves project notes, selects one action with Gemini, runs it, and optionally searches Exa once."
    icon = "bot"
    name = "ProjectAgent"

    inputs = [
        MessageTextInput(
            name="payload",
            display_name="JSON request",
            info="Connect Chat Input. The text must be JSON with project and question fields.",
            required=True,
        )
    ]
    outputs = [Output(display_name="JSON result", name="result", method="run_agent")]

    def run_agent(self) -> Message:
        try:
            request = json.loads(self.payload)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError("Chat Input must contain a JSON-encoded request object.") from exc
        if not isinstance(request, dict):
            raise ValueError("The Langflow request must be a JSON object.")

        project = request.get("project")
        question = str(request.get("question", "")).strip()
        if project not in {"sales", "travel"} or not question:
            raise ValueError("Request needs project='sales' or 'travel' and a non-empty question.")
        excerpts = retrieve_excerpts(question, project)
        action_decision = self._choose_action(project, question, request.get("columns", []), excerpts, bool(request.get("search_enabled")))
        action = action_decision["action"]

        if project == "sales":
            if action == "unsupported":
                if re.search(r"\bprofit\b", question, re.IGNORECASE):
                    tool_result = {
                        "kind": "error",
                        "title": "Profit cannot be calculated from this export",
                        "summary": "This CSV has sales but no cost column. Add unit cost or total cost before asking for profit.",
                        "rule": "The supplied sample metric is shipped SALES, not profit.",
                    }
                else:
                    tool_result = {
                        "kind": "error",
                        "title": "Request not supported",
                        "summary": "Ask for a monthly shipped-sales trend or a product-line comparison.",
                        "rule": "Only rows with STATUS = Shipped are included.",
                    }
            elif action in {"sales_monthly_trend", "sales_product_comparison"}:
                tool_result = sales_tool(
                    action,
                    question,
                    request.get("rows", []),
                    request.get("columns", []),
                )
            else:
                raise ValueError(f"Action {action!r} is not available for the sales project.")
        else:
            if action != "trip_plan":
                raise ValueError(f"Action {action!r} is not available for the travel project.")
            tool_result = trip_tool(question)

        market_context = None
        search_message = None
        search_query = action_decision.get("search_query", "").strip()
        if request.get("search_enabled") and search_query:
            try:
                market_context = self._search(search_query)
                if not market_context:
                    search_message = "Search returned no public results."
            except (urllib.error.URLError, TimeoutError, ValueError) as exc:
                search_message = f"Web search unavailable: {exc}"
        elif request.get("search_enabled"):
            search_message = "No public-information search was selected for this request."

        result = {
            "tool_action": action,
            "tool_result": tool_result,
            "sources": [item["title"] for item in excerpts],
            "retrieved_excerpts": excerpts,
            "market_context": market_context,
            "search_message": search_message,
        }
        return Message(text=json.dumps(result, ensure_ascii=False))

    def _choose_action(self, project: str, question: str, columns: list, excerpts: list, search_enabled: bool) -> dict:
        api_key = os.getenv("GOOGLE_API_KEY", "").strip()
        if not api_key:
            raise ValueError("GOOGLE_API_KEY is missing from the Langflow environment.")
        allowed = (
            ["sales_monthly_trend", "sales_product_comparison", "unsupported"]
            if project == "sales"
            else ["trip_plan"]
        )
        prompt = {
            "task": "Choose exactly one project action. Do not calculate results; tools calculate them.",
            "project": project,
            "allowed_actions": allowed,
            "user_request": question,
            "csv_column_names_only": columns if project == "sales" else [],
            "retrieved_reference_excerpts": excerpts,
            "search_enabled_by_user": search_enabled,
            "instructions": [
                "For a sales request about month-over-month or product-line change, choose sales_product_comparison.",
                "For a sales request asking for a trend over months, choose sales_monthly_trend.",
                "For profit or other unsupported metrics, choose unsupported.",
                "For a Lahore itinerary request, choose trip_plan.",
                "Create search_query only if search is enabled AND the user explicitly requests public, current, or official information.",
                "Search query must contain only generic public terms. Never include uploaded row values or personal information.",
                "Return JSON only, with keys action, reason, search_query. Use an empty search_query when no search is needed.",
            ],
        }
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-2.0-flash-lite:generateContent?key=" + urllib.parse.quote(api_key, safe="")
        )
        body = json.dumps({
            "contents": [{"parts": [{"text": json.dumps(prompt, ensure_ascii=False)}]}],
            "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
        }).encode("utf-8")
        request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                response_data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:400]
            raise ValueError(f"Gemini action selection failed (HTTP {exc.code}): {detail}") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise ValueError(f"Could not get an action from Gemini: {exc}") from exc
        try:
            answer = response_data["candidates"][0]["content"]["parts"][0]["text"]
            decision = json.loads(answer)
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("Gemini did not return the required action JSON.") from exc
        if not isinstance(decision, dict) or decision.get("action") not in allowed:
            raise ValueError("Gemini returned an action that is not allowed for this project.")
        search_query = decision.get("search_query", "")
        if not isinstance(search_query, str):
            raise ValueError("Gemini returned an invalid search query.")
        return {"action": decision["action"], "search_query": search_query[:240]}

    def _search(self, query: str) -> list[dict]:
        api_key = os.getenv("EXA_API_KEY", "").strip()
        if not api_key:
            raise ValueError("EXA_API_KEY is not configured in Langflow.")
        body = json.dumps({
            "query": query,
            "type": "lite",
            "numResults": 3,
            "contents": {"highlights": True},
        }).encode("utf-8")
        request = urllib.request.Request(
            "https://api.exa.ai/search",
            data=body,
            headers={"x-api-key": api_key, "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise ValueError(f"Exa search failed (HTTP {exc.code}): {detail}") from exc
        results = []
        for item in data.get("results", [])[:3]:
            highlights = item.get("highlights") or []
            results.append({
                "title": item.get("title") or "Untitled result",
                "url": item.get("url", ""),
                "excerpt": " ".join(highlights)[:700] or item.get("text", "")[:700],
            })
        return results
