"""Low-cost travel agent: real cheapest fare, honest savings, sample bus data never recorded."""
import asyncio
from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

from app.agents import low_cost_travel_agent as agent_module
from app.agents.low_cost_travel_agent import LowCostTravelAgent, _search_dates


def _db():
    db = MagicMock()
    db.low_cost_travel_searches.insert_one = AsyncMock()
    return db


def _flight(total, hour, stops=0):
    return {"total": str(total), "legs": [{"departure": f"2099-01-01T{hour:02d}:00:00", "stops": stops}],
            "raw_offer": {"secret": "stays server-side"}}


def _future(days):
    return (datetime.utcnow().date() + timedelta(days=days)).isoformat()


def test_search_dates_skip_days_in_the_past():
    assert _search_dates("2030-01-10", 2, today=date(2030, 1, 9)) == [
        "2030-01-09", "2030-01-10", "2030-01-11", "2030-01-12"]


def test_cheapest_option_is_the_lowest_fare_and_savings_compare_with_the_requested_date():
    preferred = _future(10)
    cheaper_day = _future(9)
    fares = {
        preferred: [_flight(6000, 14), _flight(5200, 6)],
        cheaper_day: [_flight(4000, 15, stops=1)],
    }

    async def search(**kwargs):
        return fares.get(kwargs["departure_date"], [])

    db = _db()
    with patch.object(agent_module.travel_supplier, "search_amadeus_flights", side_effect=search):
        result = asyncio.run(LowCostTravelAgent(db).find_cheapest_flights("del", "blr", preferred, flexibility_days=1))

    assert result["success"] is True  # the old code raised KeyError('average_price') here
    assert result["cheapest_option"]["price"] == 4000
    assert result["cheapest_option"]["search_date"] == cheaper_day
    assert "raw_offer" not in result["cheapest_option"]
    # 4000 vs 5200 (cheapest on the requested date), not vs the average of all fares
    assert result["savings"]["amount"] == 1200
    assert result["savings"]["percent"] == round(1200 / 5200 * 100, 2)
    assert result["statistics"]["requested_date_cheapest"] == 5200
    assert result["recommendation"].startswith(f"🟢 BOOK {cheaper_day}")
    assert result["recommended_option"] is None  # 23% cheaper beats every convenience credit
    saved = db.low_cost_travel_searches.insert_one.await_args.args[0]
    assert saved["route"] == "DEL-BLR" and saved["cheapest_price"] == 4000


def test_a_slightly_dearer_convenient_flight_is_recommended_but_never_called_cheapest():
    preferred = _future(10)
    fares = {preferred: [_flight(5200, 6)], _future(9): [_flight(4900, 15, stops=1)]}

    async def search(**kwargs):
        return fares.get(kwargs["departure_date"], [])

    with patch.object(agent_module.travel_supplier, "search_amadeus_flights", side_effect=search):
        result = asyncio.run(LowCostTravelAgent(_db()).find_cheapest_flights("DEL", "BLR", preferred, flexibility_days=1))
    assert result["cheapest_option"]["price"] == 4900
    # 5200 on the requested date, early morning and direct
    assert result["recommended_option"]["price"] == 5200
    assert result["recommendation"].startswith("🟡 SMALL DIFFERENCE")


def test_failed_dates_are_reported_not_silently_dropped():
    preferred = _future(10)

    async def search(**kwargs):
        if kwargs["departure_date"] != preferred:
            raise RuntimeError("Amadeus rate limit")
        return [_flight(5000, 9)]

    with patch.object(agent_module.travel_supplier, "search_amadeus_flights", side_effect=search):
        result = asyncio.run(LowCostTravelAgent(_db()).find_cheapest_flights("DEL", "BLR", preferred, flexibility_days=1))
    assert result["success"] is True
    assert [item["date"] for item in result["failed_dates"]] == [_future(9), _future(11)]
    assert result["recommendation"].startswith("🟢 YOUR DATE IS THE CHEAPEST")


def test_amadeus_searches_are_limited_to_three_at_a_time():
    running = {"now": 0, "peak": 0}

    async def search(**kwargs):
        running["now"] += 1
        running["peak"] = max(running["peak"], running["now"])
        await asyncio.sleep(0.01)
        running["now"] -= 1
        return [_flight(5000, 9)]

    with patch.object(agent_module.travel_supplier, "search_amadeus_flights", side_effect=search):
        asyncio.run(LowCostTravelAgent(_db()).find_cheapest_flights("DEL", "BLR", _future(20), flexibility_days=7))
    assert running["peak"] == 3


def test_sample_bus_fares_are_flagged_and_not_saved_as_price_history():
    db = _db()
    result = asyncio.run(LowCostTravelAgent(db).find_cheapest_buses("Bangalore", "Chennai", _future(10),
                                                                    flexibility_days=1))
    assert result["success"] is True
    assert result["sample_data"] is True
    assert "sample data" in result["warning"]
    assert len(result["searched_dates"]) == 3  # flexibility is used, not ignored
    assert result["cheapest_option"]["price"] < 999999  # the old code priced every sample bus at 999999
    db.low_cost_travel_searches.insert_one.assert_not_awaited()
