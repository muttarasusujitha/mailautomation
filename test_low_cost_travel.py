"""
Test Low-Cost Travel Agent
"""
import requests
import json

BASE_URL = "http://localhost:8003/api/v1/admin/travel"

def test_low_cost_flights():
    """Test low-cost flight search"""
    print("🔍 Testing Low-Cost Flight Search...")
    print("-" * 60)
    
    params = {
        "origin": "DEL",
        "destination": "BLR",
        "date": "2024-02-15",
        "adults": 1,
        "flexibility": 3
    }
    
    response = requests.get(f"{BASE_URL}/flights/search/low-cost", params=params)
    
    if response.status_code == 200:
        data = response.json()
        
        if data.get("success"):
            cheapest = data["cheapest_option"]
            savings = data["savings"]
            stats = data["statistics"]
            
            print("✅ SUCCESS!")
            print(f"\n🏆 Cheapest Option:")
            print(f"   Price: ₹{cheapest.get('total', 'N/A')}")
            print(f"   Date: {cheapest.get('search_date', 'N/A')}")
            print(f"   Early Morning: {'✈️ Yes' if cheapest.get('is_early_morning') else '❌ No'}")
            
            print(f"\n💰 Savings:")
            print(f"   Amount: ₹{savings['amount']}")
            print(f"   Percent: {savings['percent']}%")
            print(f"   {savings['comparison']}")
            
            print(f"\n📊 Statistics:")
            print(f"   Total Found: {stats['total_found']}")
            print(f"   Average: ₹{stats['average_price']}")
            print(f"   Min: ₹{stats['min_price']}")
            print(f"   Max: ₹{stats['max_price']}")
            
            print(f"\n{data['recommendation']}")
            
            print(f"\n💡 Booking Tips:")
            for tip in data.get('best_booking_tips', []):
                print(f"   {tip}")
        else:
            print(f"❌ Failed: {data.get('error', 'Unknown error')}")
    else:
        print(f"❌ HTTP {response.status_code}: {response.text}")
    
    print("\n" + "=" * 60 + "\n")


def test_low_cost_buses():
    """Test low-cost bus search"""
    print("🔍 Testing Low-Cost Bus Search...")
    print("-" * 60)
    
    params = {
        "origin": "Bangalore",
        "destination": "Chennai",
        "date": "2024-02-15",
        "passengers": 1,
        "flexibility": 2
    }
    
    response = requests.get(f"{BASE_URL}/buses/search/low-cost", params=params)
    
    if response.status_code == 200:
        data = response.json()
        
        if data.get("success"):
            cheapest = data["cheapest_option"]
            savings = data["savings"]
            stats = data["statistics"]
            
            print("✅ SUCCESS!")
            print(f"\n🏆 Cheapest Option:")
            print(f"   Fare: ₹{cheapest.get('fare', 'N/A')}")
            print(f"   Date: {cheapest.get('search_date', 'N/A')}")
            print(f"   Time: {cheapest.get('departure_time', 'N/A')}")
            print(f"   Overnight: {'🌙 Yes' if cheapest.get('is_overnight') else '❌ No'}")
            print(f"   Weekday: {'📅 Yes' if cheapest.get('is_weekday') else '❌ No'}")
            
            print(f"\n💰 Savings:")
            print(f"   Amount: ₹{savings['amount']}")
            print(f"   Percent: {savings['percent']}%")
            
            print(f"\n📊 Statistics:")
            print(f"   Total Found: {stats['total_found']}")
            print(f"   Average: ₹{stats.get('average_fare', 'N/A')}")
            print(f"   Min: ₹{stats.get('min_fare', 'N/A')}")
            print(f"   Max: ₹{stats.get('max_fare', 'N/A')}")
            
            print(f"\n{data['recommendation']}")
            
            print(f"\n💡 Booking Tips:")
            for tip in data.get('best_booking_tips', []):
                print(f"   {tip}")
        else:
            print(f"❌ Failed: {data.get('error', 'Unknown error')}")
    else:
        print(f"❌ HTTP {response.status_code}: {response.text}")
    
    print("\n" + "=" * 60 + "\n")


def test_price_trend():
    """Test price trend analysis"""
    print("🔍 Testing Price Trend Analysis...")
    print("-" * 60)
    
    params = {
        "route": "DEL-BLR",
        "type": "flight",
        "days": 30
    }
    
    response = requests.get(f"{BASE_URL}/travel/price-trend", params=params)
    
    if response.status_code == 200:
        data = response.json()
        
        if data.get("success"):
            stats = data["statistics"]
            
            print("✅ SUCCESS!")
            print(f"\n📊 Price Trend ({data['period']}):")
            print(f"   Data Points: {data['data_points']}")
            print(f"   Current: ₹{stats['current_price']}")
            print(f"   Average: ₹{stats['average_price']}")
            print(f"   Lowest: ₹{stats['lowest_price']}")
            print(f"   Highest: ₹{stats['highest_price']}")
            print(f"   Volatility: ₹{stats['price_volatility']}")
            
            print(f"\n{data['trend']}")
            print(f"{data['recommendation']}")
        else:
            print(f"ℹ️ {data.get('error', 'No historical data')}")
    else:
        print(f"❌ HTTP {response.status_code}: {response.text}")
    
    print("\n" + "=" * 60 + "\n")


if __name__ == "__main__":
    print("\n" + "=" * 60)
    print("🚀 Low-Cost Travel Agent - Test Suite")
    print("=" * 60 + "\n")
    
    try:
        # Test flights
        test_low_cost_flights()
        
        # Test buses
        test_low_cost_buses()
        
        # Test price trend
        test_price_trend()
        
        print("✅ All tests completed!")
        
    except Exception as e:
        print(f"❌ Test failed: {e}")
        import traceback
        traceback.print_exc()
