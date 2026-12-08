import { useEffect, useMemo, useRef, useState } from 'react'
import { createRequestGate } from '../utils/requestPolicy'
import { useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import clsx from 'clsx'
import {
  AlertTriangle, BriefcaseBusiness, CalendarCheck, CalendarDays, CheckCircle2, Clock,
  ExternalLink, FileText, IndianRupee, Link2, Loader2, Mail, MapPin, RefreshCw,
  Search, Send, Sparkles, Trash2, Users, Video, X
} from 'lucide-react'
import api from '../utils/api'
import { syncGmailInbox } from '../utils/gmailSync'

const FILTERS = [
  { key: 'all', label: 'All' },
  { key: 'pending_approval', label: 'Pending' },
  { key: 'auto_sent', label: 'Auto Sent' },
  { key: 'approved', label: 'Approved' },
  { key: 'needs_manual_review', label: 'Review' },
  { key: 'trainer_email_failed', label: 'Failed' },
  { key: 'rejected', label: 'Rejected' },
  { key: 'spam', label: 'Spam' },
]

const REQUEST_REFRESH_INTERVAL_MS = 15000
const INBOX_AUTO_SYNC_INTERVAL_MS = 3 * 60 * 1000

function shortlistPath(request = {}) {
  const extracted = request.extracted || {}
  const raw = String(
    request.pipeline_target || request.pipeline_page || request.batch_flow || request.batch_type ||
    request.requirement_type || extracted.pipeline_target || extracted.pipeline_page ||
    extracted.batch_flow || extracted.batch_type || extracted.requirement_type || ''
  ).toLowerCase()
  // Intake requests are proposal enquiries unless their saved requirement says confirmed.
  return raw.includes('confirmed') || raw.includes('shortlist1') ? '/shortlist1' : '/shortlist'
}

const STATUS_META = {
  pending_approval: { label: 'Pending Approval', tone: 'amber' },
  pending_review: { label: 'Pending Approval', tone: 'amber' },
  needs_manual_review: { label: 'Needs Review', tone: 'amber' },
  received: { label: 'Received', tone: 'blue' },
  processed: { label: 'Processed', tone: 'blue' },
  auto_sent: { label: 'Auto Sent', tone: 'emerald' },
  sent: { label: 'Sent', tone: 'emerald' },
  approved: { label: 'Approved', tone: 'blue' },
  reply_failed: { label: 'Reply Failed', tone: 'red' },
  send_failed: { label: 'Send Failed', tone: 'red' },
  trainer_email_failed: { label: 'Trainer Email Failed', tone: 'red' },
  trainer_email_missing: { label: 'Trainer Email Missing', tone: 'amber' },
  calendar_failed: { label: 'Calendar Failed', tone: 'red' },
  client_email_failed: { label: 'Client Email Failed', tone: 'red' },
  rejected: { label: 'Rejected', tone: 'red' },
  spam: { label: 'Spam', tone: 'slate' },
  ignored: { label: 'Ignored', tone: 'slate' },
}

function fmtDate(value) {
  if (!value) return '-'
  try {
    return new Date(value).toLocaleString()
  } catch {
    return String(value)
  }
}

function confidenceTone(score) {
  if (score >= 0.9) return 'text-emerald-700 bg-emerald-50 border-emerald-200'
  if (score >= 0.7) return 'text-amber-700 bg-amber-50 border-amber-200'
  return 'text-red-700 bg-red-50 border-red-200'
}

function statusClass(tone = 'slate') {
  const tones = {
    amber: 'bg-amber-50 text-amber-700 border-amber-200',
    emerald: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    blue: 'bg-blue-50 text-blue-700 border-blue-200',
    red: 'bg-red-50 text-red-700 border-red-200',
    slate: 'bg-slate-50 text-slate-600 border-slate-200',
  }
  return tones[tone] || tones.slate
}

function updateStatusClass(status = '') {
  if (status === 'confirmed_scheduled') return 'border-emerald-200 bg-emerald-50 text-emerald-700'
  if (status === 'trainer_email_failed' || status === 'calendar_failed') return 'border-red-200 bg-red-50 text-red-700'
  if (status === 'needs_manual_review' || status === 'trainer_email_missing') return 'border-amber-200 bg-amber-50 text-amber-700'
  return 'border-slate-200 bg-slate-50 text-slate-600'
}

function valueOrDash(value) {
  return value === undefined || value === null || value === '' ? '-' : value
}

function firstText(...values) {
  return values.find(value => typeof value === 'string' && value.trim())?.trim() || ''
}

function Stat({ icon: Icon, label, value, tone = 'blue' }) {
  const tones = {
    blue: 'text-blue-600 bg-blue-50',
    amber: 'text-amber-600 bg-amber-50',
    emerald: 'text-emerald-600 bg-emerald-50',
    slate: 'text-slate-600 bg-slate-100',
  }
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <div className="flex items-center justify-between">
        <span className="text-sm font-medium text-slate-500">{label}</span>
        <span className={clsx('flex h-9 w-9 items-center justify-center rounded-lg', tones[tone])}>
          <Icon className="h-4 w-4" />
        </span>
      </div>
      <p className="mt-2 text-2xl font-bold text-slate-900">{value}</p>
    </div>
  )
}

function ClientUpdatePanel({ updates = [], loading, onRetry, retryingId = '' }) {
  const latest = updates.slice(0, 5)
  const scheduled = updates.filter(item => item.confirmation_status === 'confirmed_scheduled').length
  const waiting = updates.filter(item => ['sent', 'auto_sent'].includes(item.confirmation_status)).length
  const review = updates.filter(item =>
    ['needs_manual_review', 'calendar_failed', 'trainer_email_failed', 'trainer_email_missing'].includes(item.confirmation_status)
  ).length

  return (
    <section className="rounded-lg border border-slate-200 bg-white shadow-sm">
      <div className="border-b border-slate-200 p-4">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
          <div>
            <p className="text-xs font-bold uppercase tracking-wide text-slate-400">Client Updates</p>
            <h2 className="mt-1 text-lg font-bold text-slate-950">Slot confirmation and Meet scheduling</h2>
            <p className="mt-1 text-sm text-slate-500">
              Track the handoff after trainer slots are shared with each client.
            </p>
          </div>
          <div className="grid grid-cols-3 gap-2 text-center">
            <div className="rounded-lg border border-slate-200 px-3 py-2">
              <p className="text-lg font-bold text-slate-950">{waiting}</p>
              <p className="text-[11px] font-semibold uppercase text-slate-400">Waiting</p>
            </div>
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2">
              <p className="text-lg font-bold text-emerald-700">{scheduled}</p>
              <p className="text-[11px] font-semibold uppercase text-emerald-600">Scheduled</p>
            </div>
            <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2">
              <p className="text-lg font-bold text-amber-700">{review}</p>
              <p className="text-[11px] font-semibold uppercase text-amber-600">Review</p>
            </div>
          </div>
        </div>
      </div>

      {loading ? (
        <div className="flex items-center gap-2 p-4 text-sm text-slate-500">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading client updates
        </div>
      ) : latest.length === 0 ? (
        <div className="p-4 text-sm text-slate-500">
          No client slot updates yet. Once trainer slots are sent to clients, they will appear here.
        </div>
      ) : (
        <div className="divide-y divide-slate-100">
          {latest.map(item => {
            const canRetry = ['calendar_failed', 'trainer_email_failed', 'client_email_failed'].includes(item.confirmation_status)
            return (
            <div key={item.email_id} className="grid gap-3 p-4 lg:grid-cols-[1.2fr_1fr_auto] lg:items-center">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="font-semibold text-slate-950">{item.technology || 'Training'}</p>
                  {item.slot_ref && (
                    <span className="rounded-md bg-slate-100 px-2 py-1 text-xs font-bold text-slate-600">{item.slot_ref}</span>
                  )}
                </div>
                <p className="mt-1 text-sm text-slate-500">
                  {item.client_company || item.client_name || item.to_email || 'Client'} {'->'} {item.trainer_name || 'Trainer'}
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <span className="inline-flex items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1 text-xs font-semibold text-blue-700">
                  <CalendarCheck className="h-3.5 w-3.5" />
                  {item.confirmed_slot?.date_time_text || item.confirmed_slot?.start_iso || 'Awaiting client time'}
                </span>
                {item.meet_link && (
                  <a
                    href={item.meet_link}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700"
                  >
                    <Video className="h-3.5 w-3.5" /> Meet
                  </a>
                )}
                {item.requirement_id && (
                  <span className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-semibold text-slate-600">
                    <Link2 className="h-3.5 w-3.5" /> {item.requirement_id}
                  </span>
                )}
                {item.client_email_sent && (
                  <span className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700">
                    <Mail className="h-3.5 w-3.5" /> Client notified
                  </span>
                )}
                {item.trainer_email_sent && (
                  <span className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700">
                    <CheckCircle2 className="h-3.5 w-3.5" /> Trainer notified
                  </span>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2 lg:justify-end">
                <span className={clsx('w-fit rounded-lg border px-2.5 py-1 text-xs font-bold capitalize', updateStatusClass(item.confirmation_status))}>
                  {(item.confirmation_status || 'sent').replaceAll('_', ' ')}
                </span>
                {canRetry && (
                  <button
                    onClick={() => onRetry?.(item)}
                    disabled={retryingId === item.email_id}
                    className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-2.5 py-1 text-xs font-bold text-white hover:bg-blue-700 disabled:opacity-60"
                  >
                    {retryingId === item.email_id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                    Retry
                  </button>
                )}
              </div>
            </div>
          )})}
        </div>
      )}
    </section>
  )
}

function DetailModal({
  request,
  onClose,
  onCreateRequirement,
  onRegenerateReply,
  processingId = '',
  regeneratingId = '',
  generationMode = 'template',
}) {
  const [trainerMails, setTrainerMails] = useState([])
  const [loadingMails, setLoadingMails] = useState(false)
  const [trainerMailsError, setTrainerMailsError] = useState('')
  const detailScrollRef = useRef(null)

  useEffect(() => {
    let cancelled = false
    const loadTrainerMails = async () => {
      if (!request?.requirement_id) {
        setTrainerMails([])
        setTrainerMailsError('')
        return
      }
      setLoadingMails(true)
      setTrainerMailsError('')
      try {
        const res = await api.get('/emails', {
          // The email-service endpoint accepts page_size, not limit. Load all
          // recent records for this requirement and identify trainer messages
          // from their mail type/trainer fields so legacy logs without a
          // direction field are still visible.
          params: { requirement_id: request.requirement_id, page: 1, page_size: 100 },
        })
        const trainerMailTypes = new Set(['mail1', 'first', 'mail1_reminder', 'mail2', 'mail2_followup'])
        const emails = (res.data?.emails || []).filter(mail => {
          const direction = String(mail.direction || '').toLowerCase()
          const isTrainerMail = trainerMailTypes.has(String(mail.mail_type || '').toLowerCase()) ||
            Boolean(mail.trainer_id || mail.trainer_name)
          return isTrainerMail && (!direction || direction === 'outbound')
        })
        if (!cancelled) setTrainerMails(emails)
      } catch (error) {
        if (!cancelled) {
          setTrainerMails([])
          setTrainerMailsError(error?.response?.data?.detail || error?.message || 'Could not load trainer email history.')
        }
      } finally {
        if (!cancelled) setLoadingMails(false)
      }
    }
    loadTrainerMails()
    return () => { cancelled = true }
  }, [request?.requirement_id])

  if (!request) return null
  const extracted = request.extracted || {}
  const reply = request.generated_reply || {}
  const replyAnalysis = request.reply_analysis || reply.reply_analysis || {}
  const status = STATUS_META[request.status] || { label: request.status || 'Unknown', tone: 'slate' }
  const originalBody = firstText(
    request.clean_body,
    request.raw_body,
    request.body,
    request.body_text,
    request.text_body,
    request.html_body,
    request.body_snippet,
    request.email_body,
    request.classification_body,
    request.email_summary,
    extracted.original_email,
    extracted.email_body,
    extracted.email_summary,
    request.reply_text,
    request.message,
  )
  const capturedSummary = [
    extracted.technology_needed && `Technology: ${extracted.technology_needed}`,
    extracted.duration_days && `Duration: ${extracted.duration_days} days`,
    extracted.duration_hours && `Duration: ${extracted.duration_hours} hours`,
    extracted.mode && `Mode: ${extracted.mode}`,
    extracted.participant_count && `Participants: ${extracted.participant_count}`,
    extracted.location && `Location: ${extracted.location}`,
    extracted.preferred_dates && `Dates: ${extracted.preferred_dates}`,
    (extracted.budget_total || extracted.budget_per_day) && `Budget: ${extracted.budget_total || extracted.budget_per_day}`,
  ].filter(Boolean).join('\n')

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4 backdrop-blur-sm"
      onWheelCapture={(event) => {
        const scrollArea = detailScrollRef.current
        if (!event.deltaY || !scrollArea || scrollArea.scrollHeight <= scrollArea.clientHeight) return
        event.preventDefault()
        const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? scrollArea.clientHeight : 1
        const nextScrollTop = scrollArea.scrollTop + event.deltaY * unit
        scrollArea.scrollTop = Math.max(0, Math.min(nextScrollTop, scrollArea.scrollHeight - scrollArea.clientHeight))
      }}
    >
      <div className="flex h-[90dvh] max-h-[90vh] w-full max-w-5xl flex-col rounded-xl bg-white shadow-xl">
        <div className="flex items-start justify-between gap-4 border-b border-slate-200 p-5">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-lg font-bold text-slate-900">{extracted.technology_needed || request.subject || 'Client Request'}</h2>
              <span className={clsx('rounded-full border px-2.5 py-1 text-xs font-semibold', statusClass(status.tone))}>
                {status.label}
              </span>
            </div>
            <p className="mt-1 text-sm text-slate-500">{request.from_name || request.from_email} - {request.from_email}</p>
          </div>
          <button onClick={onClose} className="rounded-lg p-2 text-slate-400 hover:bg-slate-100 hover:text-slate-600">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div ref={detailScrollRef} className="min-h-0 flex-1 overflow-y-auto overscroll-y-contain p-5">
          <div className="grid gap-4 md:grid-cols-3">
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-4">
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-400">Requirement</p>
              <div className="mt-3 space-y-2 text-sm text-slate-700">
                <p><strong>Technology:</strong> {valueOrDash(extracted.technology_needed)}</p>
                <p><strong>Duration:</strong> {extracted.duration_days ? `${extracted.duration_days} days` : valueOrDash(extracted.duration_hours && `${extracted.duration_hours} hours`)}</p>
                <p><strong>Mode:</strong> {valueOrDash(extracted.mode)}</p>
                <p><strong>Participants:</strong> {valueOrDash(extracted.participant_count)}</p>
                <p><strong>Location:</strong> {valueOrDash(extracted.location)}</p>
                <p><strong>Dates:</strong> {valueOrDash(extracted.preferred_dates || extracted.timeline_start)}</p>
                <p><strong>Budget:</strong> {valueOrDash(extracted.budget_total || extracted.budget_per_day)}</p>
              </div>
            </div>

            <div className="rounded-lg border border-slate-200 bg-slate-50 p-4 md:col-span-2">
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-400">Original Email</p>
              <p className="mt-2 text-sm font-semibold text-slate-900">{request.subject}</p>
              <div className="mt-3 max-w-full overflow-visible whitespace-pre-wrap break-words rounded-lg bg-white p-3 font-mono text-sm leading-6 text-slate-700">
                {originalBody || capturedSummary || 'No email body captured in this stored email record.'}
              </div>
            </div>
          </div>

          <div className="mt-4 rounded-lg border border-slate-200 bg-white p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-400">Generated Reply</p>
                <p className="mt-1 text-xs text-slate-500">
                  {generationMode === 'ai'
                    ? 'AI writes replies automatically. When auto-send is enabled, it sends them to the client.'
                    : 'Approved template mode is active. Generate a reply from the email and stored records.'}
                </p>
              </div>
              <button
                onClick={() => onRegenerateReply?.(request)}
                disabled={regeneratingId === request.email_id}
                title={generationMode === 'ai' ? 'Generate an AI reply; auto-send sends it to the client' : 'Generate a reply from approved templates and stored records'}
                className="inline-flex items-center gap-1.5 rounded-lg border border-violet-200 bg-violet-50 px-3 py-2 text-xs font-semibold text-violet-700 hover:bg-violet-100 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {regeneratingId === request.email_id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                {reply.body
                  ? (generationMode === 'ai' ? 'Regenerate with AI' : 'Regenerate reply')
                  : (generationMode === 'ai' ? 'Generate with AI' : 'Generate reply')}
              </button>
            </div>
            <p className="mt-2 text-sm font-semibold text-slate-900">{reply.subject || 'No reply generated'}</p>
            <pre className="mt-3 whitespace-pre-wrap rounded-lg bg-slate-50 p-3 text-sm leading-6 text-slate-700">
              {reply.body || 'No generated reply available.'}
            </pre>
            {replyAnalysis.sender_intent && (
              <details className="mt-3 rounded-lg border border-violet-100 bg-violet-50/60 p-3">
                <summary className="cursor-pointer text-xs font-semibold text-violet-800">Why this reply</summary>
                <div className="mt-3 grid gap-3 text-sm text-slate-700 md:grid-cols-2">
                  <p><strong>Sender intent:</strong> {replyAnalysis.sender_intent}</p>
                  <p><strong>Observed tone:</strong> {replyAnalysis.observed_tone}</p>
                  <p><strong>Conversation stage:</strong> {replyAnalysis.communication_stage}</p>
                  <p><strong>Reply strategy:</strong> {replyAnalysis.reply_strategy}</p>
                  {replyAnalysis.needs_human_review && (
                    <p className="font-semibold text-amber-800 md:col-span-2">Manual review: {replyAnalysis.human_review_reason || 'The message needs a human review before sending.'}</p>
                  )}
                  {Array.isArray(replyAnalysis.verified_facts) && replyAnalysis.verified_facts.length > 0 && (
                    <div><strong>Facts used:</strong><ul className="mt-1 list-disc pl-5">{replyAnalysis.verified_facts.map((fact, i) => <li key={`fact-${i}`}>{fact}</li>)}</ul></div>
                  )}
                  {Array.isArray(replyAnalysis.unresolved_questions) && replyAnalysis.unresolved_questions.length > 0 && (
                    <div><strong>Still needs confirmation:</strong><ul className="mt-1 list-disc pl-5">{replyAnalysis.unresolved_questions.map((item, i) => <li key={`question-${i}`}>{item}</li>)}</ul></div>
                  )}
                  {Array.isArray(replyAnalysis.commitments_to_avoid) && replyAnalysis.commitments_to_avoid.length > 0 && (
                    <div className="md:col-span-2"><strong>Guardrails:</strong><ul className="mt-1 list-disc pl-5">{replyAnalysis.commitments_to_avoid.map((item, i) => <li key={`guard-${i}`}>{item}</li>)}</ul></div>
                  )}
                </div>
              </details>
            )}
          </div>

          <div className="mt-4 rounded-lg border border-slate-200 bg-white p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-400">Trainer Mails For This Request</p>
                <p className="mt-1 text-sm text-slate-500">
                  {request.requirement_id
                    ? `Requirement ${request.requirement_id}`
                    : 'No requirement has been created from this client email yet.'}
                </p>
              </div>
              {request.requirement_id ? (
                <button
                  onClick={() => window.open(`${shortlistPath(request)}?requirement_id=${encodeURIComponent(request.requirement_id)}`, '_blank')}
                  className="rounded-lg bg-blue-600 px-3 py-2 text-xs font-semibold text-white hover:bg-blue-700"
                >
                  Open Shortlist
                </button>
              ) : (
                <button
                  onClick={() => onCreateRequirement?.(request)}
                  disabled={processingId === request.email_id}
                  className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-700 hover:bg-emerald-100 disabled:opacity-60"
                >
                  {processingId === request.email_id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FileText className="h-3.5 w-3.5" />}
                  Create Requirement
                </button>
              )}
            </div>

            {!request.requirement_id ? (
              <div className="mt-4 rounded-lg bg-slate-50 p-4 text-sm text-slate-500">
                Approve/process this client request first. After a requirement is created and trainer mails are sent, they will show here.
              </div>
            ) : loadingMails ? (
              <div className="mt-4 flex items-center gap-2 rounded-lg bg-slate-50 p-4 text-sm text-slate-500">
                <Loader2 className="h-4 w-4 animate-spin" /> Loading trainer mails...
              </div>
            ) : trainerMailsError ? (
              <div className="mt-4 rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">
                Could not load trainer mail history: {trainerMailsError}
              </div>
            ) : trainerMails.length === 0 ? (
              <div className="mt-4 rounded-lg bg-slate-50 p-4 text-sm text-slate-500">
                No trainer mails sent yet for this client request.
              </div>
            ) : (
              <div className="mt-4 overflow-x-auto">
                <table className="min-w-full divide-y divide-slate-200 text-sm">
                  <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
                    <tr>
                      <th className="px-3 py-2">Trainer</th>
                      <th className="px-3 py-2">Mail Type</th>
                      <th className="px-3 py-2">Subject</th>
                      <th className="px-3 py-2">Email</th>
                      <th className="px-3 py-2">WhatsApp</th>
                      <th className="px-3 py-2">Reply</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {trainerMails.map(mail => {
                      const whatsapp = mail.whatsapp_summary || {}
                      return (
                        <tr key={mail.email_id}>
                          <td className="px-3 py-3 align-top">
                            <p className="font-semibold text-slate-900">{mail.trainer_name || '-'}</p>
                            <p className="text-xs text-slate-500">{mail.to_email}</p>
                          </td>
                          <td className="px-3 py-3 align-top">
                            <span className="rounded-full bg-slate-100 px-2 py-1 text-xs font-semibold text-slate-600">
                              {mail.mail_type || '-'}
                            </span>
                          </td>
                          <td className="max-w-xs px-3 py-3 align-top text-slate-700">
                            <p className="line-clamp-2">{mail.subject || '-'}</p>
                            <p className="mt-1 text-xs text-slate-400">{fmtDate(mail.sent_at || mail.created_at)}</p>
                          </td>
                          <td className="px-3 py-3 align-top">
                            <span className={clsx('rounded-full border px-2 py-1 text-xs font-semibold',
                              mail.status === 'sent' ? 'border-emerald-200 bg-emerald-50 text-emerald-700' : 'border-red-200 bg-red-50 text-red-700'
                            )}>
                              {mail.status || 'unknown'}
                            </span>
                          </td>
                          <td className="px-3 py-3 align-top">
                            <span className={clsx('rounded-full border px-2 py-1 text-xs font-semibold',
                              whatsapp.success ? 'border-emerald-200 bg-emerald-50 text-emerald-700' : 'border-amber-200 bg-amber-50 text-amber-700'
                            )}>
                              {whatsapp.status || (whatsapp.success ? 'queued' : 'not sent')}
                            </span>
                            {(whatsapp.to_number || whatsapp.from_number) && (
                              <div className="mt-1 max-w-[180px] space-y-0.5 text-xs text-slate-500">
                                {whatsapp.to_number && <p className="break-all">To: {whatsapp.to_number}</p>}
                                {whatsapp.from_number && <p className="break-all">From: {whatsapp.from_number}</p>}
                              </div>
                            )}
                          </td>
                          <td className="px-3 py-3 align-top">
                            <span className={clsx('rounded-full border px-2 py-1 text-xs font-semibold',
                              mail.reply_received ? 'border-blue-200 bg-blue-50 text-blue-700' : 'border-slate-200 bg-slate-50 text-slate-500'
                            )}>
                              {mail.reply_received ? 'Received' : 'Waiting'}
                            </span>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}

export default function ClientRequests() {
  const navigate = useNavigate()
  const [requests, setRequests] = useState([])
  const [clientUpdates, setClientUpdates] = useState([])
  const [stats, setStats] = useState({})
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [syncing, setSyncing] = useState(false)
  const [lastInboxSyncAt, setLastInboxSyncAt] = useState(null)
  const [inboxSyncError, setInboxSyncError] = useState('')
  const [processingId, setProcessingId] = useState('')
  const [deletingId, setDeletingId] = useState('')
  const [retryingUpdateId, setRetryingUpdateId] = useState('')
  const [regeneratingId, setRegeneratingId] = useState('')
  const [generationMode, setGenerationMode] = useState('template')
  const [filter, setFilter] = useState('all')
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState(null)
  const autoSyncRunningRef = useRef(false)
  const inboxSyncRef = useRef(null)
  const requestGate = useRef(createRequestGate())

  const loadRequests = async (silent = false) => {
    if (silent && document.hidden) return
    const request = requestGate.current.start({ supersede: !silent })
    if (!request) return
    if (!silent) setLoading(true)
    if (!silent) setLoadError('')
    try {
      const [requestsResult, updatesResult] = await Promise.allSettled([
        api.get('/inbox', {
          params: { status: filter === 'all' ? '' : filter, include_hidden: false, limit: 80 },
          timeout: 20000,
          signal: request.signal,
          retry: false,
        }),
        api.get('/client-updates', { params: { limit: 25 }, timeout: 20000, signal: request.signal, retry: false }),
      ])
      if (!request.isCurrent()) return
      const errors = []
      if (requestsResult.status === 'fulfilled') {
        const requestsRes = requestsResult.value
        setRequests(requestsRes.data.emails || [])
        setStats({ ...(requestsRes.data.stats || {}), visible_total: requestsRes.data.total || 0 })
      } else {
        errors.push('client requests')
      }
      if (updatesResult.status === 'fulfilled') {
        setClientUpdates(updatesResult.value.data.updates || [])
      } else {
        errors.push('client updates')
      }
      if (errors.length) {
        const message = `Could not load ${errors.join(' and ')}. Check the connection and retry.`
        setLoadError(message)
        if (!silent) toast.error(message)
      } else {
        setLoadError('')
      }
    } finally {
      if (request.isCurrent()) { if (!silent) setLoading(false); request.finish() }
    }
  }

  const refreshInterval = useRef(null)

  useEffect(() => {
    loadRequests()
    refreshInterval.current = window.setInterval(() => loadRequests(true), REQUEST_REFRESH_INTERVAL_MS)
    return () => {
      if (refreshInterval.current) {
        window.clearInterval(refreshInterval.current)
        refreshInterval.current = null
      }
      requestGate.current.cancel()
    }
  }, [filter])

  useEffect(() => {
    api.get('/requirements/generation-mode')
      .then(res => setGenerationMode(res.data?.generation_mode === 'ai' ? 'ai' : 'template'))
      .catch(() => setGenerationMode('template'))
  }, [])

  const syncNow = async (silent = false) => {
    if (autoSyncRunningRef.current) return
    autoSyncRunningRef.current = true
    if (!silent) setSyncing(true)
    try {
      const res = await syncGmailInbox({ limit: 100, process: false })
      const stored = Number(res.stored ?? res.processed_count ?? 0)
      setLastInboxSyncAt(new Date())
      setInboxSyncError('')
      if (!silent) toast.success(stored
        ? 'Inbox checked: ' + stored + ' message(s) refreshed for review'
        : 'Inbox checked. No matching messages were found.'
      )
      await loadRequests(true)
    } catch (e) {
      const message = e.response?.data?.detail || e.message || 'Inbox sync failed'
      setInboxSyncError(message)
      if (!silent) toast.error(message)
    } finally {
      autoSyncRunningRef.current = false
      if (!silent) setSyncing(false)
    }
  }

  inboxSyncRef.current = syncNow

  useEffect(() => {
    const runInboxSync = () => {
      if (document.hidden) return
      inboxSyncRef.current?.(true)
    }
    const handleVisibilityChange = () => {
      if (!document.hidden) runInboxSync()
    }
    runInboxSync()
    const interval = window.setInterval(runInboxSync, INBOX_AUTO_SYNC_INTERVAL_MS)
    document.addEventListener('visibilitychange', handleVisibilityChange)
    return () => {
      window.clearInterval(interval)
      document.removeEventListener('visibilitychange', handleVisibilityChange)
    }
  }, [])

  const retryClientUpdate = async item => {
    if (!item?.email_id || retryingUpdateId) return
    setRetryingUpdateId(item.email_id)
    try {
      const res = await api.post(`/client-updates/${item.email_id}/retry-schedule`)
      if (res.data?.status === 'confirmed_scheduled') {
        toast.success('Calendar created and both client/trainer notifications sent')
      } else {
        toast.error(res.data?.error || `Retry ended with status: ${res.data?.status || 'unknown'}`)
      }
      await loadRequests()
    } catch (e) {
      toast.error(e.response?.data?.detail || e.message || 'Calendar retry failed')
    } finally {
      setRetryingUpdateId('')
    }
  }

  const createRequirementFromEmail = async item => {
    if (!item?.email_id || processingId) return
    setProcessingId(item.email_id)
    try {
      const res = await api.post(`/inbox/${item.email_id}/create-requirement`)
      const reqId = res.data?.requirement_id
      const sent = res.data?.mail_automation?.sent || 0
      toast.success(reqId ? `Requirement ${reqId} created, ${sent} trainer mail(s) sent` : 'Requirement processing completed')
      if (reqId) {
        setSelected(current => current?.email_id === item.email_id ? {
          ...current,
          requirement_id: reqId,
          requirement_created: true,
          pipeline_target: res.data?.pipeline_target || res.data?.pipeline_page || current.pipeline_target,
          pipeline_page: res.data?.pipeline_page || res.data?.pipeline_target || current.pipeline_page,
          batch_flow: res.data?.batch_flow || current.batch_flow,
          mail_automation: res.data?.mail_automation || current.mail_automation,
          status: res.data?.status || current.status,
        } : current)
      }
      await loadRequests()
    } catch (e) {
      toast.error(e.response?.data?.detail || e.message || 'Could not create requirement')
    } finally {
      setProcessingId('')
    }
  }

  const regenerateClientReply = async item => {
    if (!item?.email_id || regeneratingId) return
    setRegeneratingId(item.email_id)
    try {
      const res = await api.post(`/inbox/${item.email_id}/regenerate-reply`, {})
      const generatedReply = res.data?.generated_reply || {}
      const clientStatus = res.data?.status || 'pending_approval'
      const replyStatus = res.data?.reply_status || clientStatus
      setSelected(current => current?.email_id === item.email_id
        ? { ...current, generated_reply: generatedReply, reply_analysis: res.data?.reply_analysis || generatedReply.reply_analysis, ai_reply: res.data?.reply || generatedReply.body, status: clientStatus, reply_status: replyStatus }
        : current)
      setRequests(current => current.map(request => request.email_id === item.email_id
        ? { ...request, generated_reply: generatedReply, reply_analysis: res.data?.reply_analysis || generatedReply.reply_analysis, ai_reply: res.data?.reply || generatedReply.body, status: clientStatus, reply_status: replyStatus }
        : request))
      const replySource = res.data?.generation_source === 'template' ? 'Approved template' : 'AI'
      if (replyStatus === 'sent') toast.success(`${replySource} reply generated and sent to the client.`)
      else if (replyStatus === 'pending_review') toast.success(`${replySource} reply generated and saved as a draft. Auto-send is disabled.`)
      else toast.error(res.data?.error || `${replySource} reply was generated, but it could not be sent.`)
    } catch (e) {
      toast.error(e.response?.data?.detail || e.message || 'Could not generate the reply')
    } finally {
      setRegeneratingId('')
    }
  }

  const deleteClientRequest = async item => {
    if (!item?.email_id || deletingId) return
    const label = item.from_name || item.from_email || item.subject || 'this client request'
    if (!window.confirm(`Delete ${label} from Client Requests?`)) return
    setDeletingId(item.email_id)
    try {
      if (item.requirement_id) {
        try {
          await api.delete(`/requirements/${item.requirement_id}`)
        } catch (e) {
          if (e.response?.status !== 404) throw e
        }
      }
      try {
        await api.delete(`/inbox/${item.email_id}`)
      } catch (e) {
        if (e.response?.status !== 404) throw e
      }
      setRequests(prev => prev.filter(req => req.email_id !== item.email_id))
      setSelected(current => current?.email_id === item.email_id ? null : current)
      toast.success('Client request deleted')
      await loadRequests(true)
    } catch (e) {
      toast.error(e.response?.data?.detail || e.message || 'Could not delete client request')
    } finally {
      setDeletingId('')
    }
  }

  const filtered = useMemo(() => {
    const term = query.trim().toLowerCase()
    if (!term) return requests
    return requests.filter(item => {
      const extracted = item.extracted || {}
      return [
        item.from_name,
        item.from_email,
        item.subject,
        extracted.client_company,
        extracted.technology_needed,
        extracted.location,
        item.requirement_id,
      ].some(value => String(value || '').toLowerCase().includes(term))
    })
  }, [requests, query])

  const statValues = useMemo(() => {
    const autoSent = Number(stats.auto_sent || 0)
    const pending = Number(stats.pending_approval || 0)
    const created = Number(stats.requirements_created || 0)
    return [
      { icon: Mail, label: 'Client Requests', value: stats.visible_total || 0, tone: 'blue' },
      { icon: AlertTriangle, label: 'Pending', value: pending, tone: 'amber' },
      { icon: Send, label: 'Auto Sent', value: autoSent, tone: 'emerald' },
      { icon: CheckCircle2, label: 'Requirements Created', value: created, tone: 'slate' },
    ]
  }, [stats])

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-4 xl:flex-row xl:items-start xl:justify-between">
        <div>
          <h1 className="page-title flex items-center gap-2">
            <BriefcaseBusiness className="h-6 w-6 text-blue-500" /> Client Requests
          </h1>
          <p className="mt-1 text-sm text-slate-500" aria-live="polite">
            Saved requests refresh every 15 seconds. Gmail is checked automatically every 3 minutes while this page is open.
            {lastInboxSyncAt && ` Last checked ${lastInboxSyncAt.toLocaleTimeString()}.`}
            {inboxSyncError && ` Last inbox check failed: ${inboxSyncError}`}
          </p>
          <div className={clsx('mt-3 flex flex-wrap items-center gap-3 rounded-xl border px-3 py-2.5 text-sm', generationMode === 'ai' ? 'border-violet-300 bg-violet-50/60' : 'border-slate-300 bg-slate-50')}>
            <Sparkles className={clsx('h-4 w-4', generationMode === 'ai' ? 'text-violet-700' : 'text-slate-500')} />
            <span className="text-xs font-bold uppercase tracking-wide text-slate-700">AI reply generation</span>
            <span className={clsx('rounded-full px-2.5 py-1 text-xs font-bold', generationMode === 'ai' ? 'bg-violet-100 text-violet-800' : 'bg-slate-200 text-slate-700')}>
              {generationMode === 'ai' ? 'ON — AI WRITES DRAFTS' : 'OFF — APPROVED TEMPLATES'}
            </span>
            <span className="text-xs text-slate-500">Controlled from Dashboard.</span>
          </div>
        </div>

        <div className="flex flex-wrap gap-2">
          <button onClick={() => syncNow(false)} disabled={syncing} className="btn-secondary text-sm disabled:opacity-50">
            {syncing ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
            {syncing ? 'Checking Inbox...' : 'Check Inbox Now'}
          </button>
          <button onClick={() => navigate('/inbox')} className="btn-secondary text-sm">
            <FileText className="h-4 w-4" /> Review Drafts
          </button>
          <button onClick={() => navigate('/client-mail-pipeline')} className="btn-secondary text-sm">
            <Send className="h-4 w-4" /> Mail Pipeline
          </button>
          <button onClick={() => navigate('/admin')} className="btn-primary text-sm">
            <ExternalLink className="h-4 w-4" /> Gmail Settings
          </button>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {statValues.map(item => <Stat key={item.label} {...item} />)}
      </div>

      <ClientUpdatePanel
        updates={clientUpdates}
        loading={loading}
        onRetry={retryClientUpdate}
        retryingId={retryingUpdateId}
      />

      <div className="flex flex-col gap-3 rounded-lg border border-slate-200 bg-white p-4 shadow-sm lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-wrap gap-2">
          {FILTERS.map(tab => (
            <button
              key={tab.key}
              onClick={() => setFilter(tab.key)}
              className={clsx(
                'rounded-lg px-3 py-2 text-sm font-semibold transition',
                filter === tab.key
                  ? 'bg-blue-600 text-white shadow-sm'
                  : 'border border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
              )}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div className="relative w-full lg:w-80">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            value={query}
            onChange={e => setQuery(e.target.value)}
            placeholder="Search client, tech, location..."
            className="w-full rounded-lg border border-slate-200 bg-slate-50 py-2 pl-9 pr-3 text-sm outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-500/10"
          />
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        {loadError && !loading && (
          <div className="m-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900" role="alert">
            <span>{loadError}</span>
            <button type="button" onClick={() => loadRequests()} className="btn-secondary text-xs"><RefreshCw className="h-3.5 w-3.5" /> Retry</button>
          </div>
        )}
        {loading ? (
          <div className="flex items-center justify-center py-16 text-slate-400">
            <Loader2 className="mr-2 h-5 w-5 animate-spin" /> Loading client requests
          </div>
        ) : filtered.length === 0 ? (
          <div className="py-16 text-center text-slate-400">
            <Mail className="mx-auto mb-3 h-10 w-10 opacity-40" />
            <p className="font-medium text-slate-500">No client requests found</p>
            <p className="mt-1 text-sm">Connect the client inbox and click Check Inbox Now.</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-sm">
              <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-4 py-3">Client</th>
                  <th className="px-4 py-3">Requirement</th>
                  <th className="px-4 py-3">Details</th>
                  <th className="px-4 py-3">Budget</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {filtered.map(item => {
                  const extracted = item.extracted || {}
                  const status = STATUS_META[item.status] || { label: item.status || 'Unknown', tone: 'slate' }
                  const confidence = Number(item.confidence ?? extracted.confidence ?? 0)
                  return (
                    <tr key={item.email_id} className="hover:bg-slate-50">
                      <td className="px-4 py-4 align-top">
                        <p className="font-semibold text-slate-900">{item.from_name || item.from_email || 'Client'}</p>
                        <p className="mt-1 text-xs text-slate-500">{item.from_email}</p>
                        <p className="mt-1 flex items-center gap-1 text-xs text-slate-400">
                          <Clock className="h-3 w-3" /> {fmtDate(item.received_at || item.created_at || item.updated_at)}
                        </p>
                      </td>
                      <td className="px-4 py-4 align-top">
                        <p className="font-semibold text-slate-900">{extracted.technology_needed || 'Technology pending'}</p>
                        <p className="mt-1 line-clamp-2 max-w-xs text-xs text-slate-500">{extracted.email_summary || item.subject}</p>
                        {item.requirement_id && <p className="mt-1 text-xs font-semibold text-blue-600">{item.requirement_id}</p>}
                      </td>
                      <td className="px-4 py-4 align-top">
                        <div className="flex flex-wrap gap-1.5">
                          <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 px-2 py-1 text-xs text-slate-600">
                            <CalendarDays className="h-3 w-3" /> {extracted.duration_days ? `${extracted.duration_days} days` : valueOrDash(extracted.preferred_dates || extracted.timeline_start)}
                          </span>
                          <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 px-2 py-1 text-xs text-slate-600">
                            <Users className="h-3 w-3" /> {valueOrDash(extracted.participant_count)}
                          </span>
                          <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 px-2 py-1 text-xs text-slate-600">
                            <MapPin className="h-3 w-3" /> {valueOrDash(extracted.location || extracted.mode)}
                          </span>
                        </div>
                      </td>
                      <td className="px-4 py-4 align-top">
                        <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 px-2 py-1 text-xs font-semibold text-slate-700">
                          <IndianRupee className="h-3 w-3" />
                          {valueOrDash(extracted.budget_total || extracted.budget_per_day)}
                        </span>
                      </td>
                      <td className="px-4 py-4 align-top">
                        <div className="flex flex-col items-start gap-2">
                          <span className={clsx('rounded-full border px-2 py-1 text-xs font-semibold', statusClass(status.tone))}>
                            {status.label}
                          </span>
                          <span
                            title="Heuristic extraction score only. It does not verify the sender's identity or prove the request is legitimate."
                            className={clsx('rounded-full border px-2 py-1 text-xs font-semibold', confidenceTone(confidence))}
                          >
                            {Math.round(confidence * 100)}% extraction score
                          </span>
                        </div>
                      </td>
                      <td className="px-4 py-4 text-right align-top">
                        <div className="flex justify-end gap-2">
                          {!item.requirement_id && (
                            <button
                              onClick={() => createRequirementFromEmail(item)}
                              disabled={processingId === item.email_id}
                              className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-700 hover:bg-emerald-100 disabled:opacity-60"
                            >
                              {processingId === item.email_id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FileText className="h-3.5 w-3.5" />}
                              Create Req
                            </button>
                          )}
                          <button
                            onClick={() => deleteClientRequest(item)}
                            disabled={deletingId === item.email_id}
                            title="Delete client request"
                            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-red-200 bg-red-50 text-red-600 hover:bg-red-100 disabled:opacity-60"
                          >
                            {deletingId === item.email_id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}
                          </button>
                          <button onClick={() => setSelected(item)} className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50">
                            View
                          </button>
                          <button onClick={() => navigate('/inbox')} className="rounded-lg bg-blue-600 px-3 py-2 text-xs font-semibold text-white hover:bg-blue-700">
                            Review
                          </button>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <DetailModal
        request={selected}
        onClose={() => setSelected(null)}
        onCreateRequirement={createRequirementFromEmail}
        onRegenerateReply={regenerateClientReply}
        processingId={processingId}
        regeneratingId={regeneratingId}
        generationMode={generationMode}
      />
    </div>
  )
}
