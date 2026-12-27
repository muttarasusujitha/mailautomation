import { useEffect, useState } from 'react'
import { BookOpen, UploadCloud, Users, FileText, RefreshCw, ClipboardList, Cloud, ShieldCheck } from 'lucide-react'
import toast from 'react-hot-toast'
import api from '../utils/api'

const fail = error => error?.response?.data?.detail || error?.message || 'Action failed. Please retry.'
const CATEGORIES = [
  ['course_material', 'Course material'], ['student_record', 'Student record'],
  ['assessment_report', 'Assessment report'], ['trainer_report', 'Trainer report'], ['other', 'Other'],
]

function LearnerCloudAccess({ courseId, learner, onSaved }) {
  const [awsEnabled, setAwsEnabled] = useState(false)
  const [azureEnabled, setAzureEnabled] = useState(false)
  const [aws, setAws] = useState({ role_arn: '', account_id: '', region: 'ap-southeast-2', external_id: '' })
  const [tenantId, setTenantId] = useState('')
  const [subscriptionId, setSubscriptionId] = useState('')
  const [saving, setSaving] = useState(false)
  const save = async event => {
    event.preventDefault()
    const payload = {}
    if (awsEnabled) payload.aws = aws
    if (azureEnabled) payload.azure = { tenant_id: tenantId, subscription_id: subscriptionId }
    if (!Object.keys(payload).length) return toast.error('Select AWS or Azure and enter its read-only scope.')
    setSaving(true)
    try {
      await api.put(`/trainers/learning-team/courses/${encodeURIComponent(courseId)}/learners/${encodeURIComponent(learner.learner_id)}/cloud-access`, payload)
      toast.success(`Read-only cloud scope saved for ${learner.name}.`)
      setAwsEnabled(false); setAzureEnabled(false)
      setAws({ role_arn: '', account_id: '', region: 'ap-southeast-2', external_id: '' }); setTenantId(''); setSubscriptionId('')
      await onSaved()
    } catch (error) { toast.error(fail(error)) } finally { setSaving(false) }
  }
  const status = learner.cloud_access_status || {}
  return <details className="mt-3 w-full rounded-xl border border-slate-200 bg-slate-50 p-3">
    <summary className="flex cursor-pointer list-none items-center gap-2 text-xs font-bold text-slate-700"><Cloud size={15} className="text-blue-700" /> Cloud verification scope <span className="ml-auto text-[11px] font-semibold text-slate-500">AWS {status.aws ? 'linked' : 'not linked'} · Azure {status.azure ? 'linked' : 'not linked'}</span></summary>
    <form onSubmit={save} className="mt-3 space-y-3 border-t border-slate-200 pt-3">
      <p className="text-xs text-slate-600">Bind this learner to an approved read-only cloud scope. Student files cannot supply or change these mappings. Values are stored server-side and are not returned to the browser.</p>
      <label className="flex items-center gap-2 text-xs font-bold text-slate-700"><input type="checkbox" checked={awsEnabled} onChange={event => setAwsEnabled(event.target.checked)} /> Configure AWS cross-account read-only role</label>
      {awsEnabled && <div className="grid gap-2 sm:grid-cols-2"><input required aria-label="AWS role ARN" placeholder="arn:aws:iam::123456789012:role/TrainerSyncReadOnly" value={aws.role_arn} onChange={event => setAws({ ...aws, role_arn: event.target.value })} className="rounded-lg border border-slate-300 bg-white p-2 text-xs sm:col-span-2" /><input required aria-label="AWS account ID" inputMode="numeric" placeholder="12-digit AWS account ID" value={aws.account_id} onChange={event => setAws({ ...aws, account_id: event.target.value })} className="rounded-lg border border-slate-300 bg-white p-2 text-xs" /><input required aria-label="AWS region" placeholder="ap-southeast-2" value={aws.region} onChange={event => setAws({ ...aws, region: event.target.value })} className="rounded-lg border border-slate-300 bg-white p-2 text-xs" /><input required aria-label="AWS external ID" placeholder="External ID configured in role trust policy" value={aws.external_id} onChange={event => setAws({ ...aws, external_id: event.target.value })} className="rounded-lg border border-slate-300 bg-white p-2 text-xs sm:col-span-2" /></div>}
      <label className="flex items-center gap-2 text-xs font-bold text-slate-700"><input type="checkbox" checked={azureEnabled} onChange={event => setAzureEnabled(event.target.checked)} /> Configure Azure subscription</label>
      {azureEnabled && <div className="grid gap-2 sm:grid-cols-2"><input required aria-label="Azure tenant ID" placeholder="Azure tenant UUID" value={tenantId} onChange={event => setTenantId(event.target.value)} className="rounded-lg border border-slate-300 bg-white p-2 text-xs" /><input required aria-label="Azure subscription ID" placeholder="Azure subscription UUID" value={subscriptionId} onChange={event => setSubscriptionId(event.target.value)} className="rounded-lg border border-slate-300 bg-white p-2 text-xs" /></div>}
      {(awsEnabled || azureEnabled) && <p className="flex items-start gap-2 text-[11px] text-slate-500"><ShieldCheck size={14} className="shrink-0 text-emerald-700" />Use read-only IAM/Azure Reader permissions. AWS trust must allow only the TrainerSync verifier role and the configured ExternalId. Azure checks are constrained to this learner’s generated resource group.</p>}
      <button disabled={saving || (!awsEnabled && !azureEnabled)} className="rounded-lg bg-blue-700 px-3 py-2 text-xs font-bold text-white disabled:opacity-50">{saving ? 'Saving scope…' : 'Save approved scope'}</button>
    </form>
  </details>
}

export default function LmsTeamPortal() {
  const [courses, setCourses] = useState([])
  const [courseId, setCourseId] = useState('')
  const [detail, setDetail] = useState(null)
  const [learner, setLearner] = useState({ name: '', email: '' })
  const [assessmentId, setAssessmentId] = useState('')
  const [existingSubmissionId, setExistingSubmissionId] = useState('')
  const [reportAssessmentId, setReportAssessmentId] = useState('')
  const [reportFile, setReportFile] = useState(null)
  const [learnerId, setLearnerId] = useState('')
  const [assessmentFile, setAssessmentFile] = useState(null)
  const [attemptMeta, setAttemptMeta] = useState({ started_at: '', completed_at: '', time_taken_seconds: '', images_captured: '', source_state: '', application_url: '' })
  const [document, setDocument] = useState({ category: 'course_material', title: '', learner_id: '', assessment_id: '', file: null })
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)

  const loadCourses = async () => {
    setLoading(true)
    try {
      const { data } = await api.get('/trainers/learning-team/courses')
      setCourses(data.items || [])
      if (!courseId && data.items?.length) setCourseId(data.items[0].course_id)
    } catch (error) { toast.error(fail(error)) }
    finally { setLoading(false) }
  }
  const loadCourse = async id => {
    if (!id) { setDetail(null); return }
    try { const { data } = await api.get(`/trainers/learning-team/courses/${encodeURIComponent(id)}`); setDetail(data) }
    catch (error) { toast.error(fail(error)) }
  }
  useEffect(() => { loadCourses() }, [])
  useEffect(() => { loadCourse(courseId) }, [courseId])
  useEffect(() => {
    const queued = (detail?.submissions || []).some(item => item.grading_status === 'queued')
    if (!courseId || !queued) return undefined
    const timer = window.setInterval(() => loadCourse(courseId), 2500)
    return () => window.clearInterval(timer)
  }, [courseId, detail?.submissions])
  const selectedAssessment = detail?.assessments?.find(item => item.assessment_id === assessmentId)
  const selectedCapstone = selectedAssessment?.profile_id === 'project-capstone-v1'
  const selectedLearner = detail?.learners?.find(item => item.learner_id === learnerId)
  const selectedCodingQuestions = selectedAssessment?.questions?.filter(item => item.kind === 'coding') || []
  const selectedCodingAssessment = selectedCodingQuestions.length > 0
  const requiresCodingZip = selectedCodingQuestions.length > 1
  const requiresDevopsZip = selectedCodingQuestions.some(item => item.coding_spec?.project_type === 'devops_project')

  const addLearner = async event => {
    event.preventDefault(); setBusy(true)
    try {
      await api.post(`/trainers/learning-team/courses/${courseId}/learners`, learner)
      setLearner({ name: '', email: '' }); toast.success('Student record added to this course.'); await loadCourse(courseId); await loadCourses()
    } catch (error) { toast.error(fail(error)) } finally { setBusy(false) }
  }
  const uploadAssessment = async event => {
    event.preventDefault()
    if (!assessmentFile || !learnerId || !assessmentId) return toast.error('Select the student, assessment and file.')
    if ((requiresCodingZip || requiresDevopsZip) && !assessmentFile.name.toLowerCase().endsWith('.zip')) return toast.error(requiresDevopsZip ? 'DevOps project work must be uploaded as a ZIP containing project files and evidence.' : 'This assessment has multiple coding questions. Upload one ZIP containing every unique required entry-point file.')
    setBusy(true)
    try {
      const body = new FormData(); body.append('learner_id', learnerId); body.append('submission_id', existingSubmissionId); body.append('file', assessmentFile)
      Object.entries(attemptMeta).forEach(([key, value]) => body.append(key, value))
      const { data } = await api.post(`/trainers/learning-team/courses/${courseId}/assessments/${assessmentId}/submissions`, body, { timeout: 600000 })
      const submission = data.submission
      const message = submission.grading_status === 'graded'
        ? submission.grading_method === 'sandbox'
          ? `Code/artifact checks completed: ${submission.score}/${submission.max_score}.${submission.ai_grading_status === 'suggested' ? ' Ollama project review is attached.' : submission.ai_grading_note ? ` ${submission.ai_grading_note}` : ''}`
          : submission.grading_method === 'ai_code_document'
            ? `Ollama reviewed code in the document: ${submission.score}/${submission.max_score}. It was not executed.`
            : `Assessment document evaluated by Ollama: ${submission.score}/${submission.max_score}.`
        : submission.grading_status === 'grading_error'
          ? `${submission.ai_grading_note || 'Automatic grading could not produce a score.'} The uploaded attempt was saved without a grade.`
          : submission.grading_status === 'queued' ? 'Saved safely. This submission is queued for isolated evaluation; you can continue uploading the class.' : submission.validation_report ? 'Artifact checks are recorded. Live deployment and scenario checks remain pending; no final project score was issued.' : 'The uploaded attempt was saved and is awaiting grading.'
      if (submission.grading_status === 'grading_error') toast.error(message)
      else toast.success(message)
      setAssessmentFile(null); setExistingSubmissionId(''); setAttemptMeta({ started_at: '', completed_at: '', time_taken_seconds: '', images_captured: '', source_state: '', application_url: '' }); event.target.reset(); await loadCourse(courseId); await loadCourses()
    } catch (error) { toast.error(fail(error)) } finally { setBusy(false) }
  }
  const importReport = async event => {
    event.preventDefault()
    if (!reportFile || !reportAssessmentId) return toast.error('Select an assessment and CSV/XLSX report.')
    setBusy(true)
    try {
      const body = new FormData(); body.append('file', reportFile)
      const { data } = await api.post(`/trainers/learning-team/courses/${courseId}/assessments/${reportAssessmentId}/report-import`, body, { timeout: 195000 })
      toast.success(`Report imported: ${data.imported} attempt(s), ${data.status_rows} status row(s), ${data.duplicates_skipped} duplicate(s) skipped. Rows with answer text were sent to Ollama; CSV/XLSX gradebook marks alone are preserved as imported evidence.`)
      setReportFile(null); event.target.reset(); await loadCourse(courseId); await loadCourses()
    } catch (error) { toast.error(fail(error)) } finally { setBusy(false) }
  }
  const retryCodingGrade = async submissionId => {
    setBusy(true)
    try {
      const { data } = await api.post(`/trainers/learning-team/submissions/${encodeURIComponent(submissionId)}/retry-coding-grade`)
      toast.success(data.submission.grading_status === 'graded' ? `Auto-grade completed: ${data.submission.score}/${data.submission.max_score}.` : 'Runner is still unavailable; no score was assigned.')
      await loadCourse(courseId)
    } catch (error) { toast.error(fail(error)) } finally { setBusy(false) }
  }
  const uploadDocument = async event => {
    event.preventDefault()
    if (!document.file) return toast.error('Choose a document to upload.')
    setBusy(true)
    try {
      const body = new FormData()
      body.append('category', document.category); body.append('title', document.title)
      body.append('learner_id', document.learner_id); body.append('assessment_id', document.assessment_id)
      body.append('file', document.file)
      await api.post(`/trainers/learning-team/courses/${courseId}/documents`, body, { timeout: 120000 })
      toast.success('Course record uploaded to the trainer workspace.')
      setDocument({ category: 'course_material', title: '', learner_id: '', assessment_id: '', file: null }); event.target.reset(); await loadCourse(courseId)
    } catch (error) { toast.error(fail(error)) } finally { setBusy(false) }
  }
  const downloadDocument = async item => {
    try {
      const { data } = await api.get(`/trainers/learning-team/documents/${encodeURIComponent(item.document_id)}/file`, { responseType: 'blob' })
      const url = URL.createObjectURL(data); const link = document.createElement('a')
      link.href = url; link.download = item.filename; link.click(); URL.revokeObjectURL(url)
    } catch (error) { toast.error(fail(error)) }
  }

  return <main className="min-h-screen bg-[#F5F9FF] text-slate-900"><div className="mx-auto max-w-7xl px-4 py-8 sm:px-8"><div className="flex flex-wrap items-end justify-between gap-4"><div><p className="text-xs font-bold uppercase tracking-[.18em] text-blue-700">Operations · LMS Team</p><h1 className="mt-2 text-3xl font-bold sm:text-4xl">Course records and uploads</h1><p className="mt-2 max-w-3xl text-slate-600">Load student rosters, submitted assessment files, reports and course documents. Completed searchable PDF, DOCX and text answers are scored by Ollama. Coding source files and ZIP projects are executed only in the isolated assessment sandbox.</p></div><button onClick={() => { loadCourses(); loadCourse(courseId) }} className="inline-flex items-center gap-2 rounded-xl border border-blue-200 bg-white px-4 py-2.5 text-sm font-bold text-blue-800"><RefreshCw size={15} /> Refresh</button></div>
    <section className="mt-6 rounded-2xl border border-blue-100 bg-white p-5 shadow-sm"><label className="block text-sm font-bold">Course / training batch<select value={courseId} onChange={event => { setCourseId(event.target.value); setLearnerId(''); setAssessmentId(''); setAssessmentFile(null); setDocument({ category: 'course_material', title: '', learner_id: '', assessment_id: '', file: null }) }} className="mt-2 w-full rounded-xl border border-slate-300 p-3 font-normal">{courses.map(item => <option key={item.course_id} value={item.course_id}>{item.title} · {item.trainer?.profile_name || item.trainer?.email || 'Trainer'}</option>)}</select></label>{loading && <p className="mt-2 text-sm text-slate-500">Loading courses…</p>}{!loading && !courses.length && <p className="mt-3 text-sm text-slate-500">No trainer courses exist yet. A trainer must create the course and its assessment before the LMS team can import student submissions.</p>}</section>
    {detail && <><div className="mt-5 grid gap-3 sm:grid-cols-3"><div className="rounded-2xl border border-blue-100 bg-white p-4"><p className="text-xs font-semibold uppercase text-slate-500">Course</p><p className="mt-1 font-bold">{detail.course.title}</p></div><div className="rounded-2xl border border-blue-100 bg-white p-4"><p className="text-xs font-semibold uppercase text-slate-500">Students</p><p className="mt-1 font-bold">{detail.learners.length}</p></div><div className="rounded-2xl border border-blue-100 bg-white p-4"><p className="text-xs font-semibold uppercase text-slate-500">Published assessments</p><p className="mt-1 font-bold">{detail.assessments.filter(item => item.status === 'published').length}</p></div></div>
    <section className="mt-5 rounded-2xl border border-blue-100 bg-white p-5 shadow-sm"><h2 className="text-lg font-bold">Student cloud scopes</h2><p className="mt-1 text-sm text-slate-500">Assign AWS roles or Azure subscriptions separately to each learner. Live infrastructure checks use this mapping when the LMS team uploads the learner's submission.</p>{detail.learners.length ? <div className="mt-3 divide-y divide-slate-100">{detail.learners.map(item => <div key={item.learner_id} className="py-3"><div className="flex flex-wrap items-center gap-2"><p className="font-semibold">{item.name}</p><span className="text-xs text-slate-500">{item.email}</span><span className="ml-auto text-xs text-slate-500">{item.capstone_namespace}</span></div><LearnerCloudAccess courseId={courseId} learner={item} onSaved={() => loadCourse(courseId)} /></div>)}</div> : <p className="mt-3 text-sm text-slate-500">Add students to this course before configuring their cloud scopes.</p>}</section>
    <div className="mt-5 grid items-start gap-5 xl:grid-cols-2"><form onSubmit={addLearner} className="rounded-2xl border border-blue-100 bg-white p-5 shadow-sm"><h2 className="flex items-center gap-2 text-lg font-bold"><Users size={18} className="text-blue-700" /> Add student record</h2><p className="mt-1 text-sm text-slate-500">Add or update the learner identity used to file assessment attempts.</p><input required placeholder="Student full name" value={learner.name} onChange={event => setLearner({ ...learner, name: event.target.value })} className="mt-4 w-full rounded-xl border border-slate-300 p-3" /><input required type="email" placeholder="Student email" value={learner.email} onChange={event => setLearner({ ...learner, email: event.target.value })} className="mt-2 w-full rounded-xl border border-slate-300 p-3" /><button disabled={busy} className="mt-3 rounded-xl bg-blue-700 px-4 py-3 font-bold text-white disabled:opacity-50">{busy ? 'Saving…' : 'Save student record'}</button></form>
      <form onSubmit={uploadAssessment} className="rounded-2xl border border-blue-100 bg-white p-5 shadow-sm"><h2 className="flex items-center gap-2 text-lg font-bold"><UploadCloud size={18} className="text-blue-700" /> Upload completed assessment</h2><p className="mt-1 text-sm text-slate-500">Select one learner and one published assessment, then upload that learner’s completed file. Every learner has a separate attempt, queued job, application URL and result; uploads are never combined into a shared score. Searchable PDFs, DOCX and text answers are evaluated by Ollama. Code in PDF/DOCX is reviewed as text and is not executed; upload source files or a ZIP to run sandbox checks. Scanned PDFs without selectable text cannot be graded.</p><select required value={learnerId} onChange={event => setLearnerId(event.target.value)} className="mt-4 w-full rounded-xl border border-slate-300 p-3"><option value="">Select student</option>{detail.learners.map(item => <option key={item.learner_id} value={item.learner_id}>{item.name} · {item.email}</option>)}</select><select required value={assessmentId} onChange={event => setAssessmentId(event.target.value)} className="mt-2 w-full rounded-xl border border-slate-300 p-3"><option value="">Select published assessment</option>{detail.assessments.filter(item => item.status === 'published').map(item => <option key={item.assessment_id} value={item.assessment_id}>{item.title}</option>)}</select><select value={existingSubmissionId} onChange={event => { const id = event.target.value; setExistingSubmissionId(id); const selected = detail.submissions?.find(item => item.submission_id === id); if (selected) { setLearnerId(selected.learner_id); setAssessmentId(selected.assessment_id); setAttemptMeta({ ...attemptMeta, application_url: selected.application_url || "" }) } }} className="mt-2 w-full rounded-xl border border-slate-300 p-3"><option value="">Create a new attempt (or select an imported attempt to attach its answer file)</option>{(detail.submissions || []).filter(item => item.grading_status !== 'graded' && !item.uploaded_file_name && (!learnerId || item.learner_id === learnerId) && (!assessmentId || item.assessment_id === assessmentId)).map(item => <option key={item.submission_id} value={item.submission_id}>{item.learner_name} · {detail.assessments.find(value => value.assessment_id === item.assessment_id)?.title || 'Assessment'} · Attempt {item.attempt_number}</option>)}</select><input required type="file" accept={requiresCodingZip || requiresDevopsZip ? ".zip" : selectedCodingAssessment ? ".py,.sh,.js,.mjs,.cjs,.ts,.java,.go,.c,.h,.cc,.cpp,.cxx,.hpp,.rs,.zip" : ".pdf,.docx,.txt,.zip,.py,.ipynb,.js,.ts,.java,.sql,.json,.yaml,.yml,.md,.sh"} onChange={event => setAssessmentFile(event.target.files?.[0] || null)} className="mt-2 w-full rounded-xl border border-slate-300 p-3 text-sm" />{selectedCapstone && selectedLearner?.capstone_namespace && <p className="mt-3 rounded-lg bg-sky-50 p-3 text-xs text-sky-900">Deploy this learner's resources in namespace <code className="font-bold">{selectedLearner.capstone_namespace}</code>. The verifier checks only resources in this namespace.</p>}
<label className="mt-3 block text-xs font-semibold text-slate-600">Participant application URL {selectedCapstone ? <span className="text-rose-600">required for live checks</span> : <span className="text-slate-400">optional</span>}<input type="url" required={selectedCapstone} value={attemptMeta.application_url} onChange={event => setAttemptMeta({ ...attemptMeta, application_url: event.target.value })} placeholder="https://your-public-app.example" className="mt-1 w-full rounded-xl border border-slate-300 p-3 text-sm" /></label><p className="mt-3 text-xs font-bold uppercase tracking-wide text-slate-500">Optional LMS report details</p><div className="mt-2 grid gap-2 sm:grid-cols-2"><label className="text-xs font-semibold text-slate-600">Started<input type="datetime-local" value={attemptMeta.started_at} onChange={event => setAttemptMeta({ ...attemptMeta, started_at: event.target.value })} className="mt-1 w-full rounded-lg border border-slate-300 p-2 text-sm font-normal" /></label><label className="text-xs font-semibold text-slate-600">Completed<input type="datetime-local" value={attemptMeta.completed_at} onChange={event => setAttemptMeta({ ...attemptMeta, completed_at: event.target.value })} className="mt-1 w-full rounded-lg border border-slate-300 p-2 text-sm font-normal" /></label><label className="text-xs font-semibold text-slate-600">Time taken (seconds)<input type="number" min="0" value={attemptMeta.time_taken_seconds} onChange={event => setAttemptMeta({ ...attemptMeta, time_taken_seconds: event.target.value })} className="mt-1 w-full rounded-lg border border-slate-300 p-2 text-sm font-normal" /></label><label className="text-xs font-semibold text-slate-600">Images captured<input type="number" min="0" value={attemptMeta.images_captured} onChange={event => setAttemptMeta({ ...attemptMeta, images_captured: event.target.value })} className="mt-1 w-full rounded-lg border border-slate-300 p-2 text-sm font-normal" /></label><label className="text-xs font-semibold text-slate-600 sm:col-span-2">Original LMS state<input placeholder="Finished, overdue, in progress…" value={attemptMeta.source_state} onChange={event => setAttemptMeta({ ...attemptMeta, source_state: event.target.value })} className="mt-1 w-full rounded-lg border border-slate-300 p-2 text-sm font-normal" /></label></div><p className="mt-2 text-xs text-slate-500">For one coding question, upload its source file or ZIP. For multiple coding questions, upload one ZIP containing each unique required entry-point file. DevOps project assessments require a ZIP with the project files, firewall/network configuration and captured outputs. Add PNG/JPEG/WebP screenshots for supporting evidence; their pixels are reviewed only if OLLAMA_VISION_MODEL is configured. Written answers accept readable PDF, DOCX, TXT or ZIP, up to 20 MB.</p><button disabled={busy} className="mt-3 inline-flex items-center gap-2 rounded-xl bg-blue-700 px-4 py-3 font-bold text-white disabled:opacity-50">{busy ? 'Uploading and evaluating…' : 'Upload assessment file'}</button></form>
      <form onSubmit={importReport} className="rounded-2xl border border-blue-100 bg-white p-5 shadow-sm"><h2 className="flex items-center gap-2 text-lg font-bold"><ClipboardList size={18} className="text-blue-700" /> Import assessment grade report</h2><p className="mt-1 text-sm text-slate-500">Import a CSV/XLSX gradebook for a whole class. Answer columns are evaluated with Ollama; imported marks are retained as source evidence. This importer does not grade PDF gradebooks.</p><select required value={reportAssessmentId} onChange={event => setReportAssessmentId(event.target.value)} className="mt-4 w-full rounded-xl border border-slate-300 p-3"><option value="">Choose published assessment</option>{detail.assessments.filter(item => item.status === 'published').map(item => <option key={item.assessment_id} value={item.assessment_id}>{item.title}</option>)}</select><input required type="file" accept=".csv,.xlsx,.xlsm" onChange={event => setReportFile(event.target.files?.[0] || null)} className="mt-2 w-full rounded-xl border border-slate-300 p-3 text-sm" /><button disabled={busy} className="mt-3 rounded-xl bg-blue-700 px-4 py-3 font-bold text-white disabled:opacity-50">{busy ? 'Importing report…' : 'Import report rows'}</button></form>      <form onSubmit={uploadDocument} className="rounded-2xl border border-blue-100 bg-white p-5 shadow-sm"><h2 className="flex items-center gap-2 text-lg font-bold"><FileText size={18} className="text-blue-700" /> Upload course record</h2><p className="mt-1 text-sm text-slate-500">Store course materials and records for reference. This upload does not create or grade an attempt; use “Upload completed assessment” to evaluate one student’s answer file.</p><select value={document.category} onChange={event => setDocument({ ...document, category: event.target.value })} className="mt-4 w-full rounded-xl border border-slate-300 p-3">{CATEGORIES.map(([value,label]) => <option key={value} value={value}>{label}</option>)}</select><input placeholder="Document label" value={document.title} onChange={event => setDocument({ ...document, title: event.target.value })} className="mt-2 w-full rounded-xl border border-slate-300 p-3" /><div className="mt-2 grid gap-2 sm:grid-cols-2"><select value={document.learner_id} onChange={event => setDocument({ ...document, learner_id: event.target.value })} className="rounded-xl border border-slate-300 p-3"><option value="">Course-level record</option>{detail.learners.map(item => <option key={item.learner_id} value={item.learner_id}>{item.name}</option>)}</select><select value={document.assessment_id} onChange={event => setDocument({ ...document, assessment_id: event.target.value })} className="rounded-xl border border-slate-300 p-3"><option value="">No assessment linked</option>{detail.assessments.map(item => <option key={item.assessment_id} value={item.assessment_id}>{item.title}</option>)}</select></div><input required type="file" onChange={event => setDocument({ ...document, file: event.target.files?.[0] || null })} className="mt-2 w-full rounded-xl border border-slate-300 p-3 text-sm" /><button disabled={busy} className="mt-3 rounded-xl bg-blue-700 px-4 py-3 font-bold text-white disabled:opacity-50">{busy ? 'Uploading…' : 'Upload record'}</button></form>
      <section className="rounded-2xl border border-blue-100 bg-white p-5 shadow-sm"><h2 className="text-lg font-bold">Uploaded course documents</h2>{detail.documents.length ? <ul className="mt-3 divide-y divide-slate-100">{detail.documents.map(item => <li key={item.document_id} className="flex flex-wrap items-center justify-between gap-3 py-3"><div><p className="font-semibold">{item.title}</p><p className="text-xs text-slate-500">{CATEGORIES.find(([value]) => value === item.category)?.[1] || item.category.replaceAll('_', ' ')} · {item.filename}</p></div><button onClick={() => downloadDocument(item)} className="rounded-lg border border-blue-200 px-3 py-2 text-xs font-bold text-blue-800">Download</button></li>)}</ul> : <p className="mt-3 text-sm text-slate-500">No supplemental files uploaded yet.</p>}</section><section className="rounded-2xl border border-blue-100 bg-white p-5 shadow-sm"><h2 className="text-lg font-bold">Coding assessment results</h2><p className="mt-1 text-sm text-slate-500">Scores come from the task test pack. A sandbox outage is shown as an error, never as a student score.</p>{(detail.submissions || []).filter(item => item.grading_method === "sandbox").map(item => <div key={item.submission_id} className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 py-3"><div><p className="font-semibold">{item.learner_name} · {detail.assessments.find(value => value.assessment_id === item.assessment_id)?.title || "Coding task"}</p><p className="text-xs text-slate-500">{item.validation_scope === "artifact_only" ? `Provisional artifact score: ${item.artifact_score ?? item.score}/${item.max_score}` : item.grading_status === "graded" ? `${item.validation_scope === "project_capstone" ? "Final project grade" : "Auto-graded"}: ${item.score}/${item.max_score}` : item.validation_scope === "capstone_queue" || item.validation_scope === "project_capstone" ? `Final score pending · provisional artifact checks: ${item.artifact_score ?? "pending"}/${item.max_score}` : item.ai_grading_note || "Automatic grade unavailable"}</p>{item.validation_report && <div className="mt-2 space-y-1 text-xs"><p className="font-bold text-amber-800">Project validation: {item.validation_report.status} · final score allowed: {item.validation_report.final_score_allowed ? "yes" : "no"}</p>{item.validation_report.gates.map(gate => <p key={gate.id} className="text-slate-600">{gate.status === "passed" ? "✓" : gate.status === "failed" ? "✕" : "○"} {gate.label}: {gate.status}</p>)}{item.validation_report.rubric?.length > 0 && <div className="mt-2 border-t border-slate-100 pt-2"><p className="font-bold text-slate-700">Rubric</p>{item.validation_report.rubric.map(row => <p key={row.id} className="text-slate-600">{row.label}: {row.awarded ?? "pending"}/{row.points}</p>)}</div>}</div>}{item.runner_results?.length > 0 && <div className="mt-2 space-y-1 text-xs"><p className="font-bold text-slate-700">Automated checks</p>{item.runner_results.map((result,index) => <p key={`${result.question_id || "q"}-${result.case_id || index}`} className="text-slate-600">{result.status === "passed" ? "✓" : "✕"} {result.title || result.case_id}: {result.awarded}/{result.points}</p>)}</div>}{item.infrastructure_check_results?.length > 0 && <div className="mt-2 space-y-1 text-xs"><p className="font-bold text-slate-700">Live cloud infrastructure checks</p>{item.infrastructure_check_results.map(row => <p key={row.check_id} className="text-slate-600">{row.status.toUpperCase()} | {row.provider?.toUpperCase()} | {row.title}: {row.status} | {row.evidence}</p>)}</div>}{item.kubernetes_check_results?.length > 0 && <div className="mt-2 space-y-1 text-xs"><p className="font-bold text-slate-700">Kubernetes cluster checks</p>{item.kubernetes_check_results.map(row => <p key={row.check_id} className="text-slate-600">{row.status === "passed" ? "✓" : row.status === "failed" ? "✕" : "○"} {row.title}: {row.status} · {row.evidence}</p>)}</div>}
{item.live_check_results?.length > 0 && <div className="mt-2 space-y-1 text-xs"><p className="font-bold text-slate-700">Live application checks</p>{item.live_check_results.map(row => <p key={row.check_id} className="text-slate-600">{row.status === "passed" ? "✓" : row.status === "failed" ? "✕" : "○"} {row.title}: HTTP {row.http_status ?? "error"} / expected {row.expected_status}</p>)}</div>}</div>{item.grading_status === "grading_error" && <button type="button" disabled={busy} onClick={() => retryCodingGrade(item.submission_id)} className="rounded-lg border border-blue-200 px-3 py-2 text-xs font-bold text-blue-800 disabled:opacity-50">Retry auto-grade</button>}</div>)}{!(detail.submissions || []).some(item => item.grading_method === "sandbox") && <p className="mt-3 text-sm text-slate-500">No coding submissions recorded for this course.</p>}</section></div></>}
    </div></main>
}
