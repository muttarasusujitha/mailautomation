import { useState, useEffect } from 'react'
import { createRequirement, deleteRequirement, getRequirements } from '../utils/api'
import toast from 'react-hot-toast'
import {
  Search, Plus, X, Star, MapPin, Mail,
  Phone, Linkedin, FileText, Award, Clock, Loader2,
  TrendingUp, Users, Trash2, Eye, BriefcaseBusiness, BookOpenCheck
} from 'lucide-react'
import clsx from 'clsx'

const SKILLS_PRESETS = {
  'Python': ['python', 'django', 'flask', 'machine learning', 'pandas'],
  'React': ['react', 'javascript', 'typescript', 'html', 'css', 'redux'],
  'AWS': ['aws', 'cloud', 'ec2', 's3', 'lambda', 'devops'],
  'Data Science': ['data science', 'machine learning', 'python', 'statistics', 'tableau'],
  'Java': ['java', 'spring boot', 'maven', 'microservices', 'hibernate'],
  'DevOps': ['docker', 'kubernetes', 'jenkins', 'ci/cd', 'terraform', 'ansible'],
}


function batchFlowType(req = {}) {
  const raw = String(req.batch_flow || req.batch_type || req.requirement_type || req.pipeline_page || req.pipeline_target || req.training_status || req.source || req.metadata?.source || '').toLowerCase()
  if (raw.includes('linkedin')) return 'linkedin'
  if (raw.includes('proposal')) return 'proposal'
  return 'confirmed'
}

function batchFlowPath(req = {}) {
  if (batchFlowType(req) === 'linkedin') return '/linkedin-pipeline'
  return batchFlowType(req) === 'proposal' ? '/shortlist' : '/shortlist1'
}

function batchFlowLabel(req = {}) {
  if (batchFlowType(req) === 'linkedin') return 'LinkedIn Pipeline'
  return batchFlowType(req) === 'proposal' ? 'Proposal Batch' : 'Confirmed Batch'
}

function batchFlowOpenLabel(req = {}) {
  if (batchFlowType(req) === 'linkedin') return 'Open LinkedIn Pipeline'
  return batchFlowType(req) === 'proposal' ? 'Open Proposal Flow' : 'Open Confirmed Flow'
}

const isLinkedInRequirement = req => batchFlowType(req) === 'linkedin'

const ScoreBadge = ({ score }) => {
  const color = score >= 80 ? 'bg-emerald-100 text-emerald-700'
              : score >= 60 ? 'bg-blue-100 text-blue-700'
              : score >= 40 ? 'bg-amber-100 text-amber-700'
              : 'bg-red-100 text-red-700'
  return (
    <div className={clsx('w-12 h-12 rounded-xl flex flex-col items-center justify-center flex-shrink-0', color)}>
      <span className="font-jakarta font-bold text-lg leading-none">{score}</span>
      <span className="text-xs leading-none opacity-70">pts</span>
    </div>
  )
}

function toList(value) {
  if (Array.isArray(value)) return value.filter(Boolean)
  if (!value) return []
  return String(value).split(/[,;\n]/).map(item => item.trim()).filter(Boolean)
}

function textValue(value, fallback = 'Not available') {
  if (Array.isArray(value)) return value.filter(Boolean).join(', ') || fallback
  if (value === null || value === undefined || value === '') return fallback
  return String(value)
}

function resumeExcerpt(value) {
  if (!value) return ''
  const raw = String(value).trim()
  if (/^https?:\/\//i.test(raw)) return ''
  return raw.length > 1200 ? `${raw.slice(0, 1200).trim()}...` : raw
}

function buildFitDescription(trainer, _requirement) {
  const tech = _requirement?.technology_needed || 'this requirement'
  const matchedSkills = trainer.score_breakdown?.skills?.matched_required || []
  const preferred = trainer.score_breakdown?.skills?.matched_preferred || []
  const parts = [
    `${trainer.name} is shortlisted for ${tech} with a match score of ${trainer.match_score ?? 0}/100.`,
  ]
  if (trainer.experience_raw || trainer.experience_years) {
    parts.push(`The profile shows ${trainer.experience_raw || `${trainer.experience_years}+ years`} of experience.`)
  }
  if (matchedSkills.length) {
    parts.push(`Resume should clearly highlight hands-on work in ${matchedSkills.join(', ')}.`)
  } else if (_requirement?.required_skills?.length) {
    parts.push(`Resume should explicitly mention the required skills: ${_requirement.required_skills.join(', ')}.`)
  }
  if (preferred.length) {
    parts.push(`Preferred strengths found include ${preferred.join(', ')}.`)
  }
  if (trainer.certifications?.length) {
    parts.push(`Certifications to verify: ${toList(trainer.certifications).join(', ')}.`)
  }
  if (trainer.past_clients?.length) {
    parts.push(`Past client/training evidence should include ${toList(trainer.past_clients).slice(0, 5).join(', ')}.`)
  }
  if (trainer.ai_match_reason) parts.push(`AI fit note: ${trainer.ai_match_reason}`)
  return parts.join(' ')
}

function DetailSection({ title, icon: Icon, children }) {
  return (
    <section className="rounded-xl border border-slate-200 bg-slate-50 p-4">
      <h4 className="mb-3 flex items-center gap-2 text-sm font-bold text-slate-800">
        <Icon className="h-4 w-4 text-blue-600" /> {title}
      </h4>
      {children}
    </section>
  )
}

function TrainerDetailModal({ trainer, rank, requirement, onClose }) {
  const skills = toList(trainer.skills)
  const certs = toList(trainer.certifications)
  const clients = toList(trainer.past_clients)
  const secondary = toList(trainer.secondary_categories)
  const industries = toList(trainer.industry_focus)
  const languages = toList(trainer.language_of_delivery)
  const excerpt = resumeExcerpt(trainer.resume)

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4 backdrop-blur-sm">
      <div className="flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl">
        <div className="flex items-start justify-between gap-4 border-b border-slate-100 p-5">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-lg bg-blue-50 px-2.5 py-1 text-xs font-bold text-blue-600">Rank #{rank}</span>
              <span className="rounded-lg bg-emerald-50 px-2.5 py-1 text-xs font-bold text-emerald-700">{trainer.match_score ?? 0}/100 match</span>
              {trainer.status && <span className="badge-slate">{trainer.status}</span>}
            </div>
            <h3 className="mt-2 font-jakarta text-2xl font-bold text-slate-900">{trainer.name}</h3>
            <p className="mt-1 text-sm text-slate-500">{textValue(trainer.technologies)}</p>
          </div>
          <button onClick={onClose} className="rounded-lg p-2 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700">
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5">
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1.15fr_0.85fr]">
            <div className="space-y-4">
              <DetailSection title="Profile Description" icon={BookOpenCheck}>
                <p className="text-sm leading-6 text-slate-700">{buildFitDescription(trainer, requirement)}</p>
                {trainer.summary && (
                  <p className="mt-3 rounded-lg border border-slate-200 bg-white p-3 text-sm leading-6 text-slate-700">
                    {trainer.summary}
                  </p>
                )}
              </DetailSection>

              <DetailSection title="Resume Evidence" icon={FileText}>
                {excerpt ? (
                  <pre className="max-h-72 overflow-auto whitespace-pre-wrap rounded-lg border border-slate-200 bg-white p-3 font-sans text-sm leading-6 text-slate-700">{excerpt}</pre>
                ) : trainer.resume ? (
                  <a href={trainer.resume} target="_blank" rel="noreferrer" className="inline-flex items-center gap-2 text-sm font-semibold text-blue-600 hover:underline">
                    <FileText className="h-4 w-4" /> Open resume
                  </a>
                ) : (
                  <p className="text-sm text-slate-500">No resume text or link is stored for this trainer.</p>
                )}
              </DetailSection>

              <DetailSection title="Skills & Technologies" icon={Star}>
                <div className="flex flex-wrap gap-2">
                  {skills.length ? skills.map(skill => <span key={skill} className="badge-blue text-xs">{skill}</span>) : <span className="text-sm text-slate-500">No skills listed</span>}
                </div>
                {secondary.length > 0 && (
                  <div className="mt-3 flex flex-wrap gap-2">
                    {secondary.map(item => <span key={item} className="badge-slate">{item}</span>)}
                  </div>
                )}
              </DetailSection>
            </div>

            <div className="space-y-4">
              <DetailSection title="Contact & Experience" icon={BriefcaseBusiness}>
                <div className="space-y-2 text-sm text-slate-700">
                  <p><strong>Experience:</strong> {trainer.experience_raw || `${trainer.experience_years || 0} years`}</p>
                  <p><strong>Location:</strong> {textValue(trainer.location)}</p>
                  <p><strong>Email:</strong> {textValue(trainer.email)}</p>
                  <p><strong>Phone:</strong> {textValue(trainer.phone)}</p>
                  <p><strong>LinkedIn:</strong> {trainer.linkedin ? <a className="text-blue-600 hover:underline" href={trainer.linkedin} target="_blank" rel="noreferrer">Open profile</a> : 'Not available'}</p>
                  <p><strong>Trainings:</strong> {trainer.training_count ?? 'Not available'}</p>
                  <p><strong>Day rate:</strong> {trainer.day_rate ? `INR ${Number(trainer.day_rate).toLocaleString('en-IN')}` : 'Not available'}</p>
                </div>
              </DetailSection>

              <DetailSection title="Certifications & Clients" icon={Award}>
                <div className="space-y-3">
                  <div>
                    <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-400">Certifications</p>
                    <div className="flex flex-wrap gap-2">
                      {certs.length ? certs.map(cert => <span key={cert} className="badge-blue text-xs">{cert}</span>) : <span className="text-sm text-slate-500">No certifications listed</span>}
                    </div>
                  </div>
                  <div>
                    <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-400">Past Clients</p>
                    <div className="flex flex-wrap gap-2">
                      {clients.length ? clients.map(client => <span key={client} className="badge-slate">{client}</span>) : <span className="text-sm text-slate-500">No past clients listed</span>}
                    </div>
                  </div>
                </div>
              </DetailSection>

              <DetailSection title="Match Breakdown" icon={TrendingUp}>
                <div className="space-y-2">
                  {[
                    ['Technology', 'technology'],
                    ['Skills', 'skills'],
                    ['Experience', 'experience'],
                    ['Certifications', 'certifications'],
                    ['Location', 'location'],
                  ].map(([label, key]) => {
                    const item = trainer.score_breakdown?.[key] || {}
                    const max = item.max || 1
                    const score = item.score || 0
                    return (
                      <div key={key}>
                        <div className="mb-1 flex justify-between text-xs font-semibold text-slate-500">
                          <span>{label}</span><span>{score}/{max}</span>
                        </div>
                        <div className="h-2 overflow-hidden rounded-full bg-slate-200">
                          <div className="h-full rounded-full bg-blue-500" style={{ width: `${Math.min(100, Math.round((score / max) * 100))}%` }} />
                        </div>
                      </div>
                    )
                  })}
                </div>
              </DetailSection>

              {(industries.length > 0 || languages.length > 0 || trainer.domain || trainer.primary_category) && (
                <DetailSection title="Category Details" icon={Users}>
                  <div className="space-y-2 text-sm text-slate-700">
                    <p><strong>Primary:</strong> {textValue(trainer.primary_category || trainer.technology_category || trainer.category)}</p>
                    <p><strong>Domain:</strong> {textValue(trainer.domain)}</p>
                    {industries.length > 0 && <p><strong>Industry:</strong> {industries.join(', ')}</p>}
                    {languages.length > 0 && <p><strong>Language:</strong> {languages.join(', ')}</p>}
                  </div>
                </DetailSection>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

function AutomationPipelinePreview({ trainer, requirement }) {
  const clientEmail = requirement?.client_email || ''
  const stages = [
    { step: '01', title: 'Mail 1', desc: 'First contact to trainer', tone: 'blue' },
    { step: '02', title: 'Mail 2', desc: 'Request trainer details', tone: 'indigo' },
    { step: '03', title: 'Mail 3', desc: 'Ask interview slots', tone: 'amber' },
    { step: 'C', title: 'Client Mail', desc: clientEmail ? `Slots go to ${clientEmail}` : 'Client email missing', tone: clientEmail ? 'cyan' : 'orange' },
    { step: '04', title: 'Mail 4', desc: 'Interview link to trainer', tone: 'purple' },
    { step: '05', title: 'Mail 5', desc: 'Selection or rejection', tone: 'emerald' },
    { step: '06', title: 'Mail 6', desc: 'ToC / agenda request', tone: 'teal' },
    { step: '07', title: 'Mail 7', desc: 'Training confirmation', tone: 'green' },
  ]
  const toneClass = {
    blue: 'border-blue-100 bg-blue-50 text-blue-700',
    indigo: 'border-indigo-100 bg-indigo-50 text-indigo-700',
    amber: 'border-amber-100 bg-amber-50 text-amber-700',
    cyan: 'border-blue-100 bg-blue-50 text-blue-700',
    orange: 'border-orange-100 bg-orange-50 text-orange-700',
    purple: 'border-purple-100 bg-purple-50 text-purple-700',
    emerald: 'border-emerald-100 bg-emerald-50 text-emerald-700',
    teal: 'border-teal-100 bg-teal-50 text-teal-700',
    green: 'border-green-100 bg-green-50 text-green-700',
  }

  return (
    <div className="mt-4 rounded-xl border border-slate-200 bg-white p-3">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-xs font-bold uppercase tracking-wide text-slate-500">7-stage automation pipeline</p>
          <p className="mt-0.5 text-xs text-slate-500">For {trainer.name}: trainer mails, client slot mail, ToC, and final confirmation.</p>
        </div>
        <a
          href={batchFlowPath(requirement)}
          onClick={e => e.stopPropagation()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-blue-500 px-3 py-2 text-xs font-bold text-white transition hover:bg-blue-600"
        >
          <TrendingUp className="h-3.5 w-3.5" /> {batchFlowOpenLabel(requirement)}
        </a>
      </div>
      <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
        {stages.map(item => (
          <div key={`${item.step}-${item.title}`} className={clsx('rounded-lg border px-2.5 py-2', toneClass[item.tone])}>
            <div className="flex items-center gap-2">
              <span className="flex h-5 min-w-5 items-center justify-center rounded-md bg-white px-1 text-[10px] font-black">{item.step}</span>
              <span className="text-xs font-bold">{item.title}</span>
            </div>
            <p className="mt-1 text-[11px] leading-4 opacity-80">{item.desc}</p>
          </div>
        ))}
      </div>
    </div>
  )
}

const TrainerCard = ({ trainer, rank, requirement, onOpen }) => (
  <div
    role="button"
    tabIndex={0}
    onClick={() => onOpen(trainer, rank)}
    onKeyDown={e => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault()
        onOpen(trainer, rank)
      }
    }}
    className="card-hover cursor-pointer p-5 animate-slide-up focus:outline-none focus:ring-2 focus:ring-blue-500/30"
  >
    <div className="flex items-start gap-4">
      <div className="w-8 h-8 rounded-lg bg-blue-50 flex items-center justify-center flex-shrink-0">
        <span className="font-jakarta font-bold text-blue-600 text-sm">#{rank}</span>
      </div>
      <div className="flex-1 min-w-0">
        <div className="flex items-start justify-between gap-3 flex-wrap">
          <div>
            <h3 className="font-jakarta font-semibold text-slate-900">{trainer.name}</h3>
            <p className="text-sm text-slate-500 mt-0.5 line-clamp-1">{trainer.technologies?.substring(0, 80)}</p>
            {trainer.ai_match_reason && (
              <p className="mt-1 text-xs text-slate-500 line-clamp-1">{trainer.ai_match_reason}</p>
            )}
          </div>
          <ScoreBadge score={trainer.match_score} />
        </div>
        <div className="mt-3 flex flex-wrap gap-2 text-xs text-slate-600">
          <span className="flex items-center gap-1"><Clock className="w-3.5 h-3.5 text-slate-400" />{trainer.experience_raw || `${trainer.experience_years}yrs`}</span>
          {trainer.location && <span className="flex items-center gap-1"><MapPin className="w-3.5 h-3.5 text-slate-400" />{trainer.location}</span>}
          {trainer.email && <span className="flex items-center gap-1"><Mail className="w-3.5 h-3.5 text-slate-400" />{trainer.email}</span>}
          {trainer.phone && <span className="flex items-center gap-1"><Phone className="w-3.5 h-3.5 text-slate-400" />{trainer.phone}</span>}
        </div>
        {trainer.skills?.length > 0 && (
          <div className="mt-3 flex flex-wrap gap-1.5">
            {trainer.skills.slice(0, 5).map((s, i) => (
              <span key={i} className="badge-blue text-xs">{s}</span>
            ))}
            {trainer.skills.length > 5 && <span className="badge-slate">+{trainer.skills.length - 5}</span>}
          </div>
        )}
        {trainer.score_breakdown && (
          <div className="mt-3 grid grid-cols-5 gap-2">
            {[
              { label: 'Tech',  key: 'technology',    max: 35, color: 'bg-blue-500' },
              { label: 'Skills',key: 'skills',        max: 30, color: 'bg-emerald-500' },
              { label: 'Exp',   key: 'experience',    max: 20, color: 'bg-purple-500' },
              { label: 'Cert',  key: 'certifications',max: 10, color: 'bg-amber-500' },
              { label: 'Loc',   key: 'location',      max: 5,  color: 'bg-rose-500' },
            ].map(({ label, key, max, color }) => {
              const val = trainer.score_breakdown[key]?.score ?? 0
              const pct = Math.round((val / max) * 100)
              return (
                <div key={key} className="text-center">
                  <div className="h-1.5 bg-slate-100 rounded-full overflow-hidden mb-1">
                    <div className={clsx('h-full rounded-full', color)} style={{ width: `${pct}%` }} />
                  </div>
                  <p className="text-xs text-slate-400">{label}</p>
                  <p className="text-xs font-semibold text-slate-700">{val}/{max}</p>
                </div>
              )
            })}
          </div>
        )}
        <AutomationPipelinePreview trainer={trainer} requirement={requirement} />
        <div className="mt-3 flex items-center gap-3">
          {trainer.has_linkedin && (
            <a href={trainer.linkedin} target="_blank" rel="noreferrer" onClick={e => e.stopPropagation()}
               className="flex items-center gap-1 text-xs text-blue-600 hover:underline">
              <Linkedin className="w-3.5 h-3.5" /> LinkedIn
            </a>
          )}
          {trainer.has_resume && (
            <a href={trainer.resume} target="_blank" rel="noreferrer" onClick={e => e.stopPropagation()}
               className="flex items-center gap-1 text-xs text-blue-600 hover:underline">
              <FileText className="w-3.5 h-3.5" /> Resume
            </a>
          )}
          <span className="flex items-center gap-1 text-xs font-semibold text-blue-600">
            <Eye className="w-3.5 h-3.5" /> View details
          </span>
          <span className={clsx('ml-auto badge',
            trainer.status === 'interested' ? 'badge-green' :
            trainer.status === 'contacted'  ? 'badge-blue'  :
            trainer.status === 'declined'   ? 'badge-red'   : 'badge-slate')}>
            {trainer.status}
          </span>
        </div>
      </div>
    </div>
  </div>
)

export default function Requirements() {
  const [reqs, setReqs]         = useState([])
  const [showForm, setShowForm] = useState(false)
  const [loading, setLoading]   = useState(false)
  const [loadingMode, setLoadingMode] = useState('')
  const [result, setResult]     = useState(null)
  const [selectedTrainer, setSelectedTrainer] = useState(null)
  const [skillInput, setSkillInput] = useState('')
  const [skillSuggestions, setSkillSuggestions] = useState([])
  const [deletingReqId, setDeletingReqId] = useState('')
  const [companyFilter, setCompanyFilter] = useState('')
  const [form, setForm] = useState({
    technology_needed: '',
    job_title: '',
    job_description: '',
    min_experience_years: 5,
    required_skills: [],
    preferred_skills: [],
    required_certifications: [],
    preferred_location: '',
    client_name: '',
    client_company: '',
    client_email: '',
    duration_days: '',
    duration_hours: '',
    timeline_start: '',
    timeline_end: '',
    timing: '',
    must_have_linkedin: false,
    must_have_resume: false,
    top_n: 5,
    batch_flow: 'confirmed',
    batch_type: 'confirmed',
    requirement_type: 'confirmed_batch',
  })

  useEffect(() => {
    getRequirements().then(r => setReqs((r.data.items || r.data.requirements || []).filter(req => !isLinkedInRequirement(req)))).catch(() => {})
  }, [])

  // Generate skill suggestions based on input
  useEffect(() => {
    if (!skillInput.trim()) { setSkillSuggestions([]); return }
    const allSkills = [
      'python','javascript','typescript','react','angular','vue','node.js','django','flask','fastapi',
      'aws','azure','gcp','docker','kubernetes','jenkins','terraform','ansible','linux','git',
      'machine learning','deep learning','data science','statistics','tensorflow','pytorch','scikit-learn',
      'pandas','numpy','tableau','power bi','sql','mongodb','postgresql','redis','elasticsearch',
      'java','spring boot','microservices','hibernate','maven','gradle',
      'c++','c#','.net','unity','rust','go','kotlin','swift','flutter','react native',
      'ci/cd','devops','agile','scrum','jira','confluence','selenium','cypress',
    ]
    const q = skillInput.toLowerCase()
    const matches = allSkills.filter(s => s.includes(q) && !form.required_skills.includes(s)).slice(0, 6)
    setSkillSuggestions(matches)
  }, [skillInput, form.required_skills])

  const addSkill = (skill, field = 'required_skills') => {
    const s = skill.trim().toLowerCase()
    if (s && !form[field].includes(s))
      setForm(f => ({ ...f, [field]: [...f[field], s] }))
    setSkillInput('')
    setSkillSuggestions([])
  }

  const removeSkill = (skill, field) =>
    setForm(f => ({ ...f, [field]: f[field].filter(s => s !== skill) }))

  const applyPreset = (tech) => {
    setForm(f => ({
      ...f,
      technology_needed: tech,
      job_title: `${tech} Trainer`,
      required_skills: SKILLS_PRESETS[tech] || [],
    }))
  }

  // Only shortlist, no email
  const handleShortlistOnly = async (topN = form.top_n) => {
    if (!form.technology_needed) return toast.error('Technology is required')
    if (!form.client_email.trim()) return toast.error('Client email is required for automatic slot handoff')
    if (form.timeline_start && form.timeline_end && form.timeline_end < form.timeline_start) {
      return toast.error('Training end date cannot be before start date')
    }
    const shortlistCount = Number(topN) || form.top_n
    const flowType = batchFlowType(form)
    const payload = {
      ...form,
      top_n: shortlistCount,
      send_emails: false,
      batch_flow: flowType,
      batch_type: flowType,
      requirement_type: flowType === 'proposal' ? 'proposal_batch' : 'confirmed_batch',
    }
    setLoading(true); setLoadingMode(shortlistCount === 1 ? 'top1' : 'shortlist'); setResult(null)
    try {
      const res = await createRequirement(payload)
      setResult(res.data)
      setShowForm(false)
      toast.success(`✅ Shortlisted ${res.data.top_trainers} trainers!`)
      getRequirements().then(r => setReqs((r.data.items || r.data.requirements || []).filter(req => !isLinkedInRequirement(req))))
    } catch (e) { toast.error(e.message) }
    finally { setLoading(false); setLoadingMode('') }
  }

  const handleDeleteRequirement = async requirement => {
    const requirementId = requirement?.requirement_id || requirement
    if (!requirementId || deletingReqId) return
    const label = requirement?.technology_needed || form.technology_needed || requirementId
    if (!globalThis.confirm(`Delete "${label}" from Find Trainers? This removes its shortlist and pipeline data.`)) return

    setDeletingReqId(requirementId)
    try {
      await deleteRequirement(requirementId)
      localStorage.removeItem(`sl_v5_${requirementId}`)
      setReqs(prev => prev.filter(item => item.requirement_id !== requirementId))
      if (result?.requirement_id === requirementId) {
        setResult(null)
        setSelectedTrainer(null)
      }
      toast.success(`${label} deleted`)
    } catch (err) {
      toast.error(err.response?.data?.detail || err.message || 'Could not delete search')
    } finally {
      setDeletingReqId('')
    }
  }

  const companyOptions = [...new Map(reqs.filter(item => item.company_id).map(item => [
    item.company_id,
    { id: item.company_id, name: item.client_company || item.client_name || 'Client company' },
  ])).values()]
  const visibleRequirements = companyFilter
    ? reqs.filter(item => item.company_id === companyFilter)
    : reqs


  return (
    <div className="-m-4 min-h-full space-y-6 bg-gradient-to-br from-blue-500 via-blue-400 to-blue-300 p-4 animate-fade-in sm:-m-6 sm:p-6">
      <div className="panel relative border-white/50 bg-white/90 shadow-lg">
        <div className="pointer-events-none absolute right-0 top-0 hidden h-full w-80 skew-x-[-18deg] bg-[linear-gradient(180deg,rgba(6,182,212,0.18),rgba(16,185,129,0.10),transparent)] md:block" />
        <div className="pointer-events-none absolute right-20 top-0 hidden h-full w-px bg-cyan-200/80 md:block" />
        <div className="relative grid gap-5 border-b border-blue-100 px-5 py-5 lg:grid-cols-[1fr_360px]">
          <div className="min-w-0 max-w-3xl">
            <div className="mb-2 inline-flex items-center gap-2 rounded-full border border-blue-200 bg-white px-3 py-1 text-[11px] font-bold uppercase tracking-wide text-blue-700 shadow-sm">
              <Search className="h-3.5 w-3.5" />
              Trainer intelligence cockpit
            </div>
            <h1 className="font-jakarta text-3xl font-bold tracking-tight text-slate-950 sm:text-4xl">Find Trainers</h1>
            <p className="mt-1 max-w-2xl text-sm leading-6 text-slate-600">
              Capture client requirement, training dates, duration, and trainer-fit signals in one place.
            </p>
            <div className="mt-4 flex flex-wrap gap-2">
              {['Skill graph', 'Schedule signal', 'Client context', 'Automation ready'].map(item => (
                <span key={item} className="command-chip bg-white">{item}</span>
              ))}
            </div>
          </div>
          <div className="rounded-xl border border-white/80 bg-white p-4 shadow-[0_18px_45px_rgba(14,116,144,0.12)] backdrop-blur-xl">
            <div className="flex items-center justify-between gap-3">
              <div>
                <p className="text-xs font-black uppercase tracking-wide text-blue-700">AI Match Engine</p>
                <p className="mt-1 text-sm font-semibold text-slate-900">Requirement signal quality</p>
              </div>
              <button onClick={() => { setShowForm(true); setResult(null); setSelectedTrainer(null) }} className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-3 py-2 text-sm font-semibold text-white shadow-blue-sm transition hover:-translate-y-0.5 hover:bg-blue-700">
                <Plus className="w-4 h-4" /> New
              </button>
            </div>
            <div className="mt-4 space-y-3">
              {[
                ['Skills clarity', form.technology_needed ? '88%' : '42%', form.technology_needed ? '88%' : '42%'],
                ['Client handoff', form.client_email ? '92%' : '35%', form.client_email ? '92%' : '35%'],
                ['Schedule lock', form.timeline_start && form.timeline_end ? '86%' : '28%', form.timeline_start && form.timeline_end ? '86%' : '28%'],
              ].map(([label, value, width]) => (
                <div key={label}>
                  <div className="mb-1 flex justify-between text-xs font-bold text-slate-500">
                    <span>{label}</span><span>{value}</span>
                  </div>
                  <div className="engine-line"><span style={{ width }} /></div>
                </div>
              ))}
            </div>
          </div>
        </div>
        <div className="relative grid gap-3 bg-blue-50/70 px-5 py-4 text-sm sm:grid-cols-3">
          <div className="signal-card border-blue-100">
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="text-xs font-bold uppercase tracking-wide text-slate-400">Flow</p>
                <p className="mt-1 font-semibold text-slate-900">Requirement to shortlist</p>
                <p className="mt-1 text-xs text-slate-500">Client signal captured</p>
              </div>
              <span className="rounded-md bg-blue-100 px-2 py-1 text-xs font-bold text-blue-800">01</span>
            </div>
          </div>
          <div className="signal-card border-emerald-100">
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="text-xs font-bold uppercase tracking-wide text-slate-400">Inputs</p>
                <p className="mt-1 font-semibold text-slate-900">Duration, dates, timing</p>
                <p className="mt-1 text-xs text-slate-500">Training scope locked</p>
              </div>
              <span className="rounded-md bg-emerald-100 px-2 py-1 text-xs font-bold text-emerald-800">02</span>
            </div>
          </div>
          <div className="signal-card border-sky-100">
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="text-xs font-bold uppercase tracking-wide text-slate-400">Output</p>
                <p className="mt-1 font-semibold text-slate-900">Ranked trainer matches</p>
                <p className="mt-1 text-xs text-slate-500">Shortlist ready</p>
              </div>
              <span className="rounded-md bg-sky-100 px-2 py-1 text-xs font-bold text-sky-800">03</span>
            </div>
          </div>
        </div>
      </div>

      <div className="process-ribbon border-white/50 bg-white/90 shadow-lg">
        <div className="grid gap-2 sm:grid-cols-4">
          {[
            ['01', 'Capture requirement'],
            ['02', 'Match trainer pool'],
            ['03', 'Send automation mails'],
            ['04', 'TOC, PO, invoice'],
          ].map(([step, label], index) => (
            <div key={step} className={clsx('process-step', index === 0 && 'process-step-active')}>
              <span className={clsx(
                'flex h-6 w-6 items-center justify-center rounded-md text-[10px]',
                index === 0 ? 'bg-white/20 text-white' : 'bg-blue-50 text-blue-700'
              )}>{step}</span>
              <span className="truncate">{label}</span>
            </div>
          ))}
        </div>
      </div>

      {/* Search Form */}
      {showForm && (
        <div className="panel animate-slide-up overflow-hidden border-white/50 bg-white/95 shadow-lg">
          <div className="mb-5 flex items-center justify-between border-b border-slate-100 bg-white px-6 py-5">
            <div>
              <div className="mb-2 inline-flex items-center gap-2 rounded-full border border-blue-200 bg-blue-50 px-3 py-1 text-[11px] font-bold uppercase tracking-wide text-blue-700">
                <span className="h-1.5 w-1.5 rounded-full bg-blue-500" />
                Signal intake layer
              </div>
              <h2 className="section-title">Search Requirements</h2>
              <p className="mt-1 text-sm text-slate-500">Use precise duration and schedule inputs for automation mails and TOC generation.</p>
            </div>
            <button onClick={() => setShowForm(false)} className="rounded-lg p-1.5 transition hover:bg-white hover:shadow-sm">
              <X className="w-4 h-4 text-slate-500" />
            </button>
          </div>

          {/* Quick presets */}
          <div className="mb-5 px-6">
            <p className="label">Quick Presets</p>
            <div className="inline-flex max-w-full flex-wrap gap-2 rounded-xl border border-slate-200 bg-slate-50/70 p-2">
              {Object.keys(SKILLS_PRESETS).map(tech => (
                <button key={tech} onClick={() => applyPreset(tech)}
                  className={clsx('rounded-lg border px-3 py-1.5 text-sm font-semibold transition-all',
                    form.technology_needed === tech
                      ? 'border-slate-950 bg-slate-950 text-white shadow-sm'
                      : 'border-slate-200 bg-white text-slate-600 hover:border-slate-400 hover:text-slate-950'
                  )}>{tech}</button>
              ))}
            </div>
          </div>

          <div className="mx-6 mb-5 grid gap-2 rounded-xl border border-blue-100 bg-blue-50/60 p-3 text-xs sm:grid-cols-4">
            {[
              ['Signal', form.technology_needed || 'Technology'],
              ['Client', form.client_name || form.client_company || 'Company'],
              ['Duration', form.duration_days ? `${form.duration_days} days` : form.duration_hours ? `${form.duration_hours} hours` : 'Timeline'],
              ['Mode', form.timing || 'Daily timing'],
            ].map(([label, value]) => (
              <div key={label} className="rounded-lg bg-white px-3 py-2 shadow-sm">
                <p className="font-bold uppercase tracking-wide text-blue-700">{label}</p>
                <p className="mt-1 truncate font-semibold text-slate-800">{value}</p>
              </div>
            ))}
          </div>

          <div className="grid grid-cols-1 gap-4 px-6 lg:grid-cols-2">
            <div className="field-module lg:col-span-2">
              <label className="label">Batch Flow</label>
              <div className="grid gap-3 sm:grid-cols-2">
                {[
                  { value: 'confirmed', title: 'Confirmed Batch', desc: 'Use Shortlist1 automated flow: Mail 1, missing details, slots, client handoff, interview link, selected.' },
                  { value: 'proposal', title: 'Proposal Batch', desc: 'Use Shortlist proposal flow for non-confirmed/proposal training batches.' },
                ].map(option => (
                  <button
                    key={option.value}
                    type="button"
                    onClick={() => setForm(f => ({
                      ...f,
                      batch_flow: option.value,
                      batch_type: option.value,
                      requirement_type: option.value === 'proposal' ? 'proposal_batch' : 'confirmed_batch',
                    }))}
                    className={clsx(
                      'rounded-xl border p-4 text-left transition',
                      batchFlowType(form) === option.value
                        ? 'border-blue-500 bg-blue-50 text-blue-900 shadow-sm'
                        : 'border-slate-200 bg-white text-slate-700 hover:border-blue-200 hover:bg-blue-50/40'
                    )}
                  >
                    <span className="text-sm font-bold">{option.title}</span>
                    <span className="mt-1 block text-xs leading-5 text-slate-500">{option.desc}</span>
                  </button>
                ))}
              </div>
            </div>
            <div className="field-module">
              <label className="label">Technology / Domain *</label>
              <input className="input" placeholder="e.g. Python, AWS, React"
                value={form.technology_needed}
                onChange={e => setForm(f => ({ ...f, technology_needed: e.target.value }))} />
            </div>
            <div className="field-module">
              <label className="label">Job Title</label>
              <input className="input" placeholder="e.g. Python Trainer"
                value={form.job_title}
                onChange={e => setForm(f => ({ ...f, job_title: e.target.value }))} />
            </div>
            <div className="field-module">
              <label className="label">Client Email *</label>
              <input className="input" type="email" placeholder="client@company.com"
                value={form.client_email}
                onChange={e => setForm(f => ({ ...f, client_email: e.target.value }))} />
            </div>
            <div className="field-module">
              <label className="label">Client Contact / HR Name</label>
              <input className="input" placeholder="e.g. Priya Sharma"
                value={form.client_name}
                onChange={e => setForm(f => ({ ...f, client_name: e.target.value }))} />
            </div>
            <div className="field-module">
              <label className="label">Client Company</label>
              <input className="input" placeholder="Use the same company name on all its requests"
                value={form.client_company}
                onChange={e => setForm(f => ({ ...f, client_company: e.target.value }))} />
              <p className="mt-1 text-xs text-slate-500">Each contact keeps a separate request and pipeline; matching company names group them together.</p>
            </div>
            <div className="field-module">
              <label className="label">Training Duration Days</label>
              <input className="input" type="number" min="1" step="0.5" placeholder="e.g. 10"
                value={form.duration_days}
                onChange={e => setForm(f => ({ ...f, duration_days: e.target.value }))} />
            </div>
            <div className="field-module">
              <label className="label">Total Training Hours</label>
              <input className="input" type="number" min="1" step="0.5" placeholder="e.g. 70"
                value={form.duration_hours}
                onChange={e => setForm(f => ({ ...f, duration_hours: e.target.value }))} />
            </div>
            <div className="field-module">
              <label className="label">Training Start Date</label>
              <input className="input" type="date"
                value={form.timeline_start}
                onChange={e => setForm(f => ({ ...f, timeline_start: e.target.value }))} />
            </div>
            <div className="field-module">
              <label className="label">Training End Date</label>
              <input className="input" type="date"
                value={form.timeline_end}
                onChange={e => setForm(f => ({ ...f, timeline_end: e.target.value }))} />
            </div>
            <div className="field-module lg:col-span-2">
              <label className="label">Daily Timing / Working Hours</label>
              <input className="input" placeholder="e.g. 9:00 AM - 5:00 PM, 7 hours/day"
                value={form.timing}
                onChange={e => setForm(f => ({ ...f, timing: e.target.value }))} />
            </div>
            <div className="field-module">
              <label className="label">Minimum Experience</label>
              <select className="input" value={form.min_experience_years}
                onChange={e => setForm(f => ({ ...f, min_experience_years: parseInt(e.target.value) }))}>
                {[1,2,3,5,8,10,12,15].map(y => (
                  <option key={y} value={y}>{y}+ year{y > 1 ? 's' : ''}</option>
                ))}
              </select>
              <p className="mt-1 text-xs text-slate-500">Candidates below this experience are excluded.</p>
            </div>
            <div className="field-module">
              <label className="label">Preferred Location</label>
              <input className="input" placeholder="e.g. Bangalore, Pune"
                value={form.preferred_location}
                onChange={e => setForm(f => ({ ...f, preferred_location: e.target.value }))} />
            </div>
            <div className="field-module">
              <label className="label">Shortlist Top</label>
              <select className="input" value={form.top_n}
                onChange={e => setForm(f => ({ ...f, top_n: parseInt(e.target.value) }))}>
                {[1,3,5].map(n => <option key={n} value={n}>Top {n} Trainer{n > 1 ? 's' : ''}</option>)}
              </select>
            </div>
            <div className="field-module">
              <label className="label">Required Certifications</label>
              <input className="input" placeholder="e.g. AWS Certified, PMP"
                value={form.required_certifications.join(', ')}
                onChange={e => setForm(f => ({
                  ...f,
                  required_certifications: e.target.value.split(',').map(s => s.trim()).filter(Boolean)
                }))} />
            </div>
          </div>

          <div className="mt-4 px-6">
            <label className="label">Job Description <span className="text-slate-400 font-normal">(optional)</span></label>
            <textarea className="input resize-none" rows={3}
              placeholder="Describe the training role, batch details, etc."
              value={form.job_description}
              onChange={e => setForm(f => ({ ...f, job_description: e.target.value }))} />
          </div>

          {/* Required Skills with autocomplete suggestions */}
          <div className="mt-4 px-6">
            <label className="label">Required Skills <span className="text-slate-400 font-normal">(all must match)</span></label>
            <div className="flex gap-2 mb-2">
              <div className="relative flex-1">
                <input className="input w-full" placeholder="Type skill + Enter or click suggestion"
                  value={skillInput}
                  onChange={e => setSkillInput(e.target.value)}
                  onKeyDown={e => e.key === 'Enter' && addSkill(skillInput)} />
                {/* Suggestions dropdown */}
                {skillSuggestions.length > 0 && (
                  <div className="absolute top-full left-0 right-0 z-10 mt-1 bg-white border border-slate-200 rounded-xl shadow-lg overflow-hidden">
                    {skillSuggestions.map(s => (
                      <button key={s} type="button"
                        onClick={() => addSkill(s)}
                        className="w-full text-left px-4 py-2.5 text-sm text-slate-700 hover:bg-blue-50 hover:text-blue-600 transition-colors">
                        {s}
                      </button>
                    ))}
                  </div>
                )}
              </div>
              <button onClick={() => addSkill(skillInput)} className="btn-secondary">Add</button>
            </div>
            <div className="flex flex-wrap gap-2">
              {form.required_skills.map(s => (
                <span key={s} className="badge-blue flex items-center gap-1">
                  {s}
                  <button onClick={() => removeSkill(s, 'required_skills')}><X className="w-3 h-3" /></button>
                </span>
              ))}
            </div>
          </div>

          {/* Preferred Skills */}
          <div className="mt-4 px-6">
            <label className="label">Preferred Skills <span className="text-slate-400 font-normal">(bonus scoring)</span></label>
            <div className="flex gap-2 mb-2">
              <input className="input flex-1" placeholder="Type preferred skill + Enter"
                onKeyDown={e => { if (e.key === 'Enter') { addSkill(e.target.value, 'preferred_skills'); e.target.value = '' }}} />
            </div>
            <div className="flex flex-wrap gap-2">
              {form.preferred_skills.map(s => (
                <span key={s} className="badge-slate flex items-center gap-1">
                  {s}
                  <button onClick={() => removeSkill(s, 'preferred_skills')}><X className="w-3 h-3" /></button>
                </span>
              ))}
            </div>
          </div>

          <div className="mt-4 flex flex-wrap items-center gap-6 px-6">
            {[
              { key: 'must_have_linkedin', label: 'Must have LinkedIn' },
              { key: 'must_have_resume',   label: 'Must have Resume'   },
            ].map(({ key, label }) => (
              <label key={key} className="flex items-center gap-2 cursor-pointer">
                <input type="checkbox" className="w-4 h-4 accent-blue-600"
                  checked={form[key]}
                  onChange={e => setForm(f => ({ ...f, [key]: e.target.checked }))} />
                <span className="text-sm text-slate-700">{label}</span>
              </label>
            ))}
          </div>

          {/* TWO SEPARATE BUTTONS */}
          <div className="mt-6 flex flex-wrap gap-3 border-t border-blue-100 bg-blue-50/80 px-6 py-5">
            <button onClick={() => handleShortlistOnly(1)} disabled={loading} className="inline-flex min-w-40 flex-1 items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-3 font-semibold text-white shadow-blue-sm transition hover:-translate-y-0.5 hover:bg-blue-700 disabled:opacity-70">
              {loading && loadingMode === 'top1' ? (
                <><Loader2 className="w-4 h-4 animate-spin" /> Finding Top 1...</>
              ) : (
                <><Star className="w-4 h-4" /> Top 1 Shortlist</>
              )}
            </button>
            <button onClick={() => handleShortlistOnly()} disabled={loading} className="inline-flex min-w-40 flex-1 items-center justify-center gap-2 rounded-lg border border-blue-200 bg-white px-4 py-3 font-semibold text-blue-800 shadow-sm transition hover:bg-white">
              {loading && loadingMode === 'shortlist' ? (
                <><Loader2 className="w-4 h-4 animate-spin" /> Finding...</>
              ) : (
                <><Users className="w-4 h-4" /> Shortlist Only</>
              )}
            </button>
            <button onClick={() => setShowForm(false)} className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-4 py-2.5 font-semibold text-slate-700 shadow-sm transition hover:bg-white">Cancel</button>
          </div>
        </div>
      )}

      {/* Results */}
      {result && (
        <div className="space-y-4 animate-fade-in">
          <div className="card border-blue-100 bg-blue-50/70 p-5">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <TrendingUp className="w-5 h-5 text-blue-700" />
              <h2 className="section-title text-slate-900">Pipeline Results - {result.requirement_id}</h2>
              </div>
              <button
                onClick={() => handleDeleteRequirement(result)}
                disabled={deletingReqId === result.requirement_id}
                className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-white px-3 py-2 text-xs font-bold text-red-600 transition hover:bg-red-50 disabled:opacity-50">
                {deletingReqId === result.requirement_id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}
                Delete
              </button>
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              {[
                { label: 'Scanned',      value: result.total_trainers_scanned },
                { label: 'Matched',      value: result.total_matched },
                { label: 'Shortlisted',  value: result.top_trainers },
                { label: 'Client Mail',  value: result.client_email || form.client_email || 'Missing' },
                { label: 'Batch Flow',   value: batchFlowLabel({ ...form, ...result }) },
              ].map(s => (
                <div key={s.label} className="bg-white rounded-xl p-3 text-center border border-blue-100">
                  <p className={clsx(
                    'font-jakarta font-bold text-blue-700',
                    s.label === 'Client Mail' ? 'break-all text-sm' : 'text-2xl'
                  )}>{s.value}</p>
                  <p className="text-xs text-slate-500 mt-0.5">{s.label}</p>
                </div>
              ))}
            </div>
          </div>
          <h2 className="section-title text-white">Top Matched Trainers</h2>
          <div className="space-y-3">
            {(result.top_trainers_list || []).map((t, i) => (
              <TrainerCard
                key={t.trainer_id}
                trainer={t}
                rank={i + 1}
                requirement={{ ...form, ...result, client_email: result.client_email || form.client_email }}
                onOpen={(trainer, rank) => setSelectedTrainer({ trainer, rank })}
              />
            ))}
          </div>
        </div>
      )}

      {selectedTrainer && (
        <TrainerDetailModal
          trainer={selectedTrainer.trainer}
          rank={selectedTrainer.rank}
          requirement={form}
          onClose={() => setSelectedTrainer(null)}
        />
      )}

      {/* Past Requirements */}
      {reqs.length > 0 && !result && (
        <div>
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <h2 className="section-title text-white">Client Requirements</h2>
            <label className="flex items-center gap-2 rounded-xl bg-white/95 px-3 py-2 text-xs font-semibold text-slate-600">
              Company
              <select value={companyFilter} onChange={event => setCompanyFilter(event.target.value)} className="max-w-64 bg-transparent text-sm text-slate-900 outline-none">
                <option value="">All companies</option>
                {companyOptions.map(company => <option key={company.id} value={company.id}>{company.name}</option>)}
              </select>
            </label>
          </div>
          <div className="space-y-3">
            {visibleRequirements.map(r => (
              <div key={r.requirement_id} className="card-hover p-4 flex items-center gap-4 group">
                <div className="w-10 h-10 rounded-xl bg-blue-50 flex items-center justify-center flex-shrink-0">
                  <Search className="w-5 h-5 text-blue-600" />
                </div>
                <div className="flex-1 min-w-0">
                  <p className="font-medium text-slate-800">{r.technology_needed}</p>
                  <p className={clsx('mt-1 flex items-center gap-1 text-xs', r.client_email ? 'text-emerald-600' : 'text-amber-600')}>
                    <Mail className="h-3 w-3" />
                    {r.client_email ? `Client: ${r.client_email}` : 'Client email missing'}
                  </p>
                  {r.client_company && <p className="mt-1 text-xs text-slate-500">Company: {r.client_company}{r.client_contact_name ? ` · Contact: ${r.client_contact_name}` : ''}</p>}
                  <p className="text-xs text-slate-400">{r.requirement_id} • {r.min_experience_years}+ yrs exp • Top {r.top_n}</p>
                  {r.client_portal_source && <p className="mt-1 text-xs font-semibold text-blue-700">Client portal · Premium {r.premium_priority_paid ? 'paid' : r.premium_choice === 'skipped' ? 'skipped' : 'not selected'}</p>}
                  {r.client_selected_trainer_name && <p className="mt-1 text-xs font-semibold text-emerald-700">Client first choice: {r.client_selected_trainer_name} · awaiting staff confirmation</p>}
                </div>
                <div className="flex items-center gap-3">
                  <span className="badge-blue">{r.total_matched || 0} matched</span>
                  <button
                    onClick={e => {
                      e.stopPropagation()
                      handleDeleteRequirement(r)
                    }}
                    disabled={deletingReqId === r.requirement_id}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-red-100 bg-red-50 px-3 py-2 text-xs font-bold text-red-600 transition-all hover:bg-red-100 disabled:opacity-50">
                    {deletingReqId === r.requirement_id ? <Loader2 className="h-4 w-4 animate-spin" /> : <Trash2 className="w-4 h-4" />}
                    Delete
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
