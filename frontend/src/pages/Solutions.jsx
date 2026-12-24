import { Link, useNavigate } from 'react-router-dom'
import {
  ArrowRight, BookOpenCheck, BriefcaseBusiness, CalendarCheck2, CheckCircle2,
  ClipboardList, FileCheck2, IndianRupee, Mail, Plane, Search, Send,
  Sparkles, UsersRound, Workflow,
} from 'lucide-react'
import BrandMark from '../components/BrandMark'

const teams = [
  { icon: BriefcaseBusiness, title: 'Training operations', description: 'Keep each client requirement in its own workspace, from intake and matching through delivery and finance.' },
  { icon: UsersRound, title: 'LMS teams', description: 'Organize study materials, student submissions, assessment reports and course records for trainer review.' },
  { icon: BookOpenCheck, title: 'Trainers', description: 'Review course work, add learning materials and see the assessment results for your delivery.' },
  { icon: CheckCircle2, title: 'Clients', description: 'Follow shortlisted trainers, interviews, decisions, confirmed work, purchase orders and invoices.' },
]

const workflow = [
  { icon: Mail, number: '01', title: 'Capture the requirement', description: 'Parse client enquiries into distinct, trackable requirements. Staff confirm the batch classification and details.' },
  { icon: Search, number: '02', title: 'Find and review trainers', description: 'Parse resumes, search public LinkedIn results and rank profiles against skills and availability for staff review.' },
  { icon: Sparkles, number: '03', title: 'Coordinate outreach', description: 'Use Ollama to draft eligible acknowledgements, trainer replies and ToCs for staff review before sending.' },
  { icon: CalendarCheck2, number: '04', title: 'Schedule and confirm', description: 'Coordinate client choices, interview slots, Meet links, calendar invites and WhatsApp reminders.' },
  { icon: ClipboardList, number: '05', title: 'Deliver and assess', description: 'Share study materials, collect student assessment documents and track scores and trainer grading.' },
  { icon: FileCheck2, number: '06', title: 'Close the commercial loop', description: 'Track purchase orders, invoice status and offline training logistics against the requirement.' },
]

const capabilities = [
  ['Requirement workflows', 'Separate pipeline and status history for every client request.'],
  ['Trainer sourcing', 'Resume parsing, public LinkedIn search and shortlist review.'],
  ['AI-assisted drafting', 'Ollama-assisted mail and ToC drafts with staff review.'],
  ['Assessment validation', 'Question-specific deterministic checks for supported coding tasks; written grading remains subject to trainer review.'],
  ['Travel coordination', 'Sandbox reservation flow for comparing and sharing itinerary details. Live ticket purchases are disabled.'],
  ['Documents and finance', 'Course records, purchase orders and invoice status linked to delivery work.'],
]

function LinkedInLogo() {
  return <svg viewBox="0 0 32 32" aria-hidden="true" className="h-7 w-7"><rect width="32" height="32" rx="7" fill="#0A66C2"/><path fill="#fff" d="M8 12h4v12H8zm2-5a2.3 2.3 0 1 1 0 4.6A2.3 2.3 0 0 1 10 7zm4 5h3.8v1.7h.1c.5-1 1.8-2 3.7-2 4 0 4.7 2.6 4.7 6V24h-4v-5.6c0-1.4 0-3.2-2-3.2s-2.3 1.5-2.3 3.1V24h-4z"/></svg>
}

function WhatsAppLogo() {
  return <svg viewBox="0 0 40 40" aria-hidden="true" className="h-7 w-7"><path fill="#25D366" d="M20 3.5a16 16 0 0 0-13.7 24.3L4.5 36l8.4-2.2A16 16 0 1 0 20 3.5Z"/><path fill="#fff" d="M20 7a12.5 12.5 0 0 0-10.7 19l.4.7-1.1 4 4.1-1.1.7.4A12.5 12.5 0 1 0 20 7Zm7 17.6c-.3.8-1.7 1.5-2.4 1.6-.6.1-1.4.2-2.3-.1-.5-.2-1.2-.4-2.1-.8-3.7-1.6-6.1-5.4-6.3-5.7-.2-.2-1.5-2-.1-3.9.7-.9 1.4-1.1 1.9-1.1h.6c.2 0 .5-.1.8.6l1 2.4c.1.2.1.5 0 .7l-.4.6-.6.7c-.2.2-.4.4-.2.7.2.3.9 1.4 1.9 2.3 1.3 1.2 2.4 1.6 2.8 1.8.3.1.5.1.7-.1l1-1.2c.2-.3.5-.3.8-.2l2.3 1.1c.3.1.5.2.6.4.1.2.1.8-.2 1.6Z"/></svg>
}

function MeetLogo() {
  return <svg viewBox="0 0 40 40" aria-hidden="true" className="h-7 w-7"><path fill="#00832D" d="M25 12.5 31 8c1-.8 2.5-.1 2.5 1.2v21.6c0 1.3-1.5 2-2.5 1.2l-6-4.5z"/><path fill="#0066DA" d="M7 11h13l5 5v8l-5 5H7a3 3 0 0 1-3-3V14a3 3 0 0 1 3-3Z"/><path fill="#2684FC" d="M4 15a4 4 0 0 1 4-4h5v10H4z"/><path fill="#00AC47" d="M13 22h12v4l-5 5h-7z"/><path fill="#FFBA00" d="M13 7h7l5 5-5 5h-7z"/><path fill="#EA4335" d="M7 11 13 5h7v6z"/></svg>
}

function PhonePeLogo() {
  return <svg viewBox="0 0 40 40" aria-hidden="true" className="h-7 w-7"><circle cx="20" cy="20" r="19" fill="#5F259F"/><text x="20" y="26" textAnchor="middle" fill="white" fontFamily="Arial,sans-serif" fontSize="17" fontWeight="700">पे</text></svg>
}

const networkNodes = [
  { key: 'request', x: 13, y: 15, icon: Mail, title: 'Client request', detail: 'Email intake' },
  { key: 'resume', x: 42, y: 11, icon: FileCheck2, title: 'Resume parsing', detail: 'Profile evidence' },
  { key: 'linkedin', x: 81, y: 16, icon: LinkedInLogo, title: 'LinkedIn search', detail: 'Trainer discovery' },
  { key: 'matching', x: 88, y: 42, icon: UsersRound, title: 'Match & shortlist', detail: 'Staff review' },
  { key: 'outreach', x: 83, y: 73, icon: WhatsAppLogo, title: 'WhatsApp group', detail: 'Trainer + client' },
  { key: 'interview', x: 58, y: 89, icon: MeetLogo, title: 'Google Meet', detail: 'Calendar + reminders' },
  { key: 'travel', x: 25, y: 86, icon: Plane, title: 'Travel logistics', detail: 'Ticket itinerary' },
  { key: 'learning', x: 12, y: 62, icon: BookOpenCheck, title: 'LMS assessment', detail: 'Materials · grading' },
  { key: 'finance', x: 15, y: 39, icon: PhonePeLogo, title: 'PO & invoice', detail: 'Payment tracking' },
]

const networkEdges = [
  'M104 102 C175 58 265 58 336 75',
  'M336 75 C430 24 552 45 648 109',
  'M648 109 C716 145 728 215 704 286',
  'M704 286 C757 352 738 436 664 496',
  'M664 496 C603 560 526 606 464 605',
  'M464 605 C370 648 276 632 200 585',
  'M200 585 C130 552 78 490 96 422',
  'M96 422 C62 353 78 295 120 265',
  'M120 265 C76 205 74 147 104 102',
  'M400 340 C373 245 354 156 336 75',
  'M400 340 C510 302 615 280 704 286',
  'M400 340 C506 390 585 445 664 496',
  'M400 340 C304 370 194 396 96 422',
  'M400 340 C300 300 206 276 120 265',
].map((path, index) => ({ path, begin: `${-index * 0.42}s`, duration: `${4.8 + (index % 4) * 0.55}s` }))

const teamTone = ['#2563EB', '#06B6D4', '#9333EA', '#0284C7']

function TeamNetwork() {
  return <div className="relative mt-10 md:h-[470px]">
    <style>{`.team-flow-node{animation:solutionsNodeGlow 4s ease-in-out infinite}@media(prefers-reduced-motion:reduce){.team-flow-node,.team-flow-particle{animation:none!important;display:none}}`}</style>
    <svg className="pointer-events-none absolute inset-0 hidden h-full w-full md:block" viewBox="0 0 1000 470" preserveAspectRatio="none" aria-hidden="true">
      <g fill="none" stroke="#2563EB" strokeWidth="6" strokeLinecap="round" opacity=".78">
        <path id="team-flow-a" d="M500 235 C410 185 330 130 210 92"/><path id="team-flow-b" d="M500 235 C590 185 670 130 790 92"/>
        <path id="team-flow-c" d="M500 235 C410 285 330 340 210 378"/><path id="team-flow-d" d="M500 235 C590 285 670 340 790 378"/>
        <path d="M210 92 C330 30 670 30 790 92 M210 378 C330 440 670 440 790 378" strokeWidth="2" opacity=".25"/>
      </g>
      <g className="team-flow-particle" fill="#60A5FA"><circle r="5"><animateMotion path="M500 235 C410 185 330 130 210 92" dur="5s" repeatCount="indefinite"/></circle><circle r="5"><animateMotion path="M500 235 C590 185 670 130 790 92" dur="5.8s" begin="-1.8s" repeatCount="indefinite"/></circle><circle r="5"><animateMotion path="M500 235 C410 285 330 340 210 378" dur="6.2s" begin="-2.8s" repeatCount="indefinite"/></circle><circle r="5"><animateMotion path="M500 235 C590 285 670 340 790 378" dur="5.4s" begin="-3.5s" repeatCount="indefinite"/></circle></g>
      <g className="team-flow-node"><circle cx="500" cy="235" r="20" fill="#fff" stroke="#2563EB" strokeWidth="5"/><circle cx="500" cy="235" r="6" fill="#38BDF8"/></g>
    </svg>
    <div className="relative mb-8 flex items-center gap-3 border-b border-blue-100 pb-5 md:absolute md:left-1/2 md:top-1/2 md:z-10 md:mb-0 md:-translate-x-1/2 md:-translate-y-1/2 md:border-0 md:bg-[#F7FAFF] md:px-5 md:py-3">
      <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full border-2 border-blue-500 bg-white text-blue-700 shadow-[0_0_28px_rgba(37,99,235,.2)]"><Workflow size={21}/></span>
      <span><strong className="block text-sm font-extrabold text-slate-950">Training workflow</strong><span className="text-xs text-slate-500">One connected workspace</span></span>
    </div>
    <div className="relative grid gap-8 before:absolute before:bottom-5 before:left-[21px] before:top-5 before:w-[3px] before:bg-gradient-to-b before:from-blue-600 before:via-sky-400 before:to-fuchsia-400 md:static md:block md:before:hidden">
      {teams.map(({ icon: Icon, title, description }, index) => <article key={title} className={`relative flex gap-4 pl-1 md:absolute md:w-[290px] md:pl-0 ${index === 0 ? 'md:left-[4%] md:top-[7%]' : index === 1 ? 'md:right-[4%] md:top-[7%]' : index === 2 ? 'md:bottom-[7%] md:left-[4%]' : 'md:bottom-[7%] md:right-[4%]'}`}>
        <span className="relative z-10 flex h-11 w-11 shrink-0 items-center justify-center rounded-full border-2 bg-white shadow-[0_0_0_7px_#F7FAFF]" style={{ borderColor: teamTone[index], color: teamTone[index] }}><Icon size={19}/></span>
        <div className="pt-0.5"><h3 className="font-bold text-slate-950">{title}</h3><p className="mt-1 max-w-xs text-sm leading-6 text-slate-600">{description}</p><a href="#capabilities" className="mt-2 inline-flex items-center gap-1 text-xs font-bold text-blue-700 hover:text-blue-900">Explore capabilities <ArrowRight size={13}/></a></div>
      </article>)}
    </div>
  </div>
}

function AgentNetwork() {
  return <div className="relative mx-auto w-full max-w-xl" aria-label="Animated TrainerSync workflow graph">
    <style>{`.solutions-network-grid{background-image:linear-gradient(rgba(37,99,235,.045) 1px,transparent 1px),linear-gradient(90deg,rgba(37,99,235,.045) 1px,transparent 1px);background-size:36px 36px}.solutions-node{animation:solutionsNodeGlow 4s ease-in-out infinite}@keyframes solutionsNodeGlow{0%,100%{filter:drop-shadow(0 0 0 rgba(56,189,248,0))}50%{filter:drop-shadow(0 0 9px rgba(56,189,248,.32))}}@media(prefers-reduced-motion:reduce){.solutions-node{animation:none!important}.solutions-motion{display:none}}`}</style>
    <div className="solutions-network-grid relative aspect-[1.17/1] min-h-[390px] overflow-hidden sm:min-h-[470px]">
      <svg className="absolute inset-0 h-full w-full" viewBox="0 0 800 680" preserveAspectRatio="none" aria-hidden="true">
        <g fill="none" strokeWidth="6" strokeLinecap="round" strokeLinejoin="round" opacity=".9">
          {networkEdges.map(({ path, begin, duration }, index) => <g key={`edge-${index}`}><path d={path} stroke="#2563EB" /><circle className="solutions-motion" r="5.5" fill="#60A5FA"><animateMotion path={path} begin={begin} dur={duration} repeatCount="indefinite" /></circle></g>)}
        </g>
        <circle cx="400" cy="340" r="32" fill="#DBEAFE" opacity=".75" /><circle cx="400" cy="340" r="13" fill="#2563EB" />
      </svg>
      {networkNodes.map(({ key, x, y, icon: Icon, title, detail }, index) => <div key={key} className="solutions-node absolute -translate-x-1/2 -translate-y-1/2" style={{ left: `${x}%`, top: `${y}%`, animationDelay: `${index * 260}ms` }}>
        <span className="mx-auto flex h-10 w-10 items-center justify-center rounded-full border-[3px] border-blue-600 bg-white shadow-[0_8px_22px_rgba(37,99,235,.14)] sm:h-12 sm:w-12"><Icon size={21} className="text-blue-700" /></span>
        <div className="mt-1 w-[92px] text-center sm:w-[126px]"><p className="text-[9px] font-extrabold leading-3 text-slate-900 sm:text-[11px] sm:leading-4">{title}</p><p className="mt-0.5 text-[8px] leading-3 text-slate-500 sm:text-[9px]">{detail}</p></div>
      </div>)}
      <div className="absolute left-1/2 top-1/2 z-10 flex -translate-x-1/2 -translate-y-1/2 flex-col items-center">
        <span className="flex h-12 w-12 items-center justify-center rounded-full border-[3px] border-blue-600 bg-white text-blue-700 shadow-[0_10px_30px_rgba(37,99,235,.2)] sm:h-14 sm:w-14"><Workflow size={24} /></span>
        <span className="mt-1.5 whitespace-nowrap text-[8px] font-extrabold tracking-wide text-blue-800 sm:text-[9px]">WORKFLOW ORCHESTRATOR</span>
      </div>
    </div>
  </div>
}

export default function Solutions({ user, onLogout }) {
  const navigate = useNavigate()
  const workspace = user?.role === 'trainer' ? '/trainer-portal' : user?.role === 'client' ? '/client-portal' : '/dashboard'

  return <main className="min-h-screen bg-[#F7FAFF] text-slate-950">
    <style>{`@keyframes solutionsRise{from{opacity:0;transform:translateY(14px)}to{opacity:1;transform:translateY(0)}}.solutions-reveal{animation:solutionsRise .75s cubic-bezier(.2,.7,.2,1) both}@media(prefers-reduced-motion:reduce){.solutions-reveal{animation:none!important;transition:none!important}}`}</style>
    <header className="sticky top-0 z-30 border-b border-blue-100/80 bg-white/90 backdrop-blur-xl">
      <div className="mx-auto flex h-[68px] max-w-7xl items-center justify-between px-5 sm:px-8">
        <BrandMark size="sm" onClick={() => navigate('/home')} />
        <nav aria-label="Main navigation" className="hidden items-center gap-1 md:flex">
          <Link to="/home" className="rounded-lg px-3 py-2 text-sm font-medium text-slate-600 hover:bg-blue-50 hover:text-blue-700">Home</Link>
          <Link to="/solutions" aria-current="page" className="rounded-lg bg-blue-50 px-3 py-2 text-sm font-semibold text-blue-700">Solutions</Link>
          <Link to="/features" className="rounded-lg px-3 py-2 text-sm font-medium text-slate-600 hover:bg-blue-50 hover:text-blue-700">Features</Link>
          <Link to="/contact" className="rounded-lg px-3 py-2 text-sm font-medium text-slate-600 hover:bg-blue-50 hover:text-blue-700">Contact</Link>
        </nav>
        <div className="flex items-center gap-2">
          <button onClick={() => navigate(user ? workspace : '/login')} className="rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:-translate-y-0.5 hover:bg-blue-700">
            {user ? 'Open workspace' : 'Staff sign in'} <ArrowRight className="ml-1 inline" size={15} />
          </button>
          {user && onLogout && <button onClick={onLogout} className="hidden rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm font-semibold text-slate-600 hover:border-blue-200 hover:text-blue-700 sm:inline-flex">Sign out</button>}
        </div>
      </div>
      <nav aria-label="Mobile navigation" className="flex items-center gap-2 border-t border-blue-50 px-5 py-2 md:hidden">
        <Link to="/home" className="rounded-lg px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-blue-50">Home</Link>
        <Link to="/solutions" aria-current="page" className="rounded-lg bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-700">Solutions</Link>
        <Link to="/features" className="rounded-lg px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-blue-50">Features</Link>
        <Link to="/contact" className="rounded-lg px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-blue-50">Contact</Link>
      </nav>
    </header>

    <section className="relative isolate overflow-hidden border-b border-slate-100 bg-white">
      <div className="relative mx-auto grid max-w-7xl items-center gap-12 px-5 py-20 sm:px-8 lg:grid-cols-[1.05fr_.95fr] lg:py-24">
        <div className="solutions-reveal">
          <div className="inline-flex items-center gap-2 rounded-full border border-blue-200 bg-white/90 px-3.5 py-2 text-xs font-bold tracking-wide text-blue-700 shadow-sm"><Workflow size={15} /> SOLUTIONS FOR TRAINING OPERATIONS</div>
          <h1 className="mt-6 max-w-3xl text-4xl font-extrabold leading-[1.05] tracking-[-.045em] sm:text-5xl lg:text-6xl">Training work, connected <span className="bg-gradient-to-r from-blue-600 to-sky-500 bg-clip-text text-transparent">from request to delivery.</span></h1>
          <p className="mt-6 max-w-2xl text-lg leading-8 text-slate-600">TrainerSync brings client requirements, trainer sourcing, communication, course assessments and finance into one traceable workflow.</p>
          <div className="mt-8 flex flex-wrap gap-3">
            <button onClick={() => navigate(user ? workspace : '/client-login')} className="rounded-xl bg-blue-600 px-5 py-3 text-sm font-bold text-white shadow-lg shadow-blue-600/20 transition hover:-translate-y-0.5 hover:bg-blue-700">Explore the workspace <ArrowRight className="ml-2 inline" size={16} /></button>
            <a href="#teams" className="rounded-xl border border-blue-200 bg-white/90 px-5 py-3 text-sm font-bold text-slate-700 transition hover:border-blue-400 hover:text-blue-700">Find your team</a>
          </div>
        </div>

        <div className="solutions-reveal relative mx-auto w-full max-w-xl" style={{ animationDelay: '120ms' }}><div className="absolute inset-8 rounded-[2.5rem] bg-blue-400/25 blur-3xl" /><AgentNetwork /></div>
      </div>
    </section>

    <section id="teams" className="mx-auto max-w-7xl scroll-mt-24 px-5 py-16 sm:px-8 lg:py-20">
      <div className="max-w-2xl"><p className="text-xs font-extrabold uppercase tracking-[.18em] text-blue-700">By team</p><h2 className="mt-3 text-3xl font-extrabold tracking-[-.04em] sm:text-4xl">A clearer view for everyone involved.</h2><p className="mt-4 leading-7 text-slate-600">Give each team a focused place in the same training delivery process.</p></div>
      <TeamNetwork />
    </section>

    <section className="border-y border-blue-100 bg-white">
      <div className="mx-auto grid max-w-7xl gap-12 px-5 py-16 sm:px-8 lg:grid-cols-[.75fr_1.25fr] lg:py-20">
        <div className="lg:sticky lg:top-28 lg:self-start"><p className="text-xs font-extrabold uppercase tracking-[.18em] text-blue-700">By workflow</p><h2 className="mt-3 text-3xl font-extrabold tracking-[-.04em] sm:text-4xl">Move each requirement forward with context.</h2><p className="mt-4 leading-7 text-slate-600">Keep the request, people, documents and status connected as work moves across teams.</p><div className="mt-7 inline-flex items-center gap-2 rounded-full border border-blue-100 bg-blue-50/70 px-4 py-2 text-xs font-bold text-blue-800"><Workflow size={15} /> One trackable pipeline per request</div></div>
        <div className="relative space-y-3 before:absolute before:bottom-8 before:left-[22px] before:top-8 before:w-[2px] before:bg-gradient-to-b before:from-blue-600 before:via-sky-400 before:to-emerald-400">
          {workflow.map(({ icon: Icon, number, title, description }, index) => <article key={number} className="group relative flex gap-4 rounded-2xl p-4 transition duration-300 hover:bg-blue-50/70 sm:gap-5 sm:p-5">
            <span className="relative z-10 flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl border border-blue-200 bg-white text-blue-700 shadow-sm transition group-hover:border-blue-600 group-hover:bg-blue-600 group-hover:text-white"><Icon size={19} /></span>
            <div className="min-w-0 flex-1"><div className="flex flex-wrap items-center gap-2"><span className="text-[11px] font-extrabold tracking-[.16em] text-blue-500">STEP {number}</span><h3 className="font-bold text-slate-950">{title}</h3></div><p className="mt-1.5 max-w-2xl text-sm leading-6 text-slate-600">{description}</p></div>
            <ArrowRight className="mt-2 hidden shrink-0 text-blue-300 transition group-hover:translate-x-1 group-hover:text-blue-600 sm:block" size={17} />
          </article>)}
        </div>
      </div>
    </section>

    <section id="capabilities" className="mx-auto max-w-7xl scroll-mt-24 px-5 py-16 sm:px-8 lg:py-20">
      <div className="flex flex-wrap items-end justify-between gap-5"><div className="max-w-2xl"><p className="text-xs font-extrabold uppercase tracking-[.18em] text-blue-700">By capability</p><h2 className="mt-3 text-3xl font-extrabold tracking-[-.04em] sm:text-4xl">The operations behind the workflow.</h2></div><p className="max-w-md text-sm leading-6 text-slate-600">AI helps with parsing, matching and drafts. Team members retain control of shortlist, selection, grading and approvals.</p></div>
      <div className="mt-8 divide-y divide-blue-100 border-y border-blue-100">
        {capabilities.map(([title, description], index) => <div key={title} className="group grid gap-2 py-5 transition hover:px-2 sm:grid-cols-[54px_220px_1fr] sm:items-center">
          <span className="text-xs font-extrabold tracking-[.16em] text-blue-300">0{index + 1}</span><h3 className="font-bold text-slate-900">{title}</h3><p className="text-sm leading-6 text-slate-600">{description}</p>
        </div>)}
      </div>
    </section>

    <section className="px-5 pb-16 sm:px-8 lg:pb-20">
      <div className="mx-auto flex max-w-7xl flex-col items-start justify-between gap-6 overflow-hidden rounded-[2rem] bg-gradient-to-r from-blue-700 via-blue-600 to-sky-500 px-6 py-9 text-white shadow-[0_22px_70px_-32px_rgba(37,99,235,.65)] sm:flex-row sm:items-center sm:px-10 sm:py-11">
        <div><div className="flex items-center gap-2 text-xs font-extrabold uppercase tracking-[.16em] text-blue-100"><Sparkles size={15} /> Ready to explore</div><h2 className="mt-3 text-2xl font-extrabold tracking-[-.035em] sm:text-3xl">Bring your training workflow together.</h2><p className="mt-2 max-w-2xl text-sm leading-6 text-blue-50">Open the workspace to explore the tools available to your team.</p></div>
        <button onClick={() => navigate(user ? workspace : '/client-login')} className="shrink-0 rounded-xl bg-white px-5 py-3 text-sm font-bold text-blue-700 shadow-sm transition hover:-translate-y-0.5 hover:shadow-lg">Open TrainerSync <ArrowRight className="ml-2 inline" size={15} /></button>
      </div>
      <p className="mx-auto mt-4 flex max-w-7xl items-center justify-center gap-2 text-center text-xs text-slate-500"><Plane size={14} className="text-blue-600" /> Travel booking shown in a sandbox flow; live purchases are disabled.</p>
    </section>

    <footer className="border-t border-blue-100 bg-white px-5 py-6 sm:px-8"><div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4"><BrandMark size="sm" onClick={() => navigate('/home')} /><span className="text-xs text-slate-500">TrainerSync · Clahan Technologies</span><Link to="/home" className="text-sm font-semibold text-blue-700 hover:text-blue-900">Back to home</Link></div></footer>
  </main>
}
