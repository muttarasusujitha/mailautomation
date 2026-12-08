import { useEffect, useMemo, useState } from 'react'
import clsx from 'clsx'
import toast from 'react-hot-toast'
import { CheckCircle2, FileSearch, Loader2, RefreshCw, XCircle } from 'lucide-react'
import { useSearchParams } from 'react-router-dom'
import api from '../utils/api'

const emptyForm = {
  client_name: '', client_email: '', po_number: '', po_date: '', total_amount: '', gst_rate: '',
  billing_address: '', gstin: '', payment_terms: '', description: 'Professional training services', due_date: '',
}

function clientNameFor(item = {}, fields = item.extracted_po_fields || {}) {
  const extractedName = String(fields.client_name || '').trim()
  if (extractedName && !/^\/?\s*bill\s*to\s*$/i.test(extractedName) && !/^(client|customer|unknown)$/i.test(extractedName)) return extractedName
  return item.client_name || ''
}

function formFor(item = {}) {
  const fields = item.extracted_po_fields || {}
  return {
    ...emptyForm,
    client_name: clientNameFor(item, fields),
    client_email: item.client_email || '',
    po_number: fields.po_number || '',
    po_date: fields.po_date || '',
    total_amount: fields.total_amount || '',
    gst_rate: fields.gst_rate || '',
    billing_address: fields.billing_address || '',
    gstin: fields.gstin || '',
    payment_terms: fields.payment_terms || '',
    due_date: fields.due_date || '',
    description: fields.description || (item.requirement_id ? `Training services for ${item.requirement_id}` : emptyForm.description),
  }
}

function approvalStatusLabel(status = '') {
  if (status === 'invoice_sent') return 'Email accepted; inbox delivery unconfirmed'
  return status.replaceAll('_', ' ')
}

export default function FinanceApprovals() {
  const [searchParams] = useSearchParams()
  const requestedFinanceId = searchParams.get('finance_id') || ''
  const [items, setItems] = useState([])
  const [selectedId, setSelectedId] = useState(requestedFinanceId)
  const [form, setForm] = useState(emptyForm)
  const [coordinationForm, setCoordinationForm] = useState({ travel: '', accommodation: '', food: '', whatsapp_invite_link: '' })
  const [bookingResultForm, setBookingResultForm] = useState({ booking_reference: '', ticket_actual_cost_inr: '', hotel_actual_cost_inr: '', receipt_url: '', ticket_or_hotel_document_url: '', itinerary_summary: '', recorded_by: 'Travel Agent' })
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState('')
  const selected = useMemo(() => items.find(item => item.finance_id === selectedId) || items.find(item => item.status === 'pending_human_approval') || items[0] || null, [items, selectedId])
  const extraction = selected?.purchase_order_extraction || {}
  const fields = selected?.extracted_po_fields || {}

  const load = async () => {
    setLoading(true)
    try {
      const response = await api.get('/finance/approvals')
      const rows = response.data.approvals || []
      setItems(rows)
      setSelectedId(current => rows.some(item => item.finance_id === current) ? current : rows.some(item => item.finance_id === requestedFinanceId) ? requestedFinanceId : rows.find(item => item.status === 'pending_human_approval')?.finance_id || rows[0]?.finance_id || '')
    } catch (error) {
      toast.error(error.message || 'Could not load finance approvals')
    } finally { setLoading(false) }
  }

  useEffect(() => { load() }, [])
  useEffect(() => {
    setForm(formFor(selected || {}))
    setCoordinationForm({
      travel: '', accommodation: '', food: '',
      whatsapp_invite_link: selected?.whatsapp_group_invite_link || '',
    })
    setBookingResultForm({
      booking_reference: selected?.booking_reference || '',
      ticket_actual_cost_inr: selected?.ticket_actual_cost_inr || '',
      hotel_actual_cost_inr: selected?.hotel_actual_cost_inr || '',
      receipt_url: selected?.receipt_url || '',
      ticket_or_hotel_document_url: selected?.ticket_or_hotel_document_url || '',
      itinerary_summary: selected?.itinerary_summary || '',
      recorded_by: selected?.recorded_by || 'Travel Agent',
    })
  }, [selected?.finance_id, selected?.whatsapp_group_invite_link])

  const update = (key, value) => setForm(current => ({ ...current, [key]: value }))

  const openSource = async () => {
    if (!selected) return
    const preview = window.open('about:blank', '_blank')
    setBusy('source')
    try {
      const response = await api.get(`/finance/approvals/${selected.finance_id}/source-document`, { responseType: 'blob' })
      const url = URL.createObjectURL(new Blob([response.data], { type: 'application/pdf' }))
      if (preview) preview.location.href = url
      else toast.error('Allow pop-ups to open the source PDF')
      window.setTimeout(() => URL.revokeObjectURL(url), 60000)
    } catch (error) { preview?.close(); toast.error(error.message || 'Source PDF is unavailable') }
    finally { setBusy('') }
  }

  const approve = async () => {
    if (!selected) return
    if (!form.po_number.trim() || Number(form.total_amount) <= 0) return toast.error('Confirm the PO number and total amount from the source document')
    setBusy('approve')
    try {
      const { data } = await api.post(`/finance/approvals/${selected.finance_id}/approve-send`, {
        ...form,
        total_amount: Number(form.total_amount),
        gst_rate: Number(form.gst_rate || 0),
      })
      if (data?.status !== 'invoice_sent' || data.success !== true) throw new Error('Invoice send was not confirmed')
      toast.success(`Invoice ${data.invoice_id} was accepted by the email service for ${data.sent_to || form.client_email}. Inbox delivery is not confirmed.`)
      await load()
    } catch (error) { toast.error(error.message || 'Could not approve the PO') }
    finally { setBusy('') }
  }

  const reject = async () => {
    if (!selected) return
    setBusy('reject')
    try {
      await api.post(`/finance/approvals/${selected.finance_id}/reject`, { reason: 'Rejected during finance review' })
      toast.success('Finance item rejected')
      await load()
    } catch (error) { toast.error(error.message || 'Could not reject this item') }
    finally { setBusy('') }
  }

  const approveTrainerPO = async () => {
    if (!selected || selected.request_type !== 'trainer_po') return
    setBusy('approve')
    try {
      const { data } = await api.post(`/finance/approvals/${selected.finance_id}/approve-trainer-po`)
      if (data?.success !== true || data.status !== 'trainer_po_sent') throw new Error('Trainer PO send was not confirmed')
      toast.success(`Trainer PO sent to ${data.sent_to}`)
      await load()
    } catch (error) { toast.error(error.message || 'Could not approve trainer PO') }
    finally { setBusy('') }
  }

  const approveTravelBooking = async () => {
    if (!selected || selected.request_type !== 'travel_booking') return
    setBusy('approve-booking')
    try {
      const { data } = await api.post(`/shortlists/logistics/${encodeURIComponent(selected.requirement_id)}/${encodeURIComponent(selected.trainer_id)}/booking-task/${encodeURIComponent(selected.booking_task_id)}/approve`, {
        approved_by: 'Finance Team', approval_note: 'Approved in Finance Approvals',
      })
      if (data?.success !== true || data.status !== 'ready_to_book') throw new Error('Travel booking approval was not confirmed')
      toast.success('Travel booking is ready for the human booker. No payment has been made by the system.')
      await load()
    } catch (error) { toast.error(error.response?.data?.detail || error.message || 'Could not approve travel booking') }
    finally { setBusy('') }
  }

  const recordTravelBooking = async () => {
    if (!selected || selected.request_type !== 'travel_booking') return
    if (!bookingResultForm.booking_reference.trim()) return toast.error('Enter the ticket PNR or hotel booking reference')
    setBusy('record-booking')
    try {
      const { data } = await api.post(`/shortlists/logistics/${encodeURIComponent(selected.requirement_id)}/${encodeURIComponent(selected.trainer_id)}/booking-task/${encodeURIComponent(selected.booking_task_id)}/record-booking`, {
        ...bookingResultForm,
        ticket_actual_cost_inr: Number(bookingResultForm.ticket_actual_cost_inr || 0),
        hotel_actual_cost_inr: Number(bookingResultForm.hotel_actual_cost_inr || 0),
      })
      if (data?.success !== true) throw new Error('Booking result was not saved')
      toast.success(`Booking recorded. Actual cost ₹${Number(data.actual_total_cost_inr || 0).toLocaleString('en-IN')} is ready for finance review.`)
      await load()
    } catch (error) { toast.error(error.response?.data?.detail || error.message || 'Could not record the travel booking') }
    finally { setBusy('') }
  }

  const completeOfflineCoordination = async () => {
    if (!selected || selected.request_type !== 'offline_coordination') return
    setBusy('complete')
    try {
      const actual_expenses = Object.fromEntries(Object.entries(coordinationForm).filter(([key, value]) => key !== 'whatsapp_invite_link' && value !== '').map(([key, value]) => [key, Number(value)]))
      const { data } = await api.post(`/email/offline-coordination/${selected.requirement_id}/complete`, {
        booking_complete: true,
        actual_expenses,
        whatsapp_invite_link: coordinationForm.whatsapp_invite_link,
      })
      if (data?.success !== true) throw new Error('Offline coordination completion was not confirmed')
      toast.success('Offline coordination completed and client PO requested')
      await load()
    } catch (error) { toast.error(error.message || 'Could not complete offline coordination') }
    finally { setBusy('') }
  }

  const input = (key, label, type = 'text') => (
    <label key={key} className="space-y-1">
      <span className="text-xs font-bold uppercase tracking-wide text-slate-500">{label}</span>
      <input type={type} value={form[key]} onChange={event => update(key, event.target.value)} className="h-10 w-full rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-blue-400" />
    </label>
  )

  return (
    <main className="min-w-0 space-y-4 animate-fade-in">
      <header className="flex flex-wrap items-end justify-between gap-3 rounded-2xl border border-blue-100 bg-white px-5 py-4 shadow-sm">
        <div><p className="text-xs font-bold uppercase tracking-wide text-blue-700">Client finance</p><h1 className="mt-1 page-title">PO PDF review</h1><p className="mt-1 text-sm text-slate-500">When the PO number and amount are read, the system creates a draft invoice and advances the pipeline. Check the extracted values against the source PDF before approving and sending it.</p></div>
        <button type="button" onClick={load} disabled={loading} className="btn-secondary text-sm"><RefreshCw className={clsx('h-4 w-4', loading && 'animate-spin')} /> Refresh</button>
      </header>
      <div className="grid min-w-0 gap-4 xl:grid-cols-[310px_minmax(0,1fr)]">
        <aside className="overflow-hidden rounded-xl border border-slate-200 bg-white">
          <div className="border-b border-slate-100 px-4 py-3 text-sm font-bold">Finance approvals <span className="ml-1 text-slate-400">{items.filter(item => item.status === 'pending_human_approval').length} pending</span></div>
          {loading ? <div className="p-5 text-sm text-slate-500">Loading approvals…</div> : items.length ? items.map(item => (
            <button key={item.finance_id} type="button" onClick={() => setSelectedId(item.finance_id)} className={clsx('block w-full border-b border-slate-100 px-4 py-3 text-left hover:bg-slate-50', item.finance_id === selected?.finance_id && 'bg-blue-50')}>
              <span className="block truncate text-sm font-semibold text-slate-900">{item.trainer_name || item.client_name || item.client_email || 'Finance item'}</span>
              <span className="mt-1 block truncate text-xs text-slate-500">{item.extracted_po_fields?.po_number || item.subject || item.finance_id}</span>
              <span className="mt-1 block text-xs text-slate-500">{approvalStatusLabel(item.status)}</span>
            </button>
          )) : <div className="p-6 text-sm text-slate-500">No PO or invoice approvals yet.</div>}
        </aside>

        {!selected ? <div className="rounded-xl border border-slate-200 bg-white p-8 text-sm text-slate-500">Select a finance item to review.</div> : <section className="min-w-0 space-y-4 rounded-xl border border-slate-200 bg-white p-4 sm:p-6">
          {selected.request_type === 'travel_booking' && <div className="rounded-lg border border-blue-200 bg-blue-50 p-4 text-sm text-slate-800"><p>Requirement: {selected.requirement_id}</p><p>Trainer: {selected.trainer_name}</p><p>Training dates: {selected.training_dates || 'Not recorded'}</p><p>Venue: {selected.venue_address}</p>{selected.venue_maps_url && <a href={selected.venue_maps_url} target="_blank" rel="noreferrer" className="mt-2 inline-block font-semibold text-blue-700 underline">Open confirmed Google Maps pin</a>}<p className="mt-2"><strong>Client travel terms:</strong> {selected.client_travel_terms}</p><p className="mt-2"><strong>Client authorization:</strong> {selected.client_authorization_text}</p><p className="mt-3 text-xs text-slate-600">Finance approval makes this task ready for a human booker. It does not charge a card, reserve a ticket, or contact a supplier.</p></div>}
          {selected.request_type === 'travel_booking' && selected.status === 'ready_to_book' && <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-4"><p className="text-sm font-bold text-emerald-950">Record completed manual booking</p><p className="mt-1 text-xs text-slate-600">After the travel agent books in their own portal, save the PNR/reference and actual cost here. Finance reviews the amount before it goes on the client invoice.</p><div className="mt-3 grid gap-3 sm:grid-cols-2"><label className="text-xs font-semibold text-slate-700">Ticket PNR / booking reference<input value={bookingResultForm.booking_reference} onChange={event => setBookingResultForm(current => ({ ...current, booking_reference: event.target.value }))} className="mt-1 h-10 w-full rounded-lg border border-slate-200 px-3 text-sm font-normal" /></label><label className="text-xs font-semibold text-slate-700">Recorded by<input value={bookingResultForm.recorded_by} onChange={event => setBookingResultForm(current => ({ ...current, recorded_by: event.target.value }))} className="mt-1 h-10 w-full rounded-lg border border-slate-200 px-3 text-sm font-normal" /></label>{selected.ticket_required && <label className="text-xs font-semibold text-slate-700">Actual ticket cost (INR)<input type="number" min="0" value={bookingResultForm.ticket_actual_cost_inr} onChange={event => setBookingResultForm(current => ({ ...current, ticket_actual_cost_inr: event.target.value }))} className="mt-1 h-10 w-full rounded-lg border border-slate-200 px-3 text-sm font-normal" /></label>}{selected.hotel_required && <label className="text-xs font-semibold text-slate-700">Actual hotel cost (INR)<input type="number" min="0" value={bookingResultForm.hotel_actual_cost_inr} onChange={event => setBookingResultForm(current => ({ ...current, hotel_actual_cost_inr: event.target.value }))} className="mt-1 h-10 w-full rounded-lg border border-slate-200 px-3 text-sm font-normal" /></label>}<label className="text-xs font-semibold text-slate-700 sm:col-span-2">Receipt URL / file link<input value={bookingResultForm.receipt_url} onChange={event => setBookingResultForm(current => ({ ...current, receipt_url: event.target.value }))} placeholder="Optional receipt location" className="mt-1 h-10 w-full rounded-lg border border-slate-200 px-3 text-sm font-normal" /></label><label className="text-xs font-semibold text-slate-700 sm:col-span-2">Itinerary summary<textarea rows={2} value={bookingResultForm.itinerary_summary} onChange={event => setBookingResultForm(current => ({ ...current, itinerary_summary: event.target.value }))} placeholder="Flight/train/bus/hotel dates and confirmation details" className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm font-normal" /></label></div></div>}
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div><h2 className="text-lg font-bold text-slate-950">{selected.request_type === 'trainer_po' ? 'Trainer purchase order approval' : selected.request_type === 'offline_coordination' ? 'Complete offline coordination' : selected.request_type === 'travel_booking' ? 'Client-authorized travel booking' : selected.request_type === 'po_to_invoice' ? 'Client purchase order' : 'Client invoice request'}</h2><p className="mt-1 text-sm text-slate-500">{selected.trainer_email || selected.client_email}</p></div>
            {!['trainer_po', 'offline_coordination', 'travel_booking'].includes(selected.request_type) && <button type="button" onClick={openSource} disabled={busy === 'source'} className="btn-secondary text-sm">{busy === 'source' ? <Loader2 className="h-4 w-4 animate-spin" /> : <FileSearch className="h-4 w-4" />} Open source PDF</button>}
          </div>
          {selected.request_type === 'trainer_po' ? <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950"><p>Requirement: {selected.requirement_id}</p><p>Trainer: {selected.trainer_name} · {selected.trainer_email}</p><p>Training: {selected.training_domain} · {selected.training_dates}</p><p className="mt-2 font-semibold">Trainer PO amount: ₹{Number(selected.total_amount || 0).toLocaleString('en-IN')}</p><p className="mt-2">Review the trainer and amount before approving. Approval emails the PO PDF to the trainer.</p></div> : selected.request_type === 'offline_coordination' ? <div className="grid gap-3 sm:grid-cols-2"><p className="sm:col-span-2 text-sm text-slate-700">Actual costs are added to the client invoice. The system creates a Meta WhatsApp group when the account is eligible; its invite link appears here when Meta sends the webhook. If Meta is unavailable, enter the link staff creates.</p>{selected.whatsapp_group_requested && <p className="sm:col-span-2 text-xs text-slate-500">Group status: {String(selected.whatsapp_group_status || 'pending').replaceAll('_', ' ')}</p>}{Object.keys(selected.logistics_owners || {}).filter(key => selected.logistics_owners[key] === 'clahan').map(key => <label key={key} className="space-y-1"><span className="text-xs font-bold uppercase tracking-wide text-slate-500">{key} cost (INR)</span><input type="number" min="0" value={coordinationForm[key] || ''} onChange={e => setCoordinationForm(current => ({ ...current, [key]: e.target.value }))} className="h-10 w-full rounded-lg border border-slate-200 px-3 text-sm" /></label>)}{selected.whatsapp_group_requested && <label className="space-y-1 sm:col-span-2"><span className="text-xs font-bold uppercase tracking-wide text-slate-500">WhatsApp group invite link</span><input value={coordinationForm.whatsapp_invite_link} onChange={e => setCoordinationForm(current => ({ ...current, whatsapp_invite_link: e.target.value }))} placeholder="Filled automatically when Meta creates the group" className="h-10 w-full rounded-lg border border-slate-200 px-3 text-sm" /></label>}</div> : <div className={clsx('rounded-lg border p-3 text-sm', extraction.status === 'parsed' ? 'border-emerald-200 bg-emerald-50 text-emerald-900' : 'border-amber-200 bg-amber-50 text-amber-900')}>
            PDF read status: <strong>{extraction.status || 'not processed'}</strong>{extraction.documents?.some(item => item.ocr_used) ? ' · OCR used' : ''}. Extracted values are suggestions and must be checked against the PDF.
            {fields.missing_fields?.length > 0 && <span className="block mt-1">Needs review: {fields.missing_fields.join(', ').replaceAll('_', ' ')}</span>}
          </div>}
          {selected.attachment_names?.length > 0 && <p className="text-xs text-slate-500">Attachments: {selected.attachment_names.join(', ')}</p>}
          {!['trainer_po', 'offline_coordination', 'travel_booking'].includes(selected.request_type) && <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {input('client_name', 'Client name')}{input('client_email', 'Client email', 'email')}{input('po_number', 'PO number')}{input('po_date', 'PO date')}{input('total_amount', 'PO total amount', 'number')}{input('gst_rate', 'GST rate %', 'number')}{input('gstin', 'Client GSTIN')}{input('payment_terms', 'Payment terms')}{input('due_date', 'Invoice due date')}
            <label className="space-y-1 sm:col-span-2 lg:col-span-3"><span className="text-xs font-bold uppercase tracking-wide text-slate-500">Billing address</span><textarea rows={2} value={form.billing_address} onChange={event => update('billing_address', event.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-blue-400" /></label>
            <label className="space-y-1 sm:col-span-2 lg:col-span-3"><span className="text-xs font-bold uppercase tracking-wide text-slate-500">Invoice description</span><input value={form.description} onChange={event => update('description', event.target.value)} className="h-10 w-full rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-blue-400" /></label>
          </div>}
          <div className="flex flex-wrap justify-end gap-2 border-t border-slate-100 pt-4">
            {!['offline_coordination', 'travel_booking'].includes(selected.request_type) && <button type="button" onClick={reject} disabled={!!busy || selected.status !== 'pending_human_approval'} className="btn-secondary text-sm"><XCircle className="h-4 w-4" /> Reject</button>}
            {selected.request_type === 'trainer_po'
              ? <button type="button" onClick={approveTrainerPO} disabled={!!busy || selected.status !== 'pending_human_approval'} className="btn-primary text-sm">{busy === 'approve' ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />} Approve and send trainer PO</button>
              : selected.request_type === 'offline_coordination'
                ? <button type="button" onClick={completeOfflineCoordination} disabled={!!busy} className="btn-primary text-sm">{busy === 'complete' ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />} Complete coordination and request client PO</button>
                : selected.request_type === 'travel_booking'
                  ? selected.status === 'ready_to_book'
                    ? <button type="button" onClick={recordTravelBooking} disabled={!!busy} className="btn-primary text-sm">{busy === 'record-booking' ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />} Save booking result for finance review</button>
                    : <button type="button" onClick={approveTravelBooking} disabled={!!busy || selected.status !== 'pending_human_approval'} className="btn-primary text-sm">{busy === 'approve-booking' ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />} Approve for human booking</button>
                : <button type="button" onClick={approve} disabled={!!busy || selected.status !== 'pending_human_approval'} className="btn-primary text-sm">{busy === 'approve' ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />} Approve and send invoice</button>}
          </div>
        </section>}
      </div>
    </main>
  )
}
