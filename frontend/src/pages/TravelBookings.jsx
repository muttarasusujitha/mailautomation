import { useEffect, useMemo, useState } from 'react'
import { Bus, Car, ExternalLink, Hotel, Plane, RefreshCw, Search } from 'lucide-react'
import toast from 'react-hot-toast'
import api from '../utils/api'

const statusText = value => String(value || 'awaiting_finance_approval').replaceAll('_', ' ')
const statusStyle = value => value === 'booked_pending_cost_review'
  ? 'bg-violet-100 text-violet-800'
  : value === 'ready_to_book'
    ? 'bg-emerald-100 text-emerald-800'
    : 'bg-amber-100 text-amber-900'

function searchUrl(kind, item) {
  const route = `from ${item.trainer_origin || 'trainer city'} to ${item.venue_address || 'training venue'} ${item.training_dates || ''} India`
  const search = kind === 'hotel'
    ? `hotels near ${item.venue_address || 'training venue'} ${item.training_dates || ''}`
    : `${kind} travel ${route}`
  return `https://www.google.com/search?q=${encodeURIComponent(search)}`
}

export default function TravelBookings() {
  const [bookings, setBookings] = useState([])
  const [loading, setLoading] = useState(true)
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState('all')
  const [quoteForms, setQuoteForms] = useState({})
  const [hotelSearchForms, setHotelSearchForms] = useState({})
  const [quoting, setQuoting] = useState('')
  const [sandboxBusy, setSandboxBusy] = useState('')

  const load = async () => {
    setLoading(true)
    try {
      const { data } = await api.get('/finance/travel-bookings')
      setBookings(data.bookings || [])
    } catch (error) {
      toast.error(error.response?.data?.detail || error.message || 'Could not load travel bookings')
    } finally { setLoading(false) }
  }

  useEffect(() => { load() }, [])
  const quoteForm = item => quoteForms[item.booking_task_id] || { origin_iata: '', destination_iata: '', departure_date: '', return_date: '', adults: 1 }
  const patchQuote = (item, key, value) => setQuoteForms(current => ({ ...current, [item.booking_task_id]: { ...quoteForm(item), [key]: value } }))
  const hotelSearchForm = item => hotelSearchForms[item.booking_task_id] || { city_code: '', check_in_date: '', check_out_date: '', adults: 1 }
  const patchHotelSearch = (item, key, value) => setHotelSearchForms(current => ({ ...current, [item.booking_task_id]: { ...hotelSearchForm(item), [key]: value } }))
  const searchSandboxFlights = async item => {
    const form = quoteForm(item)
    if (!form.origin_iata || !form.destination_iata || !form.departure_date) {
      toast.error('Enter departure airport, arrival airport, and date first.')
      return
    }
    setQuoting(item.booking_task_id)
    try {
      const { data } = await api.post(`/finance/travel-bookings/${encodeURIComponent(item.booking_task_id)}/sandbox/flight-quotes`, form)
      setBookings(current => current.map(row => row.booking_task_id === item.booking_task_id
        ? { ...row, live_flight_search: { supplier: 'amadeus_sandbox', quotes: data.quotes, quoted_at: new Date().toISOString() } } : row))
      toast.success(`${data.quotes?.length || 0} sandbox flight quote(s) found.`)
      const cheapest = [...(data.quotes || [])].sort((a, b) => Number(a.total) - Number(b.total))[0]
      if (cheapest) await bookSandbox(item, 'flight', cheapest)
    } catch (error) {
      toast.error(error.response?.data?.detail || error.message || 'Could not retrieve sandbox flight quotes')
    } finally { setQuoting('') }
  }
  const searchSandboxHotels = async item => {
    const form = hotelSearchForm(item)
    if (!form.city_code || !form.check_in_date || !form.check_out_date) return toast.error('Enter hotel city IATA code and check-in/check-out dates first.')
    setQuoting(item.booking_task_id)
    try {
      const { data } = await api.post(`/finance/travel-bookings/${encodeURIComponent(item.booking_task_id)}/sandbox/hotel-quotes`, form)
      setBookings(current => current.map(row => row.booking_task_id === item.booking_task_id
        ? { ...row, sandbox_hotel_search: { quotes: data.quotes || [], city_code: form.city_code, check_in_date: form.check_in_date, check_out_date: form.check_out_date } } : row))
      toast.success(`${data.quotes?.length || 0} sandbox hotel quote(s) found.`)
      const cheapest = [...(data.quotes || [])].sort((a, b) => Number(a.price?.total) - Number(b.price?.total))[0]
      if (cheapest) await bookSandbox(item, 'hotel', cheapest)
    } catch (error) { toast.error(error.response?.data?.detail || error.message || 'Could not retrieve sandbox hotel quotes') }
    finally { setQuoting('') }
  }
  const bookSandbox = async (item, category, offer) => {
    const key = `${item.booking_task_id}:${category}`
    setSandboxBusy(key)
    try {
      const { data } = await api.post(`/finance/travel-bookings/${encodeURIComponent(item.booking_task_id)}/sandbox/${category}/book`, { offer_id: offer.supplier_offer_id || offer.offer_id })
      setBookings(current => current.map(row => row.booking_task_id === item.booking_task_id
        ? { ...row, sandbox_bookings: { ...(row.sandbox_bookings || {}), [category]: { status: 'booked', result: data.booking } }, sandbox_booking_status: data.sandbox_booking_status } : row))
      toast.success(`${category} sandbox reservation recorded: ${data.booking?.supplier_order_id || 'confirmed'}`)
    } catch (error) { toast.error(error.response?.data?.detail || error.message || `Could not book ${category} in sandbox`) }
    finally { setSandboxBusy('') }
  }
  const visible = useMemo(() => bookings.filter(item => {
    const text = [item.client_name, item.client_email, item.trainer_name, item.requirement_id, item.venue_address, item.trainer_origin].join(' ').toLowerCase()
    return (status === 'all' || item.status === status) && text.includes(query.trim().toLowerCase())
  }), [bookings, query, status])

  return <main className="min-w-0 space-y-4 animate-fade-in">
    <header className="flex flex-wrap items-end justify-between gap-3 rounded-2xl border border-blue-100 bg-white px-5 py-4 shadow-sm">
      <div><p className="text-xs font-bold uppercase tracking-wide text-blue-700">Operations</p><h1 className="mt-1 page-title">Travel Bookings</h1><p className="mt-1 text-sm text-slate-500">Search and exercise client-authorized flight and hotel bookings in the supplier sandbox. Live purchases are blocked.</p></div>
      <button type="button" onClick={load} disabled={loading} className="btn-secondary text-sm"><RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} /> Refresh</button>
    </header>
    <div className="flex flex-wrap gap-3 rounded-xl border border-slate-200 bg-white p-3">
      <label className="relative min-w-[240px] flex-1"><Search className="absolute left-3 top-3 h-4 w-4 text-slate-400" /><input value={query} onChange={event => setQuery(event.target.value)} placeholder="Client, trainer, requirement or route" className="h-10 w-full rounded-lg border border-slate-200 pl-9 pr-3 text-sm" /></label>
      <select value={status} onChange={event => setStatus(event.target.value)} className="h-10 rounded-lg border border-slate-200 px-3 text-sm"><option value="all">All statuses</option><option value="awaiting_finance_approval">Awaiting finance approval</option><option value="ready_to_book">Finance approved</option><option value="booked_pending_cost_review">Booked - cost review</option></select>
    </div>
    <p className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-950">Sandbox only: flight and hotel reservations use synthetic test traveler/payment data and the Amadeus test host. Live purchases are blocked by the server. Do not use real traveler or card details in sandbox. Client authorization is required.</p>
    {loading ? <div className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-500">Loading travel tasks...</div> : visible.length === 0 ? <div className="rounded-xl border border-slate-200 bg-white p-8 text-sm text-slate-500">No travel booking tasks match this view.</div> : <div className="grid gap-4 xl:grid-cols-2">
      {visible.map(item => <article key={item.booking_task_id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-2"><div><p className="text-xs font-bold uppercase tracking-wide text-blue-700">{item.booking_task_id}</p><h2 className="mt-1 text-base font-bold text-slate-950">{item.client_name}</h2><p className="text-sm text-slate-500">Requirement {item.requirement_id}</p>{item.sandbox_booking_status && <p className="mt-1 text-xs font-semibold text-amber-800">Sandbox: {statusText(item.sandbox_booking_status)}</p>}</div><span className={`rounded-full px-2.5 py-1 text-xs font-bold ${statusStyle(item.status)}`}>{statusText(item.status)}</span></div>
        <div className="mt-4 grid gap-3 text-sm sm:grid-cols-2"><div><p className="text-xs font-bold uppercase tracking-wide text-slate-500">Trainer</p><p className="mt-1 font-semibold text-slate-900">{item.trainer_name || 'Selected trainer'}</p><p className="text-slate-600">From: {item.trainer_origin || 'Not recorded'}</p></div><div><p className="text-xs font-bold uppercase tracking-wide text-slate-500">Training</p><p className="mt-1 font-semibold text-slate-900">{item.training_dates || 'Dates not recorded'}</p><p className="text-slate-600">To: {item.venue_address || 'Venue not recorded'}</p></div></div>
        <div className="mt-3 flex flex-wrap gap-2">{item.ticket_required && <span className="rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-700">Ticket required</span>}{item.hotel_required && <span className="rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-700">Hotel required</span>}{item.booking_reference && <span className="rounded-lg bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-800">Reference: {item.booking_reference}</span>}</div>
        <div className="mt-3 flex flex-wrap gap-2">{[['flight', Plane], ['bus', Bus], ['car', Car], ['hotel', Hotel]].map(([kind, Icon]) => <a key={kind} href={searchUrl(kind, item)} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"><Icon className="h-3.5 w-3.5" /> Search {kind}<ExternalLink className="h-3 w-3" /></a>)}</div>
        {item.ticket_required && <div className="mt-3 rounded-lg border border-blue-200 bg-blue-50/60 p-3"><p className="text-xs font-bold text-blue-950">Flight quotes</p><p className="mt-1 text-[11px] text-slate-600">Use airport IATA codes. After search, the lowest priced option is automatically reserved in sandbox with synthetic TEST traveler details.</p><div className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-5"><input value={quoteForm(item).origin_iata} onChange={event => patchQuote(item, 'origin_iata', event.target.value.toUpperCase())} placeholder="From IATA (MAA)" maxLength={3} className="h-9 rounded-md border border-slate-200 px-2 text-xs" /><input value={quoteForm(item).destination_iata} onChange={event => patchQuote(item, 'destination_iata', event.target.value.toUpperCase())} placeholder="To IATA (BLR)" maxLength={3} className="h-9 rounded-md border border-slate-200 px-2 text-xs" /><input type="date" value={quoteForm(item).departure_date} onChange={event => patchQuote(item, 'departure_date', event.target.value)} className="h-9 rounded-md border border-slate-200 px-2 text-xs" /><input type="date" value={quoteForm(item).return_date} onChange={event => patchQuote(item, 'return_date', event.target.value)} className="h-9 rounded-md border border-slate-200 px-2 text-xs" /><button type="button" onClick={() => searchSandboxFlights(item)} disabled={quoting === item.booking_task_id} className="rounded-md bg-blue-700 px-3 py-2 text-xs font-semibold text-white disabled:opacity-50">{quoting === item.booking_task_id ? 'Searching…' : 'Search & sandbox book'}</button></div>{item.live_flight_search?.quotes?.length > 0 && <div className="mt-3 grid gap-2">{item.live_flight_search.quotes.slice(0, 5).map(quote => { const booked = item.sandbox_bookings?.flight?.status === 'booked'; return <div key={quote.supplier_offer_id} className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-white px-3 py-2 text-xs"><span className="font-semibold">{quote.legs?.[0]?.from} → {quote.legs?.[0]?.to} · {quote.legs?.[0]?.stops || 0} stop(s)</span><span>{quote.validating_airlines?.join(', ') || 'Airline'} · {quote.legs?.[0]?.departure || ''}</span><strong>₹ {quote.total} {quote.currency}</strong><button type="button" onClick={() => bookSandbox(item, 'flight', quote)} disabled={booked || sandboxBusy === `${item.booking_task_id}:flight`} className="rounded-md bg-amber-700 px-2 py-1 font-semibold text-white disabled:opacity-50">{booked ? 'Sandbox booked' : sandboxBusy === `${item.booking_task_id}:flight` ? 'Booking…' : 'Book in sandbox'}</button></div> })}</div>}</div>}
        {item.hotel_required && <div className="mt-3 rounded-lg border border-violet-200 bg-violet-50/60 p-3"><p className="text-xs font-bold text-violet-950">Hotel quotes (sandbox)</p><p className="mt-1 text-[11px] text-slate-600">Use a city IATA code. The lowest priced hotel is automatically reserved with synthetic guest and test-card data.</p><div className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-5"><input value={hotelSearchForm(item).city_code} onChange={event => patchHotelSearch(item, 'city_code', event.target.value.toUpperCase())} placeholder="City IATA (MAA)" maxLength={3} className="h-9 rounded-md border border-slate-200 px-2 text-xs" /><input type="date" value={hotelSearchForm(item).check_in_date} onChange={event => patchHotelSearch(item, 'check_in_date', event.target.value)} className="h-9 rounded-md border border-slate-200 px-2 text-xs" /><input type="date" value={hotelSearchForm(item).check_out_date} onChange={event => patchHotelSearch(item, 'check_out_date', event.target.value)} className="h-9 rounded-md border border-slate-200 px-2 text-xs" /><input type="number" min="1" max="9" value={hotelSearchForm(item).adults} onChange={event => patchHotelSearch(item, 'adults', Number(event.target.value))} className="h-9 rounded-md border border-slate-200 px-2 text-xs" /><button type="button" onClick={() => searchSandboxHotels(item)} disabled={quoting === item.booking_task_id} className="rounded-md bg-violet-700 px-3 py-2 text-xs font-semibold text-white disabled:opacity-50">Search & sandbox book</button></div>{item.sandbox_hotel_search?.quotes?.length > 0 && <div className="mt-3 grid gap-2">{item.sandbox_hotel_search.quotes.slice(0, 5).map(quote => { const booked = item.sandbox_bookings?.hotel?.status === 'booked'; return <div key={quote.offer_id} className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-white px-3 py-2 text-xs"><span className="font-semibold">{quote.hotel_name} · {quote.room?.text || quote.room?.description || 'Room offer'}</span><strong>₹ {quote.price?.total || ''} {quote.price?.currency || ''}</strong><button type="button" onClick={() => bookSandbox(item, 'hotel', quote)} disabled={booked || sandboxBusy === `${item.booking_task_id}:hotel`} className="rounded-md bg-amber-700 px-2 py-1 font-semibold text-white disabled:opacity-50">{booked ? 'Sandbox booked' : sandboxBusy === `${item.booking_task_id}:hotel` ? 'Booking…' : 'Book in sandbox'}</button></div> })}</div>}</div>}
        <div className="mt-4 border-t border-slate-100 pt-3 text-sm"><p><span className="font-semibold">Client terms:</span> {item.client_travel_terms || 'Not recorded'}</p>{Number(item.actual_total_cost_inr || 0) > 0 && <p className="mt-1 font-semibold text-emerald-800">Recorded actual cost: INR {Number(item.actual_total_cost_inr).toLocaleString('en-IN')}</p>}</div>
      </article>)}
    </div>}
  </main>
}
