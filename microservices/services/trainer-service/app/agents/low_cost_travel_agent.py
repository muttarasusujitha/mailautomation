"""
Low-Cost Travel Agent
Finds the cheapest flight/bus tickets by analyzing price patterns across different times/dates.
"""
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional
import asyncio
from motor.motor_asyncio import AsyncIOMotorDatabase

from app import travel_supplier


class LowCostTravelAgent:
    """
    Intelligent agent that finds the absolute lowest-cost travel options.
    
    Features:
    1. Multi-date search (checks ±3 days around requested date)
    2. Early morning priority (flights 5am-8am usually cheaper)
    3. Time-based pricing analysis (overnight buses cheaper)
    4. Historical price tracking
    5. Auto-selects cheapest option
    """
    
    def __init__(self, db: AsyncIOMotorDatabase):
        self.db = db
        
        # Price patterns based on historical data
        self.flight_cheap_hours = [5, 6, 7, 22, 23]  # 5am-8am, 10pm-11pm
        self.bus_cheap_hours = [22, 23, 0, 1, 2]  # Overnight buses
        
    async def find_cheapest_flights(
        self,
        origin: str,
        destination: str,
        preferred_date: str,  # YYYY-MM-DD
        adults: int = 1,
        flexibility_days: int = 3,
        return_date: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Find the absolute cheapest flight by searching multiple dates and times.
        
        Args:
            origin: Origin IATA code (e.g., "DEL")
            destination: Destination IATA code (e.g., "BLR")
            preferred_date: Preferred departure date
            adults: Number of passengers
            flexibility_days: Search ±N days around preferred date
            return_date: Optional return date for round-trip
            
        Returns:
            {
                "cheapest_option": {...},
                "all_options": [...],
                "savings": amount saved vs average,
                "recommendation": "Book now" or "Wait for better price"
            }
        """
        
        print(f"🔍 Searching low-cost flights: {origin} → {destination}")
        
        # Generate date range to search
        base_date = datetime.strptime(preferred_date, "%Y-%m-%d")
        dates_to_search = []
        
        for offset in range(-flexibility_days, flexibility_days + 1):
            search_date = base_date + timedelta(days=offset)
            dates_to_search.append(search_date.strftime("%Y-%m-%d"))
        
        print(f"📅 Searching {len(dates_to_search)} dates: {dates_to_search[0]} to {dates_to_search[-1]}")
        
        # Search all dates in parallel
        search_tasks = []
        for date_str in dates_to_search:
            task = self._search_single_date(
                origin=origin,
                destination=destination,
                departure_date=date_str,
                return_date=return_date,
                adults=adults
            )
            search_tasks.append(task)
        
        # Wait for all searches to complete
        all_results = await asyncio.gather(*search_tasks, return_exceptions=True)
        
        # Flatten results
        all_flights = []
        for result in all_results:
            if isinstance(result, list):
                all_flights.extend(result)
            elif isinstance(result, Exception):
                print(f"⚠️ Search failed: {result}")
        
        if not all_flights:
            return {
                "success": False,
                "error": "No flights found for any date",
                "searched_dates": dates_to_search
            }
        
        # Analyze prices
        analysis = self._analyze_flight_prices(all_flights, preferred_date)
        
        # Save search to database for historical tracking
        await self._save_search_history(
            route=f"{origin}-{destination}",
            travel_type="flight",
            searched_at=datetime.utcnow(),
            cheapest_price=float(analysis["cheapest_option"]["total"]),
            average_price=analysis["average_price"],
            options_found=len(all_flights)
        )
        
        return analysis
    
    async def _search_single_date(
        self,
        origin: str,
        destination: str,
        departure_date: str,
        return_date: Optional[str],
        adults: int
    ) -> List[Dict[str, Any]]:
        """Search flights for a single date."""
        try:
            flights = await travel_supplier.search_amadeus_flights(
                origin_iata=origin,
                destination_iata=destination,
                departure_date=departure_date,
                return_date=return_date or "",
                adults=adults,
                currency_code="INR"
            )
            
            # Add metadata
            for flight in flights:
                flight["search_date"] = departure_date
                flight["is_early_morning"] = self._is_early_morning_flight(flight)
            
            return flights
            
        except Exception as e:
            print(f"❌ Search failed for {departure_date}: {e}")
            return []
    
    def _is_early_morning_flight(self, flight: Dict[str, Any]) -> bool:
        """Check if flight departs in early morning (usually cheaper)."""
        try:
            legs = flight.get("legs", [])
            if not legs:
                return False
            
            # Check first leg departure time
            departure = legs[0].get("departure", "")
            if not departure:
                return False
            
            # Parse time (format: 2024-01-15T05:30:00)
            dt = datetime.fromisoformat(departure.replace('Z', '+00:00'))
            hour = dt.hour
            
            return hour in self.flight_cheap_hours
            
        except:
            return False
    
    def _analyze_flight_prices(
        self,
        all_flights: List[Dict[str, Any]],
        preferred_date: str
    ) -> Dict[str, Any]:
        """
        Analyze all flight options and find the cheapest.
        
        Scoring factors:
        1. Total price (highest weight)
        2. Early morning bonus (-5% effective price)
        3. Preferred date bonus (-3% effective price)
        4. Direct flight bonus (-2% effective price)
        """
        
        # Sort by price
        sorted_flights = sorted(
            all_flights,
            key=lambda f: float(f.get("total", 999999))
        )
        
        if not sorted_flights:
            return {"success": False, "error": "No flights to analyze"}
        
        # Calculate statistics
        prices = [float(f.get("total", 0)) for f in sorted_flights if f.get("total")]
        average_price = sum(prices) / len(prices) if prices else 0
        min_price = min(prices) if prices else 0
        max_price = max(prices) if prices else 0
        
        # Find truly cheapest (considering all factors)
        best_flight = sorted_flights[0]
        
        # Apply scoring
        for flight in sorted_flights[:10]:  # Check top 10
            base_price = float(flight.get("total", 999999))
            effective_price = base_price
            
            # Early morning discount
            if flight.get("is_early_morning"):
                effective_price *= 0.95  # 5% bonus
            
            # Preferred date bonus
            if flight.get("search_date") == preferred_date:
                effective_price *= 0.97  # 3% bonus
            
            # Direct flight bonus
            legs = flight.get("legs", [])
            if legs and legs[0].get("stops", 1) == 0:
                effective_price *= 0.98  # 2% bonus
            
            flight["effective_price"] = effective_price
            
            # Update best if this is cheaper
            if effective_price < best_flight.get("effective_price", 999999):
                best_flight = flight
        
        # Calculate savings
        savings_amount = average_price - float(best_flight.get("total", 0))
        savings_percent = (savings_amount / average_price * 100) if average_price > 0 else 0
        
        # Recommendation logic
        recommendation = self._get_booking_recommendation(
            cheapest_price=float(best_flight.get("total", 0)),
            average_price=average_price,
            min_price=min_price
        )
        
        # Find early morning flights
        early_morning_flights = [f for f in sorted_flights if f.get("is_early_morning")]
        
        return {
            "success": True,
            "cheapest_option": best_flight,
            "all_options": sorted_flights[:20],  # Top 20 options
            "early_morning_options": early_morning_flights[:5],
            "statistics": {
                "total_found": len(all_flights),
                "average_price": round(average_price, 2),
                "min_price": min_price,
                "max_price": max_price,
                "price_range": max_price - min_price
            },
            "savings": {
                "amount": round(savings_amount, 2),
                "percent": round(savings_percent, 2),
                "comparison": f"₹{savings_amount:.2f} cheaper than average"
            },
            "recommendation": recommendation,
            "best_booking_tips": [
                "✈️ Early morning flights (5am-8am) are usually 10-15% cheaper",
                "📅 Tuesday/Wednesday departures typically cost less",
                "⏰ Book 6-8 weeks in advance for domestic flights",
                f"💡 This search found {len(early_morning_flights)} early morning options"
            ]
        }
    
    def _get_booking_recommendation(
        self,
        cheapest_price: float,
        average_price: float,
        min_price: float
    ) -> str:
        """Generate booking recommendation based on price analysis."""
        
        discount_percent = ((average_price - cheapest_price) / average_price * 100) if average_price > 0 else 0
        
        if cheapest_price <= min_price * 1.05:  # Within 5% of absolute minimum
            return "🟢 BOOK NOW - This is an excellent price!"
        elif discount_percent >= 20:
            return "🟢 BOOK NOW - 20%+ below average price"
        elif discount_percent >= 10:
            return "🟡 GOOD DEAL - Consider booking soon"
        else:
            return "🔴 WAIT - Prices may drop further"
    
    async def find_cheapest_buses(
        self,
        origin: str,
        destination: str,
        preferred_date: str,
        passengers: int = 1,
        flexibility_days: int = 2
    ) -> Dict[str, Any]:
        """
        Find cheapest bus tickets.
        
        Bus-specific logic:
        1. Overnight buses (10pm-3am) are usually cheaper
        2. Weekday travel is cheaper than weekends
        3. AC Sleeper is better value than AC Semi-Sleeper
        """
        
        print(f"🚌 Searching low-cost buses: {origin} → {destination}")
        
        # Import bus booking module
        from app import bus_booking
        
        # Generate dates to search
        base_date = datetime.strptime(preferred_date, "%Y-%m-%d")
        dates_to_search = []
        
        for offset in range(-flexibility_days, flexibility_days + 1):
            search_date = base_date + timedelta(days=offset)
            dates_to_search.append(search_date.strftime("%Y-%m-%d"))
        
        # Search all dates
        all_buses = []
        for date_str in dates_to_search:
            try:
                buses = await bus_booking.search_buses(
                    origin_city=origin,
                    destination_city=destination,
                    travel_date=date_str,
                    num_passengers=passengers
                )
                
                # Add metadata
                for bus in buses:
                    bus["search_date"] = date_str
                    bus["is_overnight"] = self._is_overnight_bus(bus)
                    bus["is_weekday"] = self._is_weekday(date_str)
                
                all_buses.extend(buses)
                
            except Exception as e:
                print(f"❌ Bus search failed for {date_str}: {e}")
        
        if not all_buses:
            return {
                "success": False,
                "error": "No buses found",
                "searched_dates": dates_to_search
            }
        
        # Analyze and find cheapest
        analysis = self._analyze_bus_prices(all_buses, preferred_date)
        
        # Save to history
        await self._save_search_history(
            route=f"{origin}-{destination}",
            travel_type="bus",
            searched_at=datetime.utcnow(),
            cheapest_price=float(analysis["cheapest_option"].get("fare", 0)),
            average_price=analysis["average_price"],
            options_found=len(all_buses)
        )
        
        return analysis
    
    def _is_overnight_bus(self, bus: Dict[str, Any]) -> bool:
        """Check if bus departs overnight (usually cheaper)."""
        try:
            departure_time = bus.get("departure_time", "")
            if not departure_time:
                return False
            
            # Parse time (format: "22:30" or "10:30 PM")
            if ":" in departure_time:
                hour = int(departure_time.split(":")[0])
                if "PM" in departure_time and hour != 12:
                    hour += 12
                elif "AM" in departure_time and hour == 12:
                    hour = 0
                
                return hour in self.bus_cheap_hours
            
            return False
            
        except:
            return False
    
    def _is_weekday(self, date_str: str) -> bool:
        """Check if date is a weekday (Mon-Thu)."""
        try:
            dt = datetime.strptime(date_str, "%Y-%m-%d")
            return dt.weekday() < 4  # 0=Monday, 3=Thursday
        except:
            return False
    
    def _analyze_bus_prices(
        self,
        all_buses: List[Dict[str, Any]],
        preferred_date: str
    ) -> Dict[str, Any]:
        """Analyze bus prices and find cheapest option."""
        
        # Sort by fare
        sorted_buses = sorted(
            all_buses,
            key=lambda b: float(b.get("fare", 999999))
        )
        
        if not sorted_buses:
            return {"success": False, "error": "No buses to analyze"}
        
        # Calculate statistics
        fares = [float(b.get("fare", 0)) for b in sorted_buses if b.get("fare")]
        average_fare = sum(fares) / len(fares) if fares else 0
        min_fare = min(fares) if fares else 0
        max_fare = max(fares) if fares else 0
        
        # Find truly cheapest (with scoring)
        best_bus = sorted_buses[0]
        
        for bus in sorted_buses[:10]:
            base_fare = float(bus.get("fare", 999999))
            effective_fare = base_fare
            
            # Overnight bonus
            if bus.get("is_overnight"):
                effective_fare *= 0.92  # 8% bonus
            
            # Weekday bonus
            if bus.get("is_weekday"):
                effective_fare *= 0.95  # 5% bonus
            
            # Sleeper bonus (better value)
            if "sleeper" in str(bus.get("bus_type", "")).lower():
                effective_fare *= 0.97  # 3% bonus
            
            bus["effective_fare"] = effective_fare
            
            if effective_fare < best_bus.get("effective_fare", 999999):
                best_bus = bus
        
        # Find overnight buses
        overnight_buses = [b for b in sorted_buses if b.get("is_overnight")]
        
        savings_amount = average_fare - float(best_bus.get("fare", 0))
        savings_percent = (savings_amount / average_fare * 100) if average_fare > 0 else 0
        
        return {
            "success": True,
            "cheapest_option": best_bus,
            "all_options": sorted_buses[:20],
            "overnight_options": overnight_buses[:5],
            "statistics": {
                "total_found": len(all_buses),
                "average_fare": round(average_fare, 2),
                "min_fare": min_fare,
                "max_fare": max_fare
            },
            "savings": {
                "amount": round(savings_amount, 2),
                "percent": round(savings_percent, 2)
            },
            "recommendation": self._get_booking_recommendation(
                cheapest_price=float(best_bus.get("fare", 0)),
                average_price=average_fare,
                min_price=min_fare
            ),
            "best_booking_tips": [
                "🌙 Overnight buses (10pm-3am) are usually 15-20% cheaper",
                "📅 Weekday travel (Mon-Thu) costs less than weekends",
                "🛏️ AC Sleeper offers better value than Semi-Sleeper",
                f"💡 Found {len(overnight_buses)} overnight options"
            ]
        }
    
    async def _save_search_history(
        self,
        route: str,
        travel_type: str,
        searched_at: datetime,
        cheapest_price: float,
        average_price: float,
        options_found: int
    ):
        """Save search to database for historical price tracking."""
        try:
            await self.db.low_cost_travel_searches.insert_one({
                "route": route,
                "travel_type": travel_type,
                "searched_at": searched_at,
                "cheapest_price": cheapest_price,
                "average_price": average_price,
                "options_found": options_found,
                "date": searched_at.strftime("%Y-%m-%d")
            })
        except Exception as e:
            print(f"⚠️ Failed to save search history: {e}")
    
    async def get_price_trend(
        self,
        route: str,
        travel_type: str,
        days: int = 30
    ) -> Dict[str, Any]:
        """
        Get historical price trends for a route.
        
        Helps answer: "When is the best time to book this route?"
        """
        
        cutoff_date = datetime.utcnow() - timedelta(days=days)
        
        history = await self.db.low_cost_travel_searches.find({
            "route": route,
            "travel_type": travel_type,
            "searched_at": {"$gte": cutoff_date}
        }).sort("searched_at", 1).to_list(length=100)
        
        if not history:
            return {
                "success": False,
                "error": "No historical data available for this route"
            }
        
        # Calculate trend
        prices = [h["cheapest_price"] for h in history]
        dates = [h["searched_at"].strftime("%Y-%m-%d") for h in history]
        
        avg_price = sum(prices) / len(prices)
        min_price = min(prices)
        max_price = max(prices)
        current_price = prices[-1]
        
        # Trend direction
        if len(prices) >= 7:
            recent_avg = sum(prices[-7:]) / 7
            older_avg = sum(prices[:-7]) / len(prices[:-7]) if len(prices) > 7 else avg_price
            
            if recent_avg < older_avg * 0.95:
                trend = "📉 DECREASING - Wait to book"
            elif recent_avg > older_avg * 1.05:
                trend = "📈 INCREASING - Book soon!"
            else:
                trend = "➡️ STABLE - No rush"
        else:
            trend = "➡️ STABLE - Insufficient data"
        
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
                "price_volatility": round(max_price - min_price, 2)
            },
            "trend": trend,
            "chart_data": {
                "dates": dates,
                "prices": prices
            },
            "recommendation": self._get_trend_recommendation(current_price, avg_price, min_price)
        }
    
    def _get_trend_recommendation(
        self,
        current_price: float,
        average_price: float,
        min_price: float
    ) -> str:
        """Generate recommendation based on price trends."""
        
        if current_price <= min_price * 1.1:  # Within 10% of historical minimum
            return "🟢 EXCELLENT TIME TO BOOK - Near historical low"
        elif current_price <= average_price * 0.9:  # 10% below average
            return "🟢 GOOD TIME TO BOOK - Below average price"
        elif current_price <= average_price * 1.1:  # Near average
            return "🟡 FAIR PRICE - Consider your urgency"
        else:
            return "🔴 WAIT IF POSSIBLE - Price is above average"


# Convenience functions
async def find_cheapest_flight(
    db: AsyncIOMotorDatabase,
    origin: str,
    destination: str,
    date: str,
    adults: int = 1,
    flexibility_days: int = 3
) -> Dict[str, Any]:
    """Quick function to find cheapest flight."""
    agent = LowCostTravelAgent(db)
    return await agent.find_cheapest_flights(
        origin=origin,
        destination=destination,
        preferred_date=date,
        adults=adults,
        flexibility_days=flexibility_days
    )


async def find_cheapest_bus(
    db: AsyncIOMotorDatabase,
    origin: str,
    destination: str,
    date: str,
    passengers: int = 1
) -> Dict[str, Any]:
    """Quick function to find cheapest bus."""
    agent = LowCostTravelAgent(db)
    return await agent.find_cheapest_buses(
        origin=origin,
        destination=destination,
        preferred_date=date,
        passengers=passengers
    )
