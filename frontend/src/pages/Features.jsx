import { Link, useNavigate } from 'react-router-dom'
import {
  ArrowRight, BriefcaseBusiness, Building2, CalendarDays, ClipboardCheck,
  ClipboardList, FileCheck2, FileSearch, GraduationCap, Headset, Inbox,
  LayoutDashboard, Mail, MapPin, MessageSquareText, Plane, Receipt, Search,
  Settings2, ShieldCheck, Sparkles, UsersRound, Workflow,
} from 'lucide-react'
import BrandMark from '../components/BrandMark'

const groups = [
  {
    id: 'sourcing', icon: UsersRound, title: 'Trainer sourcing and matching', intro: 'Build a trainer pool, find relevant profiles and keep each requirement moving through review.',
    features: [
      ['Trainer management', 'Open the trainer directory to review profile details such as skills, experience and location. Staff can keep trainer records organized for future matching.', '/trainers', UsersRound],
      ['Trainer applications', 'Review people who have applied to join TrainerSync. Check their submitted profile information and keep application review in one workspace.', '/trainer-applications', FileCheck2],
      ['Trainer requirements', 'Record the client’s requested subject, skills, dates and delivery needs. Keep the criteria that staff use when searching for suitable trainers.', '/requirements', ClipboardList],
      ['AI trainer matching', 'Compare trainer profiles with a requirement and review the resulting shortlist. Matching supports staff discovery; people make the shortlist and selection decisions.', '/ai-pipeline', Sparkles],
      ['Resume uploads', 'Upload trainer resumes so resume information can be extracted and reviewed. Staff can check the parsed details against the original profile before using them.', '/resume-upload', FileSearch],
      ['Trainer locations', 'View and maintain location details for trainer profiles. Use location information when reviewing potential matches and travel needs.', '/trainer-locations', MapPin],
      ['Partner opportunities', 'Record opportunities involving training partners and keep partner-related work available to the operations team.', '/partner-opportunities', BriefcaseBusiness],
      ['LinkedIn search', 'Search LinkedIn for potential trainer profiles and bring relevant results into staff review. Search availability depends on the configured LinkedIn account and service access.', '/linkedin-search', Search],
      ['LinkedIn pipeline', 'Follow LinkedIn-sourced profiles as staff review and process them. Keep source and status visible while candidates move through recruitment steps.', '/linkedin-pipeline', Workflow],
      ['Naukri search', 'Search Naukri for potential trainer profiles and review relevant results with the sourcing team. Search availability depends on the configured service access.', '/naukri-search', Search],
    ],
  },
  {
    id: 'client-workflow', icon: Building2, title: 'Client requests and communication', intro: 'Keep client enquiries, responses and follow-up activity visible to the operations team.',
    features: [
      ['Client requests', 'Review incoming client enquiries, confirm the request details and organize them for follow-up. Each requirement can be tracked separately.', '/client-requests', MessageSquareText],
      ['Client pipeline', 'See the current stage and next action for client enquiries and requirements. Use the pipeline to follow a request from intake through delivery work.', '/client-pipeline', Workflow],
      ['Client portal', 'Give clients a sign-in area for their training-related workspace. Clients can access the services and records made available to their account.', '/client-portal', Building2],
      ['Email outreach', 'Prepare and manage email communication with trainers and clients. Review the send state and related message history in the workflow.', '/emails', Mail],
      ['Inbox', 'Review incoming messages and open the related conversation context. Use it to keep follow-up work visible to staff.', '/inbox', Inbox],
    ],
  },
  {
    id: 'training-delivery', icon: GraduationCap, title: 'Training delivery and learning', intro: 'Connect trainer coordination with course materials, assessment records and review.',
    features: [
      ['Trainer portal', 'Give trainers a sign-in area for their training work, course materials and assessment records. The available information depends on the trainer’s assigned courses.', '/trainer-portal', GraduationCap],
      ['Interview scheduling', 'Review planned interviews, coordinate available slots and track the meeting details associated with a trainer or client decision.', '/interview-scheduled', CalendarDays],
      ['LMS team portal', 'Upload study materials, student assessment files and course reports. Supported coding tasks use question-specific sandbox tests; written answers and imported grades remain available for trainer review.', '/lms-team', ClipboardCheck],
      ['Trainer profiles and reviews', 'Review trainer profile information, supporting evidence and review notes. Keep staff assessment of a profile connected to sourcing work.', '/profile-reviews', UsersRound],
      ['ToC knowledge library', 'Find stored training course and table-of-contents information. Use it as a reference when preparing or reviewing course plans.', '/toc-knowledge', FileCheck2],
    ],
  },
  {
    id: 'travel', icon: Plane, title: 'Travel and logistics', intro: 'Coordinate travel details associated with confirmed training engagements.',
    features: [
      ['Travel bookings', 'Enter training travel details, compare transport options and prepare itinerary information to share with the client and trainer. Booking is sandbox-only; live ticket purchases are disabled.', '/travel-bookings', Plane, 'Sandbox flow'],
      ['Lower-cost travel options', 'Explore lower-cost route and transport options for a training engagement. This is a sandbox flow and does not purchase tickets.', '/low-cost-travel', Search, 'Sandbox flow'],
    ],
  },
  {
    id: 'finance', icon: Receipt, title: 'Finance and commercial operations', intro: 'Keep commercial documents and cost review connected to the training work.',
    features: [
      ['Invoices', 'View invoice records associated with training work and track their recorded status. Verify the actual delivery outcome before treating an invoice as sent or paid.', '/invoices', Receipt],
      ['Purchase orders', 'Review purchase order details and connect them to the relevant client requirement and delivery work.', '/purchase-orders', FileCheck2],
      ['Finance approvals', 'Review finance items awaiting a decision and record the approval state used by operations.', '/finance-approvals', ShieldCheck],
      ['Lab costs', 'Record and review expected training lab costs so they can be considered alongside the delivery plan.', '/lab-cost', ClipboardList],
      ['Commercial analysis', 'Review commercial figures used by the operations team when planning and managing training work.', '/commercial', Receipt],
    ],
  },
  {
    id: 'platform', icon: Settings2, title: 'Platform tools and access', intro: 'Use operational views and role-based controls to support daily work.',
    features: [
      ['Voice AI assistant', 'Use voice-based interaction to access supported assistant actions. Available commands depend on the tools and permissions configured for the signed-in user.', '/voice-ai-assistant', Headset],
      ['Dashboards', 'See a summary of operational activity and entry points into staff workflows. Dashboard content depends on the signed-in role.', '/dashboard', LayoutDashboard],
      ['Administration', 'Open administrative controls for authorized staff. Access is restricted by role and permission.', '/admin', Settings2],
      ['Login and password reset', 'Sign in through the appropriate admin, trainer or client route. Use password reset to recover access when needed.', '/login', ShieldCheck],
    ],
  },
]

const featureCount = groups.reduce((count, group) => count + group.features.length, 0)

export default function Features({ user, onLogout }) {
  const navigate = useNavigate()
  const workspace = user?.role === 'trainer' ? '/trainer-portal' : user?.role === 'client' ? '/client-portal' : '/dashboard'

  return <main className="min-h-screen bg-white text-slate-950">
    <style>{`@keyframes featureRise{from{opacity:0;transform:translateY(12px)}to{opacity:1;transform:translateY(0)}}.feature-rise{animation:featureRise .65s cubic-bezier(.2,.7,.2,1) both}@media(prefers-reduced-motion:reduce){.feature-rise{animation:none!important;transition:none!important}}`}</style>
    <header className="sticky top-0 z-30 border-b border-blue-100/80 bg-white/90 backdrop-blur-xl">
      <div className="mx-auto flex h-[68px] max-w-7xl items-center justify-between px-5 sm:px-8">
        <BrandMark size="sm" onClick={() => navigate('/home')} />
        <nav aria-label="Main navigation" className="hidden items-center gap-1 md:flex">
          <Link to="/home" className="rounded-lg px-3 py-2 text-sm font-medium text-slate-600 hover:bg-blue-50 hover:text-blue-700">Home</Link>
          <Link to="/solutions" className="rounded-lg px-3 py-2 text-sm font-medium text-slate-600 hover:bg-blue-50 hover:text-blue-700">Solutions</Link>
          <Link to="/features" aria-current="page" className="rounded-lg bg-blue-50 px-3 py-2 text-sm font-semibold text-blue-700">Features</Link>
          <Link to="/contact" className="rounded-lg px-3 py-2 text-sm font-medium text-slate-600 hover:bg-blue-50 hover:text-blue-700">Contact</Link>
        </nav>
        <div className="flex items-center gap-2">
          <button onClick={() => navigate(user ? workspace : '/login')} className="rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:-translate-y-0.5 hover:bg-blue-700">{user ? 'Open workspace' : 'Staff sign in'} <ArrowRight className="ml-1 inline" size={15} /></button>
          {user && onLogout && <button onClick={onLogout} className="hidden rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm font-semibold text-slate-600 hover:border-blue-200 hover:text-blue-700 sm:inline-flex">Sign out</button>}
        </div>
      </div>
      <nav aria-label="Mobile navigation" className="flex items-center gap-2 border-t border-blue-50 px-5 py-2 md:hidden">
        <Link to="/home" className="rounded-lg px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-blue-50">Home</Link>
        <Link to="/solutions" className="rounded-lg px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-blue-50">Solutions</Link>
        <Link to="/features" aria-current="page" className="rounded-lg bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-700">Features</Link>
        <Link to="/contact" className="rounded-lg px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-blue-50">Contact</Link>
      </nav>
    </header>

    <section className="relative overflow-hidden border-b border-blue-100 bg-[linear-gradient(120deg,#f8fbff_0%,#eef6ff_55%,#ffffff_100%)]">
      <div className="pointer-events-none absolute -right-24 -top-40 h-[430px] w-[430px] rounded-full bg-blue-200/35 blur-3xl" />
      <div className="feature-rise relative mx-auto max-w-7xl px-5 py-16 sm:px-8 sm:py-20">
        <div className="max-w-3xl">
          <span className="inline-flex items-center gap-2 rounded-full border border-blue-200 bg-white px-3.5 py-2 text-xs font-bold tracking-wide text-blue-700 shadow-sm"><Sparkles size={15} /> TRAINING OPERATIONS PLATFORM</span>
          <h1 className="mt-6 text-4xl font-extrabold leading-[1.07] tracking-[-.045em] sm:text-5xl lg:text-6xl">The features behind <span className="bg-gradient-to-r from-blue-600 to-sky-500 bg-clip-text text-transparent">every step of delivery.</span></h1>
          <p className="mt-5 max-w-2xl text-lg leading-8 text-slate-600">Explore how TrainerSync helps teams organize client requests, find trainers, coordinate delivery, manage learning records and track commercial work.</p>
          <div className="mt-7 flex flex-wrap items-center gap-x-6 gap-y-3 text-sm font-semibold text-slate-600"><span className="flex items-center gap-2"><span className="text-2xl font-extrabold tracking-tight text-blue-700">{featureCount}</span> platform areas</span><span className="h-5 w-px bg-blue-200" /><span className="flex items-center gap-2"><Workflow size={16} className="text-blue-600" /> One connected operating workflow</span></div>
        </div>
        <div className="mt-10 flex flex-wrap gap-2" aria-label="Jump to feature group">
          {groups.map(({ id, title, icon: Icon }) => <a key={id} href={`#${id}`} className="inline-flex items-center gap-2 rounded-full border border-blue-100 bg-white/90 px-3.5 py-2 text-xs font-semibold text-slate-700 transition hover:border-blue-300 hover:bg-blue-50 hover:text-blue-700"><Icon size={14} /> {title}</a>)}
        </div>
      </div>
    </section>

    <div className="mx-auto grid max-w-7xl gap-10 px-5 py-12 sm:px-8 lg:grid-cols-[230px_1fr] lg:gap-16 lg:py-16">
      <aside className="hidden lg:block">
        <div className="sticky top-28">
          <p className="mb-3 text-[11px] font-extrabold uppercase tracking-[.16em] text-slate-400">Explore features</p>
          <nav aria-label="Feature categories" className="space-y-1 border-l-2 border-blue-100 pl-3">
            {groups.map(({ id, title, features }) => <a key={id} href={`#${id}`} className="flex items-center justify-between rounded-lg px-3 py-2.5 text-sm font-semibold text-slate-600 transition hover:bg-blue-50 hover:text-blue-700"><span>{title}</span><span className="ml-2 text-xs text-slate-400">{features.length}</span></a>)}
          </nav>
          <p className="mt-6 rounded-xl border border-blue-100 bg-blue-50/70 p-4 text-xs leading-5 text-slate-600">AI supports parsing, matching and drafting. Staff and trainers review important decisions and assessment results.</p>
        </div>
      </aside>

      <div className="min-w-0 space-y-14">
        {groups.map(({ id, icon: GroupIcon, title, intro, features }, groupIndex) => <section id={id} key={id} className="scroll-mt-28">
          <div className="flex items-start gap-4 border-b-2 border-blue-100 pb-5">
            <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-blue-100 bg-blue-50 text-blue-700"><GroupIcon size={20} /></span>
            <div className="min-w-0 flex-1"><div className="flex flex-wrap items-center gap-2"><span className="text-[10px] font-extrabold tracking-[.16em] text-blue-500">0{groupIndex + 1}</span><h2 className="text-xl font-extrabold tracking-tight text-slate-950 sm:text-2xl">{title}</h2></div><p className="mt-1.5 max-w-3xl text-sm leading-6 text-slate-600">{intro}</p></div>
            <span className="hidden rounded-full bg-blue-50 px-2.5 py-1 text-xs font-bold text-blue-700 sm:inline-flex">{features.length} areas</span>
          </div>
          <div className="divide-y divide-slate-100">
            {features.map(([name, description, path, Icon, badge], featureIndex) => <article key={name} className="group grid gap-3 py-4 transition sm:grid-cols-[42px_220px_1fr_auto] sm:items-center sm:gap-4 sm:py-[18px]">
              <span className="hidden h-8 w-8 items-center justify-center rounded-lg bg-slate-50 text-xs font-bold text-slate-400 group-hover:bg-blue-50 group-hover:text-blue-700 sm:flex">{String(featureIndex + 1).padStart(2, '0')}</span>
              <div className="flex items-center gap-2.5"><span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-blue-50 text-blue-700 sm:hidden"><Icon size={15} /></span><h3 className="text-sm font-bold text-slate-900">{name}</h3>{badge && <span className="rounded-full border border-sky-200 bg-sky-50 px-2 py-0.5 text-[9px] font-bold uppercase tracking-wide text-sky-700">{badge}</span>}</div>
              <p className="text-sm leading-6 text-slate-600 sm:col-span-1">{description}</p>
              <button type="button" aria-label={`Open ${name}`} title={`Open ${name}`} onClick={() => navigate(user ? path : '/login')} className="flex h-8 w-8 items-center justify-center justify-self-end rounded-full text-blue-400 transition hover:bg-blue-100 hover:text-blue-700 group-hover:translate-x-1 group-hover:text-blue-700"><ArrowRight size={15} /></button>
            </article>)}
          </div>
        </section>)}
      </div>
    </div>

    <section className="px-5 pb-16 sm:px-8">
      <div className="mx-auto flex max-w-7xl flex-col items-start justify-between gap-6 rounded-[1.75rem] bg-gradient-to-r from-blue-700 via-blue-600 to-sky-500 px-6 py-9 text-white shadow-[0_22px_70px_-32px_rgba(37,99,235,.55)] sm:flex-row sm:items-center sm:px-10">
        <div><p className="flex items-center gap-2 text-xs font-extrabold uppercase tracking-[.16em] text-blue-100"><Workflow size={15} /> One connected platform</p><h2 className="mt-3 text-2xl font-extrabold tracking-tight sm:text-3xl">See how the work connects.</h2><p className="mt-2 text-sm leading-6 text-blue-50">Explore the connected workflow or open the workspace for your team.</p></div>
        <div className="flex flex-wrap gap-3"><Link to="/solutions" className="rounded-xl border border-white/40 bg-white/10 px-4 py-3 text-sm font-bold text-white transition hover:bg-white/20">Explore solutions</Link><button onClick={() => navigate(user ? workspace : '/login')} className="rounded-xl bg-white px-4 py-3 text-sm font-bold text-blue-700 shadow-sm transition hover:-translate-y-0.5">Open workspace <ArrowRight className="ml-1 inline" size={15} /></button></div>
      </div>
      <p className="mx-auto mt-4 flex max-w-7xl items-center gap-2 text-center text-xs text-slate-500"><Plane size={14} className="text-blue-600" /> Travel booking and low-cost travel are sandbox flows; live ticket purchases are disabled.</p>
    </section>

    <footer className="border-t border-blue-100 bg-white px-5 py-6 sm:px-8"><div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4"><BrandMark size="sm" onClick={() => navigate('/home')} /><span className="text-xs text-slate-500">TrainerSync · Clahan Technologies</span><div className="flex gap-4"><Link to="/solutions" className="text-sm font-semibold text-slate-600 hover:text-blue-700">Solutions</Link><Link to="/home" className="text-sm font-semibold text-blue-700 hover:text-blue-900">Home</Link></div></div></footer>
  </main>
}
