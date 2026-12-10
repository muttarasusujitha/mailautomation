import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import clsx from 'clsx'
import {
  BriefcaseBusiness, CheckCircle2, ChevronRight, Clock, ExternalLink, Globe2, List, Mail, MapPin, RefreshCw,
  Search, Send, ShieldCheck, Sparkles, Target, Trash2, Users,
} from 'lucide-react'
import api from '../utils/api'
import {
  AUTOMATIC_LINKEDIN_DOMAINS, bestMatchEmptyText, bestMatchParams, bestMatchRows, bestMatchSkill, externalUrl,
  leadSearchWarnings, leadSourceLabel, linkedInSearchPayload, matchScoreLabel, mergeSearchLeads, newSearchRef,
  postAgeLabel, visibleSearchLeads,
} from '../utils/leadSearchFeedback'
import LeadBot from '../components/LeadBot'
import SearchSourceReport from '../components/SearchSourceReport'
import { LinkedInLeadVerifyButton, TrustLegend, VerificationBadge } from '../components/VerificationBadge'

const STATUS = ['all', 'new', 'reviewed', 'contacted', 'converted', 'rejected']
const MAX_VISIBLE_LEADS = 500
const STATUS_LABELS = {
  all: 'All',
  new: 'New',
  reviewed: 'Reviewed',
  contacted: 'Contacted',
  converted: 'Converted',
  rejected: 'Rejected',
}

function statusClass(status) {
  if (status === 'converted') return 'border-emerald-200 bg-emerald-50 text-emerald-700'
  if (status === 'contacted') return 'border-blue-200 bg-blue-50 text-blue-700'
  if (status === 'rejected') return 'border-red-200 bg-red-50 text-red-700'
  if (status === 'reviewed') return 'border-violet-200 bg-violet-50 text-violet-700'
  return 'border-amber-200 bg-amber-50 text-amber-700'
}

function relativeTime(value) {
  if (!value) return ''
  const diff = Math.max(0, Date.now() - new Date(value).getTime())
  const mins = Math.floor(diff / 60000)
  if (mins < 1) return 'just now'
  if (mins < 60) return `${mins} min ago`
  const hrs = Math.floor(mins / 60)
  if (hrs < 24) return `${hrs} hour${hrs === 1 ? '' : 's'} ago`
  const days = Math.floor(hrs / 24)
  return `${days} day${days === 1 ? '' : 's'} ago`
}

function initials(value) {
  const words = String(value || '').replace(/[^a-zA-Z0-9\s]/g, ' ').split(/\s+/).filter(Boolean)
  return (words[0]?.[0] || 'L') + (words[1]?.[0] || '')
}

function leadDomain(lead) {
  return String(lead?.domain || '').trim() || 'Other'
}

function leadSearchText(lead) {
  return [
    lead?.domain,
    lead?.trainer_name,
    lead?.headline,
    lead?.profile_text,
    lead?.company_name,
    lead?.contact_name,
    lead?.post_text,
    lead?.notes,
  ].join(' ').toLowerCase()
}

function trainerProfileText(lead) {
  return [
    lead?.trainer_name,
    lead?.name,
    lead?.headline,
    lead?.profile_text,
    lead?.snippet,
    lead?.notes,
    lead?.domain,
  ].join(' ').toLowerCase()
}

function domainTerms(domain) {
  const generic = new Set([
    'trainer',
    'training',
    'corporate',
    'freelance',
    'technical',
    'online',
    'instructor',
    'consultant',
    'developer',
    'india',
    'indian',
  ])
  const terms = String(domain || '').toLowerCase().match(/[a-z0-9+#.]+/g) || []
  return terms.filter(term => term.length > 1 && !generic.has(term))
}

function isTrainerProviderProfile(lead) {
  const text = trainerProfileText(lead)
  const terms = domainTerms(lead?.domain)
  const hasSkillMatch = !terms.length || terms.some(term => text.includes(term))
  const hasTrainerUrl = lead?.source_url?.includes('linkedin.com/in/')
    || lead?.source_url?.includes('linkedin.com/posts/')
    || lead?.source_url?.includes('linkedin.com/feed/update')
    || lead?.lead_type === 'resume_trainer_post'
  const hasName = Boolean(String(lead?.trainer_name || lead?.name || lead?.headline || '').trim())
  const saysTrainer = /trainer|instructor|corporate training|training consultant|facilitator|coach/i.test(text)
  // People search often returns a trainer whose visible card does not repeat the skill.
  const skillShown = !terms.length || terms.some(term => text.includes(term)) || saysTrainer || lead?.lead_type === 'trainer_profile'
  return Boolean(hasTrainerUrl && (hasSkillMatch || skillShown) && (saysTrainer || hasName || lead?.lead_type === 'trainer_profile'))
}

function leadEmail(lead) {
  return String(lead?.email || lead?.contact_email || '').trim()
}

function leadPhone(lead) {
  return String(lead?.phone || lead?.contact_phone || '').trim()
}

const SCORE_BADGE_CLASS = {
  strong: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  good: 'border-blue-200 bg-blue-50 text-blue-700',
  fair: 'border-amber-200 bg-amber-50 text-amber-700',
  weak: 'border-slate-200 bg-slate-50 text-slate-600',
}

export default function LinkedInSearch() {
  const navigate = useNavigate()
  const [mode, setMode] = useState('client')
  const [leads, setLeads] = useState([])
  const [storedTotal, setStoredTotal] = useState(0)
  const [filter, setFilter] = useState('all')
  const [q, setQ] = useState('')
  const [selectedDomain, setSelectedDomain] = useState('all')
  const [searchDomains, setSearchDomains] = useState('')
  const [loading, setLoading] = useState(false)
  const [searching, setSearching] = useState(false)
  const [searchReport, setSearchReport] = useState(null)
  const [showSearchMatches, setShowSearchMatches] = useState(false)
  const [deletingDomain, setDeletingDomain] = useState('')
  const [verifyingLead, setVerifyingLead] = useState('')
  const [view, setView] = useState('saved')
  // The skill box follows the domain box until the user types in it.
  const [bestSkill, setBestSkill] = useState(null)
  const [bestLocation, setBestLocation] = useState('')
  const [bestLoading, setBestLoading] = useState(false)
  const [bestError, setBestError] = useState('')
  const [bestResult, setBestResult] = useState(null)
  const bestToken = useRef(0)
  const listToken = useRef(0)
  const searchingRef = useRef(false)
  const skipFilterLoad = useRef(true)

  const isTrainer = mode === 'trainer'

  const load = async ({ query = q, statusFilter = filter, searchMode = mode } = {}) => {
    const token = listToken.current
    setLoading(true)
    try {
      const trainerList = searchMode === 'trainer'
      const endpoint = trainerList ? '/trainer-profile-leads' : '/client-leads'
      // The API supports up to 500. A 150-row browser cap made the dashboard
      // look frozen even when the collector had saved additional posts.
      const params = { q: query.trim(), limit: MAX_VISIBLE_LEADS }
      if (statusFilter !== 'all') params.status = statusFilter
      const res = await api.get(endpoint, { params })
      if (token !== listToken.current) return []
      const rows = res.data.leads || []
      const visible = trainerList ? rows.filter(isTrainerProviderProfile) : rows
      setLeads(visible)
      setStoredTotal(Number(res.data.total || rows.length))
      return visible
    } catch (e) {
      if (token === listToken.current) toast.error(e.message)
      return []
    } finally {
      if (token === listToken.current) setLoading(false)
    }
  }

  const runSearch = async ({ domainText = searchDomains, automatic = false, searchMode = mode } = {}) => {
    const token = ++listToken.current
    // Sent with the search so its saved report can be loaded if this request fails.
    const searchRef = newSearchRef()
    const trainerSearch = searchMode === 'trainer'
    searchingRef.current = true
    setSearching(true)
    setSearchReport(null)
    setSelectedDomain('all')
    try {
      const savedListEndpoint = trainerSearch ? '/trainer-profile-leads' : '/client-leads'
      try {
        const savedRes = await api.get(savedListEndpoint, { params: { q: '', limit: MAX_VISIBLE_LEADS } })
        if (token === listToken.current) {
          const savedNow = trainerSearch
            ? (savedRes.data.leads || []).filter(isTrainerProviderProfile)
            : (savedRes.data.leads || [])
          setLeads(savedNow)
          setStoredTotal(Number(savedRes.data.total || savedRes.data.leads?.length || 0))
        }
      } catch {
        // The search below still reports its own result. Saved rows stay as they are.
      }
      const payload = { ...linkedInSearchPayload(searchMode, domainText), search_ref: searchRef }
      const res = await api.post('/linkedin-leads/search', payload)
      if (token !== listToken.current) return
      const savedCount = res.data.saved_count || 0
      const skippedCount = res.data.skipped_count || 0
      const autoSentCount = res.data.auto_sent_count || 0
      const warnings = leadSearchWarnings(res.data)
      setSearchReport({ ...res.data, warnings })
      setShowSearchMatches((res.data.results || []).length > 0)
      if (!automatic && savedCount) {
        const savedText = `Saved ${savedCount} LinkedIn result${savedCount === 1 ? '' : 's'}`
        toast.success(autoSentCount ? `${savedText}; auto-sent Mail 1 to ${autoSentCount}` : savedText)
      } else if (!automatic && warnings.length) {
        // Keep failures in the persistent report below, once per distinct cause.
      } else if (!automatic && trainerSearch && skippedCount) {
        const firstReason = res.data.skipped?.[0]?.reason
        const reasonText = firstReason === 'already_saved'
          ? 'already saved'
          : firstReason === 'duplicate_in_search'
            ? 'duplicate results'
            : 'already saved or duplicate'
        toast.success(`No new profiles saved. Showing ${skippedCount} ${reasonText} in the list below.`)
      } else if (!automatic) {
        toast.success('No new LinkedIn results saved')
      }
      if (filter !== 'all') skipFilterLoad.current = true
      setFilter('all')
      setSelectedDomain('all')
      setQ('')
      const listEndpoint = trainerSearch ? '/trainer-profile-leads' : '/client-leads'
      const listRes = await api.get(listEndpoint, { params: { q: '', limit: MAX_VISIBLE_LEADS } })
      if (token !== listToken.current) return
      const saved = trainerSearch
        ? (listRes.data.leads || []).filter(isTrainerProviderProfile)
        : (listRes.data.leads || [])
      setLeads(mergeSearchLeads(saved, res.data.results || []))
      setStoredTotal(Number(listRes.data.total || saved.length))
    } catch (e) {
      if (token !== listToken.current) return
      setSearchReport(current => current
        ? { ...current, warnings: [...current.warnings, e.message || 'Unable to refresh saved results.'] }
        : { found: 0, saved_count: 0, warnings: [e.message || 'Unable to complete the search.'], requestFailed: true, searchRef })
      setShowSearchMatches(false)
      toast.error(e.message)
      // The server keeps saving profiles after a dropped request; show what is saved so far.
      load({ searchMode })
    } finally {
      if (token === listToken.current) {
        searchingRef.current = false
        setSearching(false)
      }
    }
  }

  useEffect(() => {
    if (skipFilterLoad.current) {
      skipFilterLoad.current = false
      return
    }
    if (searchingRef.current) return
    load()
  }, [filter])
  useEffect(() => {
    const domains = AUTOMATIC_LINKEDIN_DOMAINS.join(', ')
    setSelectedDomain('all')
    setSearchDomains(domains)
    setSearchReport(null)
    setShowSearchMatches(false)
    setStoredTotal(0)
    // Best matches belong to one mode; drop them (and any request in flight) on a switch.
    bestToken.current += 1
    setBestResult(null)
    setBestError('')
    setBestLoading(false)
    runSearch({ domainText: domains, automatic: true, searchMode: mode })
    return () => { listToken.current += 1 }
  }, [mode])

  const bestSkillValue = bestSkill ?? bestMatchSkill(searchDomains)

  const findBestMatches = async () => {
    const params = bestMatchParams(mode, bestSkillValue, bestLocation)
    if (!params) {
      setBestError('Enter a skill to find best matches.')
      return
    }
    const token = ++bestToken.current
    setBestLoading(true)
    setBestError('')
    try {
      const res = await api.get('/linkedin-leads/find', { params })
      if (token !== bestToken.current) return
      const rows = bestMatchRows(res.data)
      setBestResult({
        mode: params.mode,
        query: res.data?.query || params.q,
        location: res.data?.location || params.location || '',
        rows,
        total: Number(res.data?.total) || rows.length,
      })
    } catch (e) {
      if (token !== bestToken.current) return
      setBestResult(null)
      setBestError(e.message || 'Unable to load best matches.')
      toast.error(e.message || 'Unable to load best matches.')
    } finally {
      if (token === bestToken.current) setBestLoading(false)
    }
  }



  const patchLead = async (lead, payload) => {
    try {
      const endpoint = isTrainer ? `/trainer-profile-leads/${lead.lead_id}` : `/client-leads/${lead.lead_id}`
      await api.patch(endpoint, payload)
      await load()
    } catch (e) {
      toast.error(e.message)
    }
  }

  const removeLead = async (lead) => {
    try {
      const endpoint = isTrainer ? `/trainer-profile-leads/${lead.lead_id}` : `/client-leads/${lead.lead_id}`
      await api.delete(endpoint)
      toast.success('Lead removed')
      await load()
    } catch (e) {
      toast.error(e.message)
    }
  }

  const removeDomain = async (domain, count) => {
    if (!window.confirm(`Delete all ${count} saved result(s) for "${domain}" from this LinkedIn Search mode?`)) return
    setDeletingDomain(domain)
    try {
      const endpoint = isTrainer ? '/trainer-profile-leads/by-domain' : '/client-leads/by-domain'
      const res = await api.delete(endpoint, { params: { domain } })
      const deletedCount = res.data.deleted_count || 0
      toast.success(`Deleted ${deletedCount} result${deletedCount === 1 ? '' : 's'} for ${domain}`)
      if (selectedDomain === domain) setSelectedDomain('all')
      await load()
    } catch (e) {
      toast.error(e.message)
    } finally {
      setDeletingDomain('')
    }
  }

  const verifyLead = async (lead) => {
    setVerifyingLead(lead.lead_id)
    try {
      const res = await api.post(`/trainer-profile-leads/${lead.lead_id}/verify-internal`)
      if (res.data.verified) toast.success(res.data.lead.verification_source || 'Trainer contact verified')
      else toast.error('No strong internal resume/trainer DB match found')
      await load()
    } catch (e) {
      toast.error(e.message)
    } finally {
      setVerifyingLead('')
    }
  }

  const sendLead = async (lead) => {
    try {
      const res = await api.post(`/client-leads/${lead.lead_id}/send-email`)
      if (res.data.success) toast.success('Approach mail sent from Clahan')
      else toast.error(res.data.error || 'Mail failed')
      await load()
    } catch (e) {
      toast.error(e.message)
    }
  }

  const openLinkedInPipeline = (domain) => {
    const targetDomain = domain === 'all' ? (searchDomains || q || '') : domain
    navigate(`/linkedin-pipeline?domain=${encodeURIComponent(targetDomain)}&from=linkedin-search`)
  }

  const domainOptions = useMemo(() => {
    const counts = new Map()
    leads.forEach(lead => {
      const domain = leadDomain(lead)
      counts.set(domain, (counts.get(domain) || 0) + 1)
    })
    return Array.from(counts.entries()).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
  }, [leads])

  const visibleLeads = useMemo(() => {
    const searchHits = (searchReport?.results || []).filter(lead => lead?.source_url || lead?.linkedin_url || lead?.lead_id)
    // A selected domain must win over the temporary latest-search view.  The
    // headline cards and result list therefore always describe the same set.
    const source = showSearchMatches && searchHits.length
      ? visibleSearchLeads([], searchReport.results, true)
      : leads
    if (selectedDomain === 'all') return source
    const selected = selectedDomain.toLowerCase()
    return source.filter(lead => leadDomain(lead).toLowerCase() === selected || leadSearchText(lead).includes(selected))
  }, [leads, selectedDomain, showSearchMatches, searchReport])

  const visibleStats = useMemo(() => ({
    total: visibleLeads.length,
    new: visibleLeads.filter(item => item.status === 'new').length,
    contacted: visibleLeads.filter(item => item.status === 'contacted').length,
    converted: visibleLeads.filter(item => item.status === 'converted').length,
  }), [visibleLeads])

  const cards = useMemo(() => [
    [isTrainer ? 'Trainer Profiles' : 'Client Posts', visibleStats.total, isTrainer ? Users : BriefcaseBusiness, 'text-slate-700'],
    ['New', visibleStats.new, Target, 'text-amber-700'],
    ['Contacted', visibleStats.contacted, Send, 'text-blue-700'],
    [isTrainer ? 'Added' : 'Converted', visibleStats.converted, CheckCircle2, 'text-emerald-700'],
  ], [visibleStats, isTrainer])

  return (
    <div className="space-y-6 animate-fade-in">
      <LeadBot
        mode={isTrainer ? 'trainer' : 'client'}
        onRefresh={load}
        onUseDomains={domains => setSearchDomains(domains.join(', '))}
        onViewResults={() => {
          setShowSearchMatches(false)
          setQ('')
          setFilter('all')
          setSelectedDomain('all')
          load({ query: '', statusFilter: 'all' })
        }}
      />
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <h1 className="page-title flex items-center gap-2">
            <Globe2 className="h-6 w-6 text-blue-600" /> LinkedIn Search
          </h1>
          <p className="mt-1 text-sm text-slate-500">Client posts from people seeking trainers, and trainer profiles, are fetched automatically into this LinkedIn Search.</p>
        </div>
        <div className="flex flex-col gap-2 sm:flex-row">
          <div className="relative min-w-[260px]">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input value={q} onChange={e => setQ(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') { setShowSearchMatches(false); load() } }} placeholder="Search saved results" className="input bg-[#eaf6ff] pl-9" />
          </div>
          <button onClick={() => { setShowSearchMatches(false); setQ(q.trim()); load() }} className="btn-secondary text-sm"><RefreshCw className="h-4 w-4" /> Filter saved results</button>
          {q && <button onClick={() => { setQ(''); load({ query: '' }) }} className="btn-secondary text-sm">Clear filter</button>}
        </div>
      </div>

      <div className="linkedin-glow-panel flex flex-wrap gap-2 rounded-lg border border-[#d8e6f5] bg-[#edf5ff] p-2">
        <button onClick={() => setMode('client')} className={clsx('inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-semibold transition', !isTrainer ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-50')}>
          <BriefcaseBusiness className="h-4 w-4" /> Client Requirement Posts
        </button>
        <button onClick={() => setMode('trainer')} className={clsx('inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-semibold transition', isTrainer ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-50')}>
          <Users className="h-4 w-4" /> Indian Trainer Profiles
        </button>
      </div>

      <section className="linkedin-glow-panel rounded-lg border border-[#d8e6f5] bg-[#edf5ff] p-4">
        <div className="grid gap-3 lg:grid-cols-[1fr_auto] lg:items-end">
          <div>
            <div className="mb-2 flex items-center gap-2">
              <Search className="h-4 w-4 text-blue-700" />
              <h2 className="text-sm font-bold text-slate-900">
                {isTrainer ? 'Search Trainer Profiles' : 'Search Recent Client Posts Seeking Trainers'}
              </h2>
            </div>
            <input
              className="input bg-[#eaf6ff]"
              value={searchDomains}
              onChange={e => setSearchDomains(e.target.value)}
              placeholder="Python"
            />
            <p className="mt-1 text-xs text-slate-400">
              <strong>Automatic search:</strong> {isTrainer ? 'Up to 100 trainer profiles' : 'Client posts seeking trainers'} for {searchDomains || AUTOMATIC_LINKEDIN_DOMAINS.join(', ')} load into the list below. Search matches appear here as soon as the search finishes; trainer profile collection stops at 100.
              Change the domains and choose {isTrainer ? 'Find Profiles' : 'Find Client Posts'} to search again. Fetching does not send email.
            </p>
          </div>
          <button onClick={runSearch} disabled={searching} className="btn-primary text-sm disabled:opacity-50">
            {searching ? <RefreshCw className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
            {searching ? 'Searching…' : isTrainer ? 'Find Profiles' : 'Find Client Posts'}
          </button>
        </div>
      </section>

      {/* Shared with the other search pages: per-domain lines (including domains not searched
          before the time limit) and, when the request failed, a button to load the saved report. */}
      <SearchSourceReport report={searchReport} noun="results" onSavedRun={() => load()}>
        {(searchReport?.skipped || []).some(item => item.reason === 'already_saved_updated' || item.reason === 'already_saved') && <p className="text-sm text-slate-600">Some matches were already saved. They are included in the search matches below.</p>}
        {searchReport && !searchReport.requestFailed && <button className="btn-secondary text-sm" onClick={() => { setShowSearchMatches(!showSearchMatches); setSelectedDomain('all') }}>{showSearchMatches ? 'Show all saved results' : 'Show latest search matches'}</button>}
        {searchReport?.warnings?.length > 0 && <p className="text-xs text-slate-600">Any results already saved remain available below.</p>}
        {searchReport?.queued_retries?.length > 0 && <p className="text-sm text-slate-600">
          Will retry automatically: {searchReport.queued_retries.map(item => `${item.domain} (after ${new Date(item.next_attempt_at).toLocaleString()})`).join(', ')}.
        </p>}
      </SearchSourceReport>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {cards.map(([label, value, Icon, tone]) => (
          <div key={label} className="linkedin-glow-card rounded-lg border border-[#d8e6f5] bg-[#edf5ff] p-4 transition-shadow">
            <div className="flex items-center justify-between gap-3">
              <p className="text-sm font-medium text-slate-500">{label}</p>
              <Icon className={clsx('h-4 w-4', tone)} />
            </div>
            <p className="mt-2 text-2xl font-bold text-slate-900">{value}</p>
          </div>
        ))}
      </div>

      <div className="linkedin-glow-panel rounded-lg border border-[#d8e6f5] bg-[#edf5ff] p-3">
        <div className="mb-2 flex items-center justify-between gap-3">
          <p className="text-sm font-bold text-slate-800">Domain Results</p>
          <span className="text-xs font-semibold text-slate-400">{visibleLeads.length} visible{selectedDomain === 'all' && storedTotal > visibleLeads.length ? ` of ${storedTotal} saved` : ''}</span>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={() => { setShowSearchMatches(false); setSelectedDomain('all') }}
            className={clsx('rounded-lg px-3 py-2 text-xs font-bold transition', selectedDomain === 'all' ? 'bg-blue-600 text-white' : 'bg-slate-50 text-slate-600 hover:bg-slate-100')}
          >
            All Domains ({leads.length})
          </button>
          {domainOptions.map(([domain, count]) => (
            <div
              key={domain}
              className={clsx('inline-flex overflow-hidden rounded-lg text-xs font-bold transition', selectedDomain === domain ? 'bg-blue-600 text-white' : 'bg-slate-50 text-slate-600 hover:bg-slate-100')}
            >
              <button
                onClick={() => { setShowSearchMatches(false); setSelectedDomain(domain) }}
                className="px-3 py-2"
              >
                {domain} ({count})
              </button>
              {isTrainer && (
                <button
                  onClick={() => openLinkedInPipeline(domain)}
                  title={`Open ${domain} LinkedIn pipeline`}
                  className={clsx('border-l px-2 transition', selectedDomain === domain ? 'border-blue-500 hover:bg-blue-700' : 'border-slate-200 text-blue-600 hover:bg-blue-50')}
                >
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              )}
              <button
                onClick={() => removeDomain(domain, count)}
                disabled={deletingDomain === domain}
                title={`Delete ${domain} results`}
                className={clsx('border-l px-2 transition disabled:opacity-50', selectedDomain === domain ? 'border-blue-500 hover:bg-blue-700' : 'border-slate-200 text-red-500 hover:bg-red-50 hover:text-red-600')}
              >
                {deletingDomain === domain ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}
              </button>
            </div>
          ))}
        </div>
      </div>

      <div className="linkedin-glow-panel flex flex-wrap gap-2 rounded-lg border border-[#d8e6f5] bg-[#edf5ff] p-2">
        {STATUS.map(item => (
          <button key={item} onClick={() => setFilter(item)} className={clsx('rounded-lg px-3 py-2 text-sm font-semibold transition', filter === item ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-50')}>
            {STATUS_LABELS[item]}
          </button>
        ))}
      </div>

      {isTrainer && <TrustLegend />}

      {searching && (
        <div className="linkedin-glow-panel rounded-lg border border-[#d8e6f5] bg-[#edf5ff] px-4 py-3 text-center text-sm text-slate-500">
          <RefreshCw className="mr-2 inline h-4 w-4 animate-spin text-blue-600" />
          Fetching {isTrainer ? 'trainer profiles' : 'client posts seeking trainers'} into LinkedIn Search. Saved profiles stay in the list.
        </div>
      )}

      <div className="linkedin-glow-panel flex flex-wrap gap-2 rounded-lg border border-[#d8e6f5] bg-[#edf5ff] p-2" role="group" aria-label="Results view">
        <button
          type="button"
          aria-pressed={view === 'saved'}
          onClick={() => setView('saved')}
          className={clsx('inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-semibold transition', view === 'saved' ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-50')}
        >
          <List className="h-4 w-4" aria-hidden="true" /> Saved results
        </button>
        <button
          type="button"
          aria-pressed={view === 'best'}
          onClick={() => setView('best')}
          className={clsx('inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-semibold transition', view === 'best' ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-50')}
        >
          <Sparkles className="h-4 w-4" aria-hidden="true" /> Best matches
        </button>
      </div>

      {view === 'best' && (
        <section className="space-y-4" aria-labelledby="best-matches-title">
          <form
            className="linkedin-glow-panel rounded-lg border border-[#d8e6f5] bg-[#edf5ff] p-4"
            onSubmit={e => { e.preventDefault(); findBestMatches() }}
          >
            <div className="mb-2 flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-blue-700" aria-hidden="true" />
              <h2 id="best-matches-title" className="text-sm font-bold text-slate-900">
                Best saved {isTrainer ? 'trainer profiles' : 'client posts'} for a skill
              </h2>
            </div>
            <div className="grid gap-3 md:grid-cols-[1fr_1fr_auto] md:items-end">
              <div>
                <label htmlFor="best-match-skill" className="mb-1 block text-xs font-semibold text-slate-600">Skill</label>
                <input
                  id="best-match-skill"
                  className="input bg-[#eaf6ff]"
                  value={bestSkillValue}
                  onChange={e => setBestSkill(e.target.value)}
                  placeholder="Python"
                />
              </div>
              <div>
                <label htmlFor="best-match-location" className="mb-1 block text-xs font-semibold text-slate-600">Location (optional)</label>
                <input
                  id="best-match-location"
                  className="input bg-[#eaf6ff]"
                  value={bestLocation}
                  onChange={e => setBestLocation(e.target.value)}
                  placeholder="Bengaluru"
                />
              </div>
              <button
                type="submit"
                disabled={bestLoading || !bestSkillValue.trim()}
                aria-label={`Find best ${isTrainer ? 'trainer profile' : 'client post'} matches`}
                className="btn-primary text-sm disabled:opacity-50"
              >
                {bestLoading ? <RefreshCw className="h-4 w-4 animate-spin" aria-hidden="true" /> : <Search className="h-4 w-4" aria-hidden="true" />}
                {bestLoading ? 'Finding…' : 'Find best matches'}
              </button>
            </div>
            <p className="mt-1 text-xs text-slate-400">
              Ranks the {isTrainer ? 'trainer profiles' : 'client posts'} already saved; it does not run a new LinkedIn search or send email.
            </p>
            {bestError && <p role="alert" className="mt-2 text-sm font-semibold text-red-600">{bestError}</p>}
          </form>

          <div role="status" aria-live="polite">
            {bestLoading && !bestResult ? (
              <div className="py-10 text-center text-sm text-slate-400">Finding best matches...</div>
            ) : bestResult && !bestResult.rows.length ? (
              <div className="linkedin-glow-panel rounded-lg border border-[#d8e6f5] bg-[#edf5ff] py-12 text-center text-slate-500">
                <Globe2 className="mx-auto mb-3 h-10 w-10 opacity-40" aria-hidden="true" />
                <p>{bestMatchEmptyText(bestResult.mode, bestResult.query)}</p>
              </div>
            ) : bestResult ? (
              <p className="text-sm font-semibold text-slate-700">
                {bestResult.rows.length} best match{bestResult.rows.length === 1 ? '' : 'es'} for {bestResult.query}
                {bestResult.location ? ` in ${bestResult.location}` : ''}
                {bestResult.total > bestResult.rows.length ? ` (top ${bestResult.rows.length} of ${bestResult.total})` : ''}, highest score first.
              </p>
            ) : (
              <p className="text-sm text-slate-500">Enter a skill and choose Find best matches to rank the saved {isTrainer ? 'trainer profiles' : 'client posts'}.</p>
            )}
          </div>

          {bestResult?.rows.length > 0 && (
            <ol className="flex flex-col gap-4">
              {bestResult.rows.map((row, index) => {
                const badge = matchScoreLabel(row.score)
                const clientPost = row.kind ? row.kind === 'client_post' : bestResult.mode === 'client'
                const title = row.name || row.headline || row.domain || (clientPost ? 'Client post' : 'Trainer profile')
                const age = clientPost ? postAgeLabel(row.created_at, relativeTime) : null
                const link = externalUrl(row.source_url)
                const email = String(row.email || '').trim()
                const phone = String(row.phone || '').trim()
                return (
                  <li key={row.lead_id || row.source_url} className="rounded-xl border border-slate-300 bg-white p-5 shadow-sm">
                    <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-xs font-bold text-slate-400">#{index + 1}</span>
                          <h3 className="font-bold text-slate-900">{title}</h3>
                          {row.status && <span className={clsx('rounded-lg border px-2 py-0.5 text-xs font-semibold capitalize', statusClass(row.status))}>{row.status}</span>}
                        </div>
                        {row.headline && row.headline !== title && <p className="mt-1 text-sm text-slate-600">{row.headline}</p>}
                        <p className="mt-1 flex flex-wrap items-center gap-3 text-xs text-slate-500">
                          {row.domain && <span className="font-semibold text-slate-700">{row.domain}</span>}
                          {row.location && <span className="inline-flex items-center gap-1"><MapPin className="h-3 w-3" aria-hidden="true" /> {row.location}</span>}
                          {age && <span className="inline-flex items-center gap-1"><Clock className="h-3 w-3" aria-hidden="true" /> {age.text}</span>}
                          {age?.isOld && <span className="rounded-lg bg-amber-50 px-2 py-0.5 font-semibold text-amber-700">{age.warning}</span>}
                        </p>
                      </div>
                      <span
                        className={clsx('shrink-0 rounded-lg border px-2.5 py-1 text-xs font-bold', SCORE_BADGE_CLASS[badge.level])}
                        title={`Match score ${badge.score} of 100`}
                      >
                        {badge.score} · {badge.label}
                      </span>
                    </div>

                    {row.summary && <p className="mt-3 line-clamp-3 text-sm leading-6 text-slate-600">{row.summary}</p>}

                    {row.match_reasons.length > 0 && (
                      <ul className="mt-3 flex flex-wrap gap-1.5" aria-label="Why this matches">
                        {row.match_reasons.map(reason => (
                          <li key={reason} className="rounded-full border border-blue-100 bg-blue-50 px-2 py-0.5 text-xs text-blue-700">{reason}</li>
                        ))}
                      </ul>
                    )}

                    <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                      {row.sources.length > 0 && <span>Found via {row.sources.join(', ')}</span>}
                      {email && <a className="rounded-lg bg-amber-50 px-2 py-1 font-semibold text-amber-700" href={`mailto:${email}`}>{email}</a>}
                      {phone && <span className="rounded-lg bg-slate-50 px-2 py-1">{phone}</span>}
                      {link && (
                        <a
                          className="inline-flex items-center gap-1 rounded-lg bg-blue-50 px-2 py-1 font-semibold text-blue-700"
                          href={link}
                          target="_blank"
                          rel="noreferrer"
                          aria-label={`${clientPost ? 'Open post' : 'Open LinkedIn profile'}: ${title} (opens in a new tab)`}
                        >
                          <ExternalLink className="h-3 w-3" aria-hidden="true" /> {clientPost ? 'Open Post' : 'Open LinkedIn Profile'}
                        </a>
                      )}
                    </div>
                  </li>
                )
              })}
            </ol>
          )}
        </section>
      )}

      {view === 'saved' && (loading && !visibleLeads.length ? (
        <div className="py-14 text-center text-sm text-slate-400">Loading LinkedIn results...</div>
      ) : visibleLeads.length ? (
        <div className="flex flex-col gap-5">
          {visibleLeads.map(lead => (
            <article
              key={lead.lead_id || lead.source_url || lead.linkedin_url}
              className="rounded-xl border border-slate-300 bg-white p-5 shadow-sm"
              style={{
                backgroundColor: '#ffffff',
                border: '1px solid #cbd5e1',
                boxShadow: '0 2px 8px rgba(15, 23, 42, 0.10)',
                marginBottom: '1.25rem',
              }}
            >
              <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                <div className="flex min-w-0 gap-3">
                  <div className="flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-full border border-blue-100 bg-blue-50 text-sm font-bold uppercase text-blue-700">
                    {lead.profile_image ? (
                      <img src={lead.profile_image} alt="" className="h-full w-full object-cover" />
                    ) : (
                      initials(isTrainer ? (lead.trainer_name || lead.headline) : (lead.company_name || lead.contact_name || lead.domain))
                    )}
                  </div>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="font-bold text-slate-900">{isTrainer ? (lead.trainer_name || lead.name || lead.headline || lead.domain || 'Trainer profile') : (lead.company_name || lead.contact_name || lead.domain || 'Client post')}</h3>
                      <span className={clsx('rounded-lg border px-2 py-0.5 text-xs font-semibold capitalize', statusClass(lead.status))}>{lead.status}</span>
                      {isTrainer && <VerificationBadge tier={lead.verification_tier || 'linkedin_signal'} />}
                      <span className="text-xs text-slate-400">{relativeTime(lead.created_at)}</span>
                    </div>
                    <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-slate-600">
                      <span className="font-semibold text-slate-800">{lead.domain || 'Domain pending'}</span>
                      <span>from {leadSourceLabel(lead)}</span>
                    </p>
                  </div>
                </div>
                <span className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-bold text-slate-600">{Math.round((lead.confidence || 0) * 100)}%</span>
              </div>

              <p className="mt-3 line-clamp-4 text-sm leading-6 text-slate-600">
                {isTrainer ? (lead.profile_text || lead.headline || lead.notes || 'No public profile text saved.') : (lead.post_text || lead.notes || 'No post text saved.')}
              </p>

              <div className="mt-3 flex flex-wrap gap-2 text-xs text-slate-500">
                {lead.verification_status === 'verified' && (
                  <span className="inline-flex items-center gap-1 rounded-lg bg-emerald-50 px-2 py-1 font-semibold text-emerald-700">
                    <ShieldCheck className="h-3 w-3" /> {lead.verification_source || 'Verified'}
                  </span>
                )}
                {lead.verification_status === 'unverified' && (
                  <span className="rounded-lg bg-amber-50 px-2 py-1 font-semibold text-amber-700">No internal match</span>
                )}
                {leadEmail(lead) && <a className={clsx('rounded-lg px-2 py-1 font-semibold', lead.verification_status === 'verified' ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700')} href={`mailto:${leadEmail(lead)}`}>{leadEmail(lead)}</a>}
                {leadPhone(lead) && <span className={clsx('rounded-lg px-2 py-1', lead.verification_status === 'verified' ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-50')}>{leadPhone(lead)}</span>}
                {lead.source_url && (
                  <a className="inline-flex items-center gap-1 rounded-lg bg-blue-50 px-2 py-1 font-semibold text-blue-700" href={lead.source_url} target="_blank" rel="noreferrer">
                    <ExternalLink className="h-3 w-3" /> {isTrainer ? 'Open LinkedIn Profile' : 'Open Post'}
                  </a>
                )}
              </div>

              {!isTrainer && lead.draft?.body && (
                <details className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm">
                  <summary className="cursor-pointer font-semibold text-slate-700">Client approach draft</summary>
                  <p className="mt-2 whitespace-pre-wrap text-slate-600">{lead.draft.body}</p>
                </details>
              )}

              <div className="mt-4 flex flex-wrap gap-2">
                {isTrainer && lead.source_url && <a href={lead.source_url} target="_blank" rel="noreferrer" className="btn-primary text-sm"><ExternalLink className="h-4 w-4" /> Open Profile</a>}
                {isTrainer && (
                  <LinkedInLeadVerifyButton
                    lead={lead}
                    loading={verifyingLead === lead.lead_id}
                    onVerify={verifyLead}
                  />
                )}
                {!isTrainer && <button onClick={() => sendLead(lead)} disabled={!lead.contact_email || lead.status === 'contacted'} className="btn-primary text-sm disabled:opacity-50"><Send className="h-4 w-4" /> Send Mail</button>}
                <button onClick={() => patchLead(lead, { status: 'reviewed' })} className="btn-secondary text-sm"><CheckCircle2 className="h-4 w-4" /> Reviewed</button>
                <button onClick={() => patchLead(lead, { status: 'converted' })} className="btn-secondary text-sm text-emerald-700"><Mail className="h-4 w-4" /> {isTrainer ? 'Added' : 'Converted'}</button>
                <button onClick={() => patchLead(lead, { status: 'rejected' })} className="btn-secondary text-sm text-red-600"><Trash2 className="h-4 w-4" /> Reject</button>
                <button onClick={() => removeLead(lead)} className="btn-secondary text-sm text-red-600"><Trash2 className="h-4 w-4" /> Delete</button>
              </div>
            </article>
          ))}
        </div>
      ) : (
        <div className="linkedin-glow-panel rounded-lg border border-[#d8e6f5] bg-[#edf5ff] py-16 text-center text-slate-400">
          <Globe2 className="mx-auto mb-3 h-10 w-10 opacity-40" />
          <p>No {isTrainer ? 'trainer profiles' : 'client posts'} in this domain/status view.</p>
        </div>
      ))}
    </div>
  )
}

