function warningText(value) {
  if (!value) return ''
  if (typeof value === 'string') return value.trim()
  return String(value.error || value.message || '').trim()
}

export function leadSearchWarnings(data) {
  const messages = []
  const push = (value) => {
    const text = warningText(value)
    if (text && !messages.includes(text)) messages.push(text)
  }
  if (!data) return messages
  push(data.search_error)
  for (const item of data.search_errors || []) push(item)
  for (const outcome of data.domain_outcomes || []) {
    push(outcome?.primary_error)
    for (const warning of outcome?.warnings || []) push(warning)
  }
  return messages
}

export const AUTOMATIC_LINKEDIN_DOMAINS = ['Python']

export function linkedInSearchDomains(domainText) {
  const entered = String(domainText || '')
    .split(',')
    .map(item => item.trim())
    .filter(Boolean)
    .slice(0, 4)
  return entered.length ? entered : AUTOMATIC_LINKEDIN_DOMAINS
}

export function linkedInSearchPayload(mode, domainText) {
  const trainerSearch = mode === 'trainer'
  return {
    search_provider: 'auto',
    source: 'linkedin',
    mode: trainerSearch ? 'trainer' : 'client',
    allow_public_fallback_on_auth: true,
    domains: linkedInSearchDomains(domainText),
    max_results: trainerSearch ? 100 : 50,
    save: true,
    max_queries: trainerSearch ? 8 : 2,
    max_domains: 4,
    concurrency: 3,
    deep_search: false,
    // Trainer domains that LinkedIn blocked, or the time limit skipped, are retried by the
    // server later (after any account cooldown, at most 5 times).
    queue_retry_on_blocked: trainerSearch,
  }
}

// Best matches: ranked saved leads from GET /linkedin-leads/find.
export const BEST_MATCH_LIMIT = 50
export const OLD_POST_DAYS = 60
const DAY_MS = 24 * 60 * 60 * 1000

// The skill box starts with the first domain typed in the live-search domain box.
export function bestMatchSkill(domainText) {
  return String(domainText || '').split(',').map(item => item.trim()).find(Boolean) || ''
}

// Query params for /linkedin-leads/find, or null when there is no skill (the API answers 400).
export function bestMatchParams(mode, skill, location) {
  const q = String(skill || '').trim()
  if (!q) return null
  const params = { mode: mode === 'trainer' ? 'trainer' : 'client', q, limit: BEST_MATCH_LIMIT }
  const place = String(location || '').trim()
  if (place) params.location = place
  return params
}

function textList(value) {
  if (!Array.isArray(value)) return []
  const items = []
  for (const item of value) {
    const text = String(item ?? '').trim()
    if (text && !items.includes(text)) items.push(text)
  }
  return items
}

export function matchScore(value) {
  const score = Number(value)
  if (!Number.isFinite(score)) return 0
  return Math.round(Math.min(100, Math.max(0, score)))
}

// Score 0-100 as a short badge, e.g. 85 -> "Strong match".
export function matchScoreLabel(value) {
  const score = matchScore(value)
  if (score >= 80) return { score, level: 'strong', label: 'Strong match' }
  if (score >= 60) return { score, level: 'good', label: 'Good match' }
  if (score >= 40) return { score, level: 'fair', label: 'Possible match' }
  return { score, level: 'weak', label: 'Weak match' }
}

// Rows from the find response, highest score first. Ties keep the server's order.
export function bestMatchRows(data) {
  const rows = Array.isArray(data?.results) ? data.results : []
  return rows
    .filter(row => row && (row.lead_id || row.source_url))
    .map((row, index) => ({
      ...row,
      score: matchScore(row.score),
      match_reasons: textList(row.match_reasons),
      sources: textList(row.sources),
      _order: index,
    }))
    .sort((a, b) => b.score - a.score || a._order - b._order)
    .map(({ _order, ...row }) => row)
}

// How old a client post is. formatAge is the page's relative-time formatter ("12 days ago").
export function postAgeLabel(createdAt, formatAge, now = Date.now()) {
  if (!createdAt) return null
  const time = new Date(createdAt).getTime()
  if (!Number.isFinite(time)) return null
  const age = Math.max(0, now - time)
  const isOld = age > OLD_POST_DAYS * DAY_MS
  return {
    isOld,
    text: `Posted ${formatAge(createdAt)}`,
    warning: isOld ? 'old post, may be closed' : '',
  }
}

export function bestMatchEmptyText(mode, query) {
  const trainer = mode === 'trainer'
  return `No saved ${trainer ? 'trainer profiles' : 'client posts'} match ${String(query || '').trim()}. Run ${trainer ? 'Find Profiles' : 'Find Client Posts'} to fetch new ones.`
}

// Only http(s) links are opened from result rows.
export function externalUrl(value) {
  const url = String(value || '').trim()
  return /^https?:\/\//i.test(url) ? url : ''
}

export function mergeSearchLeads(saved, results) {
  const merged = []
  const seen = new Set()
  for (const lead of [...(results || []), ...(saved || [])]) {
    const key = lead?.lead_id || lead?.source_url || lead?.linkedin_url
    if (!key || seen.has(key)) continue
    seen.add(key)
    merged.push(lead)
  }
  return merged
}

export function visibleSearchLeads(saved, results, showSearchMatches) {
  const fetched = (results || []).filter(lead => lead?.source_url || lead?.linkedin_url || lead?.lead_id)
  if (showSearchMatches && fetched.length) return mergeSearchLeads([], fetched)
  return saved || []
}

export function outcomeLine(outcome = {}) {
  const matched = Number(outcome.matched) || 0
  const target = Number(outcome.target)
  if (!(target > 0)) {
    const noun = matched === 1 ? 'post' : 'posts'
    return `${outcome.domain}: ${matched} ${noun} matched.`
  }
  const gap = outcome.target_met
    ? ''
    : matched > 0
      ? ' Partial results; the target is not guaranteed.'
      : ' Target not reached.'
  return `${outcome.domain}: ${matched} found (target: ${target}).${gap}`
}

const SOURCE_STATUS_TEXT = {
  ok: 'worked',
  filtered: 'results did not match',
  no_results: 'no profiles',
  blocked: 'blocked',
  paused: 'paused',
  error: 'not answering',
  not_configured: 'not configured',
  not_needed: 'not needed',
  not_run: 'not run',
}

// One line per search source, e.g. "Bing: worked, 18 matching profiles".
export function sourceReportLines(outcome = {}) {
  const sources = Array.isArray(outcome?.sources) ? outcome.sources : []
  return sources.filter(Boolean).map(source => {
    const status = SOURCE_STATUS_TEXT[source?.status] || source?.status || 'unknown'
    const count = Number(source?.qualified) || 0
    const found = count ? `, ${count} matching profile${count === 1 ? '' : 's'}` : ''
    const reason = source?.status !== 'ok' && source?.reason ? ` (${source.reason})` : ''
    // A source that worked overall but failed for some domains says so.
    const note = source?.note ? ` ${source.note}` : ''
    return {
      key: source?.source || source?.label,
      ok: source?.status === 'ok',
      text: `${source?.label || source?.source}: ${status}${found}${reason}${note}`,
    }
  })
}

export function searchOutcomeLine(outcome = {}) {
  if (outcome.status === 'not_run' || outcome.status === 'not_needed') {
    return `${outcome.domain}: ${outcome.limit_reason || 'not searched.'}`
  }
  return outcomeLine(outcome)
}

// What a search response shows: one group per searched domain, or the sources when no domain is listed.
export function searchReportGroups(data = {}) {
  const outcomes = (Array.isArray(data?.domain_outcomes) ? data.domain_outcomes : []).filter(Boolean)
  if (outcomes.length) {
    return outcomes.map((outcome, index) => ({
      key: `${index}-${outcome.domain}`,
      heading: searchOutcomeLine(outcome),
      lines: sourceReportLines(outcome),
    }))
  }
  const lines = sourceReportLines({ sources: data?.sources })
  return lines.length ? [{ key: 'sources', heading: '', lines }] : []
}

// An ID sent with a search. The server saves it with the run report, so the page can load that
// report when its own request timed out. It only links the two; it is not a secret.
export function newSearchRef() {
  const cryptoApi = globalThis.crypto
  if (cryptoApi?.randomUUID) return cryptoApi.randomUUID()
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`
}

export function leadSourceLabel(lead = {}) {
  if (lead.discovery_provider === 'public_fallback') return 'Public indexed search fallback'
  if (lead.discovery_provider === 'trainer_finder') {
    const engines = Array.isArray(lead.found_by) ? lead.found_by.join(', ') : ''
    return engines ? `Web search (${engines})` : 'Web search'
  }
  if (lead.discovery_provider === 'linkedin_account') return 'LinkedIn account'
  return lead.source || 'Public Search'
}

export function collectionOutcomeLines(outcomes) {
  const rows = Array.isArray(outcomes) ? outcomes : []
  const targeted = rows.filter(item => Number(item?.target) > 0)
  const counted = rows.filter(item => !(Number(item?.target) > 0))
  if (counted.length > 6) {
    const hits = counted.filter(item => Number(item.matched) > 0)
    const misses = counted.length - hits.length
    return [
      ...targeted.map(outcomeLine),
      ...hits.map(outcomeLine),
      misses ? `${misses} domain${misses === 1 ? '' : 's'} had no matching posts.` : '',
    ].filter(Boolean)
  }
  return rows.map(outcomeLine)
}

export function matchingSavedLeads(leads, results) {
  const urls = new Set()
  for (const item of results || []) {
    for (const key of ['source_url', 'url', 'linkedin_url']) {
      if (item?.[key]) urls.add(item[key])
    }
  }
  if (!urls.size) return []
  return (leads || []).filter(lead => urls.has(lead?.source_url) || urls.has(lead?.linkedin_url))
}

export function searchResultLeads(leads, options = {}) {
  const rows = Array.isArray(leads) ? leads : []
  const selected = String(options.selectedDomain || 'all').trim().toLowerCase()
  const domainOf = options.domainOf || (lead => lead?.domain || '')
  const textOf = options.textOf || (() => '')
  const domainFiltered = selected === 'all'
    ? rows
    : rows.filter(lead => {
      const domain = String(domainOf(lead) || '').trim().toLowerCase()
      const text = String(textOf(lead) || '').toLowerCase()
      return domain === selected || (selected && text.includes(selected))
    })
  // A domain or search-match filter that lines up with nothing must not hide
  // profiles already saved. The search report explains the latest fetch.
  const pool = domainFiltered.length ? domainFiltered : rows
  const results = options.results || []
  if (options.showSearchMatches && results.length) {
    const matched = matchingSavedLeads(pool, results)
    if (matched.length) return matched
  }
  return pool
}
