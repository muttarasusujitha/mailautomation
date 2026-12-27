"""
Low-Cost Travel Agent
Finds the cheapest flight/bus tickets by searching the dates around the requested one.
"""
import asyncio
import logging
from datetime import date as date_type, datetime, timedelta
from typing import Any, Dict, List, Optional

from motor.motor_asyncio import AsyncIOMotorDatabase

from app import travel_supplier

logger = logging.getLogger(__name__)

# Amadeus rate-limits bursts; a few searches at a time avoids silent 429 failures.
_MAX_PARALLEL_SEARCHES = 3
# A cheaper date must save at least this share of the fare to be worth moving the trip.
_WORTH_MOVING_PERCENT = 10.0
_MISSING_PRICE = float("inf")


def _price(value: Any) -> float:
    try:
        number = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return _MISSING_PRICE
    return number if number > 0 else _MISSING_PRICE


def _hour(value: Any) -> Optional[int]:
    """Hour of a time given as '2026-01-15T05:30:00', '22:30' or '10:30 PM'."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).hour
    except ValueError:
        pass
    try:
        clock = text.upper()
        hour = int(clock.split(":")[0])
    except ValueError:
        return None
    if "PM" in clock and hour != 12:
        hour += 12
    elif "AM" in clock and hour == 12:
        hour = 0
    return hour if 0 <= hour <= 23 else None


def _search_dates(preferred_date: str, flexibility_days: int, today: Optional[date_type] = None) -> List[str]:
    """Dates within ±flexibility of the preferred date, skipping days already past."""
    base = datetime.strptime(preferred_date, "%Y-%m-%d").date()
    today = today or datetime.utcnow().date()
    dates = []
    for offset in range(-flexibility_days, flexibility_days + 1):
        day = base + timedelta(days=offset)
        if day >= today:
            dates.append(day.isoformat())
    return dates


class LowCostTravelAgent:
    """
    Finds the lowest-cost travel option.

    1. Searches every date within ±N days of the requested date (past dates skipped).
    2. cheapest_option is always the lowest actual fare.
    3. recommended_option also weighs convenience (early morning, direct, the requested
       date) and is shown only when it differs from the cheapest.
    4. Savings are measured against the cheapest fare on the requested date.
    5. Each search is saved so price trends can be shown for the route.
    """

    def __init__(self, db: AsyncIOMotorDatabase):
        self.db = db
        self.flight_cheap_hours = [5, 6, 7, 22, 23]  # 5am-8am, 10pm-midnight
        self.bus_cheap_hours = [22, 23, 0, 1, 2]  # Overnight buses

    async def find_cheapest_flights(
        self,
        origin: str,
        destination: str,
        preferred_date: str,  # YYYY-MM-DD
        adults: int = 1,
        flexibility_days: int = 3,
        return_date: Optional[str] = None,
    ) -> Dict[str, Any]:
        origin, destination = origin.strip().upper(), destination.strip().upper()
        dates = _search_dates(preferred_date, flexibility_days)
        if not dates:
            return {"success": False, "error": "The requested date and every flexible date are in the past.",
                    "searched_dates": []}

        gate = asyncio.Semaphore(_MAX_PARALLEL_SEARCHES)

        async def one_date(day: str):
            async with gate:
                return day, await travel_supplier.search_amadeus_flights(
                    origin_iata=origin, destination_iata=destination, departure_date=day,
                    return_date=return_date or "", adults=adults, currency_code="INR")

        outcomes = await asyncio.gather(*(one_date(day) for day in dates), return_exceptions=True)
        flights, failed = [], []
        for day, outcome in zip(dates, outcomes):
            if isinstance(outcome, Exception):
                logger.warning("Flight search failed for %s %s-%s: %s", day, origin, destination, outcome)
                failed.append({"date": day, "error": str(outcome)[:300] or type(outcome).__name__})
                continue
            for flight in outcome[1]:
                # raw_offer stays server-side (see travel_supplier._flight_summary).
                flight = {key: value for key, value in flight.items() if key != "raw_offer"}
                legs = flight.get("legs") or [{}]
                hour = _hour(legs[0].get("departure"))
                flight["search_date"] = day
                flight["is_early_morning"] = hour in self.flight_cheap_hours
                flight["is_direct"] = bool(flight.get("legs")) and legs[0].get("stops", 1) == 0
                flight["price"] = _price(flight.get("total"))
                if flight["price"] != _MISSING_PRICE:
                    flights.append(flight)

        if not flights:
            return {"success": False, "searched_dates": dates, "failed_dates": failed,
                    "error": failed[0]["error"] if failed and len(failed) == len(dates)
                    else "No priced flights were found for any searched date."}

        analysis = self._analyze(flights, preferred_date, kind="flight")
        analysis.update(searched_dates=dates, failed_dates=failed)
        await self._save_search_history(
            route=f"{origin}-{destination}", travel_type="flight",
            cheapest_price=analysis["cheapest_option"]["price"],
            average_price=analysis["statistics"]["average_price"], options_found=len(flights))
        return analysis

    async def find_cheapest_buses(
        self,
        origin: str,
        destination: str,
        preferred_date: str,
        passengers: int = 1,
        flexibility_days: int = 2,
    ) -> Dict[str, Any]:
        from app import bus_booking

        dates = _search_dates(preferred_date, flexibility_days)
        if not dates:
            return {"success": False, "error": "The requested date and every flexible date are in the past.",
                    "searched_dates": []}
        buses, failed = [], []
        for day in dates:
            try:
                rows = await bus_booking.search_buses(
                    origin_city=origin, destination_city=destination, travel_date=day,
                    num_passengers=passengers)
            except Exception as exc:
                logger.warning("Bus search failed for %s %s-%s: %s", day, origin, destination, exc)
                failed.append({"date": day, "error": str(exc)[:300] or type(exc).__name__})
                continue
            for bus in rows:
                bus = dict(bus)
                fare = _price(bus.get("fare") or bus.get("total_price") or bus.get("price_per_seat"))
                if fare == _MISSING_PRICE:
                    continue
                bus.update(search_date=day, fare=fare, price=fare,
                           is_overnight=_hour(bus.get("departure_time")) in self.bus_cheap_hours,
                           is_weekday=self._is_weekday(day))
                buses.append(bus)

        if not buses:
            return {"success": False, "searched_dates": dates, "failed_dates": failed,
                    "error": failed[0]["error"] if failed and len(failed) == len(dates)
                    else "No priced buses were found for any searched date."}

        analysis = self._analyze(buses, preferred_date, kind="bus")
        analysis.update(searched_dates=dates, failed_dates=failed)
        sample = getattr(bus_booking, "USES_SAMPLE_DATA", False)
        if sample:
            # Sample fares are not real prices; never record them as price history.
            analysis["sample_data"] = True
            analysis["warning"] = ("Bus results are sample data. No bus booking supplier is connected, "
                                   "so these fares and operators are not real.")
        else:
            await self._save_search_history(
                route=f"{origin.strip().upper()}-{destination.strip().upper()}", travel_type="bus",
                cheapest_price=analysis["cheapest_option"]["price"],
                average_price=analysis["statistics"]["average_price"], options_found=len(buses))
        return analysis

    def _convenience_price(self, option: Dict[str, Any], preferred_date: str, kind: str) -> float:
        """Fare with small credits for convenience; used only for recommended_option."""
        value = option["price"]
        if kind == "flight":
            if option.get("is_early_morning"):
                value *= 0.95
            if option.get("is_direct"):
                value *= 0.98
        else:
            if option.get("is_overnight"):
                value *= 0.92
            if "sleeper" in str(option.get("bus_type", "")).lower():
                value *= 0.97
        if option.get("search_date") == preferred_date:
            value *= 0.97
        return value

    def _analyze(self, options: List[Dict[str, Any]], preferred_date: str, kind: str) -> Dict[str, Any]:
        # Ties go to the requested date, then the earlier date.
        ranked = sorted(options, key=lambda o: (o["price"], o.get("search_date") != preferred_date,
                                                o.get("search_date", "")))
        cheapest = ranked[0]
        recommended = min(ranked[:10], key=lambda o: self._convenience_price(o, preferred_date, kind))
        prices = [o["price"] for o in ranked]
        average = sum(prices) / len(prices)
        on_date = [o["price"] for o in ranked if o.get("search_date") == preferred_date]

        if on_date:
            baseline, basis = min(on_date), "the cheapest fare on your requested date"
        else:
            baseline, basis = average, "the average of all fares found (none on your requested date)"
        saved = max(0.0, baseline - cheapest["price"])
        percent = saved / baseline * 100 if baseline else 0.0

        if on_date and saved == 0:
            recommendation = "🟢 YOUR DATE IS THE CHEAPEST - book your requested date"
        elif percent >= _WORTH_MOVING_PERCENT:
            recommendation = (f"🟢 BOOK {cheapest.get('search_date')} - "
                              f"{percent:.0f}% cheaper than {'your date' if on_date else 'average'}")
        else:
            recommendation = "🟡 SMALL DIFFERENCE - book whichever date suits the trainer"

        stats_key = "average_price" if kind == "flight" else "average_fare"
        result = {
            "success": True,
            "cheapest_option": cheapest,
            "recommended_option": recommended if recommended is not cheapest else None,
            "all_options": ranked[:20],
            "statistics": {
                "total_found": len(ranked),
                "average_price": round(average, 2),
                "min_price": prices[0],
                "max_price": prices[-1],
                "price_range": round(prices[-1] - prices[0], 2),
                "requested_date_cheapest": min(on_date) if on_date else None,
            },
            "savings": {
                "amount": round(saved, 2),
                "percent": round(percent, 2),
                "basis": basis,
                "comparison": f"₹{saved:.0f} cheaper than {basis}",
            },
            "recommendation": recommendation,
        }
        result["statistics"][stats_key] = result["statistics"]["average_price"]
        if kind == "flight":
            early = [o for o in ranked if o.get("is_early_morning")]
            result["early_morning_options"] = early[:5]
            result["best_booking_tips"] = [
                "✈️ Early morning (5am-8am) and late-night flights are often cheaper",
                "📅 Tuesday/Wednesday departures typically cost less",
                "⏰ Book 6-8 weeks in advance for domestic flights",
                f"💡 This search found {len(early)} early morning options",
            ]
        else:
            overnight = [o for o in ranked if o.get("is_overnight")]
            result["overnight_options"] = overnight[:5]
            result["best_booking_tips"] = [
                "🌙 Overnight buses (10pm-3am) save a hotel night",
                "📅 Weekday travel (Mon-Thu) usually costs less than weekends",
                "🛏️ AC Sleeper is often better value than Semi-Sleeper",
                f"💡 Found {len(overnight)} overnight options",
            ]
        return result

    def _is_weekday(self, date_str: str) -> bool:
        """Mon-Thu."""
        try:
            return datetime.strptime(date_str, "%Y-%m-%d").weekday() < 4
        except ValueError:
            return False

    async def _save_search_history(self, route: str, travel_type: str, cheapest_price: float,
                                   average_price: float, options_found: int):
        """Save one search for price trends. Never fails the search."""
        searched_at = datetime.utcnow()
        try:
            await self.db.low_cost_travel_searches.insert_one({
                "route": route,
                "travel_type": travel_type,
                "searched_at": searched_at,
                "cheapest_price": cheapest_price,
                "average_price": average_price,
                "options_found": options_found,
                "date": searched_at.strftime("%Y-%m-%d"),
            })
        except Exception as exc:
            logger.warning("Could not save low-cost travel search history: %s", exc)

    async def get_price_trend(self, route: str, travel_type: str, days: int = 30) -> Dict[str, Any]:
        """Price trend for a route, from earlier searches."""
        cutoff_date = datetime.utcnow() - timedelta(days=days)
        history = await self.db.low_cost_travel_searches.find({
            "route": route.strip().upper(),
            "travel_type": travel_type,
            "searched_at": {"$gte": cutoff_date},
        }).sort("searched_at", 1).to_list(length=100)

        if not history:
            return {"success": False, "error": "No historical data available for this route"}

        prices = [h["cheapest_price"] for h in history]
        dates = [h["searched_at"].strftime("%Y-%m-%d") for h in history]
        avg_price = sum(prices) / len(prices)
        min_price, max_price, current_price = min(prices), max(prices), prices[-1]

        # Compare the last 7 searches with the ones before them.
        if len(prices) > 7:
            recent_avg = sum(prices[-7:]) / 7
            older_avg = sum(prices[:-7]) / len(prices[:-7])
            if recent_avg < older_avg * 0.95:
                trend = "📉 DECREASING - prices are falling"
            elif recent_avg > older_avg * 1.05:
                trend = "📈 INCREASING - book soon"
            else:
                trend = "➡️ STABLE"
        else:
            trend = "➡️ NOT ENOUGH DATA - needs more than 7 searches of this route"

        return {
            "success": True,
            "route": route,
            "travel_type": travel_type,
            "period": f"Last {days} days",
            "data_points": len(history),
            "statistics": {
                "current_price": current_price,
                "average_price": round(avg_price, 2),
                "lowest_price": min_price,
                "highest_price": max_price,
                "price_volatility": round(max_price - min_price, 2),
            },
            "trend": trend,
            "chart_data": {"dates": dates, "prices": prices},
            "recommendation": self._get_trend_recommendation(current_price, avg_price, min_price),
        }

    def _get_trend_recommendation(self, current_price: float, average_price: float, min_price: float) -> str:
        if current_price <= min_price * 1.1:
            return "🟢 EXCELLENT TIME TO BOOK - Near historical low"
        if current_price <= average_price * 0.9:
            return "🟢 GOOD TIME TO BOOK - Below average price"
        if current_price <= average_price * 1.1:
            return "🟡 FAIR PRICE - Consider your urgency"
        return "🔴 WAIT IF POSSIBLE - Price is above average"


async def find_cheapest_flight(
    db: AsyncIOMotorDatabase,
    origin: str,
    destination: str,
    date: str,
    adults: int = 1,
    flexibility_days: int = 3,
) -> Dict[str, Any]:
    agent = LowCostTravelAgent(db)
    return await agent.find_cheapest_flights(
        origin=origin, destination=destination, preferred_date=date,
        adults=adults, flexibility_days=flexibility_days)


async def find_cheapest_bus(
    db: AsyncIOMotorDatabase,
    origin: str,
    destination: str,
    date: str,
    passengers: int = 1,
    flexibility_days: int = 2,
) -> Dict[str, Any]:
    agent = LowCostTravelAgent(db)
    return await agent.find_cheapest_buses(
        origin=origin, destination=destination, preferred_date=date,
        passengers=passengers, flexibility_days=flexibility_days)
