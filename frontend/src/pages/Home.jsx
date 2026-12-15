// Home.jsx – TrainerSync · Clahan Technologies
// Professional SaaS Operations Home Page
// Uses: lucide-react, react-router-dom, inline styles only (Tailwind-free for portability)

import { useState, useEffect, Fragment } from 'react'
import PropTypes from 'prop-types'
import { useNavigate } from 'react-router-dom'
import BrandMark from '../components/BrandMark'
import {
  ArrowRight, CheckCircle, Play, Pause, Reply, Search,
  Brain,
  Filter, Send, Calendar, Sparkles,
  Inbox, FileText, UserCheck, PhoneCall,
  Layers,
  MailCheck,
  LayoutDashboard, Users, User, Workflow, BookOpen, ClipboardCheck,
  Plane, Receipt, ChevronLeft, ChevronRight, ShieldCheck,
  Mail, MessageCircle, Bus, Car
} from 'lucide-react'

// ─── Design Tokens ───────────────────────────────────────────
const T = {
  // Neutrals
  bg: '#FFFFFF',
  surface: '#FFFFFF',
  border: '#E5E8EE',
  borderLight: '#F0F2F5',
  // Text
  textPrimary: '#0D1117',
  textSecondary: '#5A6478',
  textMuted: '#9CA3B4',
  // Brand
  brand: '#2563eb',
  brandDark: '#1d4ed8',
  brandLight: '#eff6ff',
  brandMid: '#3b82f6',
  // Accents
  sky: '#2563EB',
  skyLight: '#DBEAFE',
  teal: '#1D4ED8',
  tealLight: '#DBEAFE',
  violet: '#3B82F6',
  violetLight: '#DBEAFE',
  pink: '#60A5FA',
  pinkLight: '#EFF6FF',
  amber: '#1E40AF',
  amberLight: '#DBEAFE',
  green: '#2563EB',
  greenLight: '#DBEAFE',
  red: '#DC2626',
  redLight: '#FEE2E2',
  orange: '#EA580C',
  orangeLight: '#FFEDD5',
  // Shadows
  shadow: '0 1px 3px rgba(0,0,0,0.06), 0 1px 2px rgba(0,0,0,0.04)',
  shadowMd: '0 4px 12px rgba(0,0,0,0.07), 0 1px 3px rgba(0,0,0,0.04)',
  shadowLg: '0 12px 32px rgba(0,0,0,0.09), 0 2px 6px rgba(0,0,0,0.04)',
  shadowXl: '0 24px 56px rgba(0,0,0,0.1), 0 4px 12px rgba(0,0,0,0.05)',
}

// ─── Inline CSS ───────────────────────────────────────────────
const CSS = `
  @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Plus+Jakarta+Sans:wght@600;700;800&family=JetBrains+Mono:wght@400;500&display=swap');

  .home-page, .home-page *, .home-page *::before, .home-page *::after { box-sizing: border-box; }
  html { scroll-behavior: smooth; }
  .home-page { font-family: 'Inter', system-ui, sans-serif; background: ${T.bg}; color: ${T.textPrimary}; overflow-x: hidden; }
  .home-page h1, .home-page h2, .home-page h3, .home-page h4, .home-page h5, .home-page h6 { font-family: 'Plus Jakarta Sans', system-ui, sans-serif; }

  .home-page ::selection { background: ${T.brandLight}; color: ${T.brand}; }

  /* scrollbar */
  html { scrollbar-width: thin; scrollbar-color: #94A3B8 #EDF2F7; }
  ::-webkit-scrollbar { width: 10px; height: 10px; }
  ::-webkit-scrollbar-track { background: #EDF2F7; }
  ::-webkit-scrollbar-thumb { background: #94A3B8; border: 2px solid #EDF2F7; border-radius: 999px; }
  ::-webkit-scrollbar-thumb:hover { background: #64748B; }

  /* animations */
  @keyframes fadeUp   { from { opacity:0; transform:translateY(20px); } to { opacity:1; transform:translateY(0); } }
  @keyframes fadeIn   { from { opacity:0; } to { opacity:1; } }
  @keyframes slideLeft{ from { opacity:0; transform:translateX(-20px); } to { opacity:1; transform:translateX(0); } }
  @keyframes slideRight{from { opacity:0; transform:translateX(20px); } to { opacity:1; transform:translateX(0); } }
  @keyframes scaleIn  { from { opacity:0; transform:scale(0.95); } to { opacity:1; transform:scale(1); } }
  @keyframes ping     { 0%{transform:scale(1);opacity:0.7} 100%{transform:scale(2);opacity:0} }
  /* Ticker animation removed */
  @keyframes workflowAccent {
    0%, 12% { transform: scaleX(1); opacity: 1; }
    18%, 100% { transform: scaleX(0.16); opacity: 0.28; }
  }
  @keyframes pulse2   { 0%,100%{opacity:1} 50%{opacity:0.5} }
  @keyframes shimmer  { 0%{background-position:-400px 0} 100%{background-position:400px 0} }
  @keyframes floatUp  { 0%,100%{transform:translateY(0)} 50%{transform:translateY(-6px)} }
  @keyframes barFill  { from{width:0} to{width:var(--w)} }
  @keyframes countUp  { from{opacity:0;transform:translateY(6px)} to{opacity:1;transform:translateY(0)} }
  @keyframes borderAnim { 0%{border-color:${T.brand}40} 50%{border-color:${T.brand}} 100%{border-color:${T.brand}40} }
  @keyframes dotBlink { 0%,100%{opacity:1} 50%{opacity:0.2} }
  @keyframes workflowCardRun {
    0%, 12% {
      border-color: var(--workflow-color);
      background-color: rgba(255,255,255,0.98);
      box-shadow: 0 0 0 4px var(--workflow-glow), 0 0 0 7px var(--workflow-color);
      transform: scale(1.015);
    }
    18%, 100% {
      border-color: var(--workflow-ring);
      background-color: rgba(255,255,255,0.94);
      box-shadow: 0 0 0 4px var(--workflow-soft), 0 0 0 7px var(--workflow-ring);
      transform: scale(1);
    }
  }
  @keyframes workflowIconRun {
    0%, 12% { background: var(--workflow-soft); box-shadow: 0 8px 20px var(--workflow-soft); transform: scale(1.06); }
    18%, 100% { background: ${T.surface}; box-shadow: none; transform: scale(1); }
  }
  @keyframes workflowNumberRun {
    0%, 12% { box-shadow: 0 0 0 6px var(--workflow-soft), 0 8px 18px var(--workflow-soft); transform: scale(1.1); }
    18%, 100% { box-shadow: 0 8px 18px var(--workflow-soft); transform: scale(1); }
  }
  @keyframes workflowConnectorRun {
    0%, 12% { opacity: 1; transform: translateY(-50%) scaleX(1); }
    18%, 100% { opacity: 0.25; transform: translateY(-50%) scaleX(0.35); }
  }
  @keyframes workflowStateRun {
    0%, 12% { box-shadow: 0 6px 16px var(--workflow-soft); transform: translateY(-1px); }
    18%, 100% { box-shadow: none; transform: translateY(0); }
  }
  @keyframes workflowStatusDot {
    0%, 12% { box-shadow: 0 0 0 6px var(--workflow-soft); transform: scale(1.28); }
    18%, 100% { box-shadow: 0 0 0 4px var(--workflow-soft); transform: scale(1); }
  }
  @keyframes workflowMessageIn {
    from { opacity: 0; transform: translateY(10px); }
    to { opacity: 1; transform: translateY(0); }
  }
  @keyframes aiScanLine {
    0% { transform: translateX(-22%); opacity: 0; }
    12% { opacity: 1; }
    50% { opacity: 1; }
    100% { transform: translateX(122%); opacity: 0; }
  }
  @keyframes aiSignalPulse {
    0%, 100% { transform: scale(1); opacity: 0.62; }
    50% { transform: scale(1.08); opacity: 1; }
  }
  @keyframes aiMatchFill {
    0% { width: 18%; }
    42% { width: 76%; }
    100% { width: var(--ai-width); }
  }
  @keyframes previewProgress { from { transform: scaleX(0); } to { transform: scaleX(1); } }
  @keyframes previewSignal { 0%, 100% { opacity: .45; box-shadow: 0 0 0 0 rgba(37,99,235,.22); } 50% { opacity: 1; box-shadow: 0 0 0 6px rgba(37,99,235,0); } }
  @keyframes previewLineDraw { from { transform: scaleY(0); } to { transform: scaleY(1); } }

  .fade-up   { animation: fadeUp  0.6s cubic-bezier(0.22,1,0.36,1) both; }
  .fade-in   { animation: fadeIn  0.5s ease both; }
  .slide-l   { animation: slideLeft  0.6s cubic-bezier(0.22,1,0.36,1) both; }
  .slide-r   { animation: slideRight 0.6s cubic-bezier(0.22,1,0.36,1) both; }
  .scale-in  { animation: scaleIn 0.5s cubic-bezier(0.22,1,0.36,1) both; }
  .float-up  { animation: floatUp 3s ease-in-out infinite; }
  .pulse2    { animation: pulse2 2s ease-in-out infinite; }

  /* Hover states */
  .card-hover { transition: box-shadow 0.2s, transform 0.2s, border-color 0.2s; }
  .card-hover:hover { box-shadow: ${T.shadowLg}; transform: translateY(-2px); border-color: ${T.brand}30; }

  .btn-primary {
    display: inline-flex; align-items: center; gap: 7px;
    background: ${T.brand}; color: #fff; border: none; cursor: pointer;
    font-family: 'Inter', sans-serif; font-size: 16px; font-weight: 600;
    padding: 10px 20px; border-radius: 8px;
    box-shadow: 0 1px 2px rgba(37,99,235,0.18), inset 0 1px 0 rgba(255,255,255,0.12);
    transition: all 0.18s;
  }
  .btn-primary:hover { background: ${T.brandDark}; box-shadow: 0 4px 16px rgba(37,99,235,0.28); transform: translateY(-1px); }
  .btn-primary:active { transform: translateY(0); }

  .btn-secondary {
    display: inline-flex; align-items: center; gap: 7px;
    background: ${T.surface}; color: ${T.textPrimary}; border: 1.5px solid ${T.border};
    cursor: pointer; font-family: 'Inter', sans-serif; font-size: 16px; font-weight: 600;
    padding: 10px 20px; border-radius: 8px;
    transition: all 0.18s;
  }
  .btn-secondary:hover { border-color: ${T.brand}; color: ${T.brand}; background: ${T.brandLight}; transform: translateY(-1px); }

  .nav-link {
    font-size: 14.5px; font-weight: 500; color: ${T.textSecondary};
    text-decoration: none; padding: 5px 10px; border-radius: 6px;
    transition: all 0.15s;
  }
  .nav-link:hover { color: ${T.textPrimary}; background: ${T.borderLight}; }

  .badge {
    display: inline-flex; align-items: center; gap: 4px;
    font-size: 12.5px; font-weight: 600; padding: 2px 8px;
    border-radius: 100px; letter-spacing: 0.01em;
  }

  /* Status dots */
  .dot-green { width:7px; height:7px; border-radius:50%; background:#22C55E; display:inline-block; flex-shrink:0; }
  .dot-amber { width:7px; height:7px; border-radius:50%; background:#F59E0B; display:inline-block; flex-shrink:0; }
  .dot-blue  { width:7px; height:7px; border-radius:50%; background:${T.brand}; display:inline-block; flex-shrink:0; }
  .dot-red   { width:7px; height:7px; border-radius:50%; background:#EF4444; display:inline-block; flex-shrink:0; }
  .dot-gray  { width:7px; height:7px; border-radius:50%; background:#9CA3AF; display:inline-block; flex-shrink:0; }

  /* Live ping */
  .live-ping { position:relative; display:inline-flex; }
  .live-ping::before {
    content:''; position:absolute; inset:-2px; border-radius:50%;
    background:${T.brand}; animation: ping 1.5s ease-out infinite; opacity:0.24;
  }

  /* Ticker CSS removed for reduced bundle size */

  /* First screen: navigation + hero */
  .hero-stage {
    min-height: 100svh;
    padding-top: 56px;
    display: grid;
    grid-template-rows: auto;
    overflow: visible;
    background:
      radial-gradient(ellipse at 78% 42%, rgba(37,99,235,0.10), transparent 35%),
      radial-gradient(ellipse at 18% 14%, rgba(147,197,253,0.22), transparent 38%),
      linear-gradient(120deg, #FFFFFF 0%, #F8FBFF 58%, #EFF6FF 100%);
  }
  .hero-main {
    width: 100%;
    max-width: 1440px;
    margin: 0 auto;
    padding: 72px 32px 42px;
    display: flex;
    align-items: center;
    min-height: 0;
  }
  .hero-grid {
    width: 100%;
    display: grid;
    grid-template-columns: minmax(0, 0.9fr) minmax(0, 1.1fr);
    gap: clamp(28px, 3vw, 52px);
    align-items: center;
  }
  .hero-grid > * { min-width: 0; }
  .hero-copy { min-width: 0; }
  .hero-image-panel {
    display: flex;
    flex-direction: column;
    min-height: clamp(620px, 72vh, 760px);
    position: relative;
    overflow: visible;
    border: 3px solid rgba(147,197,253,.72);
    border-radius: 28px;
    padding: 22px;
    background:
      radial-gradient(ellipse at 75% 20%, rgba(191,219,254,.5), transparent 42%),
      linear-gradient(90deg, rgba(37,99,235,.045) 1px, transparent 1px),
      linear-gradient(rgba(37,99,235,.045) 1px, transparent 1px),
      linear-gradient(145deg, #FFFFFF, #F4F8FF 80%);
    background-size: auto, 40px 40px, 40px 40px, auto;
    box-shadow: 0 24px 64px rgba(37,99,235,.12), inset 0 1px 0 rgba(255,255,255,.9);
    isolation: isolate;
  }
  .hero-scene { position:relative; width:100%; height:clamp(620px,74vh,780px); min-height:clamp(620px,74vh,780px); perspective:1500px; isolation:isolate; overflow:visible; }
  .hero-person { position:absolute; inset:0; width:100%; height:100%; object-fit:cover; object-position:61% center; border-radius:34px; box-shadow:0 30px 75px rgba(30,64,175,.2); }
  .hero-scene::after { content:''; position:absolute; inset:0; z-index:1; border-radius:34px; pointer-events:none; background:linear-gradient(90deg,rgba(245,249,255,.94) 0%,rgba(245,249,255,.44) 38%,rgba(37,99,235,.04) 76%),linear-gradient(0deg,rgba(29,78,216,.13),transparent 45%); }
  .hero-image-panel { position:absolute; z-index:2; left:2%; top:26%; width:92%; height:72%; min-height:0; padding:17px 19px; border:2px solid rgba(255,255,255,.96); border-radius:25px; background:rgba(255,255,255,.98); box-shadow:0 24px 58px rgba(30,64,175,.2),0 0 0 1px rgba(37,99,235,.13),inset 0 1px 0 #fff; backdrop-filter:blur(8px); transform-style:preserve-3d; animation:dashboardDrift 8s ease-in-out infinite; }
  .hero-floating-match { position:absolute; z-index:4; left:2%; right:auto; top:4%; display:grid; gap:5px; width:204px; padding:15px 16px; border:1px solid rgba(255,255,255,.98); border-radius:18px; color:#16233A; background:rgba(255,255,255,.98); box-shadow:0 14px 34px rgba(30,64,175,.16); backdrop-filter:blur(8px); transform:translateZ(82px) rotateY(-4deg); animation:floatUp 5.2s ease-in-out infinite; }
  .hero-floating-match-label { display:flex; align-items:center; gap:7px; color:#2563EB; font-size:9px; font-weight:800; text-transform:uppercase; letter-spacing:.07em; }
  .hero-floating-match strong { font-size:13px; line-height:1.3; }
  .hero-floating-match small { color:#64748B; font-size:10px; }
  .hero-floating-match-bar { height:5px; margin-top:3px; overflow:hidden; border-radius:999px; background:#DBEAFE; }
  .hero-floating-match-bar i { display:block; width:84%; height:100%; border-radius:inherit; background:linear-gradient(90deg,#60A5FA,#2563EB); animation:previewProgress 1.2s ease-out both; }
  .preview-search { display:flex; align-items:center; gap:8px; width:min(210px,34%); height:31px; margin-left:auto; padding:0 9px; border:1px solid #D8E6FB; border-radius:10px; color:#64748B; background:rgba(255,255,255,.88); box-shadow:0 4px 12px rgba(37,99,235,.07); font-size:8px; white-space:nowrap; }
  .preview-search svg { flex:0 0 auto; color:#2563EB; }
  .preview-search kbd { margin-left:auto; padding:2px 4px; border:1px solid #E2E8F0; border-radius:4px; color:#94A3B8; background:#F8FAFC; font:inherit; }
  .preview-topbar {
    height: 42px;
    display: flex;
    align-items: center;
    gap: 9px;
    padding: 0 0 6px;
    border-bottom: 1px solid rgba(148,163,184,.26);
    background: transparent;
  }
  .preview-brand-icon {
    width: 26px;
    height: 26px;
    display: grid;
    place-items: center;
    color: #1D4ED8;
    background: transparent;
  }
  .preview-heading { display: grid; gap: 3px; }
  .preview-heading strong { color: #111827; font-size: 12px; font-weight: 750; letter-spacing: -.01em; }
  .preview-heading span { color: #718096; font-size: 10px; }
  .preview-demo-label {
    margin-left: auto;
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 4px 0 4px 10px;
    border-left: 1px solid rgba(148,163,184,.32);
    color: #61728A;
    background: transparent;
    font-size: 9px;
    font-weight: 700;
    letter-spacing: .025em;
  }
  .preview-demo-label i { width: 6px; height: 6px; border-radius: 50%; background: #3B82F6; animation: previewSignal 2.6s ease-in-out infinite; }
  .preview-body { display: grid; flex: 1; min-height: 0; grid-template-rows: auto auto minmax(154px, 1fr); align-content: stretch; gap: 6px; padding: 4px 0 6px; }
  .preview-request-card {
    position: relative;
    overflow: hidden;
    padding: 12px 0 10px;
    border-bottom: 1px solid rgba(148,163,184,.28);
    background: transparent;
  }
  .preview-request-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
  .preview-overline { display: block; margin-bottom: 6px; color: #475569; font-size: 9px; font-weight: 800; letter-spacing: .1em; }
  .preview-request-heading h3 { margin: 0; color: #111827; font-size: clamp(21px,2.2vw,27px); font-weight: 800; letter-spacing: -.045em; }
  .preview-status { display: inline-flex; align-items: center; gap: 7px; padding: 5px 0 5px 10px; border-left: 2px solid #2563EB; color: #1D4ED8; background: transparent; font-size: 9px; font-weight: 700; white-space: nowrap; }
  .preview-status i { width: 6px; height: 6px; border-radius: 50%; background: ${T.brand}; animation: previewSignal 2.4s ease-in-out infinite; }
  .preview-request-meta { display: grid; grid-template-columns: 1.2fr 1fr 1fr; gap: 10px; margin-top: 8px; }
  .preview-request-meta div { display: grid; gap: 4px; }
  .preview-request-meta span { color: #64748B; font-size: 8px; font-weight: 800; letter-spacing: .08em; }
  .preview-request-meta strong { color: #26364C; font-size: 10px; font-weight: 700; }
  .preview-journey { padding: 8px 0 3px; }
  .preview-journey-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
  .preview-journey-head strong { color: #253248; font-size: 11px; font-weight: 750; }
  .preview-journey-head span { color: #52647D; font-size: 9px; }
  .preview-journey-head b { color: #1D4ED8; font-size: 10px; }
  .preview-journey-track { position: relative; display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); }
  .preview-journey-track::before, .preview-journey-track::after { content: ''; position: absolute; top: 11px; left: 10%; right: 10%; height: 1px; }
  .preview-journey-track::before { background: #C9D6E8; }
  .preview-journey-track::after { right: 30%; transform-origin: left; background: linear-gradient(90deg, #2563EB, #60A5FA); animation: previewProgress 1.2s cubic-bezier(.2,.8,.2,1) both; }
  .preview-journey-step { position: relative; z-index: 1; display: grid; justify-items: center; gap: 6px; color: #8A96A8; text-align: center; }
  .preview-journey-step > span { display: grid; place-items: center; width: 25px; height: 25px; border: 0; border-radius: 50%; color: #94A3B8; background: transparent; }
  .preview-journey-step > span svg { animation: scaleIn .38s cubic-bezier(.2,.8,.2,1) both; }
  .preview-journey-step:nth-child(2) > span svg { animation-delay: .1s; }
  .preview-journey-step:nth-child(3) > span svg { animation-delay: .2s; }
  .preview-journey-step:nth-child(4) > span svg { animation-delay: .3s; }
  .preview-journey-step:nth-child(5) > span svg { animation-delay: .4s; }
  .preview-journey-step > small { font-size: 8.5px; white-space: nowrap; }
  .preview-journey-step.complete > span { color: #2563EB; }
  .preview-journey-step.complete { color: #53647C; }
  .preview-journey-step.current > span { width: 29px; height: 29px; color: #1D4ED8; background: #E7F0FF; box-shadow: 0 0 0 4px rgba(231,240,255,.72); animation: previewSignal 2.5s ease-in-out infinite; }
  .preview-journey-step.current { color: #1D4ED8; font-weight: 700; }
  .preview-lower-grid { display: grid; grid-template-columns: minmax(0, 1.16fr) minmax(180px, .84fr); gap: 18px; min-height: 154px; padding-top: 4px; }
  .preview-match-card { min-width: 0; padding: 0; background: transparent; }
  .preview-next-card { position: relative; align-self: center; min-width: 0; padding: 8px 0 8px 20px; border-left: 3px solid #2563EB; background: linear-gradient(90deg, rgba(219,234,254,.58), rgba(239,246,255,0) 100%); }
  .preview-next-card::after { content: ''; position: absolute; top: 0; bottom: 0; left: -3px; width: 3px; background: #60A5FA; transform-origin: top; animation: previewLineDraw 1.1s ease-out both; }
  .preview-card-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 7px; }
  .preview-card-head strong { color: #1B2738; font-size: 11px; font-weight: 750; }
  .preview-card-head > span { color: #465D7A; font-size: 9px; font-weight: 650; white-space: nowrap; }
  .preview-trainer-row { display: flex; align-items: center; gap: 9px; min-height: 34px; border-top: 1px solid rgba(148,163,184,.23); animation: storyRowIn .55s cubic-bezier(.2,.8,.2,1) both; }
  .preview-trainer-row:nth-of-type(2) { animation-delay: .1s; }
  .preview-trainer-row:nth-of-type(3) { animation-delay: .2s; }
  .preview-avatar { width: 24px; height: 24px; display: grid; place-items: center; flex: 0 0 auto; border: 1px solid rgba(191,214,248,.8); border-radius: 50%; color: #1D4ED8; background: rgba(255,255,255,.76); }
  .preview-trainer-row .preview-avatar svg { animation: scaleIn .45s cubic-bezier(.2,.8,.2,1) both; }
  .preview-trainer-details { display: grid; gap: 3px; min-width: 0; }
  .preview-trainer-details strong { color: #26364C; font-size: 10px; font-weight: 700; }
  .preview-trainer-details small { overflow: hidden; color: #64748B; font-size: 8.5px; text-overflow: ellipsis; white-space: nowrap; }
  .preview-score { display: grid; justify-items: end; gap: 4px; margin-left: auto; color: #1D4ED8; font-size: 9px; font-weight: 800; }
  .preview-score i { display: block; width: 42px; height: 2px; overflow: hidden; background: #D7E1EF; }
  .preview-score i::after { content: ''; display: block; width: var(--score); height: 100%; border-radius: inherit; background: #3B82F6; transform-origin: left; animation: previewProgress .9s cubic-bezier(.2,.8,.2,1) both; }
  .preview-trainer-row:nth-of-type(2) .preview-score i::after { animation-delay: .14s; }
  .preview-trainer-row:nth-of-type(3) .preview-score i::after { animation-delay: .28s; }
  .preview-next-kicker { display: flex; align-items: center; gap: 6px; margin: 1px 0 12px; color: #1D4ED8; font-size: 8px; font-weight: 800; letter-spacing: .1em; }
  .preview-next-kicker i { width: 6px; height: 6px; border-radius: 50%; background: #2563EB; }
  .preview-next-card h4 { margin: 0 0 6px; color: #172338; font-size: 15px; font-weight: 800; letter-spacing: -.03em; }
  .preview-next-card p { margin: 0; color: #4B5F79; font-size: 9px; line-height: 1.55; }
  .preview-next-divider { height: 1px; margin: 12px 0 10px; background: #E1EAF6; }
  .preview-next-foot { display: flex; align-items: center; gap: 7px; color: #33465F; font-size: 8.5px; font-weight: 650; }
  .preview-next-foot > span { display: grid; place-items: center; width: 21px; height: 21px; border-radius: 50%; color: #1D4ED8; background: rgba(219,234,254,.8); }
  .preview-next-foot small { display: block; margin-top: 2px; color: #8A96A8; font-size: 7px; font-weight: 500; }

  .feature-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 18px;
  }
  .feature-card-inner {
    height: 100%;
    overflow: hidden;
    position: relative;
  }
  .feature-card-inner::before {
    content: '';
    position: absolute;
    top: 0;
    left: 24px;
    width: 40px;
    height: 4px;
    border-radius: 999px;
    background: var(--feature-color);
  }

  /* End-to-end operations feature carousel. */
  .problem-solution-band { padding: 24px 24px; background: #FFFFFF; border-bottom: 1px solid #E5EAF2; }
  .problem-solution-inner { max-width: 1440px; margin: 0 auto; }
  .problem-solution-strip { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
  .problem-solution-card { min-height: 116px; padding: 20px 22px; border: 1px solid #DCEBFF; border-left: 5px solid #BFDBFE; border-radius: 14px; background: #fff; }
  .problem-solution-card.solution { border-left-color: #2563EB; background: linear-gradient(110deg,#EFF6FF,#fff 70%); }
  .problem-solution-card strong { display: block; margin-bottom: 8px; color: #2563EB; font-size: 10px; font-weight: 800; letter-spacing: .1em; }
  .problem-solution-card p { margin: 0; color: #475569; font-size: 13px; line-height: 1.65; }
  .product-stories { position: relative; }
  .product-story {
    --story-color: ${T.brand};
    --story-soft: ${T.brandLight};
    --story-outline: #BFDBFE;
    position: relative;
    display: flex;
    flex-direction: column;
    gap: 17px;
    height: 100%;
    min-height: 596px;
    padding: 25px 23px 20px;
    border: 3px solid var(--story-outline);
    border-radius: 24px;
    background: linear-gradient(145deg, #FFFFFF 48%, var(--story-soft) 175%);
    box-shadow: 0 14px 36px rgba(37,99,235,.08), inset 0 1px 0 #fff;
    transition: transform .25s ease, box-shadow .25s ease;
    overflow: hidden;
  }
  .product-story:hover { transform: translateY(-4px); box-shadow: 0 24px 54px rgba(37,99,235,.14), inset 0 1px 0 #fff; }
  .product-story::before { content: ''; position: absolute; top: 0; left: 25px; width: 64px; height: 7px; border-radius: 0 0 999px 999px; background: var(--story-color); }
  .story-copy { position: relative; z-index: 1; }
  .story-eyebrow { display: inline-flex; align-items: center; gap: 8px; margin-bottom: 12px; color: var(--story-color); font-size: 10px; font-weight: 800; letter-spacing: .1em; text-transform: uppercase; }
  .story-eyebrow b { display: inline-grid; place-items: center; width: 29px; height: 29px; border-radius: 10px; background: var(--story-soft); font-size: 10px; letter-spacing: 0; }
  .story-copy h3 { margin: 0 0 9px; color: #111827; font-size: clamp(20px, 1.8vw, 23px); line-height: 1.18; letter-spacing: -.035em; }
  .story-copy > p { display:-webkit-box; -webkit-line-clamp:4; -webkit-box-orient:vertical; overflow:hidden; margin: 0 0 13px; color: #5A6478; font-size: 12px; line-height: 1.55; }
  .story-points { display: grid; gap: 7px; margin: 0; padding: 0; list-style: none; }
  .story-points li { display: flex; align-items: flex-start; gap: 8px; color: #334155; font-size: 11px; line-height: 1.4; }
  .story-points svg { flex: 0 0 auto; margin-top: 1px; color: var(--story-color); }
  .story-visual { min-width: 0; position: relative; margin-top:auto; padding: 13px; border: 1.5px solid var(--story-outline); border-radius: 17px; background: linear-gradient(145deg, #FFFFFF, var(--story-soft) 160%); box-shadow: inset 0 1px 0 #fff, 0 10px 24px rgba(30,64,175,.07); transition: transform .25s ease, box-shadow .25s ease; }
  .product-story:hover .story-visual { transform: translateY(-2px); box-shadow: inset 0 1px 0 #fff, 0 16px 30px rgba(30,64,175,.1); }
  .story-visual::before { content: ''; position: absolute; top: 0; left: 17px; width: 38px; height: 4px; border-radius: 0 0 999px 999px; background: var(--story-color); }
  .story-window { overflow: hidden; border: 1px solid #E2E8F0; border-radius: 13px; background: #fff; box-shadow: 0 8px 24px rgba(15,23,42,.06); }
  .story-window-head { display: flex; flex-direction:column; align-items:flex-start; justify-content:center; gap:3px; min-height: 47px; padding: 0 12px; border-bottom: 1px solid #EEF2F7; }
  .story-window-head strong { color: #1E293B; font-size: 10px; }
  .story-window-head span { color: #64748B; font-size: 8px; }
  .story-window-body { display: grid; gap: 0; padding: 2px 11px 7px; }
  .story-data-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 8px; min-height: 42px; border-bottom: 1px solid #F1F5F9; animation: storyRowIn .45s cubic-bezier(.2,.8,.2,1) both; }
  .story-data-row:nth-child(2) { animation-delay: .08s; }
  .story-data-row:nth-child(3) { animation-delay: .16s; }
  @keyframes storyRowIn { from { opacity: 0; transform: translateY(7px); } to { opacity: 1; transform: translateY(0); } }
  .story-data-row:last-child { border-bottom: 0; }
  .story-data-main { display: flex; align-items: center; gap: 9px; min-width: 0; }
  .story-data-icon { display: grid; place-items: center; flex: 0 0 auto; width: 25px; height: 25px; border-radius: 8px; color: var(--story-color); background: var(--story-soft); }
  .story-data-copy { display: grid; gap: 3px; min-width: 0; }
  .story-data-copy strong { overflow: hidden; color: #334155; font-size: 9px; text-overflow: ellipsis; white-space: nowrap; }
  .story-data-copy small { color: #94A3B8; font-size: 7px; }
  .story-data-status { padding: 4px 6px; border-radius: 999px; color: var(--story-color); background: var(--story-soft); font-size: 7px; font-weight: 800; white-space: nowrap; }
  .story-score { display: flex; align-items: center; gap: 7px; color: #2563EB; font-size: 9px; font-weight: 800; }
  .story-score i { display: block; width: 52px; height: 5px; overflow: hidden; border-radius: 999px; background: #E2E8F0; }
  .story-score i::after { content: ''; display: block; height: 100%; width: var(--score); border-radius: inherit; background: linear-gradient(90deg, #60A5FA, #2563EB); animation: storyScoreIn .9s cubic-bezier(.2,.8,.2,1) both; transform-origin: left; }
  @keyframes storyScoreIn { from { transform: scaleX(.15); } to { transform: scaleX(1); } }
  .story-bottom-note { display: flex; align-items: center; gap: 7px; margin: 7px 2px 0; color: #64748B; font-size: 8px; line-height:1.35; }
  .story-bottom-note svg { color: var(--story-color); }
  @media(max-width:800px) {
    .problem-solution-strip { grid-template-columns: 1fr; }
  }
  @media(max-width:480px) { .product-story { min-height:0; padding:22px 18px 17px; } }
  @media(prefers-reduced-motion: reduce) { .story-score i::after, .story-data-row { animation: none; } .story-visual, .product-story { transition: none; } }

  /* Full-page feature chapters replace the tiny auto-rotating cards. */
  @keyframes storyLiftIn { from { opacity:0; transform:translateY(28px) rotateX(2deg); } to { opacity:1; transform:translateY(0) rotateX(0); } }
  @keyframes dashboardDrift { 0%,100% { transform:perspective(1500px) rotateY(-8deg) rotateX(2deg) translateY(0); } 50% { transform:perspective(1500px) rotateY(-6deg) rotateX(1deg) translateY(-9px); } }
  .product-stories { display:grid; gap:34px; }
  .product-story { display:grid; grid-template-columns:minmax(0,.88fr) minmax(0,1.12fr); align-items:center; gap:clamp(28px,5vw,76px); height:auto; min-height:430px; padding:clamp(34px,4.8vw,64px); border-radius:30px; animation:storyLiftIn .78s cubic-bezier(.2,.8,.2,1) both; }
  .product-story:nth-child(even) { grid-template-columns:minmax(0,1.12fr) minmax(0,.88fr); }
  .product-story:nth-child(even) .story-copy { order:2; }
  .product-story:nth-child(even) .story-visual { order:1; }
  .product-story:nth-child(2) { animation-delay:.08s; }
  .product-story:nth-child(3) { animation-delay:.16s; }
  .product-story:nth-child(4) { animation-delay:.24s; }
  .product-story:nth-child(5) { animation-delay:.32s; }
  .product-story:nth-child(6) { animation-delay:.4s; }
  .feature-tour { display:grid; grid-template-columns:minmax(250px,.72fr) minmax(0,1.28fr); gap:28px; align-items:stretch; margin:0 0 34px; padding:clamp(24px,3.2vw,42px); border:2px solid #BFDBFE; border-radius:30px; background:radial-gradient(ellipse at 90% 0%,rgba(191,219,254,.42),transparent 48%),linear-gradient(140deg,#fff,#F5F9FF 75%); box-shadow:0 22px 58px rgba(37,99,235,.09),inset 0 1px 0 #fff; }
  .feature-tour-nav { display:grid; align-content:center; gap:8px; }
  .feature-tour-kicker { display:flex; align-items:center; gap:8px; margin-bottom:8px; color:#2563EB; font-size:11px; font-weight:800; letter-spacing:.12em; text-transform:uppercase; }
  .feature-tour-nav h3 { margin:0 0 10px; color:#0F172A; font-size:clamp(23px,2.5vw,32px); line-height:1.12; letter-spacing:-.04em; }
  .feature-tour-nav p { margin:0 0 15px; color:#64748B; font-size:13px; line-height:1.6; }
  .feature-tour-tab { width:100%; display:flex; align-items:center; gap:11px; padding:10px 12px; border:1px solid transparent; border-radius:12px; background:transparent; color:#475569; text-align:left; cursor:pointer; font:inherit; transition:background .2s ease,border-color .2s ease,transform .2s ease,color .2s ease; }
  .feature-tour-tab:hover { background:#fff; border-color:#DBEAFE; transform:translateX(3px); }
  .feature-tour-tab.is-active { border-color:var(--tour-outline); background:#fff; color:#0F172A; box-shadow:0 5px 16px rgba(37,99,235,.08); }
  .feature-tour-tab b { display:grid; place-items:center; width:30px; height:30px; flex:0 0 auto; border-radius:10px; color:var(--tour-color); background:var(--tour-soft); font-size:10px; }
  .feature-tour-tab span { font-size:12px; font-weight:750; }
  .feature-tour-controls { display:flex; align-items:center; gap:12px; margin-top:10px; color:#64748B; font-size:11px; }
  .feature-tour-toggle { display:inline-flex; align-items:center; gap:7px; padding:8px 11px; border:1px solid #BFDBFE; border-radius:999px; background:#fff; color:#1D4ED8; font:inherit; font-weight:750; cursor:pointer; }
  .feature-tour-toggle:hover { background:#EFF6FF; }
  .feature-tour-preview { position:relative; display:flex; flex-direction:column; justify-content:center; min-height:430px; padding:clamp(18px,3vw,34px); overflow:hidden; border:2px solid var(--tour-outline); border-radius:24px; background:linear-gradient(145deg,#fff,var(--tour-soft) 145%); box-shadow:0 18px 42px rgba(15,23,42,.1),inset 0 1px 0 #fff; transform-style:preserve-3d; animation:featurePreviewFloat 6s ease-in-out infinite; }
  @keyframes featurePreviewFloat { 0%,100% { transform:perspective(1400px) rotateY(-1.5deg) translateY(0); } 50% { transform:perspective(1400px) rotateY(1deg) translateY(-6px); } }
  .feature-tour-preview::before { content:''; position:absolute; top:0; left:28px; width:72px; height:7px; border-radius:0 0 999px 999px; background:var(--tour-color); }
  .feature-tour-preview-head { display:flex; align-items:center; justify-content:space-between; gap:12px; margin-bottom:23px; }
  .feature-tour-preview-title { display:flex; align-items:center; gap:12px; color:#0F172A; font-size:15px; font-weight:800; }
  .feature-tour-preview-title i { display:grid; place-items:center; width:42px; height:42px; border:1px solid var(--tour-outline); border-radius:13px; background:var(--tour-soft); color:var(--tour-color); font-style:normal; }
  .feature-tour-preview-head small { color:#64748B; font-size:10px; font-weight:750; letter-spacing:.08em; text-transform:uppercase; }
  .feature-tour-records { display:grid; gap:11px; }
  .feature-tour-record { display:flex; align-items:center; justify-content:space-between; gap:14px; min-height:66px; padding:12px 14px; border:1px solid rgba(148,163,184,.2); border-left:4px solid var(--tour-color); border-radius:14px; background:rgba(255,255,255,.88); box-shadow:0 8px 22px rgba(30,64,175,.06); animation:featureRecordIn .45s cubic-bezier(.2,.8,.2,1) both; }
  .feature-tour-record:nth-child(2) { animation-delay:.08s; }
  .feature-tour-record:nth-child(3) { animation-delay:.16s; }
  @keyframes featureRecordIn { from { opacity:0; transform:translateY(11px) scale(.985); } to { opacity:1; transform:translateY(0) scale(1); } }
  .feature-tour-record-main { display:flex; align-items:center; gap:11px; min-width:0; }
  .feature-tour-record-icon { display:grid; place-items:center; width:34px; height:34px; flex:0 0 auto; border-radius:11px; color:var(--tour-color); background:var(--tour-soft); }
  .feature-tour-record-copy { display:grid; gap:4px; min-width:0; }
  .feature-tour-record-copy strong { overflow:hidden; color:#1E293B; font-size:12px; text-overflow:ellipsis; white-space:nowrap; }
  .feature-tour-record-copy small { overflow:hidden; color:#64748B; font-size:10px; text-overflow:ellipsis; white-space:nowrap; }
  .feature-tour-record-status { padding:6px 9px; border-radius:999px; background:var(--tour-soft); color:var(--tour-color); font-size:9px; font-weight:800; white-space:nowrap; }
  .feature-tour-progress { height:4px; overflow:hidden; margin-top:22px; border-radius:999px; background:rgba(148,163,184,.2); }
  .feature-tour-progress span { display:block; width:100%; height:100%; border-radius:inherit; background:var(--tour-color); transform:scaleX(0); transform-origin:left; animation:featureTourProgress 6s linear both; }
  .feature-tour.is-paused .feature-tour-progress span { animation-play-state:paused; }
  @keyframes featureTourProgress { to { transform:scaleX(1); } }
  .feature-tour-preview-caption { display:flex; justify-content:space-between; gap:10px; margin-top:11px; color:#64748B; font-size:10px; }
  @media(max-width:800px) { .feature-tour { grid-template-columns:1fr; } .feature-tour-nav { grid-template-columns:repeat(2,minmax(0,1fr)); } .feature-tour-kicker,.feature-tour-nav h3,.feature-tour-nav p,.feature-tour-controls { grid-column:1/-1; } .feature-tour-preview { min-height:340px; } }
  @media(max-width:480px) { .feature-tour { padding:19px; border-radius:23px; } .feature-tour-nav { grid-template-columns:1fr; } .feature-tour-tab { padding:8px 10px; } .feature-tour-preview { min-height:330px; padding:18px; } .feature-tour-record { padding:10px; } .feature-tour-record-copy small { font-size:9px; } .feature-tour-record-status { padding:5px 7px; font-size:8px; } }
  @media(prefers-reduced-motion: reduce) { .feature-tour-preview,.feature-tour-record,.feature-tour-progress span { animation:none; } .feature-tour-preview { transform:none; } }
  .agentic-journey { position:relative; margin-top:52px; padding:clamp(24px,4vw,54px); overflow:hidden; border:2px solid #BFDBFE; border-radius:32px; background:radial-gradient(ellipse at 82% 10%,rgba(191,219,254,.46),transparent 40%),linear-gradient(145deg,#fff 18%,#F1F7FF 100%); box-shadow:0 24px 64px rgba(37,99,235,.1),inset 0 1px 0 #fff; }
  .agentic-journey::before { content:''; position:absolute; top:0; left:42px; width:118px; height:8px; border-radius:0 0 999px 999px; background:#2563EB; }
  .agentic-journey-head { position:relative; display:flex; align-items:flex-end; justify-content:space-between; gap:24px; margin-bottom:28px; }
  .agentic-journey-kicker { display:flex; align-items:center; gap:8px; color:#2563EB; font-size:11px; font-weight:850; letter-spacing:.12em; text-transform:uppercase; }
  .agentic-journey-head h3 { margin:10px 0 8px; color:#0F172A; font-size:clamp(26px,3.4vw,42px); line-height:1.08; letter-spacing:-.045em; }
  .agentic-journey-head p { max-width:690px; margin:0; color:#52627A; font-size:14px; line-height:1.65; }
  .agentic-orchestrator-tag { display:inline-flex; flex:0 0 auto; align-items:center; gap:9px; padding:11px 14px; border:1px solid #BFDBFE; border-radius:999px; background:rgba(255,255,255,.88); color:#1D4ED8; font-size:11px; font-weight:800; box-shadow:0 6px 18px rgba(37,99,235,.08); }
  .agentic-orchestrator-tag i { display:grid; place-items:center; width:31px; height:31px; border-radius:10px; background:#EFF6FF; font-style:normal; }
  .agentic-network { position:relative; margin:4px 0 24px; padding:18px 18px 20px; border:1px solid #D5E6FF; border-radius:22px; background:rgba(255,255,255,.72); }
  .agentic-network-hub { position:relative; z-index:1; display:flex; align-items:center; justify-content:center; gap:9px; width:max-content; max-width:100%; min-height:42px; margin:0 auto; padding:8px 15px; border:1.5px solid #93C5FD; border-radius:999px; background:#EFF6FF; color:#1D4ED8; font-size:11px; font-weight:850; box-shadow:0 7px 18px rgba(37,99,235,.1); }
  .agentic-network-hub svg { flex:0 0 auto; }
  .agentic-network-hub::after { content:''; position:absolute; top:100%; left:50%; width:2px; height:18px; background:#93C5FD; }
  .agentic-network-rows { display:grid; gap:20px; margin-top:18px; }
  .agentic-network-row { position:relative; display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); gap:9px; padding-top:12px; }
  .agentic-network-row::before { content:''; position:absolute; top:0; left:10%; right:10%; height:2px; background:#BFDBFE; }
  .agentic-network-row:first-child::after { content:''; position:absolute; top:100%; left:50%; width:2px; height:20px; background:#93C5FD; }
  .agentic-network-agent { position:relative; display:flex; align-items:center; gap:8px; min-width:0; min-height:44px; padding:9px 10px; border:1px solid #DCEBFF; border-radius:12px; background:rgba(255,255,255,.96); color:#334155; font-size:10px; font-weight:750; line-height:1.25; box-shadow:0 4px 12px rgba(30,64,175,.045); }
  .agentic-network-agent::before { content:''; position:absolute; top:-10px; left:50%; width:1.5px; height:10px; background:#93C5FD; }
  .agentic-network-agent svg { flex:0 0 auto; color:#2563EB; }
  .agentic-network-note { margin:12px 0 0; color:#718096; text-align:center; font-size:10px; line-height:1.5; }
  .agentic-storyboard { display:grid; grid-template-columns:minmax(0,1.25fr) minmax(250px,.75fr); gap:24px; align-items:stretch; }
  .agentic-scene { position:relative; display:flex; flex-direction:column; justify-content:space-between; min-height:355px; padding:clamp(22px,3vw,38px); overflow:hidden; border:2px solid #D5E6FF; border-radius:24px; background:linear-gradient(145deg,rgba(255,255,255,.96),rgba(244,249,255,.94)); box-shadow:0 18px 42px rgba(30,64,175,.08); animation:agenticSceneIn .55s cubic-bezier(.2,.8,.2,1) both; }
  @keyframes agenticSceneIn { from { opacity:0; transform:translateY(12px) scale(.992); } to { opacity:1; transform:translateY(0) scale(1); } }
  .agentic-scene::after { content:''; position:absolute; top:0; bottom:0; left:0; width:5px; background:linear-gradient(#60A5FA,#2563EB); }
  .agentic-scene-top { display:flex; justify-content:space-between; align-items:center; gap:12px; }
  .agentic-stage-label { color:#1D4ED8; font-size:10px; font-weight:850; letter-spacing:.12em; text-transform:uppercase; }
  .agentic-stage-result { display:inline-flex; align-items:center; gap:6px; padding:7px 10px; border-radius:999px; background:#EAFBF3; color:#087443; font-size:10px; font-weight:800; }
  .agentic-scene-content { display:grid; grid-template-columns:92px minmax(0,1fr); align-items:center; gap:22px; margin:26px 0; }
  .agentic-scene-icon { position:relative; display:grid; place-items:center; width:82px; height:82px; border:2px solid #BFDBFE; border-radius:24px; background:linear-gradient(145deg,#fff,#EAF3FF); color:#2563EB; box-shadow:0 13px 30px rgba(37,99,235,.13); animation:agenticIconArrive .7s cubic-bezier(.2,.8,.2,1) both; }
  .agentic-scene-icon::before { content:''; position:absolute; inset:-8px; border:1px solid rgba(59,130,246,.25); border-radius:29px; animation:agenticOrbit 3.6s ease-in-out infinite; }
  @keyframes agenticIconArrive { from { opacity:0; transform:scale(.78) rotate(-8deg); } to { opacity:1; transform:scale(1) rotate(0); } }
  @keyframes agenticOrbit { 0%,100% { transform:scale(.96); opacity:.42; } 50% { transform:scale(1.06); opacity:.9; } }
  .agentic-scene-content h4 { margin:0 0 9px; color:#0F172A; font-size:clamp(21px,2.4vw,30px); line-height:1.12; letter-spacing:-.035em; }
  .agentic-scene-content p { max-width:620px; margin:0; color:#52627A; font-size:13px; line-height:1.65; }
  .agentic-scene-flow { display:flex; align-items:center; gap:10px; flex-wrap:wrap; }
  .agentic-flow-chip { display:inline-flex; align-items:center; gap:7px; min-height:36px; padding:8px 11px; border:1px solid #DCEBFF; border-radius:12px; background:#fff; color:#334155; font-size:10px; font-weight:750; box-shadow:0 5px 14px rgba(30,64,175,.05); animation:agenticChipIn .42s ease both; }
  .agentic-flow-chip:nth-child(2) { animation-delay:.08s; } .agentic-flow-chip:nth-child(3) { animation-delay:.16s; }
  .agentic-flow-chip svg { color:#2563EB; }
  @keyframes agenticChipIn { from { opacity:0; transform:translateY(6px); } to { opacity:1; transform:translateY(0); } }
  .agentic-flow-arrow { display:grid; place-items:center; color:#60A5FA; }
  .agentic-route { display:grid; grid-template-columns:minmax(112px,.72fr) minmax(120px,1fr) minmax(112px,.72fr); align-items:center; gap:12px; margin-top:19px; padding:12px 13px; border:1px solid #DCEBFF; border-radius:15px; background:rgba(255,255,255,.86); }
  .agentic-route-party { display:grid; gap:4px; min-width:0; }
  .agentic-route-party small { color:#8292AA; font-size:8px; font-weight:850; letter-spacing:.1em; text-transform:uppercase; }
  .agentic-route-party strong { overflow:hidden; color:#26364D; font-size:10px; text-overflow:ellipsis; white-space:nowrap; }
  .agentic-route-center { display:grid; justify-items:center; gap:6px; min-width:0; }
  .agentic-route-channel { display:inline-flex; align-items:center; gap:5px; color:#1D4ED8; font-size:9px; font-weight:850; white-space:nowrap; }
  .agentic-route-track { position:relative; display:flex; align-items:center; width:100%; height:12px; }
  .agentic-route-track::before { content:''; width:100%; height:2px; border-radius:99px; background:#BFDBFE; }
  .agentic-route-track i { position:absolute; left:0; display:grid; place-items:center; width:19px; height:19px; border:1px solid #BFDBFE; border-radius:7px; background:#fff; color:#2563EB; box-shadow:0 3px 8px rgba(37,99,235,.12); animation:agenticDispatch 2.1s ease-in-out infinite; }
  @keyframes agenticDispatch { 0% { left:0; opacity:.65; } 55% { opacity:1; } 100% { left:calc(100% - 19px); opacity:.75; } }
  .agentic-route-status { grid-column:1/-1; margin-top:1px; color:#64748B; text-align:center; font-size:9px; font-weight:700; }
  .agentic-scene.is-paused .agentic-route-track i { animation-play-state:paused; }
  .agentic-scene-progress { height:4px; overflow:hidden; margin-top:18px; border-radius:99px; background:#E5EDF8; }
  .agentic-scene-progress span { display:block; width:100%; height:100%; border-radius:inherit; background:linear-gradient(90deg,#60A5FA,#2563EB); transform:scaleX(0); transform-origin:left; animation:agenticSceneProgress 5.2s linear both; }
  @keyframes agenticSceneProgress { to { transform:scaleX(1); } }
  .agentic-scene.is-paused .agentic-scene-progress span { animation-play-state:paused; }
  .agentic-side { display:flex; flex-direction:column; justify-content:space-between; gap:18px; padding:22px; border:1px solid #D5E6FF; border-radius:22px; background:rgba(255,255,255,.76); }
  .agentic-agent-label { display:grid; gap:8px; }
  .agentic-agent-label small { color:#7B8BA4; font-size:9px; font-weight:850; letter-spacing:.12em; text-transform:uppercase; }
  .agentic-agent-name { display:flex; align-items:center; gap:9px; color:#1E293B; font-size:13px; font-weight:800; }
  .agentic-agent-name svg { color:#2563EB; }
  .agentic-agent-label p { margin:0; color:#64748B; font-size:11px; line-height:1.55; }
  .agentic-crosscut { display:flex; align-items:center; gap:8px; padding:10px 11px; border:1px solid #DCEBFF; border-radius:12px; background:#F8FBFF; color:#475569; font-size:10px; line-height:1.45; }
  .agentic-crosscut svg { flex:0 0 auto; color:#2563EB; }
  .agentic-progress-label { display:flex; align-items:center; justify-content:space-between; gap:10px; margin-bottom:9px; color:#52627A; font-size:10px; font-weight:750; }
  .agentic-progress-dots { display:flex; align-items:center; gap:6px; }
  .agentic-progress-dots button { width:9px; height:9px; padding:0; border:0; border-radius:99px; background:#CBD5E1; cursor:pointer; transition:width .22s ease,background .22s ease,box-shadow .22s ease; }
  .agentic-progress-dots button.is-active { width:26px; background:#2563EB; box-shadow:0 0 0 4px #DBEAFE; }
  .agentic-controls { display:flex; align-items:center; justify-content:space-between; gap:10px; }
  .agentic-control-button { display:inline-flex; align-items:center; justify-content:center; gap:7px; min-height:38px; padding:8px 12px; border:1px solid #BFDBFE; border-radius:11px; background:#fff; color:#1D4ED8; font:inherit; font-size:11px; font-weight:800; cursor:pointer; transition:background .18s ease,transform .18s ease; }
  .agentic-control-button:hover { background:#EFF6FF; transform:translateY(-1px); }
  .agentic-control-button:focus-visible,.agentic-progress-dots button:focus-visible { outline:3px solid #93C5FD; outline-offset:3px; }
  .agentic-controls span { color:#64748B; font-size:10px; font-weight:750; }
  .agentic-support { display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); gap:10px; margin-top:18px; }
  .agentic-support-item { display:flex; align-items:center; gap:8px; min-width:0; padding:11px 12px; border:1px solid #DCEBFF; border-radius:13px; background:rgba(255,255,255,.78); color:#475569; font-size:10px; font-weight:750; }
  .agentic-support-item svg { flex:0 0 auto; color:#2563EB; }
  @media(max-width:800px) { .agentic-journey-head { align-items:flex-start; flex-direction:column; } .agentic-storyboard { grid-template-columns:1fr; } .agentic-scene { min-height:320px; } .agentic-side { gap:16px; } .agentic-network-row { grid-template-columns:repeat(2,minmax(0,1fr)); } .agentic-network-row::before,.agentic-network-row:first-child::after,.agentic-network-hub::after,.agentic-network-agent::before { display:none; } .agentic-network-rows { gap:9px; margin-top:12px; } .agentic-network-row { padding-top:0; } }
  @media(max-width:800px) { .agentic-support { grid-template-columns:repeat(2,minmax(0,1fr)); } }
  @media(max-width:480px) { .agentic-journey { padding:23px 17px; border-radius:24px; } .agentic-scene { min-height:335px; padding:22px 18px; } .agentic-scene-content { grid-template-columns:64px minmax(0,1fr); gap:15px; margin:22px 0; } .agentic-scene-icon { width:60px; height:60px; border-radius:18px; } .agentic-scene-icon svg { width:27px; height:27px; } .agentic-scene-icon::before { inset:-6px; border-radius:23px; } .agentic-flow-chip { font-size:9px; } .agentic-progress-dots { gap:5px; } .agentic-progress-dots button { width:7px; height:7px; } .agentic-progress-dots button.is-active { width:19px; } .agentic-support { grid-template-columns:1fr; } }
  @media(max-width:480px) { .agentic-route { grid-template-columns:minmax(70px,.7fr) minmax(68px,1fr) minmax(70px,.7fr); gap:7px; padding:10px 8px; } .agentic-route-party strong { font-size:9px; } .agentic-route-channel { font-size:8px; } .agentic-route-status { font-size:8px; } }
  @media(prefers-reduced-motion: reduce) { .agentic-scene,.agentic-scene-icon,.agentic-scene-icon::before,.agentic-flow-chip,.agentic-scene-progress span,.agentic-route-track i { animation:none !important; } .agentic-control-button,.agentic-progress-dots button { transition:none; } }
  .story-copy { max-width:560px; }
  .story-eyebrow { margin-bottom:18px; font-size:11px; }
  .story-copy h3 { margin-bottom:14px; font-size:clamp(25px,3vw,38px); line-height:1.13; }
  .story-copy > p { display:block; overflow:visible; margin-bottom:22px; font-size:14px; line-height:1.7; }
  .story-points { gap:11px; }
  .story-points li { gap:10px; font-size:13px; line-height:1.5; }
  .story-visual { margin-top:0; padding:24px; border-width:2px; border-radius:24px; transform-style:preserve-3d; }
  .product-story:hover .story-visual { transform:perspective(1100px) rotateY(-2deg) translateY(-4px) translateZ(5px); }
  .story-visual::before { left:24px; width:52px; height:6px; }
  .story-window-head { flex-direction:row; align-items:center; min-height:54px; padding:0 16px; }
  .story-window-head strong { font-size:12px; }
  .story-window-head span { font-size:9px; }
  .story-window-body { padding:5px 15px 10px; }
  .story-data-row { min-height:58px; gap:12px; }
  .story-data-icon { width:32px; height:32px; border-radius:10px; }
  .story-data-copy strong { font-size:11px; }
  .story-data-copy small { font-size:9px; }
  .story-data-status { padding:6px 9px; font-size:9px; }
  .story-bottom-note { margin-top:12px; font-size:10px; }
  @media(max-width:800px) {
    .product-story, .product-story:nth-child(even) { grid-template-columns:1fr; gap:24px; min-height:0; padding:32px 28px; }
    .product-story:nth-child(even) .story-copy, .product-story:nth-child(even) .story-visual { order:initial; }
    .story-copy { max-width:none; }
  }
  @media(max-width:480px) { .product-story, .product-story:nth-child(even) { padding:28px 22px; border-radius:23px; } .story-visual { padding:15px; } }

  /* Workflow command center */
  .workflow-shell {
    position: relative;
    display: grid;
    gap: 10px;
    margin-top: 8px;
  }
  .workflow-heading > div { margin-bottom: 22px !important; }
  .workflow-heading h2 { font-size: clamp(1.65rem, 3.2vw, 2.3rem) !important; margin-bottom: 7px !important; }
  .workflow-heading p { font-size: 15px !important; line-height: 1.45 !important; }
  .workflow-panel {
    position: relative;
    min-width: 0;
    border: 0;
    background: transparent;
    box-shadow: none;
    overflow: visible;
  }
  .workflow-panel::before {
    display: none;
  }
  .workflow-panel-head {
    position: relative;
    z-index: 1;
    padding: 8px 18px 0;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }
  .workflow-panel-kicker {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    color: ${T.textSecondary};
    font-size: 12px;
    font-weight: 800;
  }
  .workflow-live {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    min-height: 24px;
    padding: 3px 9px;
    border-radius: 999px;
    border: 1px solid rgba(37,99,235,0.16);
    background: ${T.greenLight};
    color: ${T.green};
    font-size: 11px;
    font-weight: 800;
    white-space: nowrap;
  }
  .workflow-live span {
    width: 7px;
    height: 7px;
    border-radius: 999px;
    background: ${T.green};
    box-shadow: 0 0 0 5px rgba(37,99,235,0.10);
    animation: dotBlink 1.4s ease-in-out infinite;
  }
  .workflow-flow-scroll {
    min-width: 0;
    overflow-x: auto;
    overflow-y: hidden;
    scrollbar-width: none;
  }
  .workflow-flow-scroll::-webkit-scrollbar { display: none; }
  .workflow-grid {
    position: relative;
    z-index: 1;
    display: grid;
    grid-template-columns: repeat(7, minmax(0, 1fr));
    gap: 30px;
    padding: 18px 24px 22px;
    overflow: visible;
  }
  .workflow-step {
    position: relative;
    min-width: 0;
    display: flex;
    --workflow-soft: rgba(37,99,235,0.10);
    --workflow-duration: 11.9s;
  }
  .workflow-step::after {
    content: '';
    position: absolute;
    left: 100%;
    top: 50%;
    width: 30px;
    height: 2px;
    border-radius: 999px;
    background: linear-gradient(90deg, var(--workflow-color), ${T.brand}55);
    transform: translateY(-50%) scaleX(0.35);
    transform-origin: left center;
    animation: workflowConnectorRun var(--workflow-duration) ease-in-out infinite;
    animation-delay: var(--workflow-delay);
  }
  .workflow-step:last-child::after { display: none; }
  .workflow-card {
    width: 100%;
    height: 174px;
    background: #FFFFFF;
    border: 3px solid var(--workflow-color);
    border-radius: 16px;
    padding: 19px 10px 12px;
    position: relative;
    cursor: default;
    display: flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
    overflow: visible;
    box-shadow: 0 2px 8px rgba(15,23,42,0.04);
    transition: transform 0.2s ease, box-shadow 0.2s ease, border-color 0.2s ease;
  }
  .workflow-card:hover { border-color: var(--workflow-color); box-shadow: 0 10px 24px var(--workflow-soft); transform: translateY(-3px); }
  .workflow-card::before {
    content: '';
    position: absolute;
    left: 50%;
    top: 0;
    width: 40px;
    height: 4px;
    border-radius: 999px;
    background: var(--workflow-color);
    transform: translateX(-50%);
    opacity: 1;
    z-index: 2;
  }
  .workflow-number {
    position: absolute;
    left: 9px;
    top: 9px;
    transform: scale(1);
    background: var(--workflow-color);
    color: #FFFFFF;
    font-size: 11px;
    font-weight: 800;
    width: 22px;
    height: 22px;
    border-radius: 999px;
    display: flex;
    align-items: center;
    justify-content: center;
    border: 1px solid var(--workflow-ring);
    z-index: 2;
  }
  .workflow-icon {
    width: 34px;
    height: 34px;
    border-radius: 9px;
    background: var(--workflow-soft);
    border: 1px solid var(--workflow-ring);
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }
  .workflow-copy {
    min-width: 0;
    width: 100%;
    display: flex;
    flex: 1;
    flex-direction: column;
    align-items: center;
    position: relative;
    z-index: 1;
  }
  .workflow-title {
    min-height: 27px;
    margin-top: 6px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 13.5px;
    font-weight: 800;
    color: ${T.textPrimary};
    line-height: 1.22;
  }
  .workflow-desc {
    min-height: 36px;
    font-size: 11px;
    color: ${T.textMuted};
    line-height: 1.3;
    overflow-wrap: anywhere;
  }
  .workflow-step-state {
    margin-top: auto;
    min-height: 22px;
    padding: 4px 6px;
    border-radius: 999px;
    background: var(--workflow-soft);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    color: var(--workflow-color);
    font-size: 8px;
    font-weight: 800;
    letter-spacing: 0.05em;
    text-transform: uppercase;
    white-space: nowrap;
    position: relative;
    z-index: 1;
  }
  .workflow-step-state span {
    width: 5px;
    height: 5px;
    border-radius: 50%;
    background: var(--workflow-color);
    box-shadow: 0 0 0 3px #DBEAFE;
  }
  .workflow-conversation {
    position: relative;
    z-index: 1;
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 10px;
    padding: 10px 18px 4px;
  }
  .workflow-message-card {
    background: rgba(255,255,255,0.94);
    border: 1px solid ${T.border};
    border-left: 4px solid var(--message-color);
    border-radius: 8px;
    padding: 10px;
    min-height: 122px;
    box-shadow: ${T.shadow};
    animation: workflowMessageIn 0.6s cubic-bezier(0.22,1,0.36,1) both;
    animation-delay: var(--message-delay);
    display: flex;
    flex-direction: column;
  }
  .workflow-message-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 6px;
  }
  .workflow-message-person {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
  }
  .workflow-message-avatar {
    width: 26px;
    height: 26px;
    border-radius: 8px;
    display: flex;
    align-items: center;
    justify-content: center;
    color: #fff;
    font-size: 11px;
    font-weight: 800;
    flex-shrink: 0;
    background: var(--message-color);
  }
  .workflow-message-text {
    font-size: 11px;
    line-height: 1.4;
    color: ${T.textSecondary};
    margin: 0;
  }
  .workflow-message-action {
    margin-top: auto;
    padding-top: 7px;
    display: flex;
    align-items: center;
    gap: 7px;
    color: var(--message-color);
    font-size: 10px;
    font-weight: 700;
  }
  .ai-mini-panel {
    margin-top: 15px;
    border-radius: 12px;
    border: 1px solid rgba(37,99,235,0.14);
    background: linear-gradient(180deg, rgba(238,243,253,0.78), rgba(255,255,255,0.92));
    padding: 12px;
    overflow: hidden;
    position: relative;
  }
  .ai-mini-panel::before {
    content: '';
    position: absolute;
    inset: 0;
    width: 42%;
    background: linear-gradient(90deg, transparent, rgba(37,99,235,0.12), transparent);
    animation: aiScanLine 3.4s ease-in-out infinite;
    pointer-events: none;
  }
  .ai-signal-row {
    position: relative;
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 7px;
  }
  .ai-signal {
    border-radius: 10px;
    background: rgba(255,255,255,0.84);
    border: 1px solid rgba(226,232,240,0.92);
    padding: 8px;
    animation: aiSignalPulse 2.8s ease-in-out infinite;
    animation-delay: var(--ai-delay);
  }
  .ai-signal-label {
    display: block;
    font-size: 10px;
    font-weight: 800;
    color: ${T.textMuted};
    text-transform: uppercase;
  }
  .ai-signal-value {
    display: block;
    margin-top: 2px;
    font-size: 12px;
    font-weight: 800;
    color: ${T.textPrimary};
  }
  .ai-match-bar {
    position: relative;
    margin-top: 10px;
    height: 6px;
    overflow: hidden;
    border-radius: 999px;
    background: rgba(148,163,184,0.22);
  }
  .ai-match-bar span {
    display: block;
    height: 100%;
    border-radius: inherit;
    background: linear-gradient(90deg, ${T.brand}, ${T.teal});
    animation: aiMatchFill 3.4s ease-in-out infinite;
  }

  /* Mono font */
  .mono { font-family:'JetBrains Mono',monospace; }

  /* Section label */
  .section-label {
    display:inline-flex; align-items:center; gap:6px;
    background:${T.brandLight}; color:${T.brand};
    font-size:11.5px; font-weight:700; letter-spacing:0.06em; text-transform:uppercase;
    padding:5px 12px; border-radius:100px;
    border: 1px solid ${T.brand}20;
  }

  /* Integration icon card */
  .int-card {
    width:52px; height:52px; border-radius:14px;
    background:white; border:1.5px solid ${T.border};
    display:flex; align-items:center; justify-content:center;
    box-shadow:${T.shadow}; transition: all 0.2s;
    font-size:22px;
  }
  .int-card:hover { border-color:${T.brand}40; box-shadow:${T.shadowMd}; transform:translateY(-2px); }

  .integration-layout {
    min-height: 520px;
    position: relative;
    display: flex;
    align-items: center;
    justify-content: center;
    perspective: 1100px;
    overflow: hidden;
  }
  .integration-cycle {
    width: min(920px, 94vw);
    height: min(560px, 66vw);
    min-height: 430px;
    position: relative;
    transform-style: preserve-3d;
    animation: floatUp 5s ease-in-out infinite;
  }
  .integration-cycle-svg {
    position: absolute;
    inset: 4%;
    width: 92%;
    height: 92%;
    overflow: visible;
    transform: rotateX(58deg) rotateZ(-8deg);
    filter: drop-shadow(0 22px 28px rgba(13,17,23,0.14));
  }
  .integration-cycle-svg ellipse {
    fill: none;
    stroke: rgba(37,99,235,0.26);
    stroke-width: 2.5;
    stroke-linecap: round;
  }
  .integration-cycle-svg .chain-dash {
    stroke: rgba(13,148,136,0.42);
    stroke-width: 7;
    stroke-dasharray: 10 18;
    animation: chainDash 16s linear infinite;
  }
  .integration-logo-node {
    position: absolute;
    left: var(--x);
    top: var(--y);
    width: 132px;
    height: 88px;
    border-radius: 24px;
    transform: translate(-50%, -50%) translateZ(var(--z)) scale(var(--scale));
    background: rgba(255,255,255,0.9);
    border: 1px solid rgba(229,232,238,0.95);
    box-shadow: 0 18px 42px rgba(13,17,23,0.16), inset 0 1px 0 rgba(255,255,255,0.9);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 8px;
    transition: transform 0.25s, box-shadow 0.25s;
  }
  .integration-logo-node:hover {
    transform: translate(-50%, -50%) translateZ(calc(var(--z) + 34px)) scale(calc(var(--scale) + 0.08));
    box-shadow: 0 28px 60px rgba(13,17,23,0.22), inset 0 1px 0 rgba(255,255,255,0.95);
  }
  .integration-logo-node::after {
    content: '';
    position: absolute;
    inset: 8px;
    border-radius: 18px;
    background: var(--bg);
    z-index: -1;
  }
  .integration-logo-label {
    color: ${T.textPrimary};
    font-size: 12.5px;
    font-weight: 800;
    line-height: 1;
    white-space: nowrap;
  }
  .integration-core-node {
    position: absolute;
    left: 50%;
    top: 50%;
    width: 104px;
    height: 104px;
    border-radius: 32px;
    transform: translate(-50%, -50%) translateZ(90px);
    background: ${T.brand};
    box-shadow: 0 28px 70px rgba(37,99,235,0.34), inset 0 1px 0 rgba(255,255,255,0.22);
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .integration-spoke {
    position: absolute;
    left: 50%;
    top: 50%;
    width: var(--len);
    height: 2px;
    background: linear-gradient(90deg, rgba(37,99,235,0.38), rgba(37,99,235,0));
    transform-origin: left center;
    transform: rotate(var(--angle)) translateZ(20px);
    border-radius: 999px;
  }
  @keyframes chainDash {
    from { stroke-dashoffset: 0; }
    to { stroke-dashoffset: -220; }
  }

  .tools-zigzag-scroll {
    overflow-x: auto;
    overflow-y: hidden;
    scrollbar-width: none;
  }
  .tools-zigzag-scroll::-webkit-scrollbar { display: none; }
  .tools-zigzag {
    position: relative;
    min-width: 1200px;
    height: 270px;
    display: grid;
    grid-template-columns: repeat(8, minmax(0, 1fr));
    gap: 20px;
    padding: 0 34px;
  }
  .tools-zigzag-lines {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    pointer-events: none;
    z-index: 0;
  }
  .tools-zigzag-path-base {
    fill: none;
    stroke: ${T.border};
    stroke-width: 4;
    stroke-linecap: round;
    stroke-linejoin: round;
    vector-effect: non-scaling-stroke;
  }
  .tools-zigzag-path-active {
    fill: none;
    stroke: url(#tools-zigzag-gradient);
    stroke-width: 3;
    stroke-linecap: round;
    stroke-linejoin: round;
    stroke-dasharray: 10 11;
    vector-effect: non-scaling-stroke;
    filter: drop-shadow(0 0 5px rgba(37,99,235,0.26));
    animation: chainDash 5s linear infinite;
  }
  .tools-zigzag-node {
    position: relative;
    z-index: 1;
    height: 112px;
    transform: translateY(var(--zig-y));
    border: 1.5px solid var(--tool-color);
    border-radius: 18px;
    background: rgba(255,255,255,0.97);
    box-shadow: 0 0 0 5px #fff, 0 10px 28px rgba(15,23,42,0.08), 0 0 22px var(--tool-soft);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 10px;
    padding: 14px;
    transition: transform 0.22s ease, box-shadow 0.22s ease;
  }
  .tools-zigzag-node:hover {
    transform: translateY(calc(var(--zig-y) - 5px));
    box-shadow: 0 0 0 5px #fff, 0 16px 34px rgba(15,23,42,0.12), 0 0 30px var(--tool-soft);
  }
  .tools-zigzag-icon {
    width: 48px;
    height: 48px;
    border-radius: 15px;
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .tools-zigzag-name {
    color: ${T.textPrimary};
    font-size: 13px;
    font-weight: 800;
    line-height: 1.15;
    text-align: center;
  }

  /* Pipeline step */
  .pipe-step-active { animation: borderAnim 2s ease-in-out infinite; }

  /* Responsive */
  @media(max-width:1100px){
    .hero-grid { grid-template-columns: minmax(0, 0.9fr) minmax(0, 1.1fr); gap: 28px; }
    .workflow-grid { gap: 22px; padding-inline: 18px; }
    .workflow-card { padding-inline: 8px; }
    .workflow-step-state { padding-inline: 7px; font-size: 9px; }
    .feature-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  }
  @media(max-width:900px){
    .hero-stage { height: auto; min-height: auto; overflow: visible; }
    .hero-main { padding-top: 42px; padding-bottom: 42px; }
    .hero-grid { grid-template-columns: 1fr; }
    .hero-image-panel { min-height: 0; }
    .hero-scene { height: 620px; min-height: 620px; }
    .hero-image-panel { left:4%; top:24%; width:92%; height:70%; }
    .workflow-grid { min-width: 1120px; gap: 30px; padding-inline: 24px; }
    .workflow-card { padding-inline: 11px; }
    .workflow-step-state { padding-inline: 9px; font-size: 10px; }
  }
  @media(max-width:768px){
    .hide-mobile { display:none !important; }
    .cols-mobile-1 { grid-template-columns: 1fr !important; }
    .cols-mobile-2 { grid-template-columns: repeat(2,1fr) !important; }
    .hero-main { padding: 34px 20px; }
    .hero-scene { height: 760px; min-height: 760px; margin-inline: 12px; }
    .hero-person { object-position:62% center; border-radius:26px; }
    .hero-scene::after { border-radius:26px; }
    .hero-image-panel { left:5%; top:28%; width:90%; height:auto; min-height:440px; padding:16px; border-radius:22px; animation:none; transform:none; }
    .hero-floating-match { left:2%; right:auto; top:3%; width:190px; }
    .preview-body { flex: initial; grid-template-rows: none; align-content: initial; padding: 13px; }
    .preview-lower-grid { grid-template-columns: 1fr; min-height: auto; }
    .preview-match-card, .preview-next-card { padding: 12px; }
    .preview-next-card { padding-left: 16px; }
    .preview-trainer-row { min-height: 46px; }
    .feature-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .workflow-shell { gap: 16px; }
    .workflow-panel-head { padding: 15px 15px 0; }
    .workflow-conversation { padding: 10px; }
    .integration-layout { min-height: 420px; }
    .integration-cycle { height: 420px; }
    .integration-logo-node { width: 104px; height: 76px; border-radius: 20px; }
    .integration-logo-label { font-size: 11.5px; }
    .integration-core-node { width: 86px; height: 86px; border-radius: 26px; }
  }
  @media(max-width:480px){
    .cols-mobile-2 { grid-template-columns: 1fr !important; }
    .hero-main { padding-inline: 16px; }
    .hero-scene { height: 800px; min-height: 800px; margin-inline: 0; }
    .hero-image-panel { left:5%; top:29%; width:90%; min-height:470px; padding:12px; border-width:2px; border-radius:18px; }
    .hero-floating-match { left:2%; right:auto; top:3%; }
    .hero-floating-match { width:168px; padding:12px; }
    .preview-search { width:38%; gap:5px; font-size:7px; }
    .preview-search kbd { display:none; }
    .preview-topbar { height: 58px; padding-inline: 13px; }
    .preview-demo-label { padding: 5px 6px; font-size: 7px; }
    .preview-request-card { padding: 12px; }
    .preview-request-meta { gap: 6px; }
    .preview-request-meta strong { font-size: 8.5px; }
    .preview-journey-step > small { font-size: 6.5px; }
    .preview-journey-head { margin-bottom: 9px; }
    .workflow-panel-head { align-items: flex-start; flex-direction: column; }
  }
  @media(max-width:600px){
    .feature-grid { grid-template-columns: 1fr; }
    .workflow-conversation { grid-template-columns: 1fr; }
    .workflow-message-card { min-height: 0; }
  }
  @media(prefers-reduced-motion: reduce){
    .tools-zigzag-path-active { animation: none; }
    .preview-demo-label i,
    .preview-status i,
    .preview-journey-track::after,
    .preview-journey-step.current > span,
    .preview-next-card::after,
    .preview-score i::after,
    .preview-trainer-row,
    .preview-trainer-row .preview-avatar svg,
    .preview-journey-step > span svg { animation: none; }
    .workflow-card,
    .workflow-icon,
    .workflow-number,
    .workflow-step::after,
    .workflow-message-card,
    .workflow-card::before,
    .workflow-step-state,
    .workflow-step-state span,
    .product-story,
    .hero-image-panel,
    .hero-floating-match,
    .ai-mini-panel::before,
    .ai-signal,
    .ai-match-bar span { animation: none; }
  }
`

// ─── Utility Components ───────────────────────────────────────
function Card({ children, style, className = '', onClick }) {
  const Element = onClick ? 'button' : 'div'
  return (
    <Element
      {...(onClick ? { type: 'button', onClick } : {})}
      className={`card-hover ${className}`}
      style={{
        background: T.surface, border: `1px solid ${T.border}`,
        borderRadius: 12, overflow: 'hidden',
        boxShadow: T.shadow, ...style, cursor: onClick ? 'pointer' : 'default'
      }}
    >
      {children}
    </Element>
  )
}

Card.propTypes = {
  children: PropTypes.node.isRequired,
  style: PropTypes.object,
  className: PropTypes.string,
  onClick: PropTypes.func,
}

function Badge({ children, color = T.brand, bg, style }) {
  return (
    <span className="badge" style={{ color, background: bg || `${color}15`, ...style }}>
      {children}
    </span>
  )
}

Badge.propTypes = {
  children: PropTypes.node.isRequired,
  color: PropTypes.string,
  bg: PropTypes.string,
  style: PropTypes.object,
}

function SectionLabel({ icon: Icon, children }) {
  return (
    <div className="section-label">
      {Icon && <Icon size={12} />}
      {children}
    </div>
  )
}

SectionLabel.propTypes = {
  icon: PropTypes.elementType,
  children: PropTypes.node.isRequired,
}

function SectionHeader({ label, labelIcon, title, sub, center }) {
  const textAlign = center ? 'center' : 'left'
  const justify = center ? 'center' : 'flex-start'
  const maxWidth = center ? 560 : '100%'
  const margin = center ? '0 auto' : 0
  
  return (
    <div style={{ textAlign, marginBottom: 48 }}>
      {label && <div style={{ marginBottom: 12, display: 'flex', justifyContent: justify }}>
        <SectionLabel icon={labelIcon}>{label}</SectionLabel>
      </div>}
      <h2 style={{ fontSize: 'clamp(1.9rem,3.8vw,2.6rem)', fontWeight: 700, color: T.textPrimary, lineHeight: 1.2, marginBottom: 10 }}>
        {title}
      </h2>
      {sub && <p style={{ fontSize: 15.5, color: T.textSecondary, maxWidth, margin, lineHeight: 1.65 }}>
        {sub}
      </p>}
    </div>
  )
}

SectionHeader.propTypes = {
  label: PropTypes.string,
  labelIcon: PropTypes.elementType,
  title: PropTypes.string.isRequired,
  sub: PropTypes.string,
  center: PropTypes.bool,
}

// ─── Animated Counter ─────────────────────────────────────────
function StatusBadge({ status }) {
  return (
    <span style={{ fontSize: 11, fontWeight: 600, padding: '3px 9px', borderRadius: 100, background: T.brandLight, color: T.brand }}>
      {status}
    </span>
  )
}

StatusBadge.propTypes = {
  status: PropTypes.string.isRequired,
}

// ─── Live Activity Feed ───────────────────────────────────────
// ─── Stat Card ────────────────────────────────────────────────
// ─── Pipeline Stages ─────────────────────────────────────────
const PRODUCT_STORIES = [
  {
    number: '01', color: '#EA580C', soft: '#FFF7ED', outline: '#FDBA74', anchor: 'pipeline',
    eyebrow: 'Client requirements',
    title: 'Parse each client request and keep its pipeline moving.',
    desc: 'Turn incoming client emails into structured requirements, then keep each request in its own workspace. Similar requests can progress side by side without mixing clients, trainer shortlists, dates or decisions.',
    points: ['Parse incoming requests into structured fields', 'Keep one shortlist and status timeline per requirement', 'Show the next action and who it is waiting on'],
    panelTitle: 'Active client requirements', panelMeta: 'Each request keeps its own status',
    rows: [
      { icon: Inbox, name: 'DevOps enablement', detail: 'Client request · 8 trainer matches', status: 'Shortlisting' },
      { icon: Calendar, name: 'Cloud migration', detail: 'Client request · dates to confirm', status: 'Client decision' },
      { icon: FileText, name: 'Data engineering', detail: 'Client request · 5 trainer matches', status: 'New request' },
    ],
    note: 'Separate pipelines keep parallel client work clear',
  },
  {
    number: '02', color: '#2563EB', soft: '#EFF6FF', outline: '#93C5FD', anchor: 'matching',
    eyebrow: 'Search, parse and match',
    title: 'Parse resumes, source trainers and shortlist stronger matches.',
    desc: 'Parse uploaded resumes, search public LinkedIn results for trainer profiles or client requirement posts, and compare trainer skills, experience, rate and availability. LinkedIn search uses public results only; it does not access private data or send LinkedIn messages. Staff review source records and choose whom to shortlist.',
    points: ['Extract skills and experience from uploaded resumes', 'Search public LinkedIn results for trainers and requirement leads', 'Rank matches for review; staff choose the shortlist'],
    panelTitle: 'Sourcing and trainer matches', panelMeta: 'Public leads plus resume-backed profiles',
    rows: [
      { icon: Inbox, name: 'Client requirement lead', detail: 'Public LinkedIn result · review source', status: 'Verify lead' },
      { icon: UserCheck, name: 'Anil G.', detail: 'AWS · Kubernetes · resume parsed', score: '94%', width: '94%' },
      { icon: UserCheck, name: 'Yamuna P.', detail: 'Python · Azure · availability review', score: '88%', width: '88%' },
    ],
    note: 'Public search and AI ranking assist; staff verify and select',
  },
  {
    number: '03', color: '#2563EB', soft: '#EFF6FF', outline: '#BFDBFE', anchor: 'communication',
    eyebrow: 'Ollama AI assistance',
    title: 'Acknowledge client requests and prepare better replies.',
    desc: 'Recognized client emails can receive an automatic acknowledgement. Ollama prepares requirement-aware trainer outreach, conversation replies and curriculum-based ToCs; staff can review generated drafts before sending.',
    points: ['Acknowledge eligible client requests automatically', 'Draft trainer outreach, replies and ToCs with Ollama', 'Keep draft, approval and send status visible'],
    panelTitle: 'Client and trainer communication', panelMeta: 'Automation with clear send status',
    rows: [
      { icon: Inbox, name: 'Client auto-reply', detail: 'Request received · linked to requirement', status: 'Sent when eligible' },
      { icon: MailCheck, name: 'Trainer outreach email', detail: 'Requirement details · proposed slots', status: 'Review draft' },
      { icon: FileText, name: 'Table of contents', detail: 'Curriculum topics · generated outline', status: 'Review draft' },
    ],
    note: 'Automatic acknowledgements and AI-assisted drafts have separate delivery states',
  },
  {
    number: '04', color: '#3B82F6', soft: '#EFF6FF', outline: '#BFDBFE', anchor: 'meetings',
    eyebrow: 'Meetings and reminders',
    title: 'Coordinate interviews from booking through the reminder.',
    desc: 'After a client chooses a slot, the system can create a Google Meet event and send calendar invitations. Calendar invitations include a five-minute device alarm; scheduled WhatsApp reminders can also be sent. The meeting assistant can join configured meetings when enabled and admitted by the host.',
    points: ['Create a Google Meet link from the selected interview slot', 'Send calendar invites with a device alarm and scheduled WhatsApp reminders', 'Show meeting-assistant join status when that integration is enabled'],
    panelTitle: 'Interview coordination', panelMeta: 'Slot, link and reminder status',
    rows: [
      { icon: Calendar, name: 'Interview slot selected', detail: 'Google Meet event and invite', status: 'Link created' },
      { icon: PhoneCall, name: 'Calendar alarm', detail: 'Device reminder · 5 minutes before', status: 'In invite' },
      { icon: UserCheck, name: 'Meeting assistant', detail: 'Joins when enabled and admitted', status: 'Setup required' },
    ],
    note: 'Calendar alarms depend on the recipient accepting and syncing the invite',
  },
  {
    number: '05', color: '#059669', soft: '#ECFDF5', outline: '#86EFAC', anchor: 'assessments',
    eyebrow: 'Training content and assessments',
    title: 'Keep learning materials and assessment results together.',
    desc: 'LMS staff can organize course materials, assessment attempts, student answers and grade records against the training delivery. Trainers review submitted work and record scores; approved results can be shared as a grade table or export.',
    points: ['Organize study materials, records and assessment documents', 'Review student answers and record assessment scores', 'Keep grade and attempt history attached to the course'],
    panelTitle: 'Course assessment records', panelMeta: 'Trainer review and grade tracking',
    rows: [
      { icon: FileText, name: 'Study materials', detail: 'Course documents and records', status: 'Organized' },
      { icon: CheckCircle, name: 'Student assessment', detail: 'Attempt submitted · awaiting trainer review', status: 'Review' },
      { icon: UserCheck, name: 'Grade table', detail: 'Scores and exportable results', status: 'Track grades' },
    ],
    note: 'Assessment scores remain reviewable with attempt history',
  },
  {
    number: '06', color: '#059669', soft: '#ECFDF5', outline: '#A7F3D0', anchor: 'finance',
    eyebrow: 'Purchase orders, invoices and travel',
    title: 'Track finance and logistics after selection.',
    desc: 'Keep client PO review, invoice generation and send status tied to the selected requirement. For offline training, collect travel terms, dates and venue details and coordinate them through the workflow. Flight and hotel search or reservations currently use Amadeus sandbox data; live ticket purchases are disabled.',
    points: ['Review PO details before invoice approval and sending', 'Track invoice state separately from email acceptance and delivery', 'Coordinate offline logistics; live flight and hotel purchases remain disabled'],
    panelTitle: 'Finance and travel status', panelMeta: 'Human approval with sandbox travel',
    rows: [
      { icon: FileText, name: 'Client purchase order', detail: 'Source document · values for review', status: 'Review' },
      { icon: MailCheck, name: 'Invoice', detail: 'Approval and send status tracked', status: 'Finance review' },
      { icon: Calendar, name: 'Flight and hotel options', detail: 'Amadeus sandbox · test reservations only', status: 'Live booking off' },
    ],
    note: 'Finance approvals stay with staff; live travel purchases are blocked',
  },
]
const WORKFLOW = [
  { icon: Inbox, label: 'Client Request', color: '#EA580C', desc: 'Email parsed and requirement organized', mode: 'Request by request' },
  { icon: Brain, label: 'AI Match', color: '#2563EB', desc: 'Resume, skills and availability scored', mode: 'AI-assisted' },
  { icon: Filter, label: 'Shortlist', color: '#1D4ED8', desc: 'Staff reviews ranked trainer matches', mode: 'Staff decides' },
  { icon: Send, label: 'Outreach', color: '#3B82F6', desc: 'Approved email and WhatsApp outreach', mode: 'Staff-approved send' },
  { icon: Reply, label: 'Reply Track', color: '#2563EB', desc: 'Replies and missing details tracked', mode: 'Replies tracked' },
  { icon: Calendar, label: 'Interview', color: '#3B82F6', desc: 'Client selects slot; Meet and reminders', mode: 'Client chooses' },
  { icon: CheckCircle, label: 'Confirmed', color: '#059669', desc: 'Delivery, LMS and finance tracked', mode: 'Team confirms' },
]

function ProductStory({ story }) {
  return (
    <article id={story.anchor} className="product-story" style={{ '--story-color': story.color, '--story-soft': story.soft, '--story-outline': story.outline }}>
      <div className="story-copy">
        <div className="story-eyebrow"><b>{story.number}</b>{story.eyebrow}</div>
        <h3>{story.title}</h3>
        <p>{story.desc}</p>
        <ul className="story-points">
          {story.points.map((point) => <li key={point}><CheckCircle size={15} />{point}</li>)}
        </ul>
      </div>
      <div className="story-visual" role="group" aria-label={`${story.panelTitle} product preview`}>
        <div className="story-window">
          <div className="story-window-head"><strong>{story.panelTitle}</strong><span>Preview · {story.panelMeta}</span></div>
          <div className="story-window-body">
            {story.rows.map((row) => (
              <div className="story-data-row" key={row.name}>
                <div className="story-data-main">
                  <span className="story-data-icon"><row.icon size={14} /></span>
                  <span className="story-data-copy"><strong>{row.name}</strong><small>{row.detail}</small></span>
                </div>
                {row.score
                  ? <span className="story-score">{row.score}<i style={{ '--score': row.width }} /></span>
                  : <span className="story-data-status">{row.status}</span>}
              </div>
            ))}
          </div>
        </div>
        <div className="story-bottom-note"><CheckCircle size={13} />{story.note}</div>
      </div>
    </article>
  )
}

function FeatureTour({ stories }) {
  const [activeIndex, setActiveIndex] = useState(0)
  const [isPaused, setIsPaused] = useState(false)
  const activeStory = stories[activeIndex]
  const TourIcon = activeStory.rows[0]?.icon || Sparkles

  useEffect(() => {
    if (isPaused || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return undefined
    const timer = window.setInterval(() => {
      setActiveIndex((current) => (current + 1) % stories.length)
    }, 6000)
    return () => window.clearInterval(timer)
  }, [isPaused, stories.length])

  const selectFeature = (index) => {
    setActiveIndex(index)
    setIsPaused(true)
  }

  return (
    <div className={`feature-tour${isPaused ? ' is-paused' : ''}`}>
      <div className="feature-tour-nav" role="group" aria-label="Explore platform capabilities">
        <div className="feature-tour-kicker"><Sparkles size={15} /> Platform capabilities</div>
        <h3>One workspace. Every step of delivery.</h3>
        <p>Explore how each capability supports a client requirement from intake through delivery operations.</p>
        {stories.map((story, index) => (
          <button
            className={`feature-tour-tab${index === activeIndex ? ' is-active' : ''}`}
            key={story.number}
            type="button"
            aria-pressed={index === activeIndex}
            aria-controls="feature-tour-panel"
            style={{ '--tour-color': story.color, '--tour-soft': story.soft, '--tour-outline': story.outline }}
            onClick={() => selectFeature(index)}
          >
            <b>{story.number}</b><span>{story.eyebrow}</span>
          </button>
        ))}
        <div className="feature-tour-controls">
          <button className="feature-tour-toggle" type="button" onClick={() => setIsPaused((paused) => !paused)} aria-label={isPaused ? 'Resume automatic feature tour' : 'Pause automatic feature tour'}>
            {isPaused ? <Play size={13} /> : <Pause size={13} />}{isPaused ? 'Resume tour' : 'Pause tour'}
          </button>
          <span>{String(activeIndex + 1).padStart(2, '0')} / {String(stories.length).padStart(2, '0')}</span>
        </div>
      </div>
      <div
        id="feature-tour-panel"
        className="feature-tour-preview"
        key={activeStory.number}
        role="region"
        aria-label={`${activeStory.eyebrow} feature preview`}
        style={{ '--tour-color': activeStory.color, '--tour-soft': activeStory.soft, '--tour-outline': activeStory.outline }}
      >
        <div className="feature-tour-preview-head">
          <div className="feature-tour-preview-title"><i><TourIcon size={20} /></i><span>{activeStory.panelTitle}</span></div>
          <small>WORKSPACE PREVIEW</small>
        </div>
        <div className="feature-tour-records">
          {activeStory.rows.map((row) => (
            <div className="feature-tour-record" key={row.name}>
              <div className="feature-tour-record-main">
                <span className="feature-tour-record-icon"><row.icon size={16} /></span>
                <span className="feature-tour-record-copy"><strong>{row.name}</strong><small>{row.detail}</small></span>
              </div>
              <span className="feature-tour-record-status">{row.score || row.status}</span>
            </div>
          ))}
        </div>
        <div className="feature-tour-progress" aria-hidden="true"><span key={`${activeStory.number}-${isPaused ? 'paused' : 'playing'}`} /></div>
        <div className="feature-tour-preview-caption"><span>{activeStory.panelMeta}</span><span>Then explore the full feature details below ↓</span></div>
      </div>
    </div>
  )
}

const AGENTIC_STEPS = [
  { phase: 'CLIENT REQUEST', title: 'A client request arrives', description: 'Email or portal details become a separate requirement, routed as proposal or confirmed work from the information provided.', icon: Inbox, result: 'Requirement created', agent: 'Client Requirement Agent', owner: 'Automation organizes the request; staff can correct extracted details and verify its route.', chips: [{ icon: User, label: 'Client request' }, { icon: Inbox, label: 'Requirement parsed' }, { icon: MailCheck, label: 'Eligible auto-ack' }], route: { from: 'Client', to: 'TrainerSync team', channel: 'Gmail / client portal', icon: Mail, status: 'Inbound request linked to its requirement' }, response: { from: 'TrainerSync team', to: 'Client', channel: 'Gmail auto-ack', icon: Mail, status: 'Acknowledgement sent only when eligible; send status tracked' } },
  { phase: 'CLIENT LEAD SEARCH', title: 'Public search finds client requirement leads', description: 'Search public LinkedIn results for training requirement posts, then verify the source and decide whether to add a lead.', icon: Search, result: 'Lead ready for review', agent: 'Client Requirement Agent', owner: 'Staff verifies public leads; the system does not send LinkedIn messages.', chips: [{ icon: Search, label: 'LinkedIn search' }, { icon: FileText, label: 'Requirement post' }, { icon: UserCheck, label: 'Staff verifies' }], route: { from: 'Public LinkedIn', to: 'Staff review', channel: 'Search result', icon: Search, status: 'Lead saved for review; no LinkedIn message sent' } },
  { phase: 'TRAINER SOURCING', title: 'Resume and public sources find trainers', description: 'Parse uploaded resumes and search public LinkedIn or Naukri profiles; authorized Resdex exports can be imported for review.', icon: Users, result: 'Trainer sources organized', agent: 'Resume Evidence Agent', owner: 'Parsed details and public-source matches stay reviewable before staff uses them.', chips: [{ icon: FileText, label: 'Resume evidence' }, { icon: Search, label: 'LinkedIn + Naukri' }, { icon: Inbox, label: 'Resdex import' }], route: { from: 'Resume / public source', to: 'Trainer profile review', channel: 'Profile evidence', icon: FileText, status: 'Extracted fields can be corrected before saving' } },
  { phase: 'MATCHING', title: 'Suitable trainers are ranked', description: 'Skills, experience, rate and availability help rank eligible profiles against this requirement.', icon: Search, result: 'Matches ranked', agent: 'Trainer Matching Agent', owner: 'Matching assists the team; staff checks the evidence and fit.', chips: [{ icon: Search, label: 'Requirement criteria' }, { icon: Users, label: 'Trainer profiles' }, { icon: ShieldCheck, label: 'Ranked for review' }] },
  { phase: 'STAFF SHORTLIST', title: 'A person chooses whom to shortlist', description: 'The team reviews the ranked trainers and saves its shortlist for this requirement.', icon: UserCheck, result: 'Staff shortlisted', agent: 'Trainer Matching Agent', owner: 'A staff member makes the shortlist decision.', chips: [{ icon: Users, label: 'Trainer profiles' }, { icon: UserCheck, label: 'Staff selects' }, { icon: ShieldCheck, label: 'Shortlist saved' }] },
  { phase: 'OUTREACH + REPLIES', title: 'Trainer outreach is sent; replies return to the team', description: 'Ollama can draft a requirement-aware email. The trainer receives the message and replies; the thread records the actual send and reply states.', icon: Send, result: 'Message status tracked', agent: 'Outreach Agent', owner: 'Drafting is not sending. Delivery status comes from the configured email or WhatsApp provider.', chips: [{ icon: FileText, label: 'Ollama draft' }, { icon: Send, label: 'Team sends email' }, { icon: Reply, label: 'Trainer replies' }], route: { from: 'Operations team', to: 'Trainer', channel: 'Gmail', icon: Mail, status: 'Email sent / failed status recorded' }, response: { from: 'Trainer', to: 'Operations team', channel: 'Gmail reply', icon: Reply, status: 'Interest, availability or decline linked to the trainer thread' } },
  { phase: 'CLIENT DECISION + INTERVIEW', title: 'The client chooses; interview steps follow', description: 'The team shares reviewed trainer profiles with the client. The client chooses a slot, then interview details and outcomes stay linked to the decision.', icon: Calendar, result: 'Interview status tracked', agent: 'Interview Scheduling Agent', owner: 'The client decides; Meet, calendar alarms, WhatsApp reminders and assistant joining depend on configured integrations.', chips: [{ icon: User, label: 'Client reviews' }, { icon: UserCheck, label: 'Client selects' }, { icon: Calendar, label: 'Meet + reminders' }], route: { from: 'TrainerSync team', to: 'Client', channel: 'Email / client portal', icon: Mail, status: 'Reviewed trainer profiles and available slots shared' }, response: { from: 'Client', to: 'TrainerSync team', channel: 'Client decision', icon: UserCheck, status: 'Selection and chosen interview slot recorded' } },
  { phase: 'TOC + CURRICULUM', title: 'A curriculum-based ToC is prepared and checked', description: 'Ollama-assisted generation can use stored domain knowledge; quality checks validate coverage and duration, with fallback content when needed.', icon: BookOpen, result: 'ToC ready for review', agent: 'Curriculum Quality Agent', owner: 'Generated content is reviewed; dates and schedule details come from application data.', chips: [{ icon: BookOpen, label: 'Knowledge + ToC' }, { icon: ShieldCheck, label: 'Quality validation' }, { icon: UserCheck, label: 'Staff review' }] },
  { phase: 'LAB + COMMERCIAL', title: 'Lab and training costs are calculated', description: 'The lab estimate uses resource and pricing inputs; commercial analysis applies the training pricing rules for the requirement.', icon: FileText, result: 'Estimates ready', agent: 'Commercial Agent', owner: 'Formula-based figures and missing inputs are available for staff review.', chips: [{ icon: Search, label: 'Resource plan' }, { icon: FileText, label: 'Lab cost sheet' }, { icon: ShieldCheck, label: 'Commercial review' }] },
  { phase: 'PURCHASE ORDERS', title: 'PO documents are reviewed and sent to the trainer', description: 'The client PO is checked against its source; the team prepares a named trainer PO PDF, then tracks the Gmail send result.', icon: FileText, result: 'PO workflow tracked', agent: 'Payment Control Agent', owner: 'Source values need staff review; PDF creation, approval and email delivery have separate states.', chips: [{ icon: Search, label: 'Client PO review' }, { icon: FileText, label: 'Trainer_PO_REQ-2048.pdf' }, { icon: Mail, label: 'Gmail to trainer' }], route: { from: 'Finance team', to: 'Trainer', channel: 'Gmail · Trainer_PO_REQ-2048.pdf', icon: Mail, status: 'Email send result recorded; verify delivery separately' }, response: { from: 'Client', to: 'Finance team', channel: 'Client PO document', icon: FileText, status: 'Received PO stays linked for verification and approval' } },
  { phase: 'OFFLINE TRAVEL + GROUP', title: 'Approved travel is booked externally and shared', description: 'When the client authorizes travel and finance approves it, a booking agent records the external itinerary. If requested and configured, the team shares it in the client–trainer–delivery WhatsApp group.', icon: Plane, result: 'Travel and sharing tracked', agent: 'Travel Logistics Agent', owner: 'Live ticket purchase is disabled. Flight, bus and car arrangements are recorded after an external human booking; WhatsApp group creation depends on Meta access and client request.', chips: [{ icon: Plane, label: 'Flight option' }, { icon: Bus, label: 'Bus option' }, { icon: Car, label: 'Car transfer' }, { icon: MessageCircle, label: 'WhatsApp group' }], route: { from: 'Booking agent', to: 'Client · Trainer · Team', channel: 'WhatsApp group', icon: MessageCircle, status: 'Share booking details after external booking; group requires authorization + Meta setup' } },
  { phase: 'LMS + ASSESSMENTS', title: 'Study materials and student results stay together', description: 'LMS staff organize documents and attempts; Ollama can suggest marks from readable submissions, then a trainer reviews and records final scores.', icon: ClipboardCheck, result: 'Grades reviewable', agent: 'Curriculum Quality Agent', owner: 'AI scores are provisional until trainer review; records retain attempt and grade history.', chips: [{ icon: BookOpen, label: 'Study materials' }, { icon: ClipboardCheck, label: 'Student answers' }, { icon: UserCheck, label: 'Trainer grades' }], route: { from: 'Learner / LMS team', to: 'Trainer', channel: 'Assessment workspace', icon: ClipboardCheck, status: 'Answers and provisional marks; trainer records final grade' } },
  { phase: 'INVOICE + DELIVERY', title: 'A named invoice is emailed to the client', description: 'The team creates an invoice PDF tied to the requirement, sends it to the client, and tracks send status separately from delivery or receipt confirmation.', icon: Receipt, result: 'Finance status recorded', agent: 'Payment Control Agent', owner: 'Invoice creation, approval, email send and delivery outcome are distinct states.', chips: [{ icon: FileText, label: 'Invoice_REQ-2048.pdf' }, { icon: Mail, label: 'Gmail to client' }, { icon: MailCheck, label: 'Send / delivery status' }], route: { from: 'Finance team', to: 'Client', channel: 'Gmail · Invoice_REQ-2048.pdf', icon: Mail, status: 'Send result tracked; email delivery/receipt is a separate outcome' }, response: { from: 'Client', to: 'Finance team', channel: 'Client reply / receipt', icon: Reply, status: 'Receipt or reply shown only when the mailbox/provider reports it' } },
]

const AGENT_ROSTER = [
  { name: 'Client Requirement Agent', icon: Inbox },
  { name: 'Trainer Matching Agent', icon: Users },
  { name: 'Outreach Agent', icon: Send },
  { name: 'Commercial Agent', icon: FileText },
  { name: 'Interview Scheduling Agent', icon: Calendar },
  { name: 'Exception Review Agent', icon: ShieldCheck },
  { name: 'Curriculum Quality Agent', icon: BookOpen },
  { name: 'Resume Evidence Agent', icon: Search },
  { name: 'Travel Logistics Agent', icon: Plane },
  { name: 'Payment Control Agent', icon: Receipt },
]

function CommunicationPath({ route }) {
  const RouteIcon = route.icon
  return (
    <div className="agentic-route" aria-label={`${route.from} to ${route.to} via ${route.channel}`}>
      <div className="agentic-route-party"><small>FROM</small><strong>{route.from}</strong></div>
      <div className="agentic-route-center">
        <span className="agentic-route-channel"><RouteIcon size={13} />{route.channel}</span>
        <span className="agentic-route-track" aria-hidden="true"><i><Send size={11} /></i></span>
      </div>
      <div className="agentic-route-party"><small>TO</small><strong>{route.to}</strong></div>
      <div className="agentic-route-status">{route.status}</div>
    </div>
  )
}

function AgenticJourney() {
  const [activeIndex, setActiveIndex] = useState(0)
  const [isPaused, setIsPaused] = useState(false)
  const activeStep = AGENTIC_STEPS[activeIndex]
  const StepIcon = activeStep.icon

  useEffect(() => {
    if (isPaused || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return undefined
    const timer = window.setInterval(() => setActiveIndex(index => (index + 1) % AGENTIC_STEPS.length), 5200)
    return () => window.clearInterval(timer)
  }, [isPaused])

  const move = (direction) => {
    setActiveIndex(index => (index + direction + AGENTIC_STEPS.length) % AGENTIC_STEPS.length)
    setIsPaused(true)
  }

  return (
    <section className="agentic-journey" aria-labelledby="agentic-journey-title">
      <div className="agentic-journey-head">
        <div>
          <div className="agentic-journey-kicker"><Workflow size={15} /> Agentic workflow</div>
          <h3 id="agentic-journey-title">One request. Followed all the way through.</h3>
          <p>The workflow orchestrator connects specialist agents, application steps and human decisions. Watch one requirement move from intake to delivery and finance.</p>
        </div>
        <div className="agentic-orchestrator-tag"><i><Workflow size={17} /></i>Workflow orchestrator</div>
      </div>

      <div className="agentic-network" aria-label="Ten agent roles connected to the workflow orchestrator">
        <div className="agentic-network-hub"><Workflow size={17} />Workflow orchestrator</div>
        <div className="agentic-network-rows">
          {[AGENT_ROSTER.slice(0, 5), AGENT_ROSTER.slice(5)].map((row, rowIndex) => (
            <div className="agentic-network-row" key={`agent-row-${rowIndex}`}>
              {row.map((agent) => <div className="agentic-network-agent" key={agent.name}><agent.icon size={15} />{agent.name}</div>)}
            </div>
          ))}
        </div>
        <p className="agentic-network-note">The orchestrator routes work to relevant specialists as needed; agents do not all run in a fixed sequence.</p>
      </div>

      <div className="agentic-storyboard">
        <div className={`agentic-scene${isPaused ? ' is-paused' : ''}`} key={activeIndex} aria-live="polite">
          <div className="agentic-scene-top">
            <span className="agentic-stage-label">PHASE {String(activeIndex + 1).padStart(2, '0')} · {activeStep.phase} · REQ-2048</span>
            <span className="agentic-stage-result"><CheckCircle size={13} />{activeStep.result}</span>
          </div>
          <div className="agentic-scene-content">
            <div className="agentic-scene-icon"><StepIcon size={34} /></div>
            <div><h4>{activeStep.title}</h4><p>{activeStep.description}</p></div>
          </div>
          <div className="agentic-scene-flow">
            {activeStep.chips.map((chip, index) => {
              const ChipIcon = chip.icon
              return <Fragment key={chip.label}>{index > 0 && <span className="agentic-flow-arrow"><ArrowRight size={14} /></span>}<span className="agentic-flow-chip"><ChipIcon size={14} />{chip.label}</span></Fragment>
            })}
          </div>
          {[activeStep.route, activeStep.response].filter(Boolean).map((route, index) => <CommunicationPath key={`${route.channel}-${index}`} route={route} />)}
          <div className="agentic-scene-progress" aria-hidden="true"><span /></div>
        </div>

        <aside className="agentic-side" aria-label="Workflow agent and controls">
          <div className="agentic-agent-label"><small>Specialist agent</small><div className="agentic-agent-name"><Sparkles size={15} />{activeStep.agent}</div><p>{activeStep.owner}</p></div>
          <div className="agentic-crosscut"><ShieldCheck size={15} /><span><strong>Workflow Exception Review Agent</strong> monitors stalled or failed steps across the journey.</span></div>
          <div>
            <div className="agentic-progress-label"><span>Journey progress</span><span>{String(activeIndex + 1).padStart(2, '0')} / {String(AGENTIC_STEPS.length).padStart(2, '0')}</span></div>
            <div className="agentic-progress-dots" role="group" aria-label="Choose workflow phase">
              {AGENTIC_STEPS.map((step, index) => <button key={step.title} type="button" className={index === activeIndex ? 'is-active' : ''} aria-label={`Show phase ${index + 1}: ${step.title}`} aria-current={index === activeIndex ? 'step' : undefined} onClick={() => { setActiveIndex(index); setIsPaused(true) }} />)}
            </div>
          </div>
          <div className="agentic-controls"><button className="agentic-control-button" type="button" onClick={() => move(-1)} aria-label="Previous phase"><ChevronLeft size={15} />Previous</button><button className="agentic-control-button" type="button" onClick={() => setIsPaused(paused => !paused)}>{isPaused ? <Play size={14} /> : <Pause size={14} />}{isPaused ? 'Play story' : 'Pause'}</button><button className="agentic-control-button" type="button" onClick={() => move(1)} aria-label="Next phase">Next<ChevronRight size={15} /></button></div>
        </aside>
      </div>
      <div className="agentic-support" aria-label="Connected TrainerSync workspaces">
        {[
          { icon: UserCheck, label: 'Client + trainer portals' },
          { icon: Users, label: 'Trainer applications + opportunities' },
          { icon: PhoneCall, label: 'Voice assistant' },
          { icon: MailCheck, label: 'WhatsApp groups + email logs' },
          { icon: LayoutDashboard, label: 'Operations + analytics' },
        ].map((item) => <div className="agentic-support-item" key={item.label}><item.icon size={15} />{item.label}</div>)}
      </div>
    </section>
  )
}


// ─── Integration logos ────────────────────────────────────────


// ─── Workflow Flow ────────────────────────────────────────────
function HeroImagePanel() {
  return (
    <div className="hero-scene" role="group" aria-label="TrainerSync training operations preview">
      <img className="hero-person" src="/images/trainer-sync-hero.png" alt="Training operations team member" />
      <div className="hero-image-panel">
        <div className="preview-topbar">
          <div className="preview-brand-icon"><LayoutDashboard size={17} /></div>
          <div className="preview-heading"><strong>Requirement operations</strong><span>Training delivery workspace</span></div>
          <div className="preview-search"><Search size={12} /><span>Search trainers, skills, requests</span><kbd>Ctrl K</kbd></div>
          <span className="preview-demo-label"><i /> WORKSPACE</span>
        </div>

        <div className="preview-body">
        <div className="preview-request-card">
          <div className="preview-request-heading">
            <div><span className="preview-overline">CLIENT REQUIREMENT · REQ-2048</span><h3>DevOps enablement</h3></div>
            <span className="preview-status"><i /> In progress</span>
          </div>
          <div className="preview-request-meta">
            <div><span>FORMAT</span><strong>Instructor-led</strong></div>
            <div><span>MATCHES</span><strong>3 profiles ready</strong></div>
            <div><span>NEXT ACTION</span><strong>Client review</strong></div>
          </div>
        </div>

        <div className="preview-journey" aria-label="Requirement progress: request, match, shortlist complete; client handoff in progress; interview next">
          <div className="preview-journey-head"><strong>Requirement progress</strong><span><b>63%</b> · Client handoff</span></div>
          <div className="preview-journey-track">
            {[
              ['Request', 'complete', Inbox], ['Match', 'complete', Brain], ['Shortlist', 'complete', Filter], ['Handoff', 'current', Send], ['Interview', '', Calendar],
            ].map(([label, state, Icon]) => (
              <div className={`preview-journey-step ${state}`} key={label}>
                <span><Icon size={14} strokeWidth={state === 'current' ? 2.4 : 2} /></span>
                <small>{label}</small>
              </div>
            ))}
          </div>
        </div>

        <div className="preview-lower-grid">
          <div className="preview-match-card">
            <div className="preview-card-head"><strong>Trainer matches</strong><span>Ranked for review</span></div>
            {[
              ['AG', 'Anil G.', 'AWS · Kubernetes', '94%'],
              ['YP', 'Yamuna P.', 'Python · Azure', '88%'],
              ['SK', 'Shiva K.', 'Docker · CI/CD', '82%'],
            ].map(([initials, name, skills, score]) => (
              <div className="preview-trainer-row" key={initials}>
                <span className="preview-avatar" aria-label={`${name} trainer profile`}><UserCheck size={14} /></span>
                <span className="preview-trainer-details"><strong>{name}</strong><small>{skills}</small></span>
                <span className="preview-score">{score}<i style={{ '--score': score }} /></span>
              </div>
            ))}
          </div>

          <div className="preview-next-card">
            <div className="preview-next-kicker"><i /> NEXT STEP</div>
            <h4>Client handoff</h4>
            <p>Share the reviewed profiles and available interview slots with the client.</p>
            <div className="preview-next-divider" />
            <div className="preview-next-foot">
              <span><UserCheck size={12} /></span>
              <div>Decision owner<small>Client selects who to meet</small></div>
            </div>
          </div>
        </div>
        </div>
      </div>
      <div className="hero-floating-match" aria-hidden="true">
        <span className="hero-floating-match-label"><Brain size={12} /> Match insight</span>
        <strong>3 trainer profiles ready</strong>
        <small>Skills · availability · experience</small>
        <span className="hero-floating-match-bar"><i /></span>
      </div>
    </div>
  )
}

// ─── MAIN HOME ────────────────────────────────────────────────
export default function Home({ user, onLogout }) {
  const navigate = useNavigate()
  const portalPath = user?.role === 'trainer' ? '/trainer-portal' : user?.role === 'client' ? '/client-portal' : '/dashboard'
  const portalLabel = user?.role === 'trainer' ? 'My trainer portal' : user?.role === 'client' ? 'My client portal' : 'Open Clahan'
  const [navScrolled, setNavScrolled] = useState(false)

  useEffect(() => {
    const fn = () => setNavScrolled(window.scrollY > 30)
    window.addEventListener('scroll', fn)
    return () => window.removeEventListener('scroll', fn)
  }, [])

  const NAV_LINKS = [
    ['Workflow', '#workflow'],
    ['Platform features', '#features'],
    ['Pipeline', '#pipeline'],
  ]

  return (
    <div className="home-page" style={{ minHeight: '100vh', background: T.bg, color: T.textPrimary, overflowX: 'hidden' }}>
      <style>{CSS}</style>

      {/* ══════════════════════════════════════════════
          NAVBAR
      ══════════════════════════════════════════════ */}
      <nav style={{
        position: 'fixed', top: 0, left: 0, right: 0, zIndex: 1000, height: 56,
        background: navScrolled ? 'rgba(255,255,255,0.96)' : T.bg,
        backdropFilter: navScrolled ? 'blur(16px)' : 'none',
        borderBottom: `1px solid ${navScrolled ? T.border : 'transparent'}`,
        boxShadow: navScrolled ? T.shadow : 'none',
        transition: 'all 0.25s ease',
        display: 'flex', alignItems: 'center', justifyContent: 'space-between',
        padding: '0 28px',
      }}>
        {/* Logo */}
        <BrandMark size="sm" onClick={() => navigate('/home')} />

        {/* Desktop nav */}
        <div className="hide-mobile" style={{ display: 'flex', alignItems: 'center', gap: 2 }}>
          {NAV_LINKS.map(([label, href]) => (
            <a key={label} href={href} className="nav-link">{label}</a>
          ))}
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <button onClick={() => navigate(user ? portalPath : '/login')} className="btn-primary" style={{ padding: '7px 16px', fontSize: 13 }}>
            {user ? portalLabel : 'Staff sign in'} <ArrowRight size={13} />
          </button>
          {user && onLogout
            ? <button onClick={onLogout} className="hide-mobile btn-secondary" style={{ padding: '7px 14px', fontSize: 13 }}>Sign out</button>
            : <>
              <button onClick={() => navigate('/trainer-login')} className="hide-mobile btn-secondary" style={{ padding: '7px 14px', fontSize: 13 }}>Trainer sign up</button>
              <button onClick={() => navigate('/client-login')} className="hide-mobile btn-secondary" style={{ padding: '7px 14px', fontSize: 13 }}>Client sign up</button>
            </>}
        </div>
      </nav>

      {/* ══════════════════════════════════════════════
          HERO
      ══════════════════════════════════════════════ */}
      <div className="hero-stage">
      <section className="hero-main">
        <div className="hero-grid">

          {/* Left copy */}
          <div className="hero-copy">
            {/* Eyebrow */}
            <div className="fade-up" style={{ animationDelay: '0s', marginBottom: 14 }}>
              <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8, background: T.surface, border: `1px solid ${T.border}`, borderRadius: 100, padding: '5px 14px', boxShadow: T.shadow }}>
                <div className="live-ping">
                  <div style={{ width: 6, height: 6, borderRadius: '50%', background: T.green, position: 'relative', zIndex: 1, display: 'block' }} />
                </div>
                <span style={{ fontSize: 12.5, fontWeight: 700, color: T.brandDark }}>
                  Client requests · trainer matching · delivery operations
                </span>
              </div>
            </div>

            {/* Headline */}
            <h1 className="fade-up" style={{ animationDelay: '0.07s', fontSize: 'clamp(2.35rem, 4.8vw, 3.85rem)', fontWeight: 800, lineHeight: 1.02, letterSpacing: '-0.045em', color: '#0F172A', marginBottom: 18, maxWidth: 670 }}>
              From client request<br />
              <span style={{ color: T.brand, fontSize: '0.92em' }}>to training delivered.</span>
            </h1>

            <p className="fade-up" style={{ animationDelay: '0.14s', fontSize: 16.5, color: '#475569', lineHeight: 1.65, marginBottom: 22, maxWidth: 560 }}>
              TrainerSync turns client emails into separate, trackable requirements, then connects resume parsing, public trainer search, staff shortlisting, client replies, interviews, course assessments and finance in one workspace.
            </p>

            {/* Checklist */}
            <ul className="fade-up" style={{ animationDelay: '0.18s', listStyle: 'none', display: 'flex', flexDirection: 'column', gap: 6, marginBottom: 20, paddingLeft: 0 }}>
              {[
                { text: 'Parse client emails and keep a separate pipeline for every requirement', icon: Layers, color: '#EA580C' },
                { text: 'Parse resumes, search public LinkedIn results and review ranked trainer matches', icon: Brain, color: '#2563EB' },
                { text: 'Automate eligible client acknowledgements; use Ollama to draft trainer replies and ToCs', icon: Sparkles, color: '#3B82F6' },
                { text: 'Coordinate client decisions, Meet links, calendar invites and WhatsApp reminders', icon: Calendar, color: '#3B82F6' },
                { text: 'Manage LMS materials, student assessments, trainer grading and records', icon: FileText, color: '#059669' },
                { text: 'Track PO, invoice and offline logistics; travel reservations remain sandbox-only', icon: FileText, color: '#059669' },
              ].map((item) => (
                <li key={item.text} style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <div style={{ width: 20, height: 20, borderRadius: 6, background: `${item.color}15`, display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                    <item.icon size={11} color={item.color} />
                  </div>
                  <span style={{ fontSize: 13, lineHeight: 1.4, color: '#334155', fontWeight: 500 }}>{item.text}</span>
                </li>
              ))}
            </ul>

            {/* CTAs */}
            <div className="fade-up" style={{ animationDelay: '0.24s', display: 'flex', gap: 9, flexWrap: 'wrap', marginBottom: 20 }}>
              <button onClick={() => navigate(user ? portalPath : '/client-login')} className="btn-primary" style={{ padding: '10px 18px', fontSize: 13.5 }}>
                <LayoutDashboard size={14} /> {user ? portalLabel : 'Client workspace'}
              </button>
              {user
                ? <a href="#workflow" className="btn-secondary" style={{ padding: '10px 17px', fontSize: 13.5, textDecoration: 'none' }}><Play size={13} /> See how it works</a>
                : <button onClick={() => navigate('/trainer-login')} className="btn-secondary" style={{ padding: '10px 17px', fontSize: 13.5 }}><UserCheck size={14} /> Trainer portal</button>}
            </div>

          </div>

          {/* Right — Dashboard preview */}
          <div className="slide-r" style={{ animationDelay: '0.1s' }}>
            <HeroImagePanel />
          </div>
        </div>
      </section>

      </div>

      {/* ══════════════════════════════════════════════
          END-TO-END WORKFLOW AND OPERATIONS CARDS
      ══════════════════════════════════════════════ */}
      <section id="workflow" style={{ background: '#FFFFFF', borderTop: `1px solid ${T.border}`, borderBottom: `1px solid ${T.border}`, padding: '62px 24px 48px' }}>
        <div style={{ maxWidth: 1480, margin: '0 auto' }}>
          <div className="workflow-heading">
            <SectionHeader label="End-to-end workflow" labelIcon={Layers} title="From client request to training delivery" sub="AI assists with matching and drafting; clients and staff make the decisions. Every requirement keeps its own status from intake to delivery." center />
          </div>
          <div className="workflow-shell" style={{ gridTemplateColumns: '1fr' }}>
            <div className="workflow-panel">
              <div className="workflow-panel-head">
                <div className="workflow-panel-kicker"><Layers size={16} color={T.brand} />Connected workflow</div>
                <div className="workflow-live"><span />One trackable pipeline per request</div>
              </div>
              <div className="workflow-flow-scroll" aria-label="Seven stages from client request to training confirmation">
                <div className="workflow-grid">
                  {WORKFLOW.map((step, index) => (
                    <div key={step.label} className="workflow-step" style={{ '--workflow-color': step.color, '--workflow-soft': `${step.color}1A`, '--workflow-glow': `${step.color}42`, '--workflow-ring': `${step.color}66`, '--workflow-delay': `${index * 1.7}s` }}>
                      <div className="workflow-card">
                        <div className="workflow-number">{index + 1}</div>
                        <div className="workflow-copy">
                          <div className="workflow-icon"><step.icon size={20} color={step.color} /></div>
                          <div><div className="workflow-title">{step.label}</div><div className="workflow-desc">{step.desc}</div></div>
                        </div>
                        <div className="workflow-step-state"><span />{step.mode}</div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section id="features" style={{ background: 'linear-gradient(180deg, #F8FBFF, #EEF5FF 52%, #F8FBFF)', borderTop: `1px solid ${T.border}`, borderBottom: `1px solid ${T.border}`, padding: '76px 28px 88px' }}>
        <div style={{ maxWidth: 1440, margin: '0 auto' }}>
          <SectionHeader
            label="Platform Features"
            labelIcon={Sparkles}
            title="The operations behind every stage."
            sub="Explore the connected tools teams use to move each requirement from intake through trainer selection, delivery and finance."
            center
          />
          <FeatureTour stories={PRODUCT_STORIES} />
          <div className="product-stories">
            {PRODUCT_STORIES.map((story) => <ProductStory key={story.number} story={story} />)}
          </div>
          <AgenticJourney />
        </div>
      </section>



      {/* ══════════════════════════════════════════════
          FOOTER
      ══════════════════════════════════════════════ */}
      <footer style={{ background: '#FFFFFF', borderTop: `1px solid ${T.border}`, padding: '44px 28px 28px' }}>
        <div style={{ maxWidth: 1200, margin: '0 auto' }}>
          <div style={{ display: 'grid', gridTemplateColumns: '1.8fr 1fr 1fr', gap: 40, marginBottom: 36 }} className="cols-mobile-2">
            {/* Brand */}
            <div>
              <BrandMark size="sm" className="mb-3" onClick={() => navigate('/home')} />
              <p style={{ fontSize: 13, color: '#64748B', lineHeight: 1.7, maxWidth: 240 }}>
                TrainerSync organizes client requests, trainer matching, communication, course planning, and training delivery in one place.
              </p>
            </div>

            {[
              { title: 'Platform', links: ['Dashboard', 'AI Matching', 'Pipeline', 'Analytics', 'Client Inbox'] },
              { title: 'Company', links: ['About', 'Contact', 'Privacy Policy', 'Terms', 'Support'] },
            ].map(({ title, links }) => (
              <div key={title}>
                <p style={{ fontSize: 12, fontWeight: 700, color: '#64748B', textTransform: 'uppercase', letterSpacing: '0.06em', marginBottom: 14 }}>{title}</p>
                <ul style={{ listStyle: 'none', display: 'flex', flexDirection: 'column', gap: 8 }}>
                  {links.map(l => (
                    <li key={l}>
                      <button style={{ fontSize: 13, color: '#475569', cursor: 'pointer', transition: 'color 0.15s', background: 'none', border: 'none', padding: 0, font: 'inherit' }}
                        onMouseEnter={e => e.target.style.color = T.brand}
                        onMouseLeave={e => e.target.style.color = '#475569'}>{l}</button>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>

          <div style={{ borderTop: `1px solid ${T.border}`, paddingTop: 24, display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
            <p style={{ fontSize: 12.5, color: '#64748B', margin: 0 }}>© 2026 TrainerSync · Clahan Technologies. All rights reserved.</p>
            <p style={{ fontSize: 12, color: T.brandDark, margin: 0 }}>Match · Outreach · Track · Confirm</p>
          </div>
        </div>
      </footer>
    </div>
  )
}
