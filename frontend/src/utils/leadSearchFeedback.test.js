import test from 'node:test'
import assert from 'node:assert/strict'
import {
  bestMatchEmptyText,
  bestMatchParams,
  bestMatchRows,
  bestMatchSkill,
  externalUrl,
  matchScoreLabel,
  postAgeLabel,
  leadSourceLabel,
  linkedInSearchPayload,
  mergeSearchLeads,
  newSearchRef,
  searchReportGroups,
  searchResultLeads,
  sourceReportLines,
  visibleSearchLeads,
} from './leadSearchFeedback.js'

test('client and trainer searches both post into LinkedIn search with the same domains', () => {
  const client = linkedInSearchPayload('client', '')
  const trainer = linkedInSearchPayload('trainer', '')
  assert.equal(client.mode, 'client')
  assert.equal(trainer.mode, 'trainer')
  assert.deepEqual(client.domains, ['Python'])
  assert.deepEqual(trainer.domains, ['Python'])
  assert.equal(client.save, true)
  assert.equal(trainer.save, true)
  assert.equal(client.search_provider, 'auto')
  assert.equal(trainer.search_provider, 'auto')
  assert.equal(trainer.max_results, 100)
  assert.equal(client.max_results, 50)
  // Only trainer searches have a server retry queue.
  assert.equal(trainer.queue_retry_on_blocked, true)
  assert.equal(client.queue_retry_on_blocked, false)
})

test('an entered domain list is shared by both LinkedIn search modes', () => {
  assert.deepEqual(linkedInSearchPayload('client', 'SAP, Python').domains, ['SAP', 'Python'])
  assert.deepEqual(linkedInSearchPayload('trainer', 'SAP, Python').domains, ['SAP', 'Python'])
})

test('saved trainer profiles stay visible when the latest search matches nothing', () => {
  const leads = [
    { lead_id: 'TPL-1', domain: 'AWS', source_url: 'https://www.linkedin.com/in/a' },
    { lead_id: 'TPL-2', domain: 'Python', source_url: 'https://www.linkedin.com/in/b' },
  ]
  const visible = searchResultLeads(leads, {
    selectedDomain: 'soft skills',
    showSearchMatches: true,
    results: [{ source_url: 'https://www.linkedin.com/in/missing' }],
  })
  assert.deepEqual(visible.map(lead => lead.lead_id), ['TPL-1', 'TPL-2'])
  assert.deepEqual(
    searchResultLeads(leads, { selectedDomain: 'AWS' }).map(lead => lead.lead_id),
    ['TPL-1'],
  )
})

test('fresh search matches stay in the LinkedIn search list with saved leads', () => {
  const saved = [{ lead_id: 'CL-1', source_url: 'https://www.linkedin.com/posts/old' }]
  const results = [{ lead_id: 'CL-2', source_url: 'https://www.linkedin.com/posts/new', domain: 'Python' }]
  const merged = mergeSearchLeads(saved, results)
  assert.deepEqual(merged.map(lead => lead.lead_id), ['CL-2', 'CL-1'])
  assert.equal(mergeSearchLeads(saved, [{ lead_id: 'CL-1', source_url: 'https://www.linkedin.com/posts/old' }]).length, 1)
})

test('an empty search keeps saved profiles on screen', () => {
  const saved = [{ lead_id: 'TPL-1', source_url: 'https://www.linkedin.com/in/ada' }]
  assert.deepEqual(visibleSearchLeads(saved, [], true).map(lead => lead.lead_id), ['TPL-1'])
})

test('a finished search displays the fetched profiles even when they were already saved', () => {
  const saved = []
  const results = [
    { lead_id: 'TPL-1', trainer_name: 'Asha Rao', source_url: 'https://www.linkedin.com/in/asha' },
    { name: 'Ravi Kumar', linkedin_url: 'https://www.linkedin.com/in/ravi' },
  ]
  const shown = visibleSearchLeads(saved, results, true)
  assert.deepEqual(shown.map(lead => lead.lead_id || lead.linkedin_url), ['TPL-1', 'https://www.linkedin.com/in/ravi'])
  assert.deepEqual(visibleSearchLeads([{ lead_id: 'saved' }], results, false).map(lead => lead.lead_id), ['saved'])
})

test('source report lines say which sources worked and why others did not', () => {
  const lines = sourceReportLines({ sources: [
    { source: 'linkedin_account', label: 'LinkedIn account', status: 'paused', qualified: 0, reason: 'Paused until 10:00 UTC.' },
    { source: 'bing', label: 'Bing', status: 'ok', qualified: 18, reason: '' },
    { source: 'brave', label: 'Brave Search', status: 'blocked', qualified: 0, reason: 'Captcha page.' },
  ] })
  assert.deepEqual(lines.map(line => line.text), [
    'LinkedIn account: paused (Paused until 10:00 UTC.)',
    'Bing: worked, 18 matching profiles',
    'Brave Search: blocked (Captcha page.)',
  ])
  assert.deepEqual(lines.map(line => line.ok), [false, true, false])
  assert.deepEqual(sourceReportLines({}), [])
})

test('lead source label names the web engines that found a profile', () => {
  assert.equal(leadSourceLabel({ discovery_provider: 'trainer_finder', found_by: ['bing', 'mojeek'] }), 'Web search (bing, mojeek)')
  assert.equal(leadSourceLabel({ discovery_provider: 'public_fallback' }), 'Public indexed search fallback')
  assert.equal(leadSourceLabel({ discovery_provider: 'linkedin_account', source: 'linkedin' }), 'LinkedIn account')
  assert.equal(leadSourceLabel({ source: 'naukri' }), 'naukri')
})

test('a search-public report lists each domain and each source, including skipped domains', () => {
  const report = {
    sources: [{ source: 'duckduckgo', label: 'DuckDuckGo', status: 'ok', qualified: 2, note: 'Failed on 1 of 2 searches: refused' }],
    domain_outcomes: [
      { domain: 'Python', target: 10, matched: 2, target_met: false, status: 'partial',
        sources: [{ source: 'duckduckgo', label: 'DuckDuckGo', status: 'ok', qualified: 2 }] },
      { domain: 'AWS', target: 0, matched: 0, status: 'not_run', limit_reason: 'Not searched: the search service stopped answering.', sources: [] },
    ],
  }
  assert.deepEqual(searchReportGroups(report), [
    { key: '0-Python', heading: 'Python: 2 found (target: 10). Partial results; the target is not guaranteed.',
      lines: [{ key: 'duckduckgo', ok: true, text: 'DuckDuckGo: worked, 2 matching profiles' }] },
    { key: '1-AWS', heading: 'AWS: Not searched: the search service stopped answering.', lines: [] },
  ])
  assert.deepEqual(searchReportGroups({ sources: report.sources }), [{
    key: 'sources', heading: '',
    lines: [{ key: 'duckduckgo', ok: true, text: 'DuckDuckGo: worked, 2 matching profiles Failed on 1 of 2 searches: refused' }],
  }])
  assert.deepEqual(searchReportGroups({}), [])
})

test('a LinkedIn domain skipped at the time limit shows why it was not searched', () => {
  // Same shape as _not_searched_outcome() in intelligence-service linkedin_leads.py.
  const message = 'Java was not searched because the search time limit was reached. Search this domain again on its own.'
  const report = { domain_outcomes: [{ domain: 'Java', target: 60, matched: 0, target_met: false, status: 'not_run',
    limit_reason: message, reason: message, primary_error: message, warnings: [{ source: 'time_limit', error: message }] }] }
  assert.deepEqual(searchReportGroups(report), [{ key: '0-Java', heading: `Java: ${message}`, lines: [] }])
})

test('each search gets its own reference for its saved report', () => {
  const first = newSearchRef()
  assert.match(first, /^[\w-]{8,64}$/)
  assert.notEqual(first, newSearchRef())
})

test('best matches ask the find API with the current mode, the skill and an optional location', () => {
  assert.deepEqual(bestMatchParams('trainer', ' Python ', ''), { mode: 'trainer', q: 'Python', limit: 50 })
  assert.deepEqual(bestMatchParams('client', 'SAP', ' Pune '), { mode: 'client', q: 'SAP', limit: 50, location: 'Pune' })
  // An empty skill would get a 400, so no request is made.
  assert.equal(bestMatchParams('client', '   ', 'Pune'), null)
  assert.equal(bestMatchSkill(' SAP , Python'), 'SAP')
  assert.equal(bestMatchSkill(''), '')
})

test('a match score shows as a short badge', () => {
  assert.deepEqual(matchScoreLabel(85), { score: 85, level: 'strong', label: 'Strong match' })
  assert.equal(matchScoreLabel(80).label, 'Strong match')
  assert.equal(matchScoreLabel(79.6).label, 'Strong match')
  assert.equal(matchScoreLabel(60).label, 'Good match')
  assert.equal(matchScoreLabel(40).label, 'Possible match')
  assert.equal(matchScoreLabel(39).label, 'Weak match')
  assert.deepEqual(matchScoreLabel(140), { score: 100, level: 'strong', label: 'Strong match' })
  assert.deepEqual(matchScoreLabel(undefined), { score: 0, level: 'weak', label: 'Weak match' })
})

test('best match rows are ranked by score with clean reasons and sources', () => {
  const rows = bestMatchRows({ results: [
    { lead_id: 'CL-1', score: 40, match_reasons: ['Skill in post', '', 'Skill in post'], sources: null },
    { lead_id: 'CL-2', score: '92', match_reasons: ['Skill in headline'], sources: ['bing', 'bing', 'linkedin'] },
    { name: 'no id or link', score: 99 },
    { source_url: 'https://www.linkedin.com/posts/x', score: 40 },
  ] })
  assert.deepEqual(rows.map(row => row.lead_id || row.source_url), ['CL-2', 'CL-1', 'https://www.linkedin.com/posts/x'])
  assert.equal(rows[0].score, 92)
  assert.deepEqual(rows[0].sources, ['bing', 'linkedin'])
  assert.deepEqual(rows[1].match_reasons, ['Skill in post'])
  assert.deepEqual(rows[1].sources, [])
  assert.equal('_order' in rows[0], false)
  assert.deepEqual(bestMatchRows({}), [])
  assert.deepEqual(bestMatchRows(null), [])
})

test('a client post older than 60 days is marked as possibly closed', () => {
  const now = Date.parse('2025-06-30T00:00:00Z')
  const formatAge = () => 'some time ago'
  assert.deepEqual(postAgeLabel('2025-06-20T00:00:00Z', formatAge, now), { isOld: false, text: 'Posted some time ago', warning: '' })
  assert.equal(postAgeLabel('2025-05-01T00:00:00Z', formatAge, now).isOld, false)
  assert.deepEqual(postAgeLabel('2025-04-01T00:00:00Z', formatAge, now), { isOld: true, text: 'Posted some time ago', warning: 'old post, may be closed' })
  assert.equal(postAgeLabel('', formatAge, now), null)
  assert.equal(postAgeLabel('not a date', formatAge, now), null)
})

test('the best matches empty state names the mode, the skill and the search to run', () => {
  assert.equal(bestMatchEmptyText('trainer', 'Python'), 'No saved trainer profiles match Python. Run Find Profiles to fetch new ones.')
  assert.equal(bestMatchEmptyText('client', ' SAP '), 'No saved client posts match SAP. Run Find Client Posts to fetch new ones.')
})

test('only http links are opened from best match rows', () => {
  assert.equal(externalUrl('https://www.linkedin.com/in/ada'), 'https://www.linkedin.com/in/ada')
  assert.equal(externalUrl('javascript:alert(1)'), '')
  assert.equal(externalUrl(null), '')
})
