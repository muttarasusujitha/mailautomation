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
  Mail, MessageCircle, Bus, Car, Ticket, Share2, MapPin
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
  .hero-image-panel { --hero-preview-scale:.44; position:absolute; z-index:2; left:3%; top:49%; width:92%; height:72%; min-height:0; padding:17px 19px; border:2px solid rgba(255,255,255,.96); border-radius:25px; background:rgba(255,255,255,.98); box-shadow:0 24px 58px rgba(30,64,175,.2),0 0 0 1px rgba(37,99,235,.13),inset 0 1px 0 #fff; backdrop-filter:blur(8px); transform-origin:top left; transform-style:preserve-3d; animation:dashboardDrift 8s ease-in-out infinite; }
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
  @keyframes dashboardDrift { 0%,100% { transform:perspective(1500px) rotateY(-5deg) rotateX(1deg) translateY(0) scale(var(--hero-preview-scale)); } 50% { transform:perspective(1500px) rotateY(-3deg) rotateX(.5deg) translateY(-5px) scale(var(--hero-preview-scale)); } }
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
  .agentic-journey { position:relative; margin-top:22px; padding:16px 0; overflow:visible; border:0; border-radius:0; background:radial-gradient(ellipse at 78% 12%,rgba(219,234,254,.34),transparent 40%); box-shadow:none; }
  .agentic-journey-head { margin-bottom:6px; }
  .agentic-journey-kicker { display:flex; align-items:center; gap:8px; color:#2563EB; font-size:11px; font-weight:850; letter-spacing:.12em; text-transform:uppercase; }
  .agentic-journey-head h3 { margin:7px 0 5px; color:#0F172A; font-size:clamp(24px,3vw,36px); line-height:1.08; letter-spacing:-.045em; }
  .agentic-journey-head p { max-width:920px; margin:0; color:#52627A; font-size:13px; line-height:1.5; }
  .agentic-intro { position:relative; display:grid; place-items:center; min-height:145px; max-height:150px; overflow:hidden; transition:opacity .65s ease,transform .65s ease,max-height .65s ease,min-height .65s ease,margin .65s ease; }
  .agentic-intro.is-leaving { max-height:0; min-height:0; margin:0; opacity:0; transform:scale(.96); pointer-events:none; }
  .agentic-intro-core { position:relative; z-index:2; display:grid; justify-items:center; gap:9px; color:#1D4ED8; animation:agenticOrchestratorFlash 1.4s ease-in-out 2; }
  .agentic-intro-core-icon { display:grid; place-items:center; width:62px; height:62px; border:2px solid #60A5FA; border-radius:50%; background:#fff; box-shadow:0 0 0 10px rgba(219,234,254,.65),0 0 38px rgba(37,99,235,.24); }
  .agentic-intro-core strong { font-size:15px; }
  .agentic-intro-ring { position:absolute; width:min(660px,90%); height:128px; border:1px dotted #93C5FD; border-radius:50%; animation:agenticRing 6s linear infinite; }
  .agentic-intro-ring::before,.agentic-intro-ring::after { content:''; position:absolute; inset:17px 12%; border:1px dotted rgba(96,165,250,.6); border-radius:50%; }
  .agentic-intro-ring::after { inset:38px 24%; }
  .agentic-agent-orbit { position:absolute; inset:0; display:flex; align-items:center; justify-content:center; pointer-events:none; }
  .agentic-agent-orbit-item { position:absolute; display:flex; align-items:center; gap:7px; max-width:200px; color:#334155; font-size:11px; font-weight:750; white-space:nowrap; opacity:0; animation:agenticAgentAppear .55s ease forwards; }
  .agentic-agent-orbit-item svg { flex:0 0 auto; color:#2563EB; }
  .agentic-agent-orbit-item:nth-child(1) { --x:-300px; --y:-47px; animation-delay:.10s; }
  .agentic-agent-orbit-item:nth-child(2) { --x:-190px; --y:-58px; animation-delay:.18s; }
  .agentic-agent-orbit-item:nth-child(3) { --x:-65px; --y:-61px; animation-delay:.26s; }
  .agentic-agent-orbit-item:nth-child(4) { --x:76px; --y:-58px; animation-delay:.34s; }
  .agentic-agent-orbit-item:nth-child(5) { --x:220px; --y:-47px; animation-delay:.42s; }
  .agentic-agent-orbit-item:nth-child(6) { --x:-280px; --y:48px; animation-delay:.50s; }
  .agentic-agent-orbit-item:nth-child(7) { --x:-130px; --y:59px; animation-delay:.58s; }
  .agentic-agent-orbit-item:nth-child(8) { --x:30px; --y:60px; animation-delay:.66s; }
  .agentic-agent-orbit-item:nth-child(9) { --x:180px; --y:55px; animation-delay:.74s; }
  .agentic-agent-orbit-item:nth-child(10) { --x:310px; --y:44px; animation-delay:.82s; }
  @keyframes agenticAgentAppear { from { opacity:0; transform:translate(-50%,-50%) scale(.85); } to { opacity:1; transform:translate(calc(var(--x) - 50%),calc(var(--y) - 50%)) scale(1); } }
  @keyframes agenticOrchestratorFlash { 0%,100% { opacity:.35; filter:brightness(1); } 50% { opacity:1; filter:brightness(1.2); } }
  @keyframes agenticRing { to { transform:rotate(360deg); } }
  .agentic-story { transition:opacity .5s ease,transform .5s ease; }
  .agentic-story.is-entering { animation:agenticStoryEnter .7s cubic-bezier(.2,.8,.2,1) both; }
  @keyframes agenticStoryEnter { from { opacity:0; transform:translateY(15px); } to { opacity:1; transform:translateY(0); } }
  .agentic-timeline-wrap { position:relative; margin:0 0 8px; overflow:visible; }
  .agentic-timeline-scroll { position:relative; overflow:visible; padding:3px 0 5px; }
  .agentic-timeline { position:relative; display:grid; grid-template-columns:repeat(13,minmax(0,1fr)); width:100%; }
  .agentic-timeline::before { content:''; position:absolute; z-index:0; top:17px; left:20px; right:20px; height:2px; background:repeating-linear-gradient(90deg,#9CC5FF 0 4px,transparent 4px 10px); }
  .agentic-timeline-progress { position:absolute; z-index:1; top:17px; left:20px; width:calc(100% - 40px); height:2px; transform:scaleX(var(--journey-progress)); transform-origin:left; background:#2563EB; box-shadow:0 0 12px rgba(37,99,235,.45); transition:transform .55s ease; }
  .agentic-timeline-progress::after { content:''; position:absolute; right:-4px; top:-3px; width:7px; height:7px; border-radius:50%; background:#2563EB; box-shadow:0 0 0 5px #DBEAFE; }
  .agentic-timeline-step { position:relative; z-index:2; display:grid; justify-items:center; align-content:start; gap:5px; min-width:0; padding:0 4px; border:0; background:transparent; color:#718096; text-align:center; font:inherit; cursor:pointer; }
  .agentic-timeline-icon { display:grid; place-items:center; width:34px; height:34px; border:1.5px solid #CBD5E1; border-radius:50%; background:#fff; color:#94A3B8; transition:all .35s ease; }
  .agentic-timeline-step.is-complete .agentic-timeline-icon { border-color:#93C5FD; color:#2563EB; }
  .agentic-timeline-step.is-active { color:#1D4ED8; }
  .agentic-timeline-step.is-active .agentic-timeline-icon { width:40px; height:40px; margin-top:-3px; border:2px solid #2563EB; background:#EFF6FF; color:#1D4ED8; box-shadow:0 0 0 8px rgba(219,234,254,.78); transform:scale(1.04); }
  .agentic-timeline-step strong { max-width:100%; font-size:clamp(7px,.68vw,9px); line-height:1.15; overflow-wrap:anywhere; }
  .agentic-scene-layout { display:grid; grid-template-columns:minmax(0,1fr) minmax(280px,.8fr); align-items:center; gap:clamp(16px,2.5vw,30px); min-height:155px; padding:0; }
  .agentic-flow-visual { position:relative; min-height:155px; overflow:hidden; background-image:linear-gradient(rgba(147,197,253,.09) 1px,transparent 1px),linear-gradient(90deg,rgba(147,197,253,.09) 1px,transparent 1px); background-size:26px 26px; mask-image:linear-gradient(90deg,transparent,#000 8%,#000 92%,transparent); }
  .agentic-flow-svg { position:absolute; inset:0; width:100%; height:100%; overflow:visible; }
  .agentic-flow-path { fill:none; stroke-width:2; stroke-dasharray:7 9; stroke-linecap:round; animation:agenticDashes 1.35s linear infinite; }
  .agentic-flow-path.path-blue { stroke:#3B82F6; }
  .agentic-flow-path.path-sky { stroke:#7CB8FF; animation-delay:-.35s; }
  .agentic-flow-path.path-pink { stroke:#E879B9; animation-delay:-.7s; }
  .agentic-flow-path.path-lilac { stroke:#F0A6D2; animation-delay:-1s; }
  .agentic-flow-pulse { fill:#fff; stroke:#2563EB; stroke-width:3; filter:drop-shadow(0 0 5px rgba(37,99,235,.55)); }
  @keyframes agenticDashes { to { stroke-dashoffset:-32; } }
  .agentic-flow-source { position:absolute; z-index:2; left:3%; display:grid; place-items:center; width:35px; height:35px; border:1px solid #BFDBFE; border-radius:50%; color:#2563EB; background:rgba(255,255,255,.95); box-shadow:0 4px 16px rgba(37,99,235,.09); animation:agenticSourceIn .55s cubic-bezier(.2,.8,.2,1) both; }
  .agentic-flow-source:nth-of-type(1) { top:7%; }
  .agentic-flow-source:nth-of-type(2) { top:29%; }
  .agentic-flow-source:nth-of-type(3) { top:56%; }
  .agentic-flow-source:nth-of-type(4) { top:79%; }
  @keyframes agenticSourceIn { from { opacity:0; transform:translateX(-14px) scale(.8); } to { opacity:1; transform:none; } }
  .agentic-flow-core { position:absolute; z-index:3; top:50%; left:50%; display:grid; place-items:center; width:68px; height:68px; border:2px solid #60A5FA; border-radius:50%; background:linear-gradient(145deg,#fff,#EFF6FF); color:#1D4ED8; box-shadow:0 0 0 9px rgba(219,234,254,.8),0 9px 28px rgba(37,99,235,.2); transform:translate(-50%,-50%); animation:agenticCorePulse 2.3s ease-in-out infinite; }
  .agentic-flow-core::after { content:''; position:absolute; inset:-14px; border:1px solid rgba(59,130,246,.35); border-radius:50%; animation:agenticCoreRing 2.2s ease-out infinite; }
  @keyframes agenticCorePulse { 0%,100% { box-shadow:0 0 0 8px rgba(219,234,254,.7),0 9px 28px rgba(37,99,235,.16); } 50% { box-shadow:0 0 0 13px rgba(219,234,254,.42),0 10px 34px rgba(37,99,235,.26); } }
  @keyframes agenticCoreRing { 0% { transform:scale(.82); opacity:.8; } 100% { transform:scale(1.28); opacity:0; } }
  .agentic-flow-destination { position:absolute; z-index:2; top:50%; right:3%; display:grid; justify-items:center; gap:4px; color:#334155; font-size:9px; font-weight:750; transform:translateY(-50%); }
  .agentic-flow-destination i { display:grid; place-items:center; width:39px; height:39px; border:1.5px solid #BFDBFE; border-radius:50%; background:#fff; color:#2563EB; font-style:normal; }
  .agentic-stage-copy { min-width:0; animation:agenticCopyIn .48s ease both; }
  @keyframes agenticCopyIn { from { opacity:0; transform:translateX(12px); } to { opacity:1; transform:none; } }
  .agentic-stage-label { color:#1D4ED8; font-size:10px; font-weight:850; letter-spacing:.12em; text-transform:uppercase; }
  .agentic-stage-copy h4 { margin:10px 0 10px; color:#0F172A; font-size:clamp(22px,2.6vw,34px); line-height:1.12; letter-spacing:-.035em; }
  .agentic-stage-copy > p { margin:0; color:#52627A; font-size:13px; line-height:1.7; }
  .agentic-result { display:inline-flex; align-items:center; gap:6px; margin-top:12px; color:#1D4ED8; font-size:10px; font-weight:800; }
  .agentic-agent-label { display:grid; gap:7px; padding-left:18px; border-left:4px solid #60A5FA; }
  .agentic-agent-label small { color:#7B8BA4; font-size:9px; font-weight:850; letter-spacing:.12em; text-transform:uppercase; }
  .agentic-agent-name { display:flex; align-items:center; gap:9px; color:#1E293B; font-size:13px; font-weight:800; }
  .agentic-agent-name svg { color:#2563EB; }
  .agentic-agent-label p { margin:0; color:#64748B; font-size:11px; line-height:1.55; }
  .agentic-flowline { display:flex; flex-wrap:wrap; align-items:center; gap:4px 0; margin:4px 0 2px; overflow:visible; padding:3px 0 5px; }
  .agentic-flow-node { display:flex; align-items:center; gap:5px; flex:0 0 auto; color:#334155; font-size:9px; font-weight:750; white-space:nowrap; animation:agenticFlowAppear .35s ease both; }
  .agentic-flow-node-icon { display:grid; place-items:center; width:26px; height:26px; border:1px solid #BFDBFE; border-radius:50%; color:#2563EB; background:#fff; }
  .agentic-flow-link { width:clamp(12px,2vw,24px); height:1px; margin:0 5px; flex:0 0 auto; background:repeating-linear-gradient(90deg,#60A5FA 0 4px,transparent 4px 8px); }
  @keyframes agenticFlowAppear { from { opacity:0; transform:translateX(-7px); } to { opacity:1; transform:none; } }
  .agentic-communication { display:grid; grid-template-columns:minmax(110px,.65fr) minmax(130px,1fr) minmax(130px,.8fr); align-items:center; gap:10px; margin:4px 0 0; }
  .agentic-party { display:grid; gap:4px; min-width:0; }
  .agentic-party small { color:#8292AA; font-size:8px; font-weight:850; letter-spacing:.1em; text-transform:uppercase; }
  .agentic-party strong { color:#26364D; font-size:10px; line-height:1.4; }
  .agentic-channel { display:flex; align-items:center; justify-content:center; gap:7px; color:#1D4ED8; font-size:10px; font-weight:800; }
  .agentic-message-track { position:relative; height:19px; margin-top:6px; }
  .agentic-message-track::before { content:''; position:absolute; top:9px; left:0; right:0; border-top:2px dotted #93C5FD; }
  .agentic-message-track svg { position:absolute; top:1px; left:0; padding:3px; border-radius:50%; background:#EFF6FF; color:#2563EB; animation:agenticMessageMove 2.4s ease-in-out infinite alternate; }
  @keyframes agenticMessageMove { to { left:calc(100% - 24px); } }
  .agentic-route-status { grid-column:1/-1; margin-top:-8px; color:#64748B; font-size:9px; line-height:1.35; }
  .agentic-controls { display:flex; align-items:center; justify-content:center; gap:9px; margin-top:4px; }
  .agentic-control-button { display:inline-flex; align-items:center; justify-content:center; gap:6px; min-height:30px; padding:8px 12px; border:1px solid #BFDBFE; border-radius:999px; background:#fff; color:#1D4ED8; font:inherit; font-size:11px; font-weight:800; cursor:pointer; transition:background .18s ease,transform .18s ease; }
  .agentic-control-button:hover { background:#EFF6FF; transform:translateY(-1px); }
  .agentic-control-button:focus-visible,.agentic-timeline-step:focus-visible { outline:3px solid #93C5FD; outline-offset:4px; }
  .agentic-progress-label { display:flex; justify-content:center; gap:8px; margin-top:4px; color:#52627A; font-size:10px; font-weight:750; }
  .agentic-support { display:none; }
  @media(max-width:900px) { .agentic-agent-orbit-item:nth-child(1) { --x:-250px; } .agentic-agent-orbit-item:nth-child(5) { --x:250px; } .agentic-agent-orbit-item:nth-child(6) { --x:-245px; } .agentic-agent-orbit-item:nth-child(10) { --x:255px; } .agentic-scene-layout { grid-template-columns:1fr; gap:6px; } .agentic-flow-visual { min-height:190px; } .agentic-agent-label { margin-left:0; } }
  @media(max-width:620px) { .agentic-journey { padding:18px 0; border-radius:0; } .agentic-intro { min-height:260px; max-height:270px; } .agentic-intro-ring { width:95%; height:220px; } .agentic-agent-orbit-item { max-width:145px; font-size:9px; white-space:normal; } .agentic-agent-orbit-item:nth-child(1) { --x:-105px; --y:-100px; } .agentic-agent-orbit-item:nth-child(2) { --x:0px; --y:-117px; } .agentic-agent-orbit-item:nth-child(3) { --x:105px; --y:-100px; } .agentic-agent-orbit-item:nth-child(4) { --x:-112px; --y:-54px; } .agentic-agent-orbit-item:nth-child(5) { --x:112px; --y:-50px; } .agentic-agent-orbit-item:nth-child(6) { --x:-112px; --y:55px; } .agentic-agent-orbit-item:nth-child(7) { --x:0px; --y:62px; } .agentic-agent-orbit-item:nth-child(8) { --x:112px; --y:58px; } .agentic-agent-orbit-item:nth-child(9) { --x:-72px; --y:112px; } .agentic-agent-orbit-item:nth-child(10) { --x:78px; --y:112px; } .agentic-timeline { grid-template-columns:repeat(13,minmax(0,1fr)); } .agentic-timeline-step { padding:0; } .agentic-timeline-icon { width:20px; height:20px; border-width:1px; } .agentic-timeline-icon svg { width:13px; height:13px; } .agentic-timeline-step.is-active .agentic-timeline-icon { width:24px; height:24px; margin-top:-2px; box-shadow:0 0 0 3px rgba(219,234,254,.78); } .agentic-timeline-step strong { display:none; } .agentic-flow-visual { min-height:165px; } .agentic-flow-source { width:31px; height:31px; } .agentic-flow-core { width:58px; height:58px; } .agentic-stage-copy h4 { font-size:23px; } .agentic-agent-label,.agentic-flowline,.agentic-communication { margin-left:0; } .agentic-flowline { margin-top:12px; } .agentic-communication { grid-template-columns:minmax(70px,.6fr) minmax(95px,1fr) minmax(85px,.7fr); gap:7px; } .agentic-party strong,.agentic-route-status { font-size:9px; } }
  @media(prefers-reduced-motion: reduce) { .agentic-intro-core,.agentic-intro-ring,.agentic-agent-orbit-item,.agentic-story.is-entering,.agentic-flow-path,.agentic-flow-source,.agentic-flow-core,.agentic-flow-core::after,.agentic-stage-copy,.agentic-message-track svg { animation:none !important; } .agentic-intro,.agentic-story,.agentic-timeline-progress,.agentic-timeline-icon { transition:none; } }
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
  .feature-tour { width:min(1000px,100%); margin:0 auto 24px; padding:18px; gap:16px; border-width:1.5px; border-radius:20px; }
  .feature-tour-nav { gap:6px; }
  .feature-tour-nav h3 { font-size:clamp(21px,2.2vw,27px); }
  .feature-tour-preview { min-height:260px; padding:15px; border-width:1.5px; border-radius:17px; }
  .feature-tour-preview-head { margin-bottom:14px; }
  .feature-tour-preview-title i { width:36px; height:36px; }
  .feature-tour-records { gap:7px; }
  .feature-tour-record { min-height:42px; padding:6px 9px; border-radius:10px; }
  .feature-tour-record-icon { width:25px; height:25px; border-radius:8px; }
  .feature-tour-progress { margin-top:14px; }
  .product-stories { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:18px; max-width:1280px; margin:0 auto; }
  .product-story { display:flex; flex-direction:column; gap:10px; min-height:0; height:auto; padding:20px; border-width:2px; border-radius:19px; }
  .product-story:nth-child(even) .story-copy,.product-story:nth-child(even) .story-visual { order:initial; }
  .product-story::before { left:20px; width:46px; height:5px; }
  .story-eyebrow { margin-bottom:8px; }
  .story-eyebrow b { width:25px; height:25px; border-radius:8px; }
  .story-copy h3 { margin-bottom:7px; font-size:clamp(17px,1.45vw,21px); }
  .story-solution-label { margin:0 0 3px; color:var(--story-color); font-size:9px; font-weight:850; letter-spacing:.1em; text-transform:uppercase; }
  .story-copy > p { -webkit-line-clamp:3; margin-bottom:7px; font-size:11px; }
  .story-points { gap:5px; }
  .story-points li { font-size:10px; }
  .story-points svg { width:12px; height:12px; }
  .story-visual { margin-top:0; padding:9px; border-width:1px; border-radius:14px; }
  .story-window-head { min-height:36px; padding-inline:9px; }
  .story-data-row { min-height:31px; }
  .story-data-icon { width:21px; height:21px; border-radius:7px; }
  .story-data-main { gap:7px; }
  .story-window-body { padding:2px 8px 5px; }
  .story-bottom-note { margin-top:5px; font-size:7px; }
  @media(max-width:900px) { .product-stories { grid-template-columns:1fr; max-width:720px; } .product-story { padding:22px; } .story-copy h3 { font-size:21px; } .feature-tour-preview { min-height:260px; } }
  @media(max-width:620px) { .feature-tour { padding:16px; border-radius:18px; } .feature-tour-preview { min-height:240px; padding:13px; } .product-story { padding:18px; } }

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

  /* LinkedIn sourcing story: two public discovery streams merge into staff review. */
  .linkedin-sourcing { position:relative; overflow:hidden; padding:54px 24px 48px; background:radial-gradient(ellipse at 50% 0%,rgba(191,219,254,.38),transparent 54%),linear-gradient(180deg,#F7FAFF,#fff); }
  .linkedin-sourcing-inner { width:min(1480px,100%); margin:0 auto; }
  .linkedin-sourcing-heading { max-width:900px; margin:0 auto 12px; text-align:center; }
  .linkedin-sourcing-kicker { display:inline-flex; align-items:center; gap:9px; margin-bottom:11px; color:#2563EB; font-size:11px; font-weight:850; letter-spacing:.12em; text-transform:uppercase; }
  .linkedin-sourcing-title { margin:0 0 10px; color:#0F172A; font-family:'Plus Jakarta Sans',system-ui,sans-serif; font-size:clamp(26px,3.2vw,42px); line-height:1.08; letter-spacing:-.045em; }
  .linkedin-sourcing-intro { max-width:780px; margin:0 auto; color:#52627A; font-size:14px; line-height:1.65; }
  .linkedin-brand-mark { display:inline-grid; place-items:center; flex:0 0 auto; width:46px; height:46px; border-radius:12px; background:#0A66C2; box-shadow:0 6px 18px rgba(10,102,194,.22); }
  .linkedin-brand-mark svg { width:67%; height:67%; }
  .linkedin-flow-scene { position:relative; min-height:300px; margin:4px auto 0; }
  .linkedin-flow-svg { position:absolute; inset:0; width:100%; height:100%; overflow:visible; }
  .linkedin-flow-path-glow { fill:none; stroke-width:11; stroke-linecap:round; opacity:.17; filter:blur(2px); }
  .linkedin-flow-path { fill:none; stroke-width:2.5; stroke-dasharray:8 12; stroke-linecap:round; animation:linkedinFlowDash 1.35s linear infinite; }
  .linkedin-flow-client { stroke:#0A66C2; }
  .linkedin-flow-trainer { stroke:#60A5FA; animation-delay:-.5s; }
  .linkedin-flow-merge { stroke:#E879B9; animation-delay:-.85s; }
  .linkedin-flow-continue { stroke:#2563EB; animation-delay:-.25s; }
  @keyframes linkedinFlowDash { to { stroke-dashoffset:-40; } }
  .linkedin-flow-junction { fill:#fff; stroke:#2563EB; stroke-width:3; filter:drop-shadow(0 0 8px rgba(37,99,235,.42)); }
  .linkedin-flow-node { position:absolute; z-index:2; display:flex; align-items:center; gap:12px; max-width:290px; color:#17233B; }
  .linkedin-flow-node-copy { display:grid; gap:5px; }
  .linkedin-flow-node-copy strong { color:#17233B; font-size:14px; line-height:1.25; }
  .linkedin-flow-node-copy small { color:#64748B; font-size:11px; line-height:1.4; }
  .linkedin-flow-client-node { top:16%; left:1%; }
  .linkedin-flow-trainer-node { bottom:14%; left:1%; }
  .linkedin-flow-match-node { top:50%; left:53%; transform:translate(-50%,-50%); align-items:center; max-width:260px; }
  .linkedin-flow-match-icon { display:grid; place-items:center; width:62px; height:62px; flex:0 0 auto; border:2px solid #60A5FA; border-radius:50%; color:#1D4ED8; background:linear-gradient(145deg,#fff,#EFF6FF); box-shadow:0 0 0 10px rgba(219,234,254,.65),0 8px 25px rgba(37,99,235,.15); animation:linkedinHubPulse 2.6s ease-in-out infinite; }
  @keyframes linkedinHubPulse { 50% { box-shadow:0 0 0 15px rgba(219,234,254,.35),0 10px 30px rgba(37,99,235,.22); } }
  .linkedin-flow-review-node { top:50%; right:1%; transform:translateY(-50%); }
  .linkedin-flow-review-icon { display:grid; place-items:center; width:48px; height:48px; flex:0 0 auto; border:1px solid #BFDBFE; border-radius:50%; color:#2563EB; background:#fff; box-shadow:0 6px 20px rgba(37,99,235,.1); }
  .linkedin-sourcing-foot { display:flex; justify-content:center; flex-wrap:wrap; gap:10px 28px; margin-top:-4px; color:#52627A; font-size:11px; font-weight:700; }
  .linkedin-sourcing-foot span { display:inline-flex; align-items:center; gap:7px; }
  .linkedin-sourcing-foot svg { color:#2563EB; }
  @media(max-width:900px) { .linkedin-flow-scene { min-height:330px; } .linkedin-flow-client-node,.linkedin-flow-trainer-node { max-width:235px; } .linkedin-flow-node-copy strong { font-size:12px; } .linkedin-flow-node-copy small { font-size:10px; } .linkedin-flow-match-node { left:53%; max-width:220px; } .linkedin-flow-review-node { max-width:210px; } }
  @media(max-width:620px) { .linkedin-sourcing { padding:38px 20px 36px; } .linkedin-sourcing-intro { font-size:12px; } .linkedin-flow-scene { display:grid; grid-template-columns:1fr; gap:18px; min-height:0; margin-top:23px; } .linkedin-flow-svg { display:none; } .linkedin-flow-node { position:relative; inset:auto; transform:none; max-width:none; } .linkedin-flow-node-copy strong { font-size:13px; } .linkedin-flow-node-copy small { font-size:10px; } .linkedin-flow-match-node { margin:2px 0; } .linkedin-flow-match-icon { width:50px; height:50px; } .linkedin-flow-review-icon { width:42px; height:42px; } .linkedin-sourcing-foot { justify-content:flex-start; margin-top:18px; font-size:10px; } }
  @media(prefers-reduced-motion: reduce) { .linkedin-flow-path,.linkedin-flow-match-icon { animation:none !important; } }
  .travel-agent-flow { position:relative; overflow:hidden; padding:52px 24px 44px; background:linear-gradient(180deg,#fff,#F4F8FF 52%,#fff); }
  .travel-agent-inner { width:min(1480px,100%); margin:0 auto; }
  .travel-agent-heading { max-width:850px; margin:0 auto 5px; text-align:center; }
  .travel-agent-kicker { display:inline-flex; align-items:center; gap:8px; margin-bottom:10px; color:#2563EB; font-size:11px; font-weight:850; letter-spacing:.12em; text-transform:uppercase; }
  .travel-agent-title { margin:0 0 10px; color:#0F172A; font-family:'Plus Jakarta Sans',system-ui,sans-serif; font-size:clamp(25px,3vw,40px); line-height:1.1; letter-spacing:-.04em; }
  .travel-agent-intro { max-width:760px; margin:0 auto; color:#52627A; font-size:13px; line-height:1.6; }
  .travel-agent-scene { position:relative; min-height:350px; margin:2px auto 0; }
  .travel-agent-svg { position:absolute; inset:0; width:100%; height:100%; overflow:visible; }
  .travel-path-glow { fill:none; stroke-width:12; stroke-linecap:round; opacity:.16; filter:blur(2px); }
  .travel-path { fill:none; stroke-width:2.5; stroke-dasharray:8 12; stroke-linecap:round; animation:travelDash 1.25s linear infinite; }
  .travel-path-main { stroke:#60A5FA; }
  .travel-path-trainer { stroke:#2563EB; animation-delay:-.35s; }
  .travel-path-client { stroke:#E879B9; animation-delay:-.75s; }
  @keyframes travelDash { to { stroke-dashoffset:-40; } }
  .travel-node { position:absolute; z-index:2; display:flex; align-items:center; gap:10px; max-width:245px; color:#17233B; }
  .travel-node-copy { display:grid; gap:4px; }
  .travel-node-copy strong { color:#17233B; font-size:12px; line-height:1.25; }
  .travel-node-copy small { color:#64748B; font-size:10px; line-height:1.4; }
  .travel-agent-source { top:50%; left:1.5%; transform:translateY(-50%); }
  .travel-agent-source-icon { display:grid; place-items:center; width:50px; height:50px; flex:0 0 auto; border:1.5px solid #93C5FD; border-radius:50%; color:#1D4ED8; background:#fff; box-shadow:0 0 0 7px #DBEAFE,0 7px 20px rgba(37,99,235,.12); animation:travelSearchPulse 2.4s ease-in-out infinite; }
  @keyframes travelSearchPulse { 50% { box-shadow:0 0 0 12px rgba(219,234,254,.5),0 8px 24px rgba(37,99,235,.2); } }
  .travel-search-node { top:50%; left:22%; transform:translateY(-50%); }
  .travel-options-node { top:50%; left:43%; transform:translate(-50%,-50%); display:grid; justify-items:center; gap:12px; max-width:none; text-align:center; }
  .travel-options-icons { display:flex; align-items:center; justify-content:center; gap:15px; }
  .travel-option { display:grid; justify-items:center; gap:5px; color:#2563EB; font-size:9px; font-weight:800; }
  .travel-option i { display:grid; place-items:center; width:36px; height:36px; border:1px solid #BFDBFE; border-radius:50%; background:rgba(255,255,255,.9); font-style:normal; animation:travelOptionFloat 3s ease-in-out infinite; }
  .travel-option:nth-child(2) i { animation-delay:-1s; color:#60A5FA; }
  .travel-option:nth-child(3) i { animation-delay:-2s; color:#E879B9; }
  @keyframes travelOptionFloat { 50% { transform:translateY(-5px); box-shadow:0 7px 18px rgba(37,99,235,.12); } }
  .travel-ticket-node { top:50%; left:67%; transform:translateY(-50%); }
  .travel-ticket-icon { display:grid; place-items:center; width:48px; height:48px; flex:0 0 auto; border:1.5px solid #BFDBFE; border-radius:15px; color:#2563EB; background:#fff; box-shadow:0 7px 22px rgba(37,99,235,.1); }
  .travel-share-node { top:50%; right:1%; transform:translateY(-50%); display:grid; gap:9px; width:276px; max-width:276px; padding:12px; border:1px solid #CFE0FB; border-radius:16px; background:rgba(255,255,255,.96); box-shadow:0 14px 38px rgba(36,79,151,.13); animation:travelChatArrive .7s .45s both cubic-bezier(.2,.8,.2,1); }
  @keyframes travelChatArrive { from { opacity:0; transform:translate(18px,-50%) scale(.97); } to { opacity:1; transform:translate(0,-50%) scale(1); } }
  .travel-chat-header { display:flex; align-items:center; gap:9px; padding-bottom:9px; border-bottom:1px solid #E7EEF8; }
  .travel-chat-group-avatar { position:relative; display:grid; place-items:center; width:38px; height:38px; flex:0 0 auto; border-radius:13px; color:#fff; background:linear-gradient(140deg,#1D4ED8,#60A5FA); }
  .travel-chat-group-avatar::after { position:absolute; right:-3px; bottom:-3px; width:11px; height:11px; border:2px solid #fff; border-radius:50%; background:#22C55E; content:''; }
  .travel-chat-heading { display:grid; gap:3px; min-width:0; }
  .travel-chat-heading strong { color:#17233B; font-size:10px; }
  .travel-chat-heading small { color:#71819B; font-size:8px; }
  .travel-chat-channel { display:inline-flex; align-items:center; gap:4px; margin-left:auto; color:#15803D; font-size:8px; font-weight:800; white-space:nowrap; }
  .travel-chat-route { display:flex; align-items:center; gap:8px; padding:7px 8px; border-radius:10px; color:#2563EB; background:#EFF6FF; }
  .travel-chat-route-copy { display:grid; gap:2px; }
  .travel-chat-route-copy strong { color:#1E3A5F; font-size:9px; }
  .travel-chat-route-copy small { color:#71819B; font-size:8px; }
  .travel-chat-message { width:94%; padding:8px; border:1px solid #E4EAF1; border-radius:4px 12px 12px 12px; background:#F8FAFC; animation:travelMessageArrive .55s 1s both ease-out; }
  @keyframes travelMessageArrive { from { opacity:0; transform:translateY(8px); } to { opacity:1; transform:translateY(0); } }
  .travel-chat-sender { display:block; margin-bottom:3px; color:#2563EB; font-size:8px; font-weight:850; }
  .travel-chat-message p { margin:0 0 7px; color:#475569; font-size:8px; line-height:1.4; }
  .travel-ticket-share { display:flex; align-items:center; gap:7px; padding:7px; border:1px solid #D5E4FB; border-radius:9px; color:#2563EB; background:#fff; animation:travelTicketGlow 2.8s 1.5s ease-in-out infinite; }
  @keyframes travelTicketGlow { 50% { box-shadow:0 0 0 4px rgba(96,165,250,.12); border-color:#93C5FD; } }
  .travel-ticket-share-copy { display:grid; gap:3px; min-width:0; }
  .travel-ticket-share-copy strong { color:#17233B; font-size:8px; }
  .travel-ticket-share-copy small { color:#71819B; font-size:7px; }
  .travel-chat-delivery { display:flex; align-items:center; justify-content:flex-end; gap:4px; margin-top:5px; color:#64748B; font-size:7px; }
  .travel-chat-delivery svg { color:#22A7A1; }
  .travel-sandbox-note { display:flex; justify-content:center; align-items:center; gap:8px; margin-top:-3px; color:#52627A; font-size:10px; font-weight:750; text-align:center; }
  .travel-sandbox-note svg { color:#2563EB; }
  @media(max-width:1050px) { .travel-node-copy strong { font-size:11px; } .travel-node-copy small { font-size:9px; } .travel-options-node { left:45%; } .travel-search-node { left:20%; } .travel-ticket-node { left:67%; } .travel-options-icons { gap:9px; } }
  @media(max-width:900px) { .travel-agent-scene { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:22px 30px; min-height:0; margin-top:26px; align-items:center; } .travel-agent-svg { display:none; } .travel-node { position:relative; inset:auto; transform:none; max-width:none; } .travel-options-node { justify-items:start; text-align:left; } .travel-options-icons { justify-content:flex-start; } .travel-share-node { grid-column:1 / -1; justify-self:center; width:min(420px,100%); max-width:none; } }
  @media(max-width:700px) { .travel-agent-flow { padding:38px 20px 34px; } .travel-agent-scene { grid-template-columns:1fr; gap:20px; } .travel-share-node { grid-column:auto; width:min(360px,100%); justify-self:start; } .travel-node-copy strong { font-size:12px; } .travel-node-copy small { font-size:10px; } .travel-sandbox-note { justify-content:flex-start; margin-top:14px; font-size:9px; } }
  @media(prefers-reduced-motion: reduce) { .travel-path,.travel-agent-source-icon,.travel-option i,.travel-share-node,.travel-chat-message,.travel-ticket-share { animation:none !important; } }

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
    .hero-image-panel { --hero-preview-scale:.58; left:4%; top:38%; width:92%; height:60%; }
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
    .hero-image-panel { --hero-preview-scale:.62; left:5%; top:34%; width:90%; height:62%; min-height:0; padding:14px; border-radius:22px; animation:none; transform:scale(var(--hero-preview-scale)); transform-origin:top left; }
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
    .hero-image-panel { --hero-preview-scale:.62; left:5%; top:35%; width:90%; height:60%; min-height:0; padding:12px; border-width:2px; border-radius:18px; }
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
        <div className="story-solution-label">How TrainerSync helps</div>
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
    <div className="agentic-communication" aria-label={`${route.from} to ${route.to} via ${route.channel}`}>
      <div className="agentic-party"><small>FROM</small><strong>{route.from}</strong></div>
      <div>
        <div className="agentic-channel"><RouteIcon size={15} />{route.channel}</div>
        <div className="agentic-message-track" aria-hidden="true"><Send size={22} /></div>
      </div>
      <div className="agentic-party"><small>TO</small><strong>{route.to}</strong></div>
      <div className="agentic-route-status">{route.status}</div>
    </div>
  )
}

function AgenticJourney() {
  const [activeIndex, setActiveIndex] = useState(0)
  const [isPaused, setIsPaused] = useState(false)
  const [showStory, setShowStory] = useState(false)
  const [isIntroLeaving, setIsIntroLeaving] = useState(false)
  const activeStep = AGENTIC_STEPS[activeIndex]
  const StepIcon = activeStep.icon

  useEffect(() => {
    const fadeTimer = window.setTimeout(() => setIsIntroLeaving(true), 2050)
    const storyTimer = window.setTimeout(() => setShowStory(true), 2700)
    return () => { window.clearTimeout(fadeTimer); window.clearTimeout(storyTimer) }
  }, [])

  useEffect(() => {
    if (!showStory || isPaused || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return undefined
    const timer = window.setInterval(() => setActiveIndex(index => (index + 1) % AGENTIC_STEPS.length), 5200)
    return () => window.clearInterval(timer)
  }, [isPaused, showStory])

  const goTo = (index, pause = true) => {
    setActiveIndex((index + AGENTIC_STEPS.length) % AGENTIC_STEPS.length)
    if (pause) setIsPaused(true)
  }
  const move = direction => goTo(activeIndex + direction)

  return (
    <section className="agentic-journey" aria-labelledby="agentic-journey-title">
      <div className="agentic-journey-head">
        <div className="agentic-journey-kicker"><Workflow size={15} /> Agentic workflow</div>
        <h3 id="agentic-journey-title">One request. Followed all the way through.</h3>
        <p>From client request to trainer selection, interviews and delivery, TrainerSync keeps every requirement in one live workflow.<br />AI agents handle the handoffs; people review matches, client decisions and finance.</p>
      </div>

      <div className={`agentic-intro${isIntroLeaving ? ' is-leaving' : ''}`} aria-label="Workflow orchestrator connecting ten specialist agents">
        <div className="agentic-intro-ring" aria-hidden="true" />
        <div className="agentic-agent-orbit" aria-hidden="true">
          {AGENT_ROSTER.map(agent => {
            const AgentIcon = agent.icon
            return <div className="agentic-agent-orbit-item" key={agent.name}><AgentIcon size={15} /><span>{agent.name}</span></div>
          })}
        </div>
        <div className="agentic-intro-core"><span className="agentic-intro-core-icon"><Workflow size={30} /></span><strong>Workflow orchestrator</strong></div>
      </div>

      {showStory && <div className="agentic-story is-entering">
        <div className="agentic-timeline-wrap">
          <div className="agentic-timeline-scroll" aria-label="End-to-end requirement flow">
            <div className="agentic-timeline" style={{ '--journey-progress': AGENTIC_STEPS.length > 1 ? activeIndex / (AGENTIC_STEPS.length - 1) : 0 }}>
              <span className="agentic-timeline-progress" aria-hidden="true" />
              {AGENTIC_STEPS.map((step, index) => {
                const TimelineIcon = step.icon
                return <button key={step.phase} type="button" className={`agentic-timeline-step${index === activeIndex ? ' is-active' : ''}${index < activeIndex ? ' is-complete' : ''}`} aria-label={`Show phase ${index + 1}: ${step.phase}`} aria-current={index === activeIndex ? 'step' : undefined} onClick={() => goTo(index)}><span className="agentic-timeline-icon"><TimelineIcon size={21} /></span><strong>{step.phase}</strong></button>
              })}
            </div>
          </div>
        </div>

        <div className="agentic-scene-layout" key={activeIndex}>
          <div className="agentic-flow-visual" aria-hidden="true">
            <svg className="agentic-flow-svg" viewBox="0 0 600 270" preserveAspectRatio="none">
              {[23, 79, 191, 247].map((sourceY, index) => {
                const pathId = `agentic-stream-${activeIndex}-${index}`
                const pathStyle = ['path-blue', 'path-sky', 'path-pink', 'path-lilac'][index]
                return <g key={pathId}><path id={pathId} className={`agentic-flow-path ${pathStyle}`} d={`M 12 ${sourceY} C 145 ${sourceY}, 125 132, 300 135 S 462 135, 588 135`} /><circle r="4" className="agentic-flow-pulse"><animateMotion dur={`${2.4 + index * 0.24}s`} begin={`${index * -0.45}s`} repeatCount="indefinite"><mpath href={`#${pathId}`} /></animateMotion></circle></g>
              })}
            </svg>
            {activeStep.chips.slice(0, 3).concat([{ icon: UserCheck, label: 'Human review' }]).map((item, index) => {
              const SourceIcon = item.icon
              return <span className="agentic-flow-source" key={`${item.label}-${index}`}><SourceIcon size={16} /></span>
            })}
            <span className="agentic-flow-core"><StepIcon size={30} /></span>
            <span className="agentic-flow-destination"><i><ArrowRight size={18} /></i><span>Next step</span></span>
          </div>
          <div className="agentic-stage-copy">
            <div className="agentic-stage-label">PHASE {String(activeIndex + 1).padStart(2, '0')} · {activeStep.phase} · REQ-2048</div>
            <h4>{activeStep.title}</h4>
            <p>{activeStep.description}</p>
            <span className="agentic-result"><CheckCircle size={13} />{activeStep.result}</span>
            <div className="agentic-agent-label"><small>Agent in this step</small><div className="agentic-agent-name"><Sparkles size={15} />{activeStep.agent}</div><p>{activeStep.owner}</p></div>
          </div>
        </div>
        <div className="agentic-flowline" aria-label="Actions in this phase">
          {activeStep.chips.map((item, index) => {
            const FlowIcon = item.icon
            return <Fragment key={item.label}>{index > 0 && <span className="agentic-flow-link" aria-hidden="true" />}<span className="agentic-flow-node"><i className="agentic-flow-node-icon"><FlowIcon size={16} /></i>{item.label}</span></Fragment>
          })}
        </div>
        {[activeStep.route, activeStep.response].filter(Boolean).map((route, index) => <CommunicationPath key={`${route.channel}-${index}`} route={route} />)}

        <div className="agentic-controls">
          <button className="agentic-control-button" type="button" onClick={() => move(-1)} aria-label="Previous phase"><ChevronLeft size={15} />Previous</button>
          <button className="agentic-control-button" type="button" onClick={() => setIsPaused(paused => !paused)}>{isPaused ? <Play size={14} /> : <Pause size={14} />}{isPaused ? 'Play story' : 'Pause story'}</button>
          <button className="agentic-control-button" type="button" onClick={() => move(1)} aria-label="Next phase">Next<ChevronRight size={15} /></button>
        </div>
        <div className="agentic-progress-label"><span>Journey phase</span><span>{String(activeIndex + 1).padStart(2, '0')} / {String(AGENTIC_STEPS.length).padStart(2, '0')}</span></div>
      </div>}

   </section>
  )
}

// ─── Integration logos ────────────────────────────────────────


// ─── Workflow Flow ────────────────────────────────────────────
function LinkedInMark({ size = 46 }) {
  return (
    <span className="linkedin-brand-mark" style={{ width: size, height: size, borderRadius: Math.round(size * 0.22) }} aria-hidden="true">
      <svg viewBox="0 0 24 24" focusable="false">
        <path fill="#fff" d="M20.45 20.45h-3.55v-5.57c0-1.33-.03-3.04-1.85-3.04-1.85 0-2.14 1.45-2.14 2.94v5.67H9.35V9h3.42v1.56h.05c.47-.9 1.64-1.85 3.37-1.85 3.6 0 4.27 2.37 4.27 5.46v6.28ZM5.34 7.43a2.06 2.06 0 1 1 0-4.12 2.06 2.06 0 0 1 0 4.12ZM7.12 20.45H3.55V9h3.57v11.45ZM22.22 0H1.77C.79 0 0 .77 0 1.73v20.54C0 23.23.79 24 1.77 24h20.45c.98 0 1.78-.77 1.78-1.73V1.73C24 .77 23.2 0 22.22 0Z" />
      </svg>
    </span>
  )
}

function LinkedInSourcingFlow() {
  return (
    <section className="linkedin-sourcing" id="linkedin-sourcing" aria-labelledby="linkedin-sourcing-title">
      <div className="linkedin-sourcing-inner">
        <div className="linkedin-sourcing-heading">
          <div className="linkedin-sourcing-kicker"><LinkedInMark size={24} /> LinkedIn sourcing</div>
          <h2 className="linkedin-sourcing-title" id="linkedin-sourcing-title">Find training requests. Find the trainers to deliver them.</h2>
          <p className="linkedin-sourcing-intro">TrainerSync discovers public LinkedIn posts where organizations are seeking training, and searches public trainer profiles by domain and skills. Each source flows into its own reviewable record before staff shortlist or contact anyone.</p>
        </div>

        <div className="linkedin-flow-scene" role="img" aria-label="Public LinkedIn client posts and trainer profiles flow separately into TrainerSync matching, then to staff verification and shortlisting">
          <svg className="linkedin-flow-svg" viewBox="0 0 1400 400" preserveAspectRatio="none" aria-hidden="true">
            <path className="linkedin-flow-path-glow" stroke="#0A66C2" d="M250 100 C430 100 500 170 740 200" />
            <path className="linkedin-flow-path linkedin-flow-client" d="M250 100 C430 100 500 170 740 200" />
            <path className="linkedin-flow-path-glow" stroke="#60A5FA" d="M250 300 C430 300 500 230 740 200" />
            <path className="linkedin-flow-path linkedin-flow-trainer" d="M250 300 C430 300 500 230 740 200" />
            <path className="linkedin-flow-path-glow" stroke="#E879B9" d="M740 200 C920 200 1030 200 1290 200" />
            <path className="linkedin-flow-path linkedin-flow-merge" d="M740 200 C920 200 1030 200 1290 200" />
            <circle className="linkedin-flow-junction" cx="740" cy="200" r="8" />
            <circle className="linkedin-flow-junction" cx="1290" cy="200" r="6" />
          </svg>

          <div className="linkedin-flow-node linkedin-flow-client-node">
            <LinkedInMark />
            <span className="linkedin-flow-node-copy"><strong>Client training requests</strong><small>Public posts seeking training</small></span>
          </div>
          <div className="linkedin-flow-node linkedin-flow-trainer-node">
            <LinkedInMark />
            <span className="linkedin-flow-node-copy"><strong>Trainer profile search</strong><small>Public profiles matched by skills and domain</small></span>
          </div>
          <div className="linkedin-flow-node linkedin-flow-match-node">
            <span className="linkedin-flow-match-icon"><Workflow size={28} /></span>
            <span className="linkedin-flow-node-copy"><strong>TrainerSync matching</strong><small>Separate leads and profiles, connected for review</small></span>
          </div>
          <div className="linkedin-flow-node linkedin-flow-review-node">
            <span className="linkedin-flow-review-icon"><UserCheck size={24} /></span>
            <span className="linkedin-flow-node-copy"><strong>Staff verify and shortlist</strong><small>People make the sourcing and outreach decisions</small></span>
          </div>
        </div>

        <div className="linkedin-sourcing-foot">
          <span><CheckCircle size={14} /> Public results only</span>
          <span><CheckCircle size={14} /> Client leads stay separate by request</span>
          <span><CheckCircle size={14} /> Staff verify before action</span>
        </div>
      </div>
    </section>
  )
}

function TravelAgentFlow() {
  return (
    <section className="travel-agent-flow" id="travel-logistics" aria-labelledby="travel-agent-title">
      <div className="travel-agent-inner">
        <div className="travel-agent-heading">
          <div className="travel-agent-kicker"><Plane size={15} /> Travel Logistics Agent</div>
          <h2 className="travel-agent-title" id="travel-agent-title">Search routes. Prepare tickets. Share the itinerary.</h2>
          <p className="travel-agent-intro">After travel is authorized, the agent compares transport options, prepares the reservation details, and shares the itinerary with both the trainer and client.</p>
        </div>
        <div className="travel-agent-scene" role="group" aria-label="Travel logistics route search and itinerary sharing example">
          <svg className="travel-agent-svg" viewBox="0 0 1400 400" preserveAspectRatio="none" aria-hidden="true">
            <path className="travel-path-glow" stroke="#60A5FA" d="M110 200 C190 200 245 200 315 200" />
            <path className="travel-path travel-path-main" d="M110 200 C190 200 245 200 315 200" />
            <path className="travel-path-glow" stroke="#2563EB" d="M420 200 C500 200 550 200 610 200" />
            <path className="travel-path travel-path-main" d="M420 200 C500 200 550 200 610 200" />
            <path className="travel-path-glow" stroke="#60A5FA" d="M790 200 C865 200 920 200 990 200" />
            <path className="travel-path travel-path-main" d="M790 200 C865 200 920 200 990 200" />
            <path className="travel-path-glow" stroke="#2563EB" d="M1080 200 C1160 200 1160 125 1300 125" />
            <path className="travel-path travel-path-trainer" d="M1080 200 C1160 200 1160 125 1300 125" />
            <path className="travel-path-glow" stroke="#E879B9" d="M1080 200 C1160 200 1160 275 1300 275" />
            <path className="travel-path travel-path-client" d="M1080 200 C1160 200 1160 275 1300 275" />
            <circle className="linkedin-flow-junction" cx="1080" cy="200" r="7" />
          </svg>

          <div className="travel-node travel-agent-source">
            <span className="travel-agent-source-icon"><Plane size={22} /></span>
            <span className="travel-node-copy"><strong>Travel Logistics Agent</strong><small>Authorized dates and route</small></span>
          </div>
          <div className="travel-node travel-search-node">
            <span className="travel-agent-source-icon"><Search size={21} /></span>
            <span className="travel-node-copy"><strong>Search transport</strong><small>Compare route and schedule</small></span>
          </div>
          <div className="travel-node travel-options-node">
            <span className="travel-options-icons" aria-label="Flight, bus, and car options">
              <span className="travel-option"><i><Plane size={17} /></i>Flight</span>
              <span className="travel-option"><i><Bus size={17} /></i>Bus</span>
              <span className="travel-option"><i><Car size={17} /></i>Car</span>
            </span>
            <span className="travel-node-copy"><strong>Compare options</strong><small>Choose the requested transport</small></span>
          </div>
          <div className="travel-node travel-ticket-node">
            <span className="travel-ticket-icon"><Ticket size={22} /></span>
            <span className="travel-node-copy"><strong>Prepare ticket details</strong><small>Reservation and itinerary</small></span>
          </div>
          <div className="travel-node travel-share-node" aria-label="Example WhatsApp group itinerary share to client and trainer">
            <div className="travel-chat-header">
              <span className="travel-chat-group-avatar"><Users size={18} /></span>
              <span className="travel-chat-heading"><strong>Training travel group</strong><small>Client · Trainer · Operations</small></span>
              <span className="travel-chat-channel"><MessageCircle size={12} /> WhatsApp</span>
            </div>
            <div className="travel-chat-route">
              <MapPin size={15} />
              <span className="travel-chat-route-copy"><strong>Bengaluru → Hyderabad</strong><small>Example route · 12–14 Jan</small></span>
            </div>
            <div className="travel-chat-message">
              <span className="travel-chat-sender">Travel Logistics Agent</span>
              <p>Proposed travel details are ready for the trainer and client to review.</p>
              <div className="travel-ticket-share">
                <Ticket size={19} />
                <span className="travel-ticket-share-copy"><strong>Flight itinerary</strong><small>Example ticket · pending approval</small></span>
                <Share2 size={13} />
              </div>
              <span className="travel-chat-delivery">Shared with Client and Trainer <CheckCircle size={10} /></span>
            </div>
          </div>
        </div>
        <div className="travel-sandbox-note"><ShieldCheck size={13} />Sandbox booking flow only. Live ticket purchases are disabled.</div>
      </div>
    </section>
  )
}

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
    ['Features', '/features'],
    ['Pipeline', '#pipeline'],
    ['Solutions', '/solutions'],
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
          {NAV_LINKS.map(([label, href]) => href.startsWith('#')
            ? <a key={label} href={href} className="nav-link">{label}</a>
            : <button key={label} type="button" onClick={() => navigate(href)} className="nav-link" style={{ border: 0, background: 'transparent', cursor: 'pointer', fontFamily: 'inherit' }}>{label}</button>
          )}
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
                  <div style={{ width: 6, height: 6, borderRadius: '50%', background: T.brand, position: 'relative', zIndex: 1, display: 'block' }} />
                </div>
                <span style={{ fontSize: 12.5, fontWeight: 700, color: T.brandDark }}>
                  THE ALL-IN-ONE AI TRAINING OPERATIONS PLATFORM
                </span>
              </div>
            </div>

            {/* Headline */}
            <h1 className="fade-up" style={{ animationDelay: '0.07s', fontSize: 'clamp(2.15rem, 4vw, 3.4rem)', fontWeight: 800, lineHeight: 1.04, letterSpacing: '-0.045em', color: '#0F172A', marginBottom: 16, maxWidth: 700 }}>
              Everything Training Needs.<br />
              <span style={{ color: T.brand }}>One Intelligent Platform.</span>
            </h1>

            <p className="fade-up" style={{ animationDelay: '0.14s', fontSize: 15.5, color: '#475569', lineHeight: 1.58, marginBottom: 18, maxWidth: 610 }}>
              From the first client enquiry to successful training delivery, TrainerSync connects people, automates workflows and simplifies complex training operations — all in one place.
            </p>

            {/* Platform capabilities */}
            <ul className="fade-up" style={{ animationDelay: '0.18s', listStyle: 'none', display: 'flex', flexDirection: 'column', gap: 8, marginBottom: 15, paddingLeft: 0 }}>
              {[
                { title: 'AI-Powered Intelligence', text: 'Trainer discovery, resume parsing, skill matching and intelligent communication.', icon: Brain, color: '#2563EB' },
                { title: 'End-to-End Automation', text: 'Client requests, trainer outreach, response tracking, approvals, interviews and scheduling.', icon: Workflow, color: '#38BDF8' },
                { title: 'Complete Training Management', text: 'Learning management, assessments, trainer grading, attendance and training records.', icon: BookOpen, color: '#D946EF' },
                { title: 'Business Operations', text: 'Client and trainer portals, travel coordination, purchase orders, invoices and financial tracking.', icon: Receipt, color: '#0EA5A4' },
              ].map((item) => (
                <li key={item.title} style={{ display: 'flex', alignItems: 'flex-start', gap: 10 }}>
                  <div style={{ width: 22, height: 22, marginTop: 1, borderRadius: 7, background: `${item.color}14`, display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                    <item.icon size={13} color={item.color} />
                  </div>
                  <span style={{ display: 'grid', gap: 2, fontSize: 12.5, lineHeight: 1.42, color: '#52627A' }}>
                    <strong style={{ color: '#17233B', fontSize: 13, fontWeight: 750 }}>{item.title}</strong>
                    <span>{item.text}</span>
                  </span>
                </li>
              ))}
            </ul>

            <p className="fade-up" style={{ animationDelay: '0.21s', margin: '0 0 16px', color: '#1D4ED8', fontSize: 12.5, fontWeight: 800, letterSpacing: '.01em' }}>
              One Platform. Multiple AI Agents. Complete Training Control.
            </p>

            {/* CTAs */}
            <div className="fade-up" style={{ animationDelay: '0.24s', display: 'flex', gap: 9, flexWrap: 'wrap', marginBottom: 20 }}>
              <button onClick={() => navigate(user ? portalPath : '/client-login')} className="btn-primary" style={{ padding: '10px 18px', fontSize: 13.5 }}>
                <LayoutDashboard size={14} /> {user ? portalLabel : 'Explore Client Workspace'}
              </button>
              <button onClick={() => navigate('/trainer-login')} className="btn-secondary" style={{ padding: '10px 17px', fontSize: 13.5 }}><UserCheck size={14} /> Trainer Portal</button>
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

      <LinkedInSourcingFlow />
      <TravelAgentFlow />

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
              { title: 'Platform', links: ['Dashboard', 'AI Matching', 'Pipeline', 'Analytics', 'Client Inbox', 'Solutions', 'Features'] },
              { title: 'Company', links: ['About', 'Contact', 'Privacy Policy', 'Terms', 'Support'] },
            ].map(({ title, links }) => (
              <div key={title}>
                <p style={{ fontSize: 12, fontWeight: 700, color: '#64748B', textTransform: 'uppercase', letterSpacing: '0.06em', marginBottom: 14 }}>{title}</p>
                <ul style={{ listStyle: 'none', display: 'flex', flexDirection: 'column', gap: 8 }}>
                  {links.map(l => (
                    <li key={l}>
                      <button style={{ fontSize: 13, color: '#475569', cursor: 'pointer', transition: 'color 0.15s', background: 'none', border: 'none', padding: 0, font: 'inherit' }}
                        onMouseEnter={e => e.target.style.color = T.brand}
                        onMouseLeave={e => e.target.style.color = '#475569'} onClick={() => { if (l === 'Solutions') navigate('/solutions'); if (l === 'Features') navigate('/features') }}>{l}</button>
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
