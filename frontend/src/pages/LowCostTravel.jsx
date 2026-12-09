import { useState } from 'react';
import { Link } from 'react-router-dom';
import toast from 'react-hot-toast';
import { TrendingDown, Calendar, Clock, DollarSign, Info } from 'lucide-react';
import api from '../utils/api';
import './LowCostTravel.css';

const formatRupees = (value) => {
  const number = Number(value);
  return Number.isFinite(number) ? `₹${number.toLocaleString('en-IN', { maximumFractionDigits: 0 })}` : '—';
};

const departureTime = (option, searchType) => {
  const value = searchType === 'flight' ? option?.legs?.[0]?.departure : option?.departure_time;
  const text = String(value || '');
  return text.includes('T') ? text.split('T')[1].substring(0, 5) : text;
};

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
    const from = origin.trim();
    const to = destination.trim();
    if (!from || !to || !date) {
      toast.error('Enter origin, destination and date');
      return;
    }
    if (searchType === 'flight' && ![from, to].every(code => /^[A-Za-z]{3}$/.test(code))) {
      toast.error('Use 3-letter airport codes, e.g. DEL and BLR');
      return;
    }

    setLoading(true);
    setResults(null);
    setTrendData(null);

    try {
      const path = searchType === 'flight' ? '/travel/flights/search/low-cost' : '/travel/buses/search/low-cost';
      const params = {
        origin: from,
        destination: to,
        date,
        [searchType === 'flight' ? 'adults' : 'passengers']: passengers || 1,
        flexibility: Number.isFinite(flexibility) ? flexibility : 0,
      };
      const { data } = await api.get(path, { params, timeout: 120000 });
      setResults(data);
      if (data.success) await fetchPriceTrend(from, to);
    } catch (error) {
      const message = error?.response?.data?.detail || error.message || 'Search failed';
      setResults({ success: false, error: typeof message === 'string' ? message : 'Search failed. Check the fields and try again.' });
      toast.error('Search failed');
    } finally {
      setLoading(false);
    }
  };

  const fetchPriceTrend = async (from, to) => {
    try {
      const { data } = await api.get('/travel/price-trend', {
        params: { route: `${from}-${to}`.toUpperCase(), type: searchType, days: 30 },
      });
      if (data.success) setTrendData(data);
    } catch {
      // The trend is optional; the search result is already shown.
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
          {results.sample_data && (
            <div className="error-card" role="alert">
              <h3>Sample data</h3>
              <p>{results.warning}</p>
            </div>
          )}
          {results.failed_dates?.length > 0 && (
            <div className="search-info" role="status">
              <Info size={16} />
              <p>
                {results.failed_dates.length} of {results.searched_dates?.length || 0} dates could not be searched
                ({results.failed_dates.map(item => item.date).join(', ')}). Prices for those dates are not included.
              </p>
            </div>
          )}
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
                      {formatRupees(results.cheapest_option.price)}
                    </span>
                  </div>
                </div>

                <div className="detail">
                  <TrendingDown size={20} />
                  <div>
                    <label>Savings</label>
                    <span className="savings">
                      {formatRupees(results.savings.amount)} ({results.savings.percent}% less)
                    </span>
                    <small>vs {results.savings.basis}</small>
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
                    <span>{departureTime(results.cheapest_option, searchType)}</span>
                  </div>
                </div>
              </div>

              {results.cheapest_option.is_early_morning && (
                <div className="badge">✈️ Early morning flight</div>
              )}

              {results.cheapest_option.is_direct && (
                <div className="badge">Direct flight</div>
              )}

              {results.cheapest_option.is_overnight && (
                <div className="badge">🌙 Overnight bus</div>
              )}

              {results.cheapest_option.is_weekday && (
                <div className="badge">📅 Weekday travel</div>
              )}
            </div>

            {results.recommended_option && (
              <p className="search-info">
                <Info size={16} />
                Also worth a look: {formatRupees(results.recommended_option.price)} on {results.recommended_option.search_date}
                {' '}at {departureTime(results.recommended_option, searchType)}
                {results.recommended_option.is_direct ? ', direct' : ''}
                {results.recommended_option.is_early_morning ? ', early morning' : ''}
                {results.recommended_option.search_date === date ? ', on your date' : ''}.
              </p>
            )}

            {/* Searching does not book. Bookings go through finance approval. */}
            <Link className="book-button" to="/travel-bookings">Book through Travel Bookings</Link>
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
                <span>{formatRupees(results.statistics.average_price)}</span>
              </div>
              <div className="stat">
                <label>Lowest Price</label>
                <span>{formatRupees(results.statistics.min_price)}</span>
              </div>
              <div className="stat">
                <label>Highest Price</label>
                <span>{formatRupees(results.statistics.max_price)}</span>
              </div>
              <div className="stat">
                <label>Cheapest On Your Date</label>
                <span>{results.statistics.requested_date_cheapest == null ? 'None found' : formatRupees(results.statistics.requested_date_cheapest)}</span>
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
                  ? '🌅 Early Morning Flights'
                  : '🌙 Overnight Buses'
                }
              </h3>
              <div className="options-list">
                {(results.early_morning_options || results.overnight_options || []).slice(0, 5).map((option) => (
                  <div key={`${option.search_date}-${option.supplier_offer_id || option.bus_id}-${departureTime(option, searchType)}`} className="option-item">
                    <div className="option-info">
                      <span className="option-price">{formatRupees(option.price)}</span>
                      <span className="option-date">{option.search_date}</span>
                      <span className="option-time">{departureTime(option, searchType)}</span>
                    </div>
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
                  <span>{formatRupees(trendData.statistics.current_price)}</span>
                </div>
                <div className="trend-stat">
                  <label>30-Day Average</label>
                  <span>{formatRupees(trendData.statistics.average_price)}</span>
                </div>
                <div className="trend-stat">
                  <label>Historical Low</label>
                  <span>{formatRupees(trendData.statistics.lowest_price)}</span>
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
