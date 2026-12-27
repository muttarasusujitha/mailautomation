import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { CalendarDays, CheckCircle2, LogOut, Mail, ArrowDown, ArrowUpRight, Home, FileText, ListChecks, BookOpen, ClipboardList, Download } from 'lucide-react'
import toast from 'react-hot-toast'
import api from '../utils/api'
import BrandMark from '../components/BrandMark'

const RAZORPAY_CHECKOUT_URL = 'https://checkout.razorpay.com/v1/checkout.js'

function loadRazorpay() {
  if (window.Razorpay) return Promise.resolve()
  return new Promise((resolve, reject) => {
    const script = document.createElement('script')
    script.src = RAZORPAY_CHECKOUT_URL
    script.async = true
    script.onload = () => resolve()
    script.onerror = () => reject(new Error('Payment checkout could not load'))
    document.body.appendChild(script)
  })
}

const emptyParsed = () => ({ domain: '', required_skills: [], required_certifications: [], preferred_certifications: [], certification_required: false, duration_days: '', timeline_start: '', timeline_end: '', delivery_mode: '', commercial_amount: '', lab_hours_per_day: '', training_approach: '', business_context: '', requested_deliverables: [], min_experience_years: 0, participant_count: '', timing: '', location: '' })
const REQUEST_STAGES = ['Received', 'Matching', 'Team review', 'Client review', 'Confirmed', 'Closed']
const dateLabel = value => value ? new Date(value).toLocaleString() : '—'

function RequestProgress({ request }) {
  const stageIndexes = { received: 0, matching: 1, team_review: 2, client_review: 3, confirmed: 4, closed: 5 }
  const currentIndex = stageIndexes[request.tracking_stage] ?? 0
  return <ol aria-label="Request progress" className="mt-4 grid grid-cols-3 gap-2">
    {REQUEST_STAGES.map((label, index) => {
      const complete = index < currentIndex
      const current = index === currentIndex
      return <li key={label} className="min-w-0 text-center">
        <span className={`mx-auto flex h-6 w-6 items-center justify-center rounded-full text-xs font-bold ${complete ? 'bg-green-600 text-white' : current ? 'bg-blue-700 text-white' : 'bg-slate-100 text-slate-500'}`}>
          {complete ? '✓' : index + 1}
        </span>
        <span className={`mt-1 block text-[10px] leading-4 sm:text-xs ${current ? 'font-semibold text-blue-800' : 'text-slate-500'}`}>{label}</span>
      </li>
    })}
  </ol>
}

export default function ClientPortal({ onLogout, user }) {
  const [profile, setProfile] = useState({ name: user?.name || '', email: user?.email || '', company: '', phone: '' })
  const [subscription, setSubscription] = useState({ active: false, expires_at: null, amount: 999, checkout_enabled: false })
  const [requests, setRequests] = useState([])
  const [learningCourses, setLearningCourses] = useState([])
  const [gradeStateFilter, setGradeStateFilter] = useState('all')
  const [gradePageSize, setGradePageSize] = useState(30)
  const [gradePage, setGradePage] = useState(1)
  const [gradePopulationFilter, setGradePopulationFilter] = useState('attempted')
  const [showQuestionMarks, setShowQuestionMarks] = useState(true)
  const [regradeOnly, setRegradeOnly] = useState(false)
  const [requestText, setRequestText] = useState('')
  const [parsed, setParsed] = useState(null)
  const [requestId, setRequestId] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [profileSaving, setProfileSaving] = useState(false)
  const [emailCodeSent, setEmailCodeSent] = useState(false)
  const [emailCode, setEmailCode] = useState('')
  const [contactForm, setContactForm] = useState({ name: '', company: '', phone: '' })
  const welcomeName = profile.company || profile.name || 'Client'

  const refresh = async () => {
    const [account, plan, requestList, learning] = await Promise.all([
      api.get('/client-portal/profile'), api.get('/client-portal/subscription'), api.get('/client-portal/requests'), api.get('/client-portal/learning'),
    ])
    setProfile(account.data.profile || { name: '', email: '', company: '', phone: '' })
    setContactForm({ name: account.data.profile?.name || '', company: account.data.profile?.company || '', phone: account.data.profile?.phone || '' })
    setSubscription(plan.data)
    setRequests(requestList.data.items || [])
    setLearningCourses(learning.data.courses || [])
  }

  useEffect(() => {
    refresh().catch(error => toast.error(error.message)).finally(() => setLoading(false))
  }, [])

  const downloadLearningFile = async (url, filename) => {
    try {
      const { data } = await api.get(url, { responseType: 'blob' })
      const objectUrl = URL.createObjectURL(data)
      const link = document.createElement('a'); link.href = objectUrl; link.download = filename || 'training-record'; link.click()
      URL.revokeObjectURL(objectUrl)
    } catch (error) { toast.error(error.message) }
  }
  const exportClientGradebook = course => {
    const quoteCsv = value => `"${String(value ?? '').replaceAll('"', '""')}"`
    const assessments = course.assessments || []
    const questionHeaders = assessments.flatMap(assessment => (assessment.questions || []).map((question, index) => `${assessment.title} Q${index + 1} score`))
    const rows = [['Student', 'Student email', 'Assessment', 'Attempt', 'LMS state', 'Trainer grading', 'Started', 'Completed', 'Time taken seconds', 'Images captured', 'Final score', 'Maximum score', ...questionHeaders, 'Submitted']]
    assessments.forEach(assessment => getGradeRows(course, assessment).forEach(attempt => {
      const scores = assessments.flatMap(item => (item.questions || []).map(question => {
        if (item.assessment_id !== attempt.assessment_id || attempt.grading_status !== 'graded') return ''
        const answer = attempt.answers?.find(result => result.question_id === question.question_id)
        return `${answer?.points_awarded ?? ''}/${question.points}`
      }))
      rows.push([attempt.learner_name, attempt.learner_email, assessment.title, attempt.attempt_number ?? '',
        attempt.source_state || '', attempt.grading_status, dateLabel(attempt.started_at || attempt.submitted_at),
        dateLabel(attempt.completed_at || attempt.submitted_at), attempt.time_taken_seconds ?? '', attempt.images_captured ?? '',
        attempt.grading_status === 'graded' ? attempt.score : '', attempt.grading_status === 'graded' ? attempt.max_score : '',
        ...scores, dateLabel(attempt.submitted_at)])
    }))
    const objectUrl = URL.createObjectURL(new Blob([`\uFEFF${rows.map(row => row.map(quoteCsv).join(',')).join('\r\n')}`], { type: 'text/csv;charset=utf-8' }))
    const link = document.createElement('a'); link.href = objectUrl
    link.download = `${String(course.title || 'course').replaceAll(/[^a-z0-9]+/gi, '-')}-gradebook.csv`; link.click()
    URL.revokeObjectURL(objectUrl)
  }
  const getGradeRows = (course, assessment) => {
    const attempts = (course.submissions || []).filter(item => item.assessment_id === assessment.assessment_id)
    const statuses = (course.assessment_statuses || []).filter(item => item.assessment_id === assessment.assessment_id)
    const rows = [...attempts]
    statuses.forEach(item => rows.push({ ...item, submission_id: `status-${assessment.assessment_id}-${item.learner_id}`, grading_status: 'status_only' }))
    ;(course.learners || []).filter(learner => !rows.some(row => row.learner_id === learner.learner_id)).forEach(learner => rows.push({
      ...learner, submission_id: `none-${assessment.assessment_id}-${learner.learner_id}`, assessment_id: assessment.assessment_id,
      source_state: 'Never submitted', grading_status: 'not_submitted',
    }))
    const visible = rows.filter(row => {
      const state = String(row.source_state || (row.grading_status === 'graded' ? 'Finished' : row.grading_status === 'not_submitted' ? 'Never submitted' : 'Finished')).toLowerCase()
      const stateMatch = gradeStateFilter === 'all' || (gradeStateFilter === 'finished' && state.includes('finish')) ||
        (gradeStateFilter === 'in_progress' && state.includes('progress')) || (gradeStateFilter === 'overdue' && state.includes('overdue')) ||
        (gradeStateFilter === 'never_submitted' && (state.includes('never') || state.includes('not submitted') || row.grading_status === 'not_submitted')) ||
        (gradeStateFilter === 'requires_grading' && row.grading_status !== 'graded' && row.grading_status !== 'not_submitted') ||
        (gradeStateFilter === 'graded' && row.grading_status === 'graded')
      const populationMatch = gradePopulationFilter === 'all_enrolled' || row.grading_status !== 'not_submitted'
      return stateMatch && populationMatch && (!regradeOnly || row.requires_regrading || (row.grading_status !== 'graded' && row.grading_status !== 'not_submitted'))
    })
    return visible
  }

  const saveContact = async event => {
    event.preventDefault()
    setProfileSaving(true)
    try {
      const { data } = await api.patch('/client-portal/profile', contactForm)
      setProfile(current => ({ ...current, ...data.profile }))
      toast.success('Company and contact details saved.')
    } catch (error) { toast.error(error.message) }
    finally { setProfileSaving(false) }
  }

  const sendEmailCode = async () => {
    try {
      await api.post('/client-portal/email-verification/send')
      setEmailCodeSent(true)
      toast.success('Verification code sent to your account email.')
    } catch (error) { toast.error(error.message) }
  }

  const verifyEmailCode = async event => {
    event.preventDefault()
    try {
      await api.post('/client-portal/email-verification/verify', { code: emailCode })
      setProfile(current => ({ ...current, email_verified: true }))
      setEmailCode('')
      toast.success('Email verified. You can now submit client requests.')
    } catch (error) { toast.error(error.message) }
  }

  const parseRequest = async () => {
    if (requestText.trim().length < 20) {
      toast.error('Paste or type the client training request first.')
      return
    }
    setBusy(true)
    try {
      const { data } = await api.post('/client-portal/parse-request', { text: requestText })
      setParsed({ ...emptyParsed(), ...data.parsed, duration_days: data.parsed.duration_days || '',
        commercial_amount: data.parsed.commercial_amount ?? '', lab_hours_per_day: data.parsed.lab_hours_per_day ?? '',
        participant_count: data.parsed.participant_count ?? '' })
      toast.success(data.missing_fields?.length ? `Request read. Please fill in: ${data.missing_fields.join(', ')}.` : 'Request read. Review the extracted details below.')
    } catch (error) { toast.error(error.message) }
    finally { setBusy(false) }
  }

  const setField = (key, value) => setParsed(current => ({ ...current, [key]: value }))

  const subscribe = async () => {
    if (!subscription.checkout_enabled) return
    setBusy(true)
    try {
      await loadRazorpay()
      const { data: order } = await api.post('/client-portal/subscription/order')
      const checkout = new window.Razorpay({
        key: order.key_id, amount: order.amount, currency: order.currency, order_id: order.order_id,
        name: 'TrainerSync', description: 'One-year client plan · unlimited trainer requests',
        prefill: { name: order.name || profile.name, email: order.email || profile.email },
        theme: { color: '#1d4ed8' },
        handler: async payment => {
          try {
            await api.post('/client-portal/subscription/verify', {
              razorpay_order_id: payment.razorpay_order_id,
              razorpay_payment_id: payment.razorpay_payment_id,
              razorpay_signature: payment.razorpay_signature,
            })
            await refresh()
            toast.success('Your one-year client plan is active. You can submit unlimited trainer requests.')
          } catch (error) { toast.error(error.message) }
          finally { setBusy(false) }
        },
        modal: { ondismiss: () => setBusy(false) },
      })
      checkout.on('payment.failed', failure => {
        setBusy(false)
        toast.error(failure.error?.description || 'Payment was not completed')
      })
      checkout.open()
    } catch (error) {
      setBusy(false)
      toast.error(error.message)
    }
  }

  const submitRequest = async () => {
    if (!parsed) return
    setBusy(true)
    try {
      const { data } = await api.post('/client-portal/requests', {
        request_text: requestText,
        ...parsed,
        required_skills: Array.isArray(parsed.required_skills) ? parsed.required_skills : String(parsed.required_skills || '').split(/[,;\n]/).map(value => value.trim()).filter(Boolean),
        required_certifications: Array.isArray(parsed.required_certifications) ? parsed.required_certifications : String(parsed.required_certifications || '').split(/[,;\n]/).map(value => value.trim()).filter(Boolean),
        preferred_certifications: Array.isArray(parsed.preferred_certifications) ? parsed.preferred_certifications : String(parsed.preferred_certifications || '').split(/[,;\n]/).map(value => value.trim()).filter(Boolean),
        requested_deliverables: Array.isArray(parsed.requested_deliverables) ? parsed.requested_deliverables : String(parsed.requested_deliverables || '').split(/[,;\n]/).map(value => value.trim()).filter(Boolean),
        duration_days: parsed.duration_days === '' ? null : Number(parsed.duration_days),
        commercial_amount: parsed.commercial_amount === '' ? null : Number(parsed.commercial_amount),
        lab_hours_per_day: parsed.lab_hours_per_day === '' ? null : Number(parsed.lab_hours_per_day),
        participant_count: parsed.participant_count === '' ? null : Number(parsed.participant_count),
        min_experience_years: Number(parsed.min_experience_years || 0),
      })
      setRequestId(data.requirement_id)
      setRequestText('')
      setParsed(null)
      await refresh()
      toast.success('Request submitted to the TrainerSync team. Trainer details are not shown in this portal.')
    } catch (error) { toast.error(error.message) }
    finally { setBusy(false) }
  }

  return <main className="min-h-screen bg-[#F7F8FA] text-slate-900 lg:pl-64">
    <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 flex-col border-r border-slate-200 bg-white px-5 py-6 lg:flex">
      <BrandMark size="md" />
      <p className="mt-8 px-3 text-[11px] font-bold uppercase tracking-[.16em] text-slate-400">Client workspace</p>
      <nav aria-label="Client portal sidebar" className="mt-3 space-y-1">
        <a href="#portal-home" className="flex items-center gap-3 rounded-xl bg-blue-50 px-3 py-2.5 text-sm font-semibold text-blue-700"><Home size={17} /> Home</a>
        <a href="#request-builder" className="flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-semibold text-slate-600 hover:bg-slate-50 hover:text-blue-700"><FileText size={17} /> New request</a>
        <a href="#request-tracker" className="flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-semibold text-slate-600 hover:bg-slate-50 hover:text-blue-700"><ListChecks size={17} /> My requests</a>
        <a href="#learning-records" className="flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-semibold text-slate-600 hover:bg-slate-50 hover:text-blue-700"><BookOpen size={17} /> Training results</a>
      </nav>
      <div className="mt-auto"><button onClick={onLogout} className="flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-semibold text-slate-600 hover:bg-slate-50"><LogOut size={17} /> Sign out</button></div>
    </aside>
    <header className="sticky top-0 z-20 flex items-center justify-between border-b border-[#E5E8EE] bg-white/95 px-5 py-4 shadow-sm backdrop-blur-xl sm:px-10"><BrandMark size="md" /><div className="flex items-center gap-2 sm:gap-4"><nav aria-label="Client navigation" className="flex items-center gap-1 rounded-xl bg-slate-100 p-1 text-sm font-semibold"><Link to="/home" className="rounded-lg px-3 py-2 text-slate-600 hover:bg-white hover:text-blue-700">Home</Link><Link to="/client-portal" aria-current="page" className="rounded-lg bg-white px-3 py-2 text-blue-700 shadow-sm">My portal</Link></nav><span className="hidden text-sm font-medium text-slate-500 xl:block">{profile.company || profile.name || profile.email}</span><button onClick={onLogout} className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-semibold text-slate-600 transition hover:border-slate-300 hover:bg-slate-50"><LogOut size={16} /> <span className="hidden sm:inline">Sign out</span></button></div></header>
    <div className="mx-auto max-w-6xl space-y-7 px-4 py-6 sm:px-8 sm:py-9">
      <section id="portal-home" className="scroll-mt-24 grid overflow-hidden rounded-[28px] border border-[#E5E8EE] bg-white shadow-[0_22px_60px_-40px_rgba(15,23,42,.35)] lg:grid-cols-[1.05fr_.95fr]">
        <div className="relative min-h-[330px] overflow-hidden bg-gradient-to-br from-[#F8FBFF] via-[#EAF3FF] to-white sm:min-h-[440px]">
          <img src="/images/office-girl.png" alt="Client planning a training program" className="absolute inset-0 h-full w-full object-contain object-center" />
          <div className="absolute inset-0 bg-gradient-to-r from-white/55 via-white/5 to-blue-50/50" />
          <div className="absolute bottom-5 left-5 right-5 grid gap-2 sm:bottom-7 sm:left-7 sm:right-7">
            <div className="flex w-[88%] items-center gap-3 rounded-2xl border border-white/70 bg-white/90 p-3 shadow-lg backdrop-blur sm:p-3.5"><span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-blue-50 text-xs font-bold text-blue-700">REQ</span><span className="min-w-0 flex-1"><span className="block text-xs font-extrabold text-slate-900">Training request</span><span className="mt-0.5 block truncate text-[11px] font-semibold text-slate-600">{parsed?.domain || "Describe your team's training need"}</span></span><span className="rounded-full bg-blue-50 px-2.5 py-1 text-[10px] font-bold text-blue-700">{requests.length} saved</span></div>
            <div className="ml-auto flex w-[82%] items-center gap-3 rounded-2xl border border-white/70 bg-white/90 p-3 shadow-lg backdrop-blur sm:p-3.5"><span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-50 text-xs font-bold text-emerald-700">PLAN</span><span className="min-w-0 flex-1"><span className="block text-xs font-extrabold text-slate-900">Client plan</span><span className="mt-0.5 block truncate text-[11px] font-semibold text-slate-600">Private updates and request tracking</span></span><span className={`rounded-full px-2.5 py-1 text-[10px] font-bold ${subscription.active ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700'}`}>{subscription.active ? 'Active' : 'Available'}</span></div>
          </div>
        </div>
        <div className="flex flex-col justify-center p-6 sm:p-9 lg:p-10">
          <p className="text-xs font-bold uppercase tracking-[.18em] text-blue-700">Your client workspace</p>
          <h1 className="mt-3 max-w-2xl text-3xl font-bold leading-tight tracking-[-.035em] text-slate-950 sm:text-4xl">Welcome, {welcomeName}.<br />Let's find your trainer.</h1>
          <p className="mt-4 max-w-xl text-sm leading-6 text-slate-600 sm:text-base">Tell us what your team needs. TrainerSync will organize the requirement, coordinate the search, and keep you updated in this private workspace.</p>
          <div className="mt-6 flex flex-wrap items-center gap-3"><a href="#request-builder" className="inline-flex items-center gap-2 rounded-xl bg-blue-700 px-4 py-3 text-sm font-bold text-white shadow-sm transition hover:bg-blue-800">Create a request <ArrowDown size={16} /></a><a href="#request-tracker" className="inline-flex items-center gap-2 rounded-xl border border-slate-200 px-4 py-3 text-sm font-semibold text-slate-700 transition hover:bg-slate-50">Track requests <ArrowUpRight size={16} /></a></div>
          <div className="mt-7 grid gap-3 sm:grid-cols-2">
            <div className="rounded-2xl bg-slate-50 p-4"><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Requests submitted</p><p className="mt-1.5 text-2xl font-bold text-slate-950">{loading ? 'Loading...' : requests.length}</p></div>
            <div className="rounded-2xl bg-slate-50 p-4"><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Plan status</p><p className="mt-1.5 font-bold text-slate-950">{loading ? 'Checking...' : subscription.active ? 'Active' : 'Available'}</p></div>
          </div>
        </div>
      </section>
      <div><p className="text-xs font-bold uppercase tracking-[.15em] text-blue-700">Step 1: Tell us what you need</p><h2 className="mt-1 text-2xl font-bold tracking-tight">Submit a trainer request</h2><p className="mt-2 text-slate-600">Paste your client request email or describe the training need. We will organize it for the TrainerSync team.</p></div>
      {loading ? <p className="rounded-2xl bg-white p-6 text-slate-500">Loading your client workspace…</p> : <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1.35fr)_minmax(290px,.65fr)]">
        <div className="space-y-6">
          <section id="request-builder" className="scroll-mt-24 rounded-[24px] border border-white bg-white p-5 shadow-[0_20px_60px_-38px_rgba(27,42,77,.35)] sm:p-7">
            <div className="mb-4"><h2 className="text-lg font-bold">Training request</h2><p className="mt-1 text-sm text-slate-500">The parser identifies the domain, duration, dates, mode, commercial, lab hours, and requested documents. Review and correct them before submitting.</p></div>
            <textarea rows="11" maxLength="12000" value={requestText} onChange={event => setRequestText(event.target.value)} placeholder="Paste the full client request email or type your request here…" className="w-full rounded-xl border border-slate-300 p-4 text-sm leading-6 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100" />
            <div className="mt-3 flex flex-wrap items-center justify-between gap-3"><span className="text-xs text-slate-500">You can parse and review before subscribing.</span><button disabled={busy || requestText.trim().length < 20} onClick={parseRequest} className="rounded-xl border border-blue-200 px-4 py-2.5 text-sm font-semibold text-blue-700 hover:bg-blue-50 disabled:opacity-50">{busy ? 'Reading request…' : 'Read and extract details'}</button></div>
          </section>

          {parsed && <section className="space-y-4 rounded-2xl border border-blue-200 bg-white p-5 shadow-sm sm:p-7">
            <div><h2 className="text-lg font-bold">Review extracted details</h2><p className="mt-1 text-sm text-slate-500">Edit anything the parser missed before submitting.</p></div>
            <div className="grid gap-4 sm:grid-cols-2">
              <label className="text-sm font-semibold">Domain *<input value={parsed.domain || ''} onChange={event => setField('domain', event.target.value)} placeholder="e.g. DevOps" className="mt-1.5 w-full rounded-xl border border-slate-300 p-3 font-normal" /></label>
              <label className="text-sm font-semibold">Duration (days)<input type="number" min="1" max="365" value={parsed.duration_days} onChange={event => setField('duration_days', event.target.value)} className="mt-1.5 w-full rounded-xl border border-slate-300 p-3 font-normal" /></label>
              <label className="text-sm font-semibold">Start date<input type="date" value={parsed.timeline_start || ''} onChange={event => setField('timeline_start', event.target.value)} className="mt-1.5 w-full rounded-xl border border-slate-300 p-3 font-normal" /></label>
              <label className="text-sm font-semibold">End date<input type="date" value={parsed.timeline_end || ''} onChange={event => setField('timeline_end', event.target.value)} className="mt-1.5 w-full rounded-xl border border-slate-300 p-3 font-normal" /></label>
              <label className="text-sm font-semibold">Training mode<select value={parsed.delivery_mode || ''} onChange={event => setField('delivery_mode', event.target.value)} className="mt-1.5 w-full rounded-xl border border-slate-300 p-3 font-normal"><option value="">Select mode</option><option>Online</option><option>On-site</option><option>Hybrid</option></select></label>
              <label className="text-sm font-semibold">Commercial (₹)<input type="number" min="0" value={parsed.commercial_amount} onChange={event => setField('commercial_amount', event.target.value)} className="mt-1.5 w-full rounded-xl border border-slate-300 p-3 font-normal" /></label>
              <label className="text-sm font-semibold">Hands-on lab hours per day<input type="number" min="0" max="24" step="0.5" value={parsed.lab_hours_per_day} onChange={event => setField('lab_hours_per_day', event.target.value)} className="mt-1.5 w-full rounded-xl border border-slate-300 p-3 font-normal" /></label>
              <label className="text-sm font-semibold">Minimum trainer experience (years)<input type="number" min="0" max="70" value={parsed.min_experience_years} onChange={event => setField('min_experience_years', event.target.value)} className="mt-1.5 w-full rounded-xl border border-slate-300 p-3 font-normal" /></label>
              <label className="text-sm font-semibold sm:col-span-2">Skills / subskills<input value={(parsed.required_skills || []).join(', ')} onChange={event => setField('required_skills', event.target.value.split(/[,;\n]/).map(value => value.trim()).filter(Boolean))} placeholder="DevOps, Kubernetes, CI/CD" className="mt-1.5 w-full rounded-xl border border-slate-300 p-3 font-normal" /></label>
              <label className="text-sm font-semibold sm:col-span-2">Required certifications<input value={(parsed.required_certifications || []).join(', ')} onChange={event => setField('required_certifications', event.target.value.split(/[,;\n]/).map(value => value.trim()).filter(Boolean))} placeholder="AWS Solutions Architect, CKA" className="mt-1.5 w-full rounded-xl border border-slate-300 p-3 font-normal" /></label>
              <label className="text-sm font-semibold sm:col-span-2">Preferred certifications<input value={(parsed.preferred_certifications || []).join(', ')} onChange={event => setField('preferred_certifications', event.target.value.split(/[,;\n]/).map(value => value.trim()).filter(Boolean))} placeholder="Useful extras; these improve ranking but are not required" className="mt-1.5 w-full rounded-xl border border-slate-300 p-3 font-normal" /></label>
              <label className="flex items-center gap-2 text-sm font-semibold sm:col-span-2"><input type="checkbox" checked={Boolean(parsed.certification_required)} onChange={event => setField('certification_required', event.target.checked)} />Must hold at least one relevant certification</label>
              <label className="text-sm font-semibold sm:col-span-2">Training approach<textarea rows="2" value={parsed.training_approach || ''} onChange={event => setField('training_approach', event.target.value)} placeholder="Conceptual sessions and hands-on activities" className="mt-1.5 w-full rounded-xl border border-slate-300 p-3 font-normal" /></label>
              <label className="text-sm font-semibold sm:col-span-2">Company industry / business use case (optional)<textarea rows="3" maxLength="1200" value={parsed.business_context || ''} onChange={event => setField('business_context', event.target.value)} placeholder="For example: banking operations, retail demand forecasting, or the workflow your team wants to improve with this training." className="mt-1.5 w-full rounded-xl border border-slate-300 p-3 font-normal" /><span className="mt-1 block text-xs font-normal text-slate-500">This helps tailor the ToC, examples, and labs. Enter only details the client has shared.</span></label>
              <label className="text-sm font-semibold sm:col-span-2">Requested deliverables<input value={(parsed.requested_deliverables || []).join(', ')} onChange={event => setField('requested_deliverables', event.target.value.split(/[,;\n]/).map(value => value.trim()).filter(Boolean))} placeholder="Trainer profile / updated CV, detailed day-wise ToC, lab cost" className="mt-1.5 w-full rounded-xl border border-slate-300 p-3 font-normal" /></label>
              <label className="text-sm font-semibold">Participants<input type="number" min="1" value={parsed.participant_count || ''} onChange={event => setField('participant_count', event.target.value)} className="mt-1.5 w-full rounded-xl border border-slate-300 p-3 font-normal" /></label>
              <label className="text-sm font-semibold">Location<input value={parsed.location || ''} onChange={event => setField('location', event.target.value)} placeholder="City / country" className="mt-1.5 w-full rounded-xl border border-slate-300 p-3 font-normal" /></label>
            </div>
            {!profile.email_verified && <p className="rounded-xl bg-amber-50 p-3 text-sm text-amber-900">Verify your account email in the Client account panel before submitting a request.</p>}
            {!subscription.active && <p className="rounded-xl bg-amber-50 p-3 text-sm text-amber-900">Subscribe to the annual client plan before submitting. Your extracted request stays here while you complete checkout.</p>}
            <button disabled={busy || !subscription.active || !profile.email_verified || !parsed.domain?.trim()} onClick={submitRequest} className="w-full rounded-xl bg-blue-700 px-5 py-3 font-semibold text-white hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-50">{busy ? 'Submitting request…' : subscription.active ? 'Submit trainer request' : 'Subscribe to submit requests'}</button>
          </section>}
        </div>

        <aside id="request-tracker" className="scroll-mt-24 space-y-5">
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <h2 className="font-bold">Client account</h2>
            <p className="mt-3 flex items-center gap-2 text-sm text-slate-600"><Mail size={15} />{profile.email}</p>
            <div className={`mt-3 rounded-xl p-3 text-sm ${profile.email_verified ? 'bg-green-50 text-green-800' : 'bg-amber-50 text-amber-900'}`}>
              {profile.email_verified ? 'Account email verified' : 'Verify your account email to submit requests.'}
              {!profile.email_verified && <div className="mt-2">{!emailCodeSent ? <button type="button" onClick={sendEmailCode} className="font-semibold underline">Send verification code</button> : <><form onSubmit={verifyEmailCode} className="flex gap-2"><input required inputMode="numeric" pattern="[0-9]{6}" maxLength="6" value={emailCode} onChange={event => setEmailCode(event.target.value)} placeholder="6-digit code" className="min-w-0 flex-1 rounded-lg border border-amber-300 px-3 py-2 text-slate-900" /><button className="rounded-lg bg-amber-800 px-3 py-2 font-semibold text-white">Verify</button></form><button type="button" onClick={sendEmailCode} className="mt-2 text-xs font-semibold underline">Resend code</button></>}</div>}
            </div>
            <form onSubmit={saveContact} className="mt-4 space-y-3">
              <label className="block text-xs font-semibold text-slate-600">Contact name<input required maxLength="120" value={contactForm.name} onChange={event => setContactForm(current => ({ ...current, name: event.target.value }))} className="mt-1 w-full rounded-lg border border-slate-300 p-2.5 text-sm" /></label>
              <label className="block text-xs font-semibold text-slate-600">Company<input required maxLength="160" value={contactForm.company} onChange={event => setContactForm(current => ({ ...current, company: event.target.value }))} className="mt-1 w-full rounded-lg border border-slate-300 p-2.5 text-sm" /></label>
              <label className="block text-xs font-semibold text-slate-600">Contact phone<input required maxLength="40" value={contactForm.phone} onChange={event => setContactForm(current => ({ ...current, phone: event.target.value }))} className="mt-1 w-full rounded-lg border border-slate-300 p-2.5 text-sm" /></label>
              <button disabled={profileSaving} className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-semibold text-slate-700 disabled:opacity-50">{profileSaving ? 'Saving…' : 'Save contact details'}</button>
            </form>
          </section>
          <section className="rounded-2xl border border-blue-200 bg-white p-5 shadow-sm">
            {loading ? <><h2 className="font-bold">Checking your client plan</h2><p className="mt-2 text-sm text-slate-600">Your plan details and available client offer will appear here.</p></> : <>
              <div className="flex items-start justify-between gap-3"><div><p className="text-xs font-bold uppercase tracking-wide text-blue-700">{subscription.active ? 'Your client plan' : 'Client plan offer'}</p><h2 className="mt-1 text-2xl font-bold">₹999 <span className="text-sm font-medium text-slate-500">/ year</span></h2></div>{subscription.active && <CheckCircle2 className="text-green-600" size={23} />}</div>
              <p className="mt-2 text-sm text-slate-600">One payment for one year, with unlimited trainer requests, request tracking, and TrainerSync team coordination. Trainer profiles and personal contact details stay private in this portal.</p>
              {subscription.active ? <p className="mt-4 flex items-center gap-2 rounded-xl bg-green-50 p-3 text-sm font-semibold text-green-800"><CalendarDays size={16} /> Active until {subscription.expires_at ? new Date(subscription.expires_at).toLocaleDateString() : 'the plan expiry date'}</p> : <>
                <button disabled={busy || !subscription.checkout_enabled} onClick={subscribe} className="mt-4 w-full rounded-xl bg-blue-700 px-4 py-3 text-sm font-bold text-white hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-50">{busy ? 'Opening secure checkout…' : 'Subscribe · ₹999 for one year'}</button>
                {!subscription.checkout_enabled && <p className="mt-3 text-xs text-amber-800">Secure checkout is not available yet. Contact TrainerSync to activate this client offer.</p>}
              </>}
            </>}
          </section>
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <h2 className="mb-3 font-semibold">Your requests</h2>
            {requestId && <div role="status" className="mb-4 rounded-xl border border-green-200 bg-green-50 p-3 text-sm text-green-900"><strong>Thank you — your request was submitted.</strong><p className="mt-1">Reference: {requestId}. Follow its progress below.</p></div>}
            {requests.length ? <div className="space-y-3">{requests.map(item => <div key={item.requirement_id} className={`rounded-xl border p-3 ${requestId === item.requirement_id ? 'border-blue-300 bg-blue-50' : 'border-slate-200'}`}>
              <div className="flex items-center justify-between gap-2"><p className="font-semibold">{item.domain || item.technology_needed || item.title}</p><span className="shrink-0 text-xs font-semibold text-blue-800">{item.tracking_label || 'Request received'}</span></div>
              <p className="mt-1 text-xs text-slate-500">{item.requirement_id}{item.duration_days ? ` · ${item.duration_days} training days` : ''}{item.timeline_start ? ` · starts ${item.timeline_start}` : ''}</p>
              <RequestProgress request={item} />
              {item.tracking_note && <p className="mt-3 rounded-lg bg-blue-50 p-2.5 text-xs leading-5 text-blue-900">Team update: {item.tracking_note}</p>}
              {item.tracking_updated_at && <p className="mt-1 text-[11px] text-slate-400">Updated {new Date(item.tracking_updated_at).toLocaleString()}</p>}
              <p className="mt-3 text-xs leading-5 text-slate-500">TrainerSync coordinates matching and updates here. Trainer names and contact details stay private in this portal.</p>
            </div>)}</div> : <p className="text-sm text-slate-500">Your submitted requests will appear here.</p>}
          </section>
        </aside>
      </div>}
      {!loading && <section id="learning-records" className="scroll-mt-24 space-y-5"><div className="flex flex-wrap items-end justify-between gap-3"><div><p className="text-xs font-bold uppercase tracking-[.16em] text-blue-700">Training delivery</p><h2 className="mt-1 text-2xl font-bold">Course materials and assessment results</h2><p className="mt-1 text-sm text-slate-600">Read-only course records. Final grades appear after the trainer reviews and approves them.</p></div><div className="flex flex-wrap items-center gap-2"><select aria-label="Attempts from" value={gradePopulationFilter} onChange={event => { setGradePopulationFilter(event.target.value); setGradePage(1) }} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold"><option value="attempted">Enrolled learners with attempts</option><option value="all_enrolled">All enrolled learners</option></select><select aria-label="Filter assessment status" value={gradeStateFilter} onChange={event => { setGradeStateFilter(event.target.value); setGradePage(1) }} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold"><option value="all">All attempts</option><option value="in_progress">In progress</option><option value="overdue">Overdue</option><option value="finished">Finished</option><option value="never_submitted">Never submitted</option><option value="requires_grading">Requires grading</option><option value="graded">Graded</option></select><select aria-label="Rows per assessment report page" value={gradePageSize} onChange={event => { setGradePageSize(event.target.value === 'all' ? 'all' : Number(event.target.value)); setGradePage(1) }} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold"><option value={30}>30 rows</option><option value={50}>50 rows</option><option value={100}>100 rows</option><option value="all">All rows</option></select><label className="flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold"><input type="checkbox" checked={regradeOnly} onChange={event => { setRegradeOnly(event.target.checked); setGradePage(1) }} /> Needs regrading</label><label className="flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold"><input type="checkbox" checked={showQuestionMarks} onChange={event => setShowQuestionMarks(event.target.checked)} /> Marks per question</label></div></div>{learningCourses.length ? learningCourses.map(course => <article key={course.course_id} className="overflow-hidden rounded-2xl border border-blue-100 bg-white shadow-sm"><div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 p-5"><div><p className="text-xs font-bold uppercase tracking-wide text-blue-700">{course.domain || 'Training course'}{course.status ? ` · ${course.status}` : ''}</p><h3 className="mt-1 text-xl font-bold">{course.title}</h3><p className="mt-1 text-sm text-slate-500">{course.start_date || ''}{course.end_date ? ` — ${course.end_date}` : ''}{course.requirement_id ? ` · ${course.requirement_id}` : ''}</p>{course.description && <p className="mt-3 max-w-4xl whitespace-pre-wrap text-sm leading-6 text-slate-700">{course.description}</p>}</div><button onClick={() => exportClientGradebook(course)} className="inline-flex items-center gap-2 rounded-lg border border-blue-200 px-3 py-2 text-xs font-bold text-blue-800"><Download size={14} /> Download gradebook CSV</button></div>
        {course.modules?.length > 0 && <div className="border-b border-slate-100 p-5"><h4 className="flex items-center gap-2 font-bold"><BookOpen size={16} className="text-blue-700" /> Study materials</h4><div className="mt-3 grid gap-3 sm:grid-cols-2">{course.modules.map((module,index) => <div key={module.module_id || index} className="rounded-xl bg-slate-50 p-4"><p className="text-xs font-bold text-blue-700">Module {index + 1}</p><p className="mt-1 font-semibold">{module.title}</p>{module.content && <p className="mt-2 line-clamp-4 whitespace-pre-wrap text-xs leading-5 text-slate-600">{module.content}</p>}{module.materials?.map(material => <a key={material.material_id} href={material.url} target="_blank" rel="noreferrer" className="mt-2 block text-xs font-semibold text-blue-800 underline">{material.title}</a>)}</div>)}</div></div>}
        {course.assessments?.length > 0 && <div className="border-b border-slate-100 p-5"><h4 className="flex items-center gap-2 font-bold"><ClipboardList size={16} className="text-blue-700" /> Assessments</h4><div className="mt-3 flex flex-wrap gap-2">{course.assessments.map(assessment => <span key={assessment.assessment_id} className="rounded-full bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-800">{assessment.title} · {assessment.questions?.length || 0} questions · {assessment.max_score} points</span>)}</div></div>}
        {course.assessments?.map(assessment => { const allRows = getGradeRows(course, assessment); const pageCount = gradePageSize === 'all' ? 1 : Math.max(1, Math.ceil(allRows.length / Number(gradePageSize))); const currentPage = Math.min(gradePage, pageCount); const attempts = gradePageSize === 'all' ? allRows : allRows.slice((currentPage - 1) * Number(gradePageSize), currentPage * Number(gradePageSize)); return <div key={assessment.assessment_id} className="border-t border-slate-100"><h4 className="px-5 pt-5 font-bold">{assessment.title} · {allRows.length} records</h4><div className="overflow-x-auto p-3"><table className="min-w-[1100px] w-full text-left text-sm"><thead className="bg-slate-50 text-xs uppercase text-slate-500"><tr><th className="px-3 py-3">Student</th><th className="px-3 py-3">Email address</th><th className="px-3 py-3">State</th><th className="px-3 py-3">Started</th><th className="px-3 py-3">Completed</th><th className="px-3 py-3">Time (sec)</th><th className="px-3 py-3">Images</th><th className="px-3 py-3">Grade</th>{showQuestionMarks && assessment.questions?.map((question,index) => <th key={question.question_id} className="max-w-40 px-3 py-3">Q{index + 1} / {question.points}</th>)}<th className="px-3 py-3">File</th></tr></thead><tbody className="divide-y divide-slate-100">{attempts.length ? attempts.map(attempt => <tr key={attempt.submission_id} className="align-top"><td className="px-3 py-3 font-semibold">{attempt.learner_name}</td><td className="px-3 py-3 text-xs text-slate-500">{attempt.learner_email}</td><td className="px-3 py-3"><span className="block text-xs font-semibold text-slate-700">{attempt.source_state || 'Attempt uploaded'}</span><span className={`mt-1 inline-block whitespace-nowrap rounded-full px-2 py-1 text-[11px] font-bold ${attempt.grading_status === 'graded' ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-800'}`}>{attempt.grading_status === 'graded' ? 'Trainer approved' : attempt.grading_status === 'not_submitted' ? 'No submission' : 'Requires grading'}</span></td><td className="px-3 py-3 text-xs text-slate-500">{dateLabel(attempt.started_at || attempt.submitted_at)}</td><td className="px-3 py-3 text-xs text-slate-500">{dateLabel(attempt.completed_at || attempt.submitted_at)}</td><td className="px-3 py-3 text-xs text-slate-700">{attempt.time_taken_seconds ?? '—'}</td><td className="px-3 py-3 text-xs text-slate-700">{attempt.images_captured ?? '—'}</td><td className="px-3 py-3 font-bold">{attempt.grading_status === 'graded' ? `${attempt.score}/${attempt.max_score}` : '—'}</td>{showQuestionMarks && assessment.questions?.map(question => { const answer = attempt.answers?.find(item => item.question_id === question.question_id); return <td key={question.question_id} className="px-3 py-3 text-center font-semibold">{attempt.grading_status === 'graded' && answer?.points_awarded !== undefined ? `${answer.points_awarded}/${question.points}` : '—'}</td> })}<td className="px-3 py-3">{attempt.grading_status === 'graded' && attempt.uploaded_file_name && <button onClick={() => downloadLearningFile(`/client-portal/learning/submissions/${encodeURIComponent(attempt.submission_id)}/file`, attempt.uploaded_file_name)} className="text-xs font-bold text-blue-800 underline">Download</button>}</td></tr>) : <tr><td colSpan={(showQuestionMarks ? assessment.questions?.length || 0 : 0) + 9} className="px-3 py-7 text-center text-sm text-slate-500">No student assessment attempts have been uploaded yet.</td></tr>}</tbody></table><div className="flex items-center justify-between px-2 py-2 text-xs text-slate-500"><span>{allRows.length ? `Showing ${(currentPage - 1) * Number(gradePageSize) + 1}–${Math.min(currentPage * Number(gradePageSize), allRows.length)} of ${allRows.length}` : 'No matching rows'}</span>{gradePageSize !== 'all' && <div className="flex gap-2"><button disabled={currentPage <= 1} onClick={() => setGradePage(page => Math.max(1, page - 1))} className="rounded border px-3 py-1 disabled:opacity-40">Previous</button><span className="py-1">Page {currentPage} of {pageCount}</span><button disabled={currentPage >= pageCount} onClick={() => setGradePage(page => Math.min(pageCount, page + 1))} className="rounded border px-3 py-1 disabled:opacity-40">Next</button></div>}</div></div></div> })}
        {course.submissions?.some(item => item.grading_status === 'graded' && item.answers?.length) && <details className="border-t border-slate-100 p-5"><summary className="cursor-pointer text-sm font-bold text-blue-800">View graded answers and response history</summary><div className="mt-4 space-y-3">{course.submissions.filter(item => item.grading_status === 'graded' && item.answers?.length).map(attempt => <article key={attempt.submission_id} className="rounded-xl bg-slate-50 p-4"><p className="font-semibold">{attempt.learner_name} · {attempt.assessment_title} · {attempt.score}/{attempt.max_score}</p>{attempt.history?.length > 0 && <div className="mt-3"><p className="text-xs font-bold uppercase tracking-wide text-slate-500">Response history</p><ol className="mt-2 space-y-1">{attempt.history.map((entry,index) => <li key={`${attempt.submission_id}-history-${index}`} className="flex justify-between gap-3 text-xs text-slate-600"><span>{entry.event}</span><time>{dateLabel(entry.at)}</time></li>)}</ol></div>}<div className="mt-3 space-y-2">{attempt.answers.map((answer,index) => <div key={answer.question_id} className="rounded-lg border border-slate-200 bg-white p-3 text-sm"><p className="font-semibold">Q{index + 1}: {answer.answer || '(answer file only)'}</p><p className="mt-1 text-xs text-slate-600">Trainer grade: {answer.points_awarded} points{answer.trainer_feedback ? ` · ${answer.trainer_feedback}` : ''}</p></div>)}</div></article>)}</div></details>}        {course.documents?.length > 0 && <div className="border-t border-slate-100 p-5"><h4 className="font-bold">Course reports and records</h4><ul className="mt-2 divide-y divide-slate-100">{course.documents.map(file => <li key={file.document_id} className="flex flex-wrap items-center justify-between gap-3 py-3"><span><span className="block text-sm font-semibold">{file.title}</span><span className="text-xs text-slate-500">{String(file.category || '').replaceAll('_', ' ')} · {file.filename}</span></span><button onClick={() => downloadLearningFile(`/client-portal/learning/documents/${encodeURIComponent(file.document_id)}/file`, file.filename)} className="text-xs font-bold text-blue-800 underline">Download</button></li>)}</ul></div>}
      </article>) : <div className="rounded-2xl border border-dashed border-blue-200 bg-white p-8 text-sm text-slate-600">Your training materials and assessment gradebooks will appear here when your course is connected to a client request.</div>}</section>}
    </div>
  </main>
}
