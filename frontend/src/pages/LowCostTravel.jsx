import React, { useState } from 'react';
import { Search, TrendingDown, Calendar, Clock, DollarSign, Info } from 'lucide-react';
import './LowCostTravel.css';

const LowCostTravel = () => {
  const [searchType, setSearchType] = useState('flight'); // 'flight' or 'bus'
  const [origin, setOrigin] = useState('');
  const [destination, setDestination] = useState('');
  const [date, setDate] = useState('');
  const [passengers, setPassengers] = useState(1);
  const [flexibility, setFlexibility] = useState(3);
  
  const [loading, setLoading] = useState(false);
  const [results, setResults] = useState(null);
  const [trendData, setTrendData] = useState(null);

  const searchLowCost = async () => {
    if (!origin || !destination || !date) {
      alert('Please fill all fields');
      return;
    }

    setLoading(true);
    setResults(null);

    try {
      const endpoint = searchType === 'flight' 
        ? `/api/v1/admin/travel/flights/search/low-cost`
        : `/api/v1/admin/travel/buses/search/low-cost`;

      const params = new URLSearchParams({
        origin,
        destination,
        date,
        [searchType === 'flight' ? 'adults' : 'passengers']: passengers,
        flexibility
      });

      const response = await fetch(`${endpoint}?${params}`);
      const data = await response.json();

      setResults(data);

      // Also fetch price trend
      await fetchPriceTrend();
    } catch (error) {
      console.error('Search failed:', error);
      alert('Search failed: ' + error.message);
    } finally {
      setLoading(false);
    }
  };

  const fetchPriceTrend = async () => {
    try {
      const route = `${origin}-${destination}`;
      const response = await fetch(
        `/api/v1/admin/travel/travel/price-trend?route=${route}&type=${searchType}&days=30`
      );
      const data = await response.json();
      if (data.success) {
        setTrendData(data);
      }
    } catch (error) {
      console.error('Trend fetch failed:', error);
    }
  };

  const getRecommendationColor = (recommendation) => {
    if (recommendation.includes('🟢')) return 'green';
    if (recommendation.includes('🟡')) return 'yellow';
    if (recommendation.includes('🔴')) return 'red';
    return 'gray';
  };

  return (
    <div className="low-cost-travel">
      <div className="header">
        <TrendingDown size={32} />
        <h1>Low-Cost Travel Finder</h1>
        <p>Find the cheapest flights and buses across multiple dates</p>
      </div>

      {/* Search Form */}
      <div className="search-card">
        <div className="search-type-toggle">
          <button
            className={searchType === 'flight' ? 'active' : ''}
            onClick={() => setSearchType('flight')}
          >
            ✈️ Flights
          </button>
          <button
            className={searchType === 'bus' ? 'active' : ''}
            onClick={() => setSearchType('bus')}
          >
            🚌 Buses
          </button>
        </div>

        <div className="search-form">
          <div className="form-row">
            <div className="form-group">
              <label>Origin {searchType === 'flight' ? '(IATA Code)' : '(City)'}</label>
              <input
                type="text"
                placeholder={searchType === 'flight' ? 'e.g., DEL' : 'e.g., Bangalore'}
                value={origin}
                onChange={(e) => setOrigin(e.target.value)}
              />
            </div>

            <div className="form-group">
              <label>Destination {searchType === 'flight' ? '(IATA Code)' : '(City)'}</label>
              <input
                type="text"
                placeholder={searchType === 'flight' ? 'e.g., BLR' : 'e.g., Chennai'}
                value={destination}
                onChange={(e) => setDestination(e.target.value)}
              />
            </div>
          </div>

          <div className="form-row">
            <div className="form-group">
              <label>Preferred Date</label>
              <input
                type="date"
                value={date}
                onChange={(e) => setDate(e.target.value)}
                min={new Date().toISOString().split('T')[0]}
              />
            </div>

            <div className="form-group">
              <label>{searchType === 'flight' ? 'Adults' : 'Passengers'}</label>
              <input
                type="number"
                value={passengers}
                onChange={(e) => setPassengers(parseInt(e.target.value))}
                min={1}
                max={9}
              />
            </div>

            <div className="form-group">
              <label>Flexibility (±days)</label>
              <input
                type="number"
                value={flexibility}
                onChange={(e) => setFlexibility(parseInt(e.target.value))}
                min={0}
                max={searchType === 'flight' ? 7 : 5}
              />
            </div>
          </div>

          <button 
            className="search-button"
            onClick={searchLowCost}
            disabled={loading}
          >
            {loading ? 'Searching...' : '🔍 Find Cheapest Option'}
          </button>
        </div>

        <div className="search-info">
          <Info size={16} />
          <p>
            {searchType === 'flight' 
              ? 'Searches ±' + flexibility + ' days. Early morning flights (5am-8am) are usually 10-15% cheaper.'
              : 'Searches ±' + flexibility + ' days. Overnight buses (10pm-3am) are usually 15-20% cheaper.'
            }
          </p>
        </div>
      </div>

      {/* Results */}
      {results && results.success && (
        <div className="results-section">
          {/* Cheapest Option Card */}
          <div className="cheapest-card">
            <div className="card-header">
              <h2>🏆 Cheapest Option Found!</h2>
              <div className={`recommendation ${getRecommendationColor(results.recommendation)}`}>
                {results.recommendation}
              </div>
            </div>

            <div className="cheapest-details">
              <div className="detail-row">
                <div className="detail">
                  <DollarSign size={20} />
                  <div>
                    <label>Price</label>
                    <span className="price">
                      ₹{results.cheapest_option.total || results.cheapest_option.fare}
                    </span>
                  </div>
                </div>

                <div className="detail">
                  <TrendingDown size={20} />
                  <div>
                    <label>Savings</label>
                    <span className="savings">
                      ₹{results.savings.amount} ({results.savings.percent}% off)
                    </span>
                  </div>
                </div>
              </div>

              <div className="detail-row">
                <div className="detail">
                  <Calendar size={20} />
                  <div>
                    <label>Date</label>
                    <span>{results.cheapest_option.search_date}</span>
                  </div>
                </div>

                <div className="detail">
                  <Clock size={20} />
                  <div>
                    <label>Time</label>
                    <span>
                      {searchType === 'flight'
                        ? results.cheapest_option.legs?.[0]?.departure?.split('T')[1]?.substring(0, 5)
                        : results.cheapest_option.departure_time
                      }
                    </span>
                  </div>
                </div>
              </div>

              {results.cheapest_option.is_early_morning && (
                <div className="badge">✈️ Early Morning Flight - Best Price!</div>
              )}

              {results.cheapest_option.is_overnight && (
                <div className="badge">🌙 Overnight Bus - Best Price!</div>
              )}

              {results.cheapest_option.is_weekday && (
                <div className="badge">📅 Weekday Travel - Cheaper</div>
              )}
            </div>

            <button className="book-button">
              Book Now - ₹{results.cheapest_option.total || results.cheapest_option.fare}
            </button>
          </div>

          {/* Statistics */}
          <div className="statistics-card">
            <h3>📊 Price Analysis</h3>
            <div className="stats-grid">
              <div className="stat">
                <label>Total Options Found</label>
                <span>{results.statistics.total_found}</span>
              </div>
              <div className="stat">
                <label>Average Price</label>
                <span>₹{results.statistics.average_price || results.statistics.average_fare}</span>
              </div>
              <div className="stat">
                <label>Lowest Price</label>
                <span>₹{results.statistics.min_price || results.statistics.min_fare}</span>
              </div>
              <div className="stat">
                <label>Highest Price</label>
                <span>₹{results.statistics.max_price || results.statistics.max_fare}</span>
              </div>
            </div>
          </div>

          {/* Booking Tips */}
          <div className="tips-card">
            <h3>💡 Smart Booking Tips</h3>
            <ul>
              {results.best_booking_tips.map((tip, index) => (
                <li key={index}>{tip}</li>
              ))}
            </ul>
          </div>

          {/* Early Morning / Overnight Options */}
          {(results.early_morning_options?.length > 0 || results.overnight_options?.length > 0) && (
            <div className="special-options-card">
              <h3>
                {searchType === 'flight' 
                  ? '🌅 Early Morning Flights (Cheaper)' 
                  : '🌙 Overnight Buses (Cheaper)'
                }
              </h3>
              <div className="options-list">
                {(results.early_morning_options || results.overnight_options || []).slice(0, 5).map((option, index) => (
                  <div key={index} className="option-item">
                    <div className="option-info">
                      <span className="option-price">
                        ₹{option.total || option.fare}
                      </span>
                      <span className="option-date">{option.search_date}</span>
                      <span className="option-time">
                        {searchType === 'flight'
                          ? option.legs?.[0]?.departure?.split('T')[1]?.substring(0, 5)
                          : option.departure_time
                        }
                      </span>
                    </div>
                    <button className="mini-book-button">Book</button>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Price Trend */}
          {trendData && trendData.success && (
            <div className="trend-card">
              <h3>📈 Price Trend (Last 30 Days)</h3>
              <div className="trend-stats">
                <div className="trend-stat">
                  <label>Current Price</label>
                  <span>₹{trendData.statistics.current_price}</span>
                </div>
                <div className="trend-stat">
                  <label>30-Day Average</label>
                  <span>₹{trendData.statistics.average_price}</span>
                </div>
                <div className="trend-stat">
                  <label>Historical Low</label>
                  <span>₹{trendData.statistics.lowest_price}</span>
                </div>
              </div>
              <div className={`trend-direction ${getRecommendationColor(trendData.trend)}`}>
                {trendData.trend}
              </div>
              <div className="trend-recommendation">
                {trendData.recommendation}
              </div>
            </div>
          )}
        </div>
      )}

      {results && !results.success && (
        <div className="error-card">
          <h3>No Results Found</h3>
          <p>{results.error}</p>
          <p>Try adjusting your search criteria or increasing flexibility days.</p>
        </div>
      )}
    </div>
  );
};

export default LowCostTravel;
