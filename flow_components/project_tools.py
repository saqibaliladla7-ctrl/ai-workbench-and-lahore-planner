import itertools
import json
import re
from calendar import month_name
from datetime import date, datetime, timedelta
from pathlib import Path


ROOT = Path(__file__).resolve().parent
REQUIRED_COLUMNS = {"ORDERDATE", "PRODUCTLINE", "SALES", "STATUS"}
MONTHS = {name.casefold(): number for number, name in enumerate(month_name) if name}
MONTHS.update({name[:3].casefold(): number for number, name in enumerate(month_name) if name})


def retrieve_excerpts(question: str, project: str, limit: int = 3) -> list[dict]:
    tokens = set(re.findall(r"[a-z0-9]+", question.casefold()))
    candidates = []
    for path in sorted((ROOT / "references").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        if project == "sales" and "sales" not in path.stem:
            continue
        if project == "travel" and "travel" not in path.stem:
            continue
        title = next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")), path.stem)
        paragraphs = [part.strip() for part in text.split("\n\n") if part.strip() and not part.lstrip().startswith("#")]
        scored = []
        for paragraph in paragraphs:
            words = set(re.findall(r"[a-z0-9]+", paragraph.casefold()))
            score = len(tokens & words)
            if score:
                scored.append((score, paragraph))
        if scored:
            excerpt = max(scored, key=lambda item: item[0])[1]
            candidates.append((max(score for score, _ in scored), title, excerpt, path.name))
    candidates.sort(key=lambda item: (-item[0], item[3]))
    return [
        {"title": title, "excerpt": excerpt[:900]}
        for _, title, excerpt, _ in candidates[:limit]
    ]


def _parse_date(value: object) -> date | None:
    text = str(value or "").strip()
    for pattern in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text[:10], pattern).date()
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _money(value: float) -> str:
    return f"${value:,.2f}".rstrip("0").rstrip(".")


def _requested_months(question: str, available: set[str]) -> list[str]:
    text = question.casefold()
    year_matches = re.findall(r"\b(?:19|20)\d{2}\b", text)
    year = year_matches[-1] if year_matches else None
    found = []
    for word in re.findall(r"[a-z]+", text):
        number = MONTHS.get(word) or MONTHS.get(word[:3])
        if number:
            found.append(number)
    found = list(dict.fromkeys(found))
    if not found:
        return []
    if len(found) == 1:
        month = found[0]
        matching = sorted(key for key in available if key.endswith(f"-{month:02d}") and (year is None or key.startswith(year)))
        return matching[-1:] if matching else [f"{year or '????'}-{month:02d}"]
    if year:
        return [f"{year}-{month:02d}" for month in found[-2:]]
    matching_years = sorted({key[:4] for key in available})
    for candidate_year in reversed(matching_years):
        keys = [f"{candidate_year}-{month:02d}" for month in found[-2:]]
        if all(key in available for key in keys):
            return keys
    return [f"????-{month:02d}" for month in found[-2:]]


def sales_tool(action: str, question: str, rows: list[dict], columns: list[str] | None = None) -> dict:
    actual_columns = columns or (list(rows[0].keys()) if rows else [])
    normalized_columns = {str(column).strip().upper() for column in actual_columns}
    missing = sorted(REQUIRED_COLUMNS - normalized_columns)
    if missing:
        return {
            "kind": "error",
            "title": "CSV needs more data",
            "summary": f"Missing required column(s): {', '.join(missing)}. Include ORDERDATE, PRODUCTLINE, SALES, and STATUS.",
            "rule": "Only rows with STATUS = Shipped are included.",
        }

    totals: dict[str, float] = {}
    product_totals: dict[str, dict[str, float]] = {}
    skipped = 0
    for row in rows:
        record = {str(key).strip().upper(): value for key, value in row.items() if key is not None}
        if str(record.get("STATUS", "")).strip().casefold() != "shipped":
            continue
        parsed_date = _parse_date(record.get("ORDERDATE"))
        try:
            amount = float(str(record.get("SALES", "")).replace("$", "").replace(",", "").strip())
        except ValueError:
            parsed_date = None
        if parsed_date is None:
            skipped += 1
            continue
        month = parsed_date.strftime("%Y-%m")
        product = str(record.get("PRODUCTLINE", "")).strip() or "(unspecified)"
        totals[month] = totals.get(month, 0) + amount
        product_totals.setdefault(month, {})[product] = product_totals.setdefault(month, {}).get(product, 0) + amount

    months = sorted(totals)
    if not months:
        return {
            "kind": "error",
            "title": "No shipped sales to chart",
            "summary": "No valid shipped rows were found. Check the ORDERDATE, SALES, and STATUS values in the CSV.",
            "rule": "Only rows with STATUS = Shipped are included.",
        }
    if action == "sales_monthly_trend":
        table = [{"month": month, "shipped_sales": round(totals[month], 2)} for month in months]
        return {
            "kind": "monthly",
            "title": "Monthly shipped-sales trend",
            "summary": f"Shipped sales totaled {_money(totals[months[-1]])} in {months[-1]}.",
            "rule": "Group ORDERDATE by calendar month and sum SALES where STATUS = Shipped; cancelled and other statuses are excluded.",
            "chart": {"labels": months, "values": [round(totals[month], 2) for month in months]},
            "table": table,
            "skipped_rows": skipped,
        }

    if len(months) < 2:
        return {
            "kind": "error",
            "title": "More months needed",
            "summary": "A product-line change needs shipped sales from at least two months. Add another month to the CSV.",
            "rule": "Only rows with STATUS = Shipped are included.",
        }
    requested = _requested_months(question, set(months))
    if requested and len(requested) == 1:
        target = requested[0]
        if target not in months:
            return {
                "kind": "error",
                "title": "Requested month not found",
                "summary": f"{target} is not present in the uploaded CSV. Upload an export that includes the requested month to compare.",
                "rule": "Only rows with STATUS = Shipped are included.",
            }
        prior = (datetime.strptime(target, "%Y-%m").date().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
        if prior not in totals:
            return {
                "kind": "error",
                "title": "Previous month not found",
                "summary": f"{prior} is not present in the uploaded CSV. Include both the requested month and its previous calendar month.",
                "rule": "Only rows with STATUS = Shipped are included.",
            }
        requested = [prior, target]
    selected = requested[-2:] if len(requested) >= 2 else months[-2:]
    if len(selected) != 2 or any(month not in totals for month in selected):
        return {
            "kind": "error",
            "title": "Requested month not found",
            "summary": f"The requested month(s) {', '.join(month for month in selected if month not in totals) or 'for comparison'} are missing from this CSV. Upload an export that includes them.",
            "rule": "Only rows with STATUS = Shipped are included.",
        }
    previous, current = selected
    products = sorted(set(product_totals[previous]) | set(product_totals[current]))
    table = []
    for product in products:
        before = product_totals[previous].get(product, 0)
        after = product_totals[current].get(product, 0)
        table.append({
            "product_line": product,
            "previous_sales": round(before, 2),
            "current_sales": round(after, 2),
            "change": round(after - before, 2),
        })
    declines = [row for row in table if row["change"] < 0]
    if declines:
        largest = min(declines, key=lambda row: row["change"])
        summary = (
            f"{largest['product_line']} had the largest decline: "
            f"{_money(abs(largest['change']))} lower from {previous} to {current}."
        )
    else:
        summary = f"No product line declined from {previous} to {current}."
    table.sort(key=lambda row: row["change"])
    return {
        "kind": "comparison",
        "title": f"Shipped sales by product line: {previous} vs {current}",
        "summary": summary,
        "rule": "For each month, sum SALES where STATUS = Shipped; change = current month minus previous month.",
        "chart": {
            "labels": [row["product_line"] for row in table],
            "previous_label": previous,
            "previous_values": [row["previous_sales"] for row in table],
            "current_label": current,
            "current_values": [row["current_sales"] for row in table],
        },
        "table": table,
        "skipped_rows": skipped,
    }


def _clock_minutes(text: str, fallback: int) -> int:
    matches = re.findall(r"\b(\d{1,2}):(\d{2})\s*(am|pm)?\b", text.casefold())
    if not matches:
        return fallback
    hour, minute, suffix = matches[0]
    hour, minute = int(hour), int(minute)
    if minute > 59 or hour > 23:
        return fallback
    if suffix == "pm" and hour < 12:
        hour += 12
    if suffix == "am" and hour == 12:
        hour = 0
    return hour * 60 + minute


def _parse_visit_date(question: str) -> date:
    iso = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", question)
    if iso:
        try:
            return date.fromisoformat(iso.group(1))
        except ValueError:
            pass
    named = re.search(r"\b(\d{1,2})\s+([A-Za-z]+)\s+(20\d{2})\b", question)
    if named:
        try:
            return datetime.strptime(" ".join(named.groups()), "%d %B %Y").date()
        except ValueError:
            try:
                return datetime.strptime(" ".join(named.groups()), "%d %b %Y").date()
            except ValueError:
                pass
    weekday_names = {name.casefold(): index for index, name in enumerate(("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"))}
    requested_weekday = next((name for name in weekday_names if re.search(rf"\b{name}\b", question, re.IGNORECASE)), None)
    if requested_weekday:
        today = date.today()
        delta = (weekday_names[requested_weekday] - today.weekday()) % 7
        return date.fromordinal(today.toordinal() + delta)
    return date.today()


def _format_clock(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def trip_tool(question: str) -> dict:
    data = json.loads((ROOT / "data" / "venues.json").read_text(encoding="utf-8"))
    venues = data["venues"]
    travel = data["travel_estimate"]
    visit_date = _parse_visit_date(question)
    weekday = visit_date.strftime("%A")
    start = _clock_minutes(question, 10 * 60)
    to_match = re.search(r"\bto\b", question, re.IGNORECASE)
    end = _clock_minutes(question[to_match.end():] if to_match else "", 14 * 60)
    if end <= start:
        end = 14 * 60

    budget_match = re.search(r"\b(?:pkr|rs\.?)\s*([\d,]+)", question, re.IGNORECASE)
    if not budget_match:
        budget_match = re.search(r"\bbudget(?:\s+of|\s+up\s+to)?\s*([\d,]+)", question, re.IGNORECASE)
    budget = int(budget_match.group(1).replace(",", "")) if budget_match else 2_000
    needs_indoor = bool(re.search(r"\b(indoor|inside)\b", question, re.IGNORECASE))

    lowered = question.casefold()
    interests = {
        word for word in ("history", "museum", "art", "architecture", "mosque", "heritage", "family", "animals", "nature")
        if word in lowered
    }
    preferred = [venue for venue in venues if venue["name"].casefold() in lowered]
    if preferred:
        preferred_ids = {venue["id"] for venue in preferred}
    else:
        preferred_ids = set()

    candidates = []
    for length in (3, 2):
        for route in itertools.permutations(venues, length):
            if needs_indoor and not any(venue["indoor"] for venue in route):
                continue
            current = start
            cost = 0
            schedule = []
            valid = True
            for index, venue in enumerate(route):
                travel_minutes = travel["minutes_between_stops"] if index else 0
                travel_cost = travel["fare_pkr_between_stops"] if index else 0
                current += travel_minutes
                open_start, open_end = [int(part.split(":")[0]) * 60 + int(part.split(":")[1]) for part in venue["hours"].split("-")]
                if weekday in venue["closed_weekdays"]:
                    valid = False
                    break
                visit_start = max(current, open_start)
                visit_end = visit_start + venue["visit_minutes"]
                if current > end or visit_end > min(open_end, end):
                    valid = False
                    break
                cost += venue["fee_pkr"] + travel_cost
                schedule.append({
                    "id": venue["id"],
                    "name": venue["name"],
                    "arrival": _format_clock(current),
                    "visit_start": _format_clock(visit_start),
                    "departure": _format_clock(visit_end),
                    "wait_minutes": visit_start - current,
                    "visit_minutes": venue["visit_minutes"],
                    "travel_from_previous_minutes": travel_minutes,
                    "travel_from_previous_pkr": travel_cost,
                    "entry_fee_pkr": venue["fee_pkr"],
                    "indoor": venue["indoor"],
                })
                current = visit_end
            if not valid or cost > budget:
                continue
            matched = sum(
                1 for venue in route
                if interests.intersection(tag.casefold() for tag in venue["tags"])
            )
            explicit = sum(1 for venue in route if venue["id"] in preferred_ids)
            candidates.append(((-explicit, -matched, -len(route), cost), schedule, cost, route))

    if not candidates:
        return {
            "kind": "error",
            "title": "No route fits those constraints",
            "summary": f"No two- or three-stop route fits {weekday}, {_format_clock(start)}–{_format_clock(end)}, and PKR {budget:,} per person. Try a larger budget, a longer time window, or another date.",
            "saved_estimate_notice": "Opening hours, fees, and travel times are saved demo estimates, not verified current information.",
            "rule": "The route must fit each stop's saved hours and duration, the requested window and budget, and any indoor-stop preference.",
        }
    candidates.sort(key=lambda item: item[0])
    _, schedule, cost, route = candidates[0]
    cards = [
        {
            "id": venue["id"],
            "name": venue["name"],
            "tags": venue["tags"],
            "hours": venue["hours"],
            "closed_weekdays": venue["closed_weekdays"],
            "fee_pkr": venue["fee_pkr"],
            "visit_minutes": venue["visit_minutes"],
            "note": venue["note"],
        }
        for venue in route
    ]
    return {
        "kind": "itinerary",
        "title": f"{weekday} Lahore day trip",
        "summary": f"{len(schedule)} stops fit the saved time and budget estimates. Estimated total: PKR {cost:,} per person.",
        "date": visit_date.isoformat(),
        "budget_pkr": budget,
        "estimated_total_pkr": cost,
        "window": {"start": _format_clock(start), "end": _format_clock(end)},
        "stops": schedule,
        "venue_cards": cards,
        "saved_estimate_notice": "Opening hours, fees, and travel times are saved demo estimates, not verified current information.",
        "rule": "Each stop is checked against its saved hours and duration. Travel time and fare between stops are included in the schedule and total.",
    }
