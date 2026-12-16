import { useEffect, useMemo, useState } from 'react'
import { BookOpen, ClipboardList, Users, BarChart3, Plus, LogOut, ArrowLeft, RefreshCw, FileText, ExternalLink, CheckCircle2, Clock3 } from 'lucide-react'
import toast from 'react-hot-toast'
import api from '../utils/api'
import BrandMark from '../components/BrandMark'

const blankCourse = { requirement_id: '', title: '', domain: '', description: '', start_date: '', end_date: '', status: 'draft' }
const blankQuestion = { kind: 'multiple_choice', prompt: '', options: ['', ''], correct_index: 0, points: 1, rubric: '', reference_answer: '' }
const blankCourseDocument = { category: 'course_material', title: '', learner_id: '', assessment_id: '', file: null }
const COURSE_DOCUMENT_CATEGORIES = [
  ['course_material', 'Study material'], ['student_record', 'Student record'],
  ['assessment_report', 'Assessment report'], ['trainer_report', 'Trainer report'], ['other', 'Other'],
]
const dateLabel = value => value ? new Date(value).toLocaleString() : '—'
const errorText = error => error?.response?.data?.detail || error?.message || 'Something went wrong. Try again.'

function Stat({ label, value, icon: Icon }) {
  return <div className="rounded-2xl border border-blue-100 bg-white p-4 shadow-sm"><div className="flex items-center justify-between text-sm font-medium text-slate-500"><span>{label}</span><Icon size={17} className="text-blue-700" /></div><div className="mt-2 text-2xl font-bold text-slate-950">{value}</div></div>
}

export default function TrainerPortal({ onLogout, user }) {
  const [courses, setCourses] = useState([])
  const [requirements, setRequirements] = useState([])
  const [course, setCourse] = useState(null)
  const [learners, setLearners] = useState([])
  const [assessments, setAssessments] = useState([])
  const [attempts, setAttempts] = useState([])
  const [attemptStatuses, setAttemptStatuses] = useState([])
  const [documents, setDocuments] = useState([])
  const [courseDocument, setCourseDocument] = useState(blankCourseDocument)
  const [loading, setLoading] = useState(true)
  const [detailLoading, setDetailLoading] = useState(false)
  const [view, setView] = useState('overview')
  const [showCourseForm, setShowCourseForm] = useState(false)
  const [courseForm, setCourseForm] = useState(blankCourse)
  const [moduleForm, setModuleForm] = useState({ title: '', content: '', materials: '' })
  const [lessonForm, setLessonForm] = useState({ title: '', content: '', materials: '' })
  const [showLessonForm, setShowLessonForm] = useState(false)
  const [question, setQuestion] = useState(blankQuestion)
  const [questionList, setQuestionList] = useState([])
  const [assessmentTitle, setAssessmentTitle] = useState('')
  const [assessmentInstructions, setAssessmentInstructions] = useState('')
  const [attemptAssessmentId, setAttemptAssessmentId] = useState('')
  const [attemptLearnerId, setAttemptLearnerId] = useState('')
  const [answers, setAnswers] = useState({})
  const [gradeDraft, setGradeDraft] = useState({})
  const [submissionContent, setSubmissionContent] = useState({})
  const [busy, setBusy] = useState(false)
  const displayName = user?.name || 'Trainer'

  const loadCourses = async () => {
    setLoading(true)
    try { const { data } = await api.get('/trainers/learning-portal/courses'); setCourses(data.items || []) }
    catch (error) { toast.error(errorText(error)) }
    finally { setLoading(false) }
  }
  const loadCourseData = async courseId => {
    if (!courseId) return
    setDetailLoading(true)
    try {
      const [learnerRes, assessmentRes, reportRes, documentRes] = await Promise.all([
        api.get(`/trainers/learning-portal/courses/${courseId}/learners`),
        api.get(`/trainers/learning-portal/courses/${courseId}/assessments`),
        api.get(`/trainers/learning-portal/courses/${courseId}/reports`),
        api.get(`/trainers/learning-portal/courses/${courseId}/documents`),
      ])
      setLearners(learnerRes.data.items || [])
      setAssessments(assessmentRes.data.items || [])
      setAttempts(reportRes.data.attempts || [])
      setAttemptStatuses(reportRes.data.statuses || [])
      setDocuments(documentRes.data.items || [])
    } catch (error) { toast.error(errorText(error)) }
    finally { setDetailLoading(false) }
  }
  useEffect(() => { loadCourses() }, [])
  useEffect(() => { api.get('/trainers/learning-portal/requirements').then(({ data }) => setRequirements(data.items || [])).catch(error => toast.error(errorText(error))) }, [])
  useEffect(() => { if (course) loadCourseData(course.course_id) }, [course?.course_id])

  const activeAssessment = useMemo(() => assessments.find(item => item.assessment_id === attemptAssessmentId), [assessments, attemptAssessmentId])
  const openCourse = item => { setCourse(item); setView('overview') }
  const createCourse = async event => {
    event.preventDefault(); setBusy(true)
    const modules = moduleForm.title.trim() ? [{ title: moduleForm.title, content: moduleForm.content,
      materials: moduleForm.materials.split('\n').map(line => line.trim()).filter(Boolean).map(line => {
        const [title, url] = line.split('|').map(value => value.trim()); return { title: title || url, url: url || title, kind: 'link' }
      }) }] : []
    try {
      const { data } = await api.post('/trainers/learning-portal/courses', { ...courseForm, modules })
      toast.success('Course created.'); setShowCourseForm(false); setCourseForm(blankCourse); setModuleForm({ title: '', content: '', materials: '' }); await loadCourses(); setCourse(data.course); setView('overview')
    } catch (error) { toast.error(errorText(error)) }
    finally { setBusy(false) }
  }
  const addLesson = async event => {
    event.preventDefault(); setBusy(true)
    const materials = lessonForm.materials.split('\n').map(line => line.trim()).filter(Boolean).map(line => {
      const [title, url] = line.split('|').map(value => value.trim())
      return { title: title || url, url: url || title, kind: 'link' }
    })
    const modules = [...(course.modules || []), { title: lessonForm.title, content: lessonForm.content, materials }]
    try {
      const { data } = await api.patch(`/trainers/learning-portal/courses/${course.course_id}`, { modules })
      setCourse(data.course); setLessonForm({ title: '', content: '', materials: '' }); setShowLessonForm(false); toast.success('Study module added.')
    } catch (error) { toast.error(errorText(error)) } finally { setBusy(false) }
  }
  const addQuestion = () => {
    if (!question.prompt.trim()) return toast.error('Enter the question first.')
    if (question.kind === 'multiple_choice' && (question.options.length < 2 || question.options.some(item => !item.trim()) || !question.options[question.correct_index]?.trim())) return toast.error('Complete every option and select the correct answer.')
    setQuestionList(list => [...list, { ...question, options: question.kind === 'multiple_choice' ? question.options.map(item => item.trim()) : [], correct_index: question.kind === 'multiple_choice' ? Number(question.correct_index) : null, points: Number(question.points) || 1 }])
    setQuestion(blankQuestion)
  }
  const createAssessment = async event => {
    event.preventDefault()
    if (!questionList.length) return toast.error('Add at least one question.')
    setBusy(true)
    try { await api.post(`/trainers/learning-portal/courses/${course.course_id}/assessments`, { title: assessmentTitle, instructions: assessmentInstructions, questions: questionList, status: 'published' }); toast.success('Assessment published.'); setAssessmentTitle(''); setAssessmentInstructions(''); setQuestionList([]); await loadCourseData(course.course_id); setView('assessments') }
    catch (error) { toast.error(errorText(error)) } finally { setBusy(false) }
  }
  const recordAttempt = async event => {
    event.preventDefault(); setBusy(true)
    try { await api.post(`/trainers/learning-portal/courses/${course.course_id}/attempts`, { assessment_id: attemptAssessmentId, learner_id: attemptLearnerId, responses: answers }); toast.success('Assessment attempt recorded.'); setAnswers({}); await loadCourseData(course.course_id); setView('results') }
    catch (error) { toast.error(errorText(error)) } finally { setBusy(false) }
  }
  const gradeAttempt = async attempt => {
    const manualAnswers = (attempt.answers || []).filter(answer => answer.auto_correct === null || answer.auto_correct === undefined)
    try {
      await api.patch(`/trainers/learning-portal/submissions/${attempt.submission_id}/grade`, { answers: manualAnswers.map(answer => ({ question_id: answer.question_id, points_awarded: gradeDraft[`${attempt.submission_id}:${answer.question_id}`]?.points ?? 0, feedback: gradeDraft[`${attempt.submission_id}:${answer.question_id}`]?.feedback ?? '' })) })
      toast.success('Attempt graded.'); await loadCourseData(course.course_id)
    } catch (error) { toast.error(errorText(error)) }
  }
  const downloadAttemptFile = async attempt => {
    try {
      const { data } = await api.get(`/trainers/learning-portal/submissions/${encodeURIComponent(attempt.submission_id)}/file`, { responseType: 'blob' })
      const url = URL.createObjectURL(data); const link = document.createElement('a'); link.href = url
      link.download = attempt.uploaded_file_name || 'assessment-submission'; link.click(); URL.revokeObjectURL(url)
    } catch (error) { toast.error(errorText(error)) }
  }
  const downloadCourseDocument = async item => {
    try {
      const { data } = await api.get(`/trainers/learning-portal/documents/${encodeURIComponent(item.document_id)}/file`, { responseType: 'blob' })
      const url = URL.createObjectURL(data); const link = document.createElement('a'); link.href = url
      link.download = item.filename; link.click(); URL.revokeObjectURL(url)
    } catch (error) { toast.error(errorText(error)) }
  }
  const uploadCourseDocument = async event => {
    event.preventDefault()
    if (!courseDocument.file) return toast.error('Choose a study material or course record to upload.')
    const body = new FormData()
    body.append('category', courseDocument.category)
    body.append('title', courseDocument.title)
    body.append('learner_id', courseDocument.learner_id)
    body.append('assessment_id', courseDocument.assessment_id)
    body.append('file', courseDocument.file)
    setBusy(true)
    try {
      await api.post(`/trainers/learning-portal/courses/${encodeURIComponent(course.course_id)}/documents`, body, { timeout: 120000 })
      toast.success('Course file uploaded. The LMS team and client can access the course record.')
      setCourseDocument(blankCourseDocument)
      event.target.reset()
      await loadCourseData(course.course_id)
    } catch (error) { toast.error(errorText(error)) }
    finally { setBusy(false) }
  }
  const loadSubmissionContent = async attempt => {
    if (submissionContent[attempt.submission_id] !== undefined) return
    try {
      const { data } = await api.get(`/trainers/learning-portal/submissions/${encodeURIComponent(attempt.submission_id)}/content`)
      setSubmissionContent(current => ({ ...current, [attempt.submission_id]: data.text || '' }))
    } catch (error) { toast.error(errorText(error)) }
  }
  const exportReport = () => {
    const escape = value => `"${String(value ?? '').replaceAll('"', '""')}"`
    const rows = [['Learner', 'Email', 'Assessment', 'Attempt', 'Score', 'Maximum score', 'Grading status', 'Submitted at', 'Responses']]
    attempts.forEach(item => rows.push([item.learner_name, item.learner_email,
      assessments.find(assessment => assessment.assessment_id === item.assessment_id)?.title || item.assessment_id,
      item.attempt_number, item.score, item.max_score, item.grading_status, dateLabel(item.submitted_at),
      (item.answers || []).map((answer, index) => `Q${index + 1}: ${answer.answer} (${answer.points_awarded ?? 'pending'} points)`).join(' | ')]))
    const csv = rows.map(row => row.map(escape).join(',')).join('\r\n')
    const url = URL.createObjectURL(new Blob([`\uFEFF${csv}`], { type: 'text/csv;charset=utf-8' }))
    const link = document.createElement('a'); link.href = url; link.download = `${course.title.replaceAll(/[^a-z0-9]+/gi, '-')}-assessment-results.csv`; link.click(); URL.revokeObjectURL(url)
  }

  return <main className="min-h-screen bg-[#F5F9FF] text-slate-900">
    <header className="sticky top-0 z-20 flex items-center justify-between border-b border-blue-100 bg-white/95 px-5 py-3 shadow-sm backdrop-blur sm:px-8">
      <BrandMark size="md" />
      <div className="flex items-center gap-3"><span className="hidden text-sm font-semibold text-slate-600 sm:block">Trainer workspace · {displayName}</span><button onClick={onLogout} className="inline-flex items-center gap-2 rounded-xl border border-slate-200 px-3 py-2 text-sm font-semibold text-slate-600 hover:bg-slate-50"><LogOut size={16} /> Sign out</button></div>
    </header>
    <div className="mx-auto max-w-7xl px-4 py-7 sm:px-8 sm:py-10">
      {!course ? <>
        <div className="flex flex-wrap items-end justify-between gap-4"><div><p className="text-xs font-bold uppercase tracking-[.18em] text-blue-700">Training delivery</p><h1 className="mt-2 text-3xl font-bold tracking-tight text-slate-950 sm:text-4xl">Your courses</h1><p className="mt-2 max-w-2xl text-slate-600">Organize course material, learner rosters, assessments and results in one workspace.</p></div><button onClick={() => setShowCourseForm(value => !value)} className="inline-flex items-center gap-2 rounded-xl bg-blue-700 px-4 py-3 text-sm font-bold text-white shadow-sm hover:bg-blue-800"><Plus size={17} /> Create course</button></div>
        {showCourseForm && <form onSubmit={createCourse} className="mt-6 grid gap-3 rounded-2xl border border-blue-100 bg-white p-5 shadow-sm sm:grid-cols-2"><h2 className="text-lg font-bold sm:col-span-2">New course</h2><select required value={courseForm.requirement_id} onChange={e => { const request = requirements.find(item => item.requirement_id === e.target.value); setCourseForm({ ...courseForm, requirement_id: e.target.value, domain: courseForm.domain || request?.domain || '' }) }} className="rounded-xl border border-slate-300 p-3 sm:col-span-2"><option value="">Link to client requirement</option>{requirements.map(item => <option key={item.requirement_id} value={item.requirement_id}>{item.client_company || item.client_name || item.client_email} · {item.domain || item.title} · {item.requirement_id}</option>)}</select><input required maxLength="180" placeholder="Course title" value={courseForm.title} onChange={e => setCourseForm({ ...courseForm, title: e.target.value })} className="rounded-xl border border-slate-300 p-3" /><input placeholder="Domain (e.g. DevOps)" value={courseForm.domain} onChange={e => setCourseForm({ ...courseForm, domain: e.target.value })} className="rounded-xl border border-slate-300 p-3" /><input type="date" aria-label="Start date" value={courseForm.start_date} onChange={e => setCourseForm({ ...courseForm, start_date: e.target.value })} className="rounded-xl border border-slate-300 p-3" /><input type="date" aria-label="End date" value={courseForm.end_date} onChange={e => setCourseForm({ ...courseForm, end_date: e.target.value })} className="rounded-xl border border-slate-300 p-3" /><textarea placeholder="Course overview" rows="2" value={courseForm.description} onChange={e => setCourseForm({ ...courseForm, description: e.target.value })} className="rounded-xl border border-slate-300 p-3 sm:col-span-2" /><div className="rounded-xl border border-blue-100 bg-blue-50/40 p-4 sm:col-span-2"><p className="mb-2 text-sm font-bold">First study material module (optional)</p><div className="grid gap-2"><input placeholder="Module title" value={moduleForm.title} onChange={e => setModuleForm({ ...moduleForm, title: e.target.value })} className="rounded-lg border border-slate-300 bg-white p-3" /><textarea placeholder="Lesson notes / learning content" rows="3" value={moduleForm.content} onChange={e => setModuleForm({ ...moduleForm, content: e.target.value })} className="rounded-lg border border-slate-300 bg-white p-3" /><textarea placeholder={'Materials, one per line: PDF notes | https://...'} rows="2" value={moduleForm.materials} onChange={e => setModuleForm({ ...moduleForm, materials: e.target.value })} className="rounded-lg border border-slate-300 bg-white p-3" /></div></div><div className="flex justify-end gap-2 sm:col-span-2"><button type="button" onClick={() => setShowCourseForm(false)} className="rounded-xl px-4 py-2 font-semibold text-slate-600">Cancel</button><button disabled={busy || !requirements.length} className="rounded-xl bg-blue-700 px-5 py-2.5 font-bold text-white disabled:opacity-50">{busy ? 'Saving…' : 'Create course'}</button></div></form>}
        <div className="mt-7 grid gap-4 sm:grid-cols-2 xl:grid-cols-3">{loading ? <p className="text-slate-500">Loading courses…</p> : courses.length ? courses.map(item => <button key={item.course_id} onClick={() => openCourse(item)} className="rounded-2xl border border-blue-100 bg-white p-5 text-left shadow-sm transition hover:-translate-y-0.5 hover:border-blue-300 hover:shadow-md"><div className="flex items-start justify-between gap-3"><span className="rounded-xl bg-blue-50 p-2.5 text-blue-700"><BookOpen size={20} /></span><span className={`rounded-full px-3 py-1 text-xs font-bold ${item.status === 'active' ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-600'}`}>{item.status}</span></div><h2 className="mt-4 text-lg font-bold text-slate-950">{item.title}</h2><p className="mt-1 text-sm text-slate-500">{item.domain || 'Training course'}{item.start_date ? ` · ${item.start_date}` : ''}</p><p className="mt-4 line-clamp-2 min-h-10 text-sm text-slate-600">{item.description || 'Add course description and study materials.'}</p><div className="mt-4 flex gap-4 border-t border-slate-100 pt-4 text-xs font-semibold text-slate-500"><span className="inline-flex items-center gap-1"><Users size={14} />{item.learner_count} learners</span><span className="inline-flex items-center gap-1"><ClipboardList size={14} />{item.assessment_count} assessments</span></div></button>) : <div className="rounded-2xl border border-dashed border-blue-200 bg-white p-10 text-center sm:col-span-2 xl:col-span-3"><BookOpen size={32} className="mx-auto text-blue-500" /><h2 className="mt-3 text-lg font-bold">No courses yet</h2><p className="mt-1 text-sm text-slate-500">Create a course to add study materials, enroll learners and prepare assessments.</p></div>}</div>
      </> : <>
        <button onClick={() => setCourse(null)} className="mb-5 inline-flex items-center gap-2 text-sm font-semibold text-blue-700 hover:text-blue-900"><ArrowLeft size={16} /> All courses</button>
        <div className="rounded-3xl border border-blue-100 bg-white p-5 shadow-sm sm:p-7"><div className="flex flex-wrap items-start justify-between gap-4"><div><p className="text-xs font-bold uppercase tracking-[.16em] text-blue-700">{course.domain || 'Course workspace'} · {course.status}</p><h1 className="mt-2 text-3xl font-bold tracking-tight">{course.title}</h1><p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">{course.description || 'Use this course space to manage lessons and learner progress.'}</p><p className="mt-3 text-xs font-medium text-slate-500">{course.start_date || 'Start date not set'}{course.end_date ? ` — ${course.end_date}` : ''}</p></div><button onClick={() => loadCourseData(course.course_id)} className="inline-flex items-center gap-2 rounded-xl border border-slate-200 px-3 py-2 text-sm font-semibold text-slate-600"><RefreshCw size={15} /> Refresh</button></div>
          <div className="mt-6 grid gap-3 sm:grid-cols-3"><Stat label="Learners" value={learners.length} icon={Users} /><Stat label="Assessments" value={assessments.length} icon={ClipboardList} /><Stat label="Recorded attempts" value={attempts.length} icon={BarChart3} /></div>
        </div>
        <nav className="mt-6 flex flex-wrap gap-2 rounded-2xl border border-blue-100 bg-white p-2 shadow-sm">{[['overview','Course material',BookOpen],['learners','Learners',Users],['assessments','Assessments',ClipboardList],['results','Results & grading',BarChart3],['documents','Materials & records',FileText]].map(([key,label,Icon]) => <button key={key} onClick={() => setView(key)} className={`inline-flex items-center gap-2 rounded-xl px-4 py-2.5 text-sm font-bold ${view === key ? 'bg-blue-700 text-white' : 'text-slate-600 hover:bg-blue-50 hover:text-blue-800'}`}><Icon size={16} />{label}</button>)}</nav>
        {detailLoading ? <p className="mt-6 rounded-2xl bg-white p-6 text-slate-500">Loading course records…</p> : <div className="mt-5">
          {view === 'overview' && <div className="space-y-4">{course.modules?.map((module,index) => <article key={module.module_id || index} className="rounded-2xl border border-blue-100 bg-white p-5 shadow-sm"><p className="text-xs font-bold uppercase tracking-wide text-blue-700">Module {index + 1}</p><h2 className="mt-1 text-xl font-bold">{module.title}</h2>{module.content && <p className="mt-3 whitespace-pre-wrap text-sm leading-6 text-slate-700">{module.content}</p>}{(module.materials || []).length > 0 && <div className="mt-4 grid gap-2 sm:grid-cols-2">{module.materials.map(material => <a key={material.material_id} href={material.url || '#'} target="_blank" rel="noreferrer" className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 p-3 text-sm font-semibold text-blue-800 hover:bg-blue-50"><span className="inline-flex items-center gap-2"><FileText size={16} />{material.title}</span><ExternalLink size={14} /></a>)}</div>}</article>)}{!course.modules?.length && <div className="rounded-2xl border border-dashed border-blue-200 bg-white p-8 text-center"><BookOpen size={28} className="mx-auto text-blue-500" /><h2 className="mt-3 font-bold">No study materials added</h2><p className="mt-1 text-sm text-slate-500">Add a module with lesson notes and links to course material.</p></div>}<button onClick={() => setShowLessonForm(value => !value)} className="inline-flex items-center gap-2 rounded-xl bg-blue-700 px-4 py-3 text-sm font-bold text-white"><Plus size={16} /> Add study module</button>{showLessonForm && <form onSubmit={addLesson} className="grid gap-3 rounded-2xl border border-blue-100 bg-white p-5 shadow-sm"><h2 className="font-bold">New study module</h2><input required placeholder="Module title" value={lessonForm.title} onChange={e => setLessonForm({ ...lessonForm, title: e.target.value })} className="rounded-xl border border-slate-300 p-3" /><textarea rows="4" placeholder="Lesson notes / learning content" value={lessonForm.content} onChange={e => setLessonForm({ ...lessonForm, content: e.target.value })} className="rounded-xl border border-slate-300 p-3" /><textarea rows="3" placeholder={'Materials, one per line: PDF notes | https://...'} value={lessonForm.materials} onChange={e => setLessonForm({ ...lessonForm, materials: e.target.value })} className="rounded-xl border border-slate-300 p-3" /><button disabled={busy} className="rounded-xl bg-blue-700 px-4 py-3 font-bold text-white disabled:opacity-50">{busy ? 'Saving…' : 'Save module'}</button></form>}<p className="rounded-xl bg-blue-50 p-3 text-xs text-blue-900">Materials are currently added as secure external links. Direct file upload and learner self-service access are not enabled in this version.</p></div>}
          {view === 'learners' && <section className="overflow-hidden rounded-2xl border border-blue-100 bg-white shadow-sm"><div className="border-b border-slate-100 p-5"><h2 className="font-bold">Course roster <span className="text-slate-400">({learners.length})</span></h2><p className="mt-1 text-sm text-slate-500">The LMS team manages student records and assessment uploads.</p></div>{learners.length ? <div className="divide-y divide-slate-100">{learners.map(item => <div key={item.learner_id} className="flex flex-wrap items-center justify-between gap-3 p-4"><div><p className="font-semibold">{item.name}</p><p className="text-sm text-slate-500">{item.email}</p></div><span className="rounded-full bg-blue-50 px-3 py-1 text-xs font-bold text-blue-700">{item.attempt_count} attempts</span></div>)}</div> : <p className="p-6 text-sm text-slate-500">No students have been added by the LMS team yet.</p>}</section>}
          {view === 'assessments' && <div className="grid gap-5 lg:grid-cols-[1.05fr_.95fr]"><form onSubmit={createAssessment} className="space-y-4 rounded-2xl border border-blue-100 bg-white p-5 shadow-sm"><div><h2 className="font-bold">Create assessment</h2><p className="mt-1 text-sm text-slate-500">Multiple choice is auto-scored. AI suggests marks for written and uploaded answers; the trainer reviews every suggestion.</p></div><input required placeholder="Assessment title" value={assessmentTitle} onChange={e => setAssessmentTitle(e.target.value)} className="w-full rounded-xl border border-slate-300 p-3" /><textarea placeholder="Instructions for the learner" rows="2" value={assessmentInstructions} onChange={e => setAssessmentInstructions(e.target.value)} className="w-full rounded-xl border border-slate-300 p-3" /><div className="rounded-xl bg-slate-50 p-4"><div className="flex items-center justify-between gap-3"><h3 className="font-semibold">Question builder</h3><select value={question.kind} onChange={e => setQuestion({ ...blankQuestion, kind: e.target.value })} className="rounded-lg border border-slate-300 bg-white p-2 text-sm"><option value="multiple_choice">Multiple choice</option><option value="short_answer">Written answer</option></select></div><textarea placeholder="Question" rows="2" value={question.prompt} onChange={e => setQuestion({ ...question, prompt: e.target.value })} className="mt-3 w-full rounded-lg border border-slate-300 p-3" />{question.kind === 'multiple_choice' && <div className="mt-2 space-y-2">{question.options.map((option,index) => <div key={index} className="flex items-center gap-2"><input type="radio" name="correct-answer" checked={Number(question.correct_index) === index} onChange={() => setQuestion({ ...question, correct_index: index })} aria-label={`Option ${index + 1} is correct`} /><input placeholder={`Option ${index + 1}`} value={option} onChange={e => setQuestion({ ...question, options: question.options.map((value,i) => i === index ? e.target.value : value) })} className="min-w-0 flex-1 rounded-lg border border-slate-300 p-2.5" /></div>)}<button type="button" onClick={() => setQuestion({ ...question, options: [...question.options, ''] })} className="text-sm font-semibold text-blue-700">+ Add option</button></div>}<textarea placeholder="Grading rubric (what earns full/partial credit)" rows="2" value={question.rubric} onChange={e => setQuestion({ ...question, rubric: e.target.value })} className="mt-3 w-full rounded-lg border border-slate-300 p-3" /><textarea placeholder="Reference answer (optional; helps AI evaluate consistently)" rows="2" value={question.reference_answer} onChange={e => setQuestion({ ...question, reference_answer: e.target.value })} className="mt-2 w-full rounded-lg border border-slate-300 p-3" /><div className="mt-3 flex items-center gap-2"><label className="text-sm text-slate-600">Points</label><input type="number" min="1" max="1000" value={question.points} onChange={e => setQuestion({ ...question, points: e.target.value })} className="w-24 rounded-lg border border-slate-300 p-2" /><button type="button" onClick={addQuestion} className="ml-auto rounded-lg border border-blue-200 bg-white px-3 py-2 text-sm font-bold text-blue-700">Add question</button></div></div>{questionList.length > 0 && <ol className="space-y-2">{questionList.map((item,index) => <li key={index} className="rounded-lg border border-slate-100 p-3 text-sm"><b>{index + 1}. {item.prompt}</b><span className="ml-2 text-xs text-slate-500">{item.kind.replace('_',' ')} · {item.points} pts</span></li>)}</ol>}<button disabled={busy} className="w-full rounded-xl bg-blue-700 px-4 py-3 font-bold text-white disabled:opacity-50">{busy ? 'Publishing…' : 'Publish assessment'}</button></form><div className="space-y-3">{assessments.map(item => <article key={item.assessment_id} className="rounded-2xl border border-blue-100 bg-white p-5 shadow-sm"><div className="flex items-start justify-between gap-3"><div><h3 className="font-bold">{item.title}</h3><p className="mt-1 text-xs text-slate-500">{item.questions?.length || 0} questions · {item.max_score} points</p></div><span className="rounded-full bg-emerald-50 px-3 py-1 text-xs font-bold text-emerald-700">{item.status}</span></div><p className="mt-3 text-sm text-slate-600">{item.attempt_count} attempts recorded</p></article>)}{!assessments.length && <p className="rounded-2xl border border-dashed border-blue-200 bg-white p-7 text-sm text-slate-500">No assessments created yet.</p>}</div></div>}
          {view === 'documents' && <div className="space-y-5"><form onSubmit={uploadCourseDocument} className="rounded-2xl border border-blue-100 bg-white p-5 shadow-sm"><div><h2 className="font-bold">Upload study material or course record</h2><p className="mt-1 text-sm text-slate-500">Add trainer-owned materials and records. Link student or assessment files when they belong to a specific learner or test.</p></div><div className="mt-4 grid gap-3 sm:grid-cols-2"><select aria-label="Course document category" value={courseDocument.category} onChange={event => setCourseDocument({ ...courseDocument, category: event.target.value })} className="rounded-xl border border-slate-300 p-3">{COURSE_DOCUMENT_CATEGORIES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select><input aria-label="Document title" maxLength="180" placeholder="Document title" value={courseDocument.title} onChange={event => setCourseDocument({ ...courseDocument, title: event.target.value })} className="rounded-xl border border-slate-300 p-3" /><select aria-label="Link document to a student" value={courseDocument.learner_id} onChange={event => setCourseDocument({ ...courseDocument, learner_id: event.target.value })} className="rounded-xl border border-slate-300 p-3"><option value="">Course-level file</option>{learners.map(item => <option key={item.learner_id} value={item.learner_id}>{item.name} · {item.email}</option>)}</select><select aria-label="Link document to an assessment" value={courseDocument.assessment_id} onChange={event => setCourseDocument({ ...courseDocument, assessment_id: event.target.value })} className="rounded-xl border border-slate-300 p-3"><option value="">No assessment linked</option>{assessments.map(item => <option key={item.assessment_id} value={item.assessment_id}>{item.title}</option>)}</select><input required type="file" accept=".pdf,.doc,.docx,.ppt,.pptx,.xls,.xlsx,.csv,.txt,.zip,.md" onChange={event => setCourseDocument({ ...courseDocument, file: event.target.files?.[0] || null })} className="rounded-xl border border-slate-300 p-3 text-sm sm:col-span-2" /></div><div className="mt-3 flex flex-wrap items-center justify-between gap-3"><span className="text-xs text-slate-500">PDF, Word, PowerPoint, Excel, CSV, TXT or ZIP · up to 20 MB</span><button disabled={busy} className="rounded-xl bg-blue-700 px-4 py-3 text-sm font-bold text-white disabled:opacity-50">{busy ? 'Uploading…' : 'Upload file'}</button></div></form><section className="overflow-hidden rounded-2xl border border-blue-100 bg-white shadow-sm"><div className="border-b border-slate-100 p-5"><h2 className="font-bold">Course study materials and records</h2><p className="mt-1 text-sm text-slate-500">Trainer and LMS team documents linked to this course.</p></div>{documents.length ? <div className="divide-y divide-slate-100">{documents.map(item => <article key={item.document_id} className="flex flex-wrap items-center justify-between gap-3 p-4"><div><p className="font-semibold">{item.title}</p><p className="mt-1 text-xs text-slate-500">{item.category.replaceAll('_',' ')} · {item.filename} · {Math.ceil(item.size_bytes / 1024)} KB</p></div><button onClick={() => downloadCourseDocument(item)} className="rounded-lg border border-blue-200 px-3 py-2 text-xs font-bold text-blue-800">Download file</button></article>)}</div> : <p className="p-6 text-sm text-slate-500">No study materials or course records have been uploaded yet.</p>}</section></div>}
          {view === 'results' && <div className="space-y-5"><form onSubmit={recordAttempt} className="rounded-2xl border border-blue-100 bg-white p-5 shadow-sm"><h2 className="font-bold">Record learner attempt</h2><p className="mt-1 text-sm text-slate-500">Trainer-entered assessment responses. Multiple choice is scored automatically.</p><div className="mt-4 grid gap-3 sm:grid-cols-2"><select required value={attemptLearnerId} onChange={e => setAttemptLearnerId(e.target.value)} className="rounded-xl border border-slate-300 p-3"><option value="">Select learner</option>{learners.map(item => <option key={item.learner_id} value={item.learner_id}>{item.name}</option>)}</select><select required value={attemptAssessmentId} onChange={e => { setAttemptAssessmentId(e.target.value); setAnswers({}) }} className="rounded-xl border border-slate-300 p-3"><option value="">Select assessment</option>{assessments.map(item => <option key={item.assessment_id} value={item.assessment_id}>{item.title}</option>)}</select></div>{activeAssessment?.questions?.map((item,index) => <label key={item.question_id} className="mt-4 block rounded-xl bg-slate-50 p-4 text-sm font-semibold">{index + 1}. {item.prompt}<span className="ml-2 text-xs font-normal text-slate-500">{item.points} pts</span>{item.kind === 'multiple_choice' ? <select required value={answers[item.question_id] ?? ''} onChange={e => setAnswers({ ...answers, [item.question_id]: Number(e.target.value) })} className="mt-2 w-full rounded-lg border border-slate-300 bg-white p-3"><option value="">Choose response</option>{(item.options || []).map((option,i) => <option key={i} value={i}>{option}</option>)}</select> : <textarea required rows="2" value={answers[item.question_id] || ''} onChange={e => setAnswers({ ...answers, [item.question_id]: e.target.value })} className="mt-2 w-full rounded-lg border border-slate-300 bg-white p-3" />}</label>)}{activeAssessment && <button disabled={busy || !attemptLearnerId} className="mt-4 rounded-xl bg-blue-700 px-5 py-3 font-bold text-white disabled:opacity-50">{busy ? 'Recording…' : 'Record attempt'}</button>}</form>
            {attemptStatuses.length > 0 && <div className="overflow-hidden rounded-2xl border border-blue-100 bg-white shadow-sm"><div className="border-b border-slate-100 p-5"><h2 className="font-bold">In-progress and non-submitted records</h2><p className="text-sm text-slate-500">Imported LMS states that do not represent a completed submission.</p></div><div className="overflow-x-auto"><table className="min-w-[900px] w-full text-left text-sm"><thead className="bg-slate-50 text-xs uppercase text-slate-500"><tr><th className="px-4 py-3">Student</th><th className="px-4 py-3">Assessment</th><th className="px-4 py-3">State</th><th className="px-4 py-3">Started</th><th className="px-4 py-3">Completed</th><th className="px-4 py-3">Time (sec)</th><th className="px-4 py-3">Images</th></tr></thead><tbody className="divide-y divide-slate-100">{attemptStatuses.map(item => <tr key={`${item.assessment_id}-${item.learner_id}`}><td className="px-4 py-3 font-semibold">{item.learner_name}<span className="block text-xs font-normal text-slate-500">{item.learner_email}</span></td><td className="px-4 py-3">{assessments.find(value => value.assessment_id === item.assessment_id)?.title || 'Assessment'}</td><td className="px-4 py-3">{item.source_state}</td><td className="px-4 py-3 text-xs">{dateLabel(item.started_at)}</td><td className="px-4 py-3 text-xs">{dateLabel(item.completed_at)}</td><td className="px-4 py-3">{item.time_taken_seconds ?? '—'}</td><td className="px-4 py-3">{item.images_captured ?? '—'}</td></tr>)}</tbody></table></div></div>}<div className="overflow-hidden rounded-2xl border border-blue-100 bg-white shadow-sm"><div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 p-5"><div><h2 className="font-bold">Assessment report</h2><p className="text-sm text-slate-500">Attempt history and grading status</p></div><div className="flex items-center gap-2"><span className="rounded-full bg-amber-50 px-3 py-1 text-xs font-bold text-amber-800">{attempts.filter(item => item.grading_status !== 'graded').length} needs grading</span><button type="button" disabled={!attempts.length} onClick={exportReport} className="rounded-lg border border-blue-200 px-3 py-2 text-xs font-bold text-blue-800 disabled:opacity-40">Export CSV</button></div></div>{attempts.length ? <div className="divide-y divide-slate-100">{attempts.map(attempt => <article key={attempt.submission_id} className="p-5"><div className="flex flex-wrap items-start justify-between gap-3"><div><p className="font-semibold">{attempt.learner_name} <span className="font-normal text-slate-500">· Attempt {attempt.attempt_number}</span></p><p className="mt-1 text-xs text-slate-500">{attempt.learner_email} · {dateLabel(attempt.submitted_at)}</p><p className="mt-2 text-sm text-slate-700">{attempt.grading_status === 'graded' ? 'Final score:' : attempt.imported_score !== undefined && attempt.imported_score !== null ? 'Imported score to validate:' : attempt.ai_grading_status === 'suggested' ? 'AI suggested score (review before final):' : 'Score:'} <b>{attempt.grading_status === 'graded' ? `${attempt.score}/${attempt.max_score}` : attempt.imported_score !== undefined && attempt.imported_score !== null ? `${attempt.imported_score}/${attempt.imported_max_score}` : `${attempt.score}/${attempt.max_score}`}</b></p>{attempt.ai_grading_note && <p className="mt-1 text-xs text-amber-800">{attempt.ai_grading_note}</p>}{attempt.ai_overall_feedback && <p className="mt-2 rounded-lg bg-blue-50 p-3 text-sm text-blue-950"><b>AI summary:</b> {attempt.ai_overall_feedback}</p>}</div><div className="flex flex-wrap items-center gap-2"><span className={`inline-flex items-center gap-1 rounded-full px-3 py-1 text-xs font-bold ${attempt.grading_status === 'graded' ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-800'}`}>{attempt.grading_status === 'graded' ? <CheckCircle2 size={13} /> : <Clock3 size={13} />}{attempt.grading_status === 'graded' ? 'Trainer approved' : 'Needs trainer review'}</span>{attempt.uploaded_file_id && <button onClick={() => downloadAttemptFile(attempt)} className="rounded-lg border border-blue-200 px-3 py-2 text-xs font-bold text-blue-800">Download submitted file</button>}</div></div>{attempt.submission_text || attempt.uploaded_file_id ? <div className="mt-3 rounded-xl border border-slate-200 p-3"><button onClick={() => loadSubmissionContent(attempt)} className="text-sm font-semibold text-blue-800">{submissionContent[attempt.submission_id] === undefined ? 'View extracted submission text' : 'Refresh extracted text'}</button>{submissionContent[attempt.submission_id] !== undefined && <pre className="mt-3 max-h-96 overflow-auto whitespace-pre-wrap break-words text-xs text-slate-700">{submissionContent[attempt.submission_id] || 'No readable text was extracted.'}</pre>}</div> : null}<div className="mt-4 space-y-3">{attempt.answers?.map((answer,index) => <div key={answer.question_id} className="rounded-xl bg-slate-50 p-3 text-sm"><p className="font-semibold">Q{index + 1}: {answer.answer || '(no answer)'}</p>{answer.ai_evidence && <p className="mt-1 text-xs text-slate-600"><b>AI evidence:</b> {answer.ai_evidence} <span className="text-slate-400">({Math.round((answer.ai_confidence || 0) * 100)}% confidence)</span></p>}{answer.auto_correct !== null && answer.auto_correct !== undefined ? <p className={`mt-1 text-xs font-semibold ${answer.auto_correct ? 'text-emerald-700' : 'text-rose-700'}`}>{answer.auto_correct ? 'Correct' : 'Incorrect'} · {answer.points_awarded} points</p> : <div className="mt-2 grid gap-2 sm:grid-cols-[100px_1fr]"><input type="number" step="any" min="0" max="1000" aria-label={`Trainer approved points for answer ${index + 1}`} placeholder="Trainer score" value={gradeDraft[`${attempt.submission_id}:${answer.question_id}`]?.points ?? answer.points_awarded ?? answer.imported_points ?? ''} onChange={e => setGradeDraft({ ...gradeDraft, [`${attempt.submission_id}:${answer.question_id}`]: { ...gradeDraft[`${attempt.submission_id}:${answer.question_id}`], points: e.target.value } })} className="rounded-lg border border-slate-300 bg-white p-2" /><input aria-label={`Trainer feedback for answer ${index + 1}`} placeholder="Trainer feedback" value={gradeDraft[`${attempt.submission_id}:${answer.question_id}`]?.feedback ?? answer.trainer_feedback ?? ''} onChange={e => setGradeDraft({ ...gradeDraft, [`${attempt.submission_id}:${answer.question_id}`]: { ...gradeDraft[`${attempt.submission_id}:${answer.question_id}`], feedback: e.target.value } })} className="rounded-lg border border-slate-300 bg-white p-2" /></div>}</div>)}</div>{attempt.grading_status !== 'graded' && <button onClick={() => gradeAttempt(attempt)} className="mt-3 rounded-lg bg-blue-700 px-4 py-2 text-sm font-bold text-white">Approve scores and save final grade</button>}</article>)}</div> : <p className="p-7 text-sm text-slate-500">No attempts are recorded yet.</p>}</div>
          </div>}
        </div>}
      </>}
    </div>
  </main>
}
