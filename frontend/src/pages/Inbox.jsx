import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import clsx from 'clsx'
import {
  AlertTriangle, Bot, CheckCircle2, Clock, ExternalLink, FileText, Mail, MessageSquare,
  RefreshCw, Send, ShieldCheck, SlidersHorizontal, Trash2, Zap
} from 'lucide-react'
import api from '../utils/api'
import { normalizeGmailStatus, saveGmailOAuthPkce } from '../utils/gmailOAuth'

const FILTERS = [
  { key: 'all', label: 'All' },
  { key: 'pending_approval', label: 'Pending Approval' },
  { key: 'auto_sent', label: 'Auto Sent' },
  { key: 'sent', label: 'Sent' },
  { key: 'approved', label: 'Approved' },
  { key: 'rejected', label: 'Rejected' },
]

const STATUS_LABELS = {
  pending_approval: 'Pending Approval',
  auto_sent: 'Auto Sent',
  auto_acknowledged: 'Auto Acknowledged',
  sent: 'Sent',
  approved: 'Approved',
  rejected: 'Rejected',
  spam: 'Spam',
}

const OFFICE_CATEGORY_LABELS = {
  job_application: 'Job Application',
  trainer_interest: 'Trainer Interest',
  vendor_hotlist: 'Vendor Hotlist',
  vendor_followup: 'Vendor Follow-up',
  marketing: 'Marketing',
  admin_alert: 'Admin Alert',
  other: 'Office Mail',
}

function initials(name = '', email = '') {
  const source = name || email
  return source
    .split(/[.\s@_-]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map(part => part[0]?.toUpperCase())
    .join('') || 'CL'
}

function relativeTime(value) {
  if (!value) return ''
  const then = new Date(value).getTime()
  const diff = Math.max(0, Date.now() - then)
  const mins = Math.floor(diff / 60000)
  if (mins < 1) return 'just now'
  if (mins < 60) return `${mins} min ago`
  const hours = Math.floor(mins / 60)
  if (hours < 24) return `${hours} hour${hours === 1 ? '' : 's'} ago`
  const days = Math.floor(hours / 24)
  return `${days} day${days === 1 ? '' : 's'} ago`
}

function confidenceClass(score) {
  if (score >= 0.9) return 'bg-emerald-50 text-emerald-700 border-emerald-200'
  if (score >= 0.7) return 'bg-amber-50 text-amber-700 border-amber-200'
  return 'bg-red-50 text-red-700 border-red-200'
}

function urgencyClass(urgency = '') {
  if (urgency === 'urgent') return 'bg-red-50 text-red-700 border-red-200'
  if (urgency === 'flexible') return 'bg-slate-50 text-slate-600 border-slate-200'
  return 'bg-blue-50 text-blue-700 border-blue-200'
}

function Fact({ label, value }) {
  if (value === null || value === undefined || value === '') return null
  return (
    <span className="inline-flex items-center rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-600">
      {label}: <span className="ml-1 text-slate-900">{value}</span>
    </span>
  )
}

const INBOX_PROVIDERS = new Set(['gmail_api', 'imap', 'smtp_only'])

const normalizeClientInboxCfg = (cfg = {}) => ({
  ...cfg,
  autoProcessingEnabled: cfg.autoSendEnabled ?? cfg.autoProcessingEnabled ?? false,
  inboxProvider: INBOX_PROVIDERS.has(cfg.inboxProvider) ? cfg.inboxProvider : 'smtp_only',
})

function EmailCard({ email, onApprove, onReject, onRegenerate }) {
  const [open, setOpen] = useState(false)
  const [body, setBody] = useState(email.generated_reply?.body || '')
  const [instruction, setInstruction] = useState('')
  const [busy, setBusy] = useState('')
  const navigate = useNavigate()
  const extracted = email.extracted || {}
  const reply = email.generated_reply || {}
  const confidence = Number(email.confidence ?? extracted.confidence ?? 0)
  const missing = extracted.needs_clarification || []
  const company = extracted.client_company || email.from_email?.split('@')[1] || 'Client'
  const officeLabel = OFFICE_CATEGORY_LABELS[email.office_mail_category] || ''
  const attachmentValidation = email.attachment_validation || {}
  const replyAnalysis = email.reply_analysis || reply.reply_analysis || {}
  const purchaseOrderReview = email.purchase_order_extraction || {}
  const purchaseOrderFields = email.extracted_po_fields || purchaseOrderReview.fields || {}
  const purchaseOrderDocuments = purchaseOrderReview.documents || []
  const hasReplyAgentReview = Boolean(replyAnalysis.sender_intent || replyAnalysis.reply_strategy || replyAnalysis.verified_facts?.length || replyAnalysis.unresolved_questions?.length || replyAnalysis.human_review_reason)
  const hasDocumentAgentReview = Boolean(attachmentValidation.match_status || purchaseOrderReview.status || purchaseOrderDocuments.length)

  useEffect(() => {
    setBody(email.generated_reply?.body || '')
  }, [email.generated_reply?.body])

  const approve = async () => {
    setBusy('approve')
    try {
      await onApprove(email.email_id, { body, subject: reply.subject })
    } finally {
      setBusy('')
    }
  }

  const regenerate = async () => {
    setBusy('regenerate')
    try {
      await onRegenerate(email.email_id, instruction)
      setInstruction('')
      setOpen(true)
    } finally {
      setBusy('')
    }
  }

  return (
    <article className="rounded-lg border border-slate-200 bg-white shadow-sm">
      <div className="p-4 sm:p-5">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
          <div className="flex gap-3 min-w-0">
            <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-blue-50 text-sm font-bold text-blue-700">
              {initials(email.from_name, email.from_email)}
            </div>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="font-semibold text-slate-900">{email.from_name || 'Client'}</h3>
                <span className="text-xs text-slate-400">{company}</span>
                <span className="text-xs text-slate-400">{relativeTime(email.received_at)}</span>
              </div>
              <p className="mt-1 truncate text-sm font-medium text-slate-800">{email.subject}</p>
              <p className="mt-2 text-sm leading-6 text-slate-600">{extracted.email_summary || 'No summary available yet.'}</p>
            </div>
          </div>

          <div className="flex flex-wrap gap-2 lg:justify-end">
            {email.auto_send_eligible && (
              <span className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700">
                <Zap className="h-3.5 w-3.5" /> Auto-send eligible
              </span>
            )}
            {officeLabel && (
              <span className="inline-flex items-center gap-1 rounded-lg border border-violet-200 bg-violet-50 px-2.5 py-1 text-xs font-semibold text-violet-700">
                <Mail className="h-3.5 w-3.5" /> {officeLabel}
              </span>
            )}
            <span className={clsx('rounded-lg border px-2.5 py-1 text-xs font-semibold', urgencyClass(extracted.urgency))}>
              {extracted.urgency || 'normal'}
            </span>
            <span className={clsx('rounded-lg border px-2.5 py-1 text-xs font-semibold', confidenceClass(confidence))}>
              {Math.round(confidence * 100)}%
            </span>
            <span className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-semibold text-slate-600">
              {STATUS_LABELS[email.status] || email.status}
            </span>
            {email.needs_attention && !email.attention_resolved && (
              <span className="inline-flex items-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-700">
                <AlertTriangle className="h-3.5 w-3.5" /> Needs attention
                {email.attention_reason && `: ${String(email.attention_reason).replaceAll('_', ' ').replace(':', ': ')}`}
              </span>
            )}
          </div>
        </div>

        <div className="mt-4 flex flex-wrap gap-2">
          <span className="inline-flex items-center rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1 text-xs font-semibold text-blue-700">
            {extracted.technology_needed || 'Technology pending'}
          </span>
          <Fact label="Participants" value={extracted.participant_count} />
          <Fact label="Duration" value={extracted.duration_days ? `${extracted.duration_days} days` : extracted.duration_hours ? `${extracted.duration_hours} hours` : ''} />
          <Fact label="Mode" value={extracted.mode} />
          <Fact label="Budget" value={extracted.budget_total ? `${extracted.budget_currency || ''} ${extracted.budget_total}` : extracted.budget_per_day ? `${extracted.budget_currency || ''} ${extracted.budget_per_day}/day` : ''} />
        </div>

        {!!missing.length && (
          <div className="mt-3 flex flex-wrap gap-2">
            {missing.map(item => (
              <span key={item} className="inline-flex items-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-700">
                <AlertTriangle className="h-3.5 w-3.5" /> {item}
              </span>
            ))}
          </div>
        )}

        {open && (
          <div className="mt-5 grid gap-4 lg:grid-cols-2">
            <div>
              <label className="mb-2 block text-xs font-semibold uppercase tracking-wide text-slate-500">Original Email</label>
              <div className="max-h-72 overflow-auto rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm leading-6 text-slate-700 whitespace-pre-wrap">
                {email.clean_body || email.raw_body || 'No body captured.'}
              </div>
            </div>
            <div>
              <label className="mb-2 block text-xs font-semibold uppercase tracking-wide text-slate-500">Clahan Technologies Reply</label>
              <textarea
                value={body}
                onChange={e => setBody(e.target.value)}
                className="min-h-72 w-full resize-y rounded-lg border border-slate-200 bg-white p-3 text-sm leading-6 text-slate-800 outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-500/10"
              />
            </div>
          </div>
        )}

        {attachmentValidation.match_status && (
          <div className="mt-4 rounded-lg border border-violet-200 bg-violet-50 p-3">
            <div className="flex items-center justify-between gap-3">
              <p className="flex items-center gap-1.5 text-sm font-bold text-violet-900"><FileText className="h-4 w-4" /> Document Agent · Profile & TOC</p>
              <span className="rounded-full bg-white px-2.5 py-1 text-xs font-bold text-violet-800">{attachmentValidation.match_score || 0}% match</span>
            </div>
            <p className="mt-1 text-xs font-medium capitalize text-violet-700">Status: {String(attachmentValidation.match_status).replace('_', ' ')}</p>
            {attachmentValidation.project_status && <p className="mt-2 text-xs text-violet-800">Project evidence: {String(attachmentValidation.project_status).replaceAll('_', ' ')}</p>}
            {!!attachmentValidation.project_evidence?.length && (
              <div className="mt-1 space-y-1 text-xs text-violet-800">
                {attachmentValidation.project_evidence.slice(0, 2).map((item, index) => (
                  <p key={`${item.page || 0}-${item.line || index}`}>Page {item.page || 1}: {item.text}</p>
                ))}
              </div>
            )}
            {!!attachmentValidation.profile_gaps?.length && <p className="mt-2 text-xs text-violet-800">Profile gaps: {attachmentValidation.profile_gaps.join(', ')}</p>}
            {!!attachmentValidation.toc_gaps?.length && <p className="mt-1 text-xs text-violet-800">TOC gaps: {attachmentValidation.toc_gaps.join(', ')}</p>}
            {!!attachmentValidation.recommended_actions?.length && <p className="mt-2 text-xs text-violet-900">Next: {attachmentValidation.recommended_actions[0]}</p>}
          </div>
        )}

        {open && (hasReplyAgentReview || hasDocumentAgentReview) && (
          <div className="mt-4 grid gap-3 lg:grid-cols-2">
            {hasReplyAgentReview && (
              <section className="rounded-lg border border-blue-200 bg-blue-50/70 p-4" aria-label="Inbox reply agent findings">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="flex items-center gap-2 text-sm font-bold text-blue-950"><Bot className="h-4 w-4" /> Inbox Reply Agent</h4>
                  <span className={clsx('rounded-full border px-2.5 py-1 text-xs font-semibold', replyAnalysis.needs_human_review ? 'border-amber-200 bg-amber-50 text-amber-800' : 'border-blue-200 bg-white text-blue-800')}>
                    {replyAnalysis.needs_human_review ? 'Human review needed' : `${Math.round(Math.max(0, Math.min(1, Number(replyAnalysis.confidence ?? confidence) || 0)) * 100)}% confidence`}
                  </span>
                </div>
                {replyAnalysis.sender_intent && <p className="mt-2 text-sm text-slate-700"><strong>Understood:</strong> {String(replyAnalysis.sender_intent).replaceAll('_', ' ')}</p>}
                {replyAnalysis.communication_stage && <p className="mt-1 text-xs text-slate-600"><strong>Stage:</strong> {String(replyAnalysis.communication_stage).replaceAll('_', ' ')}</p>}
                {!!replyAnalysis.verified_facts?.length && <div className="mt-3"><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Facts found</p><ul className="mt-1 list-inside list-disc space-y-1 text-xs text-slate-700">{replyAnalysis.verified_facts.slice(0, 5).map((fact, index) => <li key={`${fact}-${index}`}>{fact}</li>)}</ul></div>}
                {!!replyAnalysis.unresolved_questions?.length && <div className="mt-3"><p className="text-xs font-semibold uppercase tracking-wide text-amber-800">Still needs an answer</p><ul className="mt-1 list-inside list-disc space-y-1 text-xs text-amber-900">{replyAnalysis.unresolved_questions.slice(0, 5).map((question, index) => <li key={`${question}-${index}`}>{question}</li>)}</ul></div>}
                {replyAnalysis.reply_strategy && <p className="mt-3 text-xs text-slate-700"><strong>Draft approach:</strong> {replyAnalysis.reply_strategy}</p>}
                {replyAnalysis.human_review_reason && <p className="mt-3 rounded-md border border-amber-200 bg-amber-50 p-2 text-xs text-amber-900">Review before sending: {replyAnalysis.human_review_reason}</p>}
              </section>
            )}
            {hasDocumentAgentReview && (
              <section className="rounded-lg border border-violet-200 bg-violet-50/70 p-4" aria-label="Document agent findings">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="flex items-center gap-2 text-sm font-bold text-violet-950"><FileText className="h-4 w-4" /> Document Agent</h4>
                  {purchaseOrderReview.status && <span className="rounded-full border border-violet-200 bg-white px-2.5 py-1 text-xs font-semibold capitalize text-violet-800">PO PDF: {String(purchaseOrderReview.status).replaceAll('_', ' ')}</span>}
                </div>
                {!!purchaseOrderDocuments.length && <ul className="mt-2 space-y-1 text-xs text-slate-700">{purchaseOrderDocuments.slice(0, 4).map((document, index) => <li key={`${document.filename || 'document'}-${index}`}><strong>{document.filename || 'PDF'}:</strong> {String(document.status || 'not reviewed').replaceAll('_', ' ')}{document.ocr_used ? ' · OCR used' : ''}{document.error ? ` · ${document.error}` : ''}</li>)}</ul>}
                {(purchaseOrderFields.po_number || purchaseOrderFields.client_name || purchaseOrderFields.total_amount) && <div className="mt-3 grid grid-cols-2 gap-2 text-xs text-slate-700"><p><strong>PO:</strong> {purchaseOrderFields.po_number || 'Not found'}</p><p><strong>Client:</strong> {purchaseOrderFields.client_name || 'Not found'}</p><p><strong>Amount:</strong> {purchaseOrderFields.total_amount ? `${purchaseOrderFields.currency || ''} ${purchaseOrderFields.total_amount}`.trim() : 'Not found'}</p><p><strong>Tax basis:</strong> {String(purchaseOrderFields.amount_basis || 'unclear').replaceAll('_', ' ')}</p></div>}
                {!!purchaseOrderFields.missing_fields?.length && <p className="mt-2 text-xs text-amber-900"><strong>Missing from PO:</strong> {purchaseOrderFields.missing_fields.join(', ').replaceAll('_', ' ')}</p>}
                {purchaseOrderReview.status && <p className="mt-3 text-xs text-violet-900">Extracted document values are suggestions. Check them against the original PDF before approving finance or invoice actions.</p>}
              </section>
            )}
          </div>
        )}

        <div className="mt-5 flex flex-wrap items-center gap-2">
          <button onClick={() => setOpen(v => !v)} className="btn-secondary text-sm">
            <Mail className="h-4 w-4" /> {open ? 'Collapse' : 'Review Draft'}
          </button>
          <button onClick={approve} disabled={busy === 'approve' || ['approved', 'auto_sent', 'sent'].includes(email.status)} className="btn-primary text-sm disabled:opacity-50">
            {busy === 'approve' ? <RefreshCw className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
            Approve and Send
          </button>
          <div className="flex min-w-[260px] flex-1 items-center gap-2">
            <input
              value={instruction}
              onChange={e => setInstruction(e.target.value)}
              placeholder="Optional instruction for regeneration"
              className="min-w-0 flex-1 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-500/10"
            />
            <button onClick={regenerate} disabled={busy === 'regenerate'} className="btn-secondary text-sm">
              {busy === 'regenerate' ? <RefreshCw className="h-4 w-4 animate-spin" /> : <Bot className="h-4 w-4" />}
              Regenerate
            </button>
          </div>
          <button onClick={() => onReject(email.email_id)} className="btn-secondary text-sm text-red-600 hover:bg-red-50">
            <Trash2 className="h-4 w-4" /> Reject
          </button>
          {email.requirement_id && (
            <button onClick={() => navigate('/requirements')} className="btn-secondary text-sm">
              <ExternalLink className="h-4 w-4" /> View Requirement
            </button>
          )}
        </div>
      </div>
    </article>
  )
}

export default function Inbox() {
  const [filter, setFilter] = useState('all')
  const [emails, setEmails] = useState([])
  const [stats, setStats] = useState({})
  const [logs, setLogs] = useState([])
  const [gmailStatus, setGmailStatus] = useState(null)
  const [loading, setLoading] = useState(true)
  const [syncingNow, setSyncingNow] = useState(false)
  const [clientInboxCfg, setClientInboxCfg] = useState({ inboxProvider: 'smtp_only' })
  const [autoSendEnabled, setAutoSendEnabled] = useState(false)
  const [autoSendThreshold, setAutoSendThreshold] = useState(70)

  const queryStatus = filter === 'all' ? '' : filter
  const inboxProvider = clientInboxCfg.inboxProvider || 'smtp_only'
  const usingGmailApi = inboxProvider === 'gmail_api'
  const connected = usingGmailApi ? !!gmailStatus?.connected : true

  const fetchInbox = async () => {
    setLoading(true)
    try {
      const res = await api.get('/inbox', { params: { status: queryStatus, limit: 50 } })
      setEmails(res.data.emails || [])
      setStats(res.data.stats || {})
      setLogs(res.data.whatsapp_logs || [])
    } catch (e) {
      toast.error(e.message)
    } finally {
      setLoading(false)
    }
  }

  const fetchStatus = async () => {
    try {
      const res = await api.get('/gmail/auth-status')
      setGmailStatus(normalizeGmailStatus(res.data))
    } catch {
      setGmailStatus(normalizeGmailStatus({ connected: false }))
    }
  }

  const fetchSettings = async () => {
    try {
      const res = await api.get('/admin/settings')
      const settings = res.data.settings || res.data
      const cfg = settings.clientInboxCfg || {}
      setClientInboxCfg(normalizeClientInboxCfg(cfg))
      setAutoSendEnabled(Boolean(cfg.autoSendEnabled ?? settings.autoSendCfg?.enabled ?? settings.schedulerCfg?.autoSendEnabled ?? false))
      setAutoSendThreshold(Number(cfg.autoSendThreshold ?? settings.autoSendCfg?.threshold ?? settings.schedulerCfg?.autoSendConfidenceThreshold ?? 70))
    } catch {}
  }

  useEffect(() => {
    fetchInbox()
  }, [filter])

  useEffect(() => {
    fetchStatus()
    fetchSettings()
  }, [])

  const saveAutoSend = async (enabled = autoSendEnabled, threshold = autoSendThreshold) => {
    setAutoSendEnabled(enabled)
    setAutoSendThreshold(threshold)
    try {
      await api.post('/admin/settings', {
        clientInboxCfg: {
          ...clientInboxCfg,
          autoSendEnabled: enabled,
          autoProcessingEnabled: enabled,
          autoSendThreshold: threshold,
        },
      })
      setClientInboxCfg(prev => ({ ...prev, autoSendEnabled: enabled, autoProcessingEnabled: enabled, autoSendThreshold: threshold }))
      toast.success(enabled ? 'Automatic processing enabled' : 'Automation paused — manual review required')
    } catch (e) {
      toast.error(e.message)
    }
  }

  const approve = async (emailId, payload) => {
    await api.post(`/inbox/${emailId}/approve`, payload)
    toast.success('Reply sent from Clahan Technologies')
    fetchInbox()
  }

  const reject = async (emailId) => {
    await api.post(`/inbox/${emailId}/reject`)
    toast.success('Email rejected')
    fetchInbox()
  }

  const regenerate = async (emailId, instruction) => {
    const res = await api.post(`/inbox/${emailId}/regenerate-reply`, { instruction })
    setEmails(items => items.map(item =>
      item.email_id === emailId ? { ...item, generated_reply: res.data.generated_reply } : item
    ))
    if (res.data.status === 'sent') {
      toast.success('Reply regenerated and sent')
      fetchInbox()
      return
    }
    toast.success('Reply regenerated')
  }

  const connectGmail = async () => {
    try {
      if (!usingGmailApi) {
        toast.success('SMTP/IMAP mode is active. Google OAuth skipped.')
        return
      }
      if (!connected || !gmailStatus?.calendar_connected) {
        const res = await api.get('/gmail/oauth-url')
        const authUrl = res.data.auth_url || res.data.url
        if (!authUrl) throw new Error('Google OAuth service returned no authorization URL')
        saveGmailOAuthPkce(res.data)
        window.location.href = authUrl
        return
      }

      await api.post('/gmail/renew-watch')
      toast.success('Gmail watch renewed')
      fetchStatus()
    } catch (e) {
      toast.error(e.message)
    }
  }

  const syncNow = async () => {
    setSyncingNow(true)
    try {
      const preview = await api.get('/email/inbox/process-pending/preview', { params: { limit: 10 } })
      const batch = preview.data || {}
      const proceed = globalThis.confirm(
        `AI batch preview\n\nEligible pending emails: ${batch.eligible || 0}\nThis run limit: ${batch.planned || 0}\nEstimated AI requests: ${batch.estimated_ai_requests || 0}\nEstimated cost: $${Number(batch.estimated_cost_usd || 0).toFixed(2)}\n\nContinue?`
      )
      if (!proceed) return
      const res = await api.post('/gmail/sync-now?limit=10')
      if (res.data?.queued) {
        toast.success(res.data?.message || 'Inbox sync started. Refreshing shortly.')
        window.setTimeout(() => {
          fetchStatus()
          fetchInbox()
        }, 6000)
        return
      }
      const count = res.data?.processed_count || 0
      const autoSentExisting = res.data?.auto_sent_existing_count || 0
      const requirementsCreated = res.data?.requirements_created || 0
      const autoSent = res.data?.auto_sent || 0
      const skipped = res.data?.skipped || 0
      toast.success(`Inbox checked: ${requirementsCreated || count} requirement(s), ${autoSent || autoSentExisting} auto-mail batch(es), ${skipped} skipped`)
      await fetchStatus()
      await fetchInbox()
    } catch (e) {
      toast.error(e.response?.data?.detail || e.message || 'Inbox sync failed')
    } finally {
      setSyncingNow(false)
    }
  }

  const statItems = useMemo(() => [
    { label: 'Today', value: stats.today || 0, icon: Clock },
    { label: 'Pending Approval', value: stats.pending_approval || 0, icon: AlertTriangle },
    { label: 'Auto Sent', value: stats.auto_sent || 0, icon: ShieldCheck },
    { label: 'Sent', value: stats.sent || 0, icon: Send },
    { label: 'Office Replies', value: stats.office_replies || 0, icon: Mail },
    { label: 'Requirements Created', value: stats.requirements_created || 0, icon: CheckCircle2 },
  ], [stats])

  return (
    <div className="space-y-6 animate-fade-in">
      <div className="flex flex-col gap-4 xl:flex-row xl:items-start xl:justify-between">
        <div>
          <h1 className="page-title flex items-center gap-2">
            <Mail className="h-6 w-6 text-blue-500" /> Client Inbox
          </h1>
          <p className="mt-1 text-sm text-slate-500">AI reads and drafts replies automatically</p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <span className={clsx(
            'inline-flex items-center gap-2 rounded-lg border px-3 py-2 text-sm font-semibold',
            connected ? 'border-emerald-200 bg-emerald-50 text-emerald-700' : 'border-red-200 bg-red-50 text-red-700'
          )}>
            <span className={clsx('h-2 w-2 rounded-full', connected ? 'bg-emerald-500' : 'bg-red-500')} />
            {usingGmailApi
              ? (connected ? (gmailStatus?.calendar_connected ? 'Gmail + Calendar ready' : 'Calendar permission required') : 'Not Connected')
              : (inboxProvider === 'smtp_only' ? 'SMTP Only Mode' : 'IMAP Mode')}
          </span>
          {usingGmailApi && (
            <button onClick={connectGmail} className="btn-secondary text-sm">
              <RefreshCw className="h-4 w-4" /> {!gmailStatus?.calendar_connected ? 'Enable Calendar' : (connected ? 'Renew Watch' : 'Connect Gmail')}
            </button>
          )}
          <button onClick={syncNow} disabled={!connected || syncingNow} className="btn-secondary text-sm disabled:opacity-50">
            <RefreshCw className={clsx('h-4 w-4', syncingNow && 'animate-spin')} /> Check Inbox Now
          </button>
          <div className="flex items-center gap-3 rounded-lg border border-slate-200 bg-white px-3 py-2">
            <SlidersHorizontal className="h-4 w-4 text-slate-400" />
            <label className="flex items-center gap-2 text-sm font-medium text-slate-700">
              <input
                type="checkbox"
                checked
                disabled
                title="Automatic inbox processing is always enabled"
              />
              Auto-process (always on)
            </label>
            <input
              type="range"
              min="50"
              max="99"
              value={autoSendThreshold}
              onChange={e => setAutoSendThreshold(Number(e.target.value))}
              onMouseUp={() => saveAutoSend(autoSendEnabled, autoSendThreshold)}
              className="w-24"
            />
            <span className="text-xs font-semibold text-slate-500">{autoSendThreshold}%</span>
          </div>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {statItems.map(({ label, value, icon: Icon }) => (
          <div key={label} className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
            <div className="flex items-center justify-between">
              <span className="text-sm font-medium text-slate-500">{label}</span>
              <Icon className="h-4 w-4 text-blue-500" />
            </div>
            <p className="mt-2 text-2xl font-bold text-slate-900">{value}</p>
          </div>
        ))}
      </div>

      <div className="flex flex-wrap gap-2">
        {FILTERS.map(tab => (
          <button
            key={tab.key}
            onClick={() => setFilter(tab.key)}
            className={clsx(
              'rounded-lg px-3 py-2 text-sm font-semibold transition',
              filter === tab.key ? 'bg-blue-600 text-white shadow-sm' : 'bg-white text-slate-600 border border-slate-200 hover:bg-slate-50'
            )}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {loading ? (
        <div className="flex items-center justify-center py-16 text-slate-400">
          <RefreshCw className="mr-2 h-5 w-5 animate-spin" /> Loading client inbox
        </div>
      ) : emails.length ? (
        <div className="space-y-4">
          {emails.map(email => (
            <EmailCard
              key={email.email_id}
              email={email}
              onApprove={approve}
              onReject={reject}
              onRegenerate={regenerate}
            />
          ))}
        </div>
      ) : (
        <div className="rounded-lg border border-slate-200 bg-white py-16 text-center text-slate-400">
          <Mail className="mx-auto mb-3 h-10 w-10 opacity-40" />
          <p>No client emails in this view</p>
        </div>
      )}

      <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
        <div className="mb-3 flex items-center gap-2">
          <MessageSquare className="h-4 w-4 text-emerald-500" />
          <h2 className="text-sm font-bold text-slate-900">Recent WhatsApp Notifications</h2>
        </div>
        {logs.length ? (
          <div className="divide-y divide-slate-100">
            {logs.map(log => (
              <div key={log.whatsapp_id} className="py-3 text-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium text-slate-700">{log.status}</span>
                  <span className="text-xs text-slate-400">{relativeTime(log.created_at)}</span>
                </div>
                <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-500">
                  <span className="break-all"><strong className="font-semibold text-slate-600">To:</strong> {log.to_number || 'Not saved'}</span>
                  {log.from_number && <span className="break-all"><strong className="font-semibold text-slate-600">From:</strong> {log.from_number}</span>}
                  {log.provider && <span className="capitalize"><strong className="font-semibold text-slate-600">Provider:</strong> {log.provider}</span>}
                </div>
                <p className="mt-1 text-slate-500">{log.body}</p>
              </div>
            ))}
          </div>
        ) : (
          <p className="text-sm text-slate-400">No WhatsApp notifications yet.</p>
        )}
      </section>
    </div>
  )
}
