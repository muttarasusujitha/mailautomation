// Home.jsx – TrainerSync · Clahan Technologies
// Professional SaaS Operations Home Page
// Uses: lucide-react, react-router-dom, inline styles only (Tailwind-free for portability)

import { useState, useEffect } from 'react'
import PropTypes from 'prop-types'
import { useNavigate } from 'react-router-dom'
import BrandMark from '../components/BrandMark'
import {
  ArrowRight, CheckCircle, Play,
  Brain,
  Filter, Send, Calendar, Sparkles,
  Inbox, FileText, UserCheck, PhoneCall,
  RefreshCw, Layers,
  MailCheck, Reply,
  Award,
  SquareKanban,
  LayoutDashboard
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
    height: 100svh;
    min-height: 640px;
    padding-top: 56px;
    display: grid;
    grid-template-rows: minmax(0, 1fr) auto;
    overflow: hidden;
    background:
      radial-gradient(ellipse at 78% 42%, rgba(37,99,235,0.10), transparent 35%),
      radial-gradient(ellipse at 18% 14%, rgba(147,197,253,0.22), transparent 38%),
      linear-gradient(120deg, #FFFFFF 0%, #F8FBFF 58%, #EFF6FF 100%);
  }
  .hero-main {
    width: 100%;
    max-width: 1200px;
    margin: 0 auto;
    padding: 24px 28px 18px;
    display: flex;
    align-items: center;
    min-height: 0;
  }
  .hero-grid {
    width: 100%;
    display: grid;
    grid-template-columns: minmax(0, 0.95fr) minmax(420px, 1.05fr);
    gap: clamp(28px, 4vw, 56px);
    align-items: center;
  }
  .hero-image-panel {
    display: flex;
    flex-direction: column;
    min-height: clamp(480px, 64vh, 590px);
    position: relative;
    overflow: visible;
    border: 0;
    border-radius: 0;
    background:
      radial-gradient(ellipse at 73% 24%, rgba(191,219,254,.52), transparent 39%),
      linear-gradient(90deg, rgba(37,99,235,.035) 1px, transparent 1px),
      linear-gradient(rgba(37,99,235,.035) 1px, transparent 1px);
    background-size: auto, 38px 38px, 38px 38px;
    box-shadow: none;
    isolation: isolate;
  }
  .preview-topbar {
    height: 48px;
    display: flex;
    align-items: center;
    gap: 9px;
    padding: 0 0 12px;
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
  .preview-body { display: grid; flex: 1; grid-template-rows: auto auto minmax(198px, 1fr); align-content: space-between; gap: 10px; padding: 4px 0 8px; }
  .preview-request-card {
    position: relative;
    overflow: hidden;
    padding: 20px 0 16px;
    border-bottom: 1px solid rgba(148,163,184,.28);
    background: transparent;
  }
  .preview-request-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
  .preview-overline { display: block; margin-bottom: 6px; color: #64748B; font-size: 8px; font-weight: 800; letter-spacing: .12em; }
  .preview-request-heading h3 { margin: 0; color: #111827; font-size: clamp(21px,2.2vw,27px); font-weight: 800; letter-spacing: -.045em; }
  .preview-status { display: inline-flex; align-items: center; gap: 7px; padding: 5px 0 5px 10px; border-left: 2px solid #2563EB; color: #1D4ED8; background: transparent; font-size: 9px; font-weight: 700; white-space: nowrap; }
  .preview-status i { width: 6px; height: 6px; border-radius: 50%; background: ${T.brand}; animation: previewSignal 2.4s ease-in-out infinite; }
  .preview-request-meta { display: grid; grid-template-columns: 1.2fr 1fr 1fr; gap: 10px; margin-top: 15px; }
  .preview-request-meta div { display: grid; gap: 4px; }
  .preview-request-meta span { color: #94A3B8; font-size: 7px; font-weight: 800; letter-spacing: .1em; }
  .preview-request-meta strong { color: #344054; font-size: 9.5px; font-weight: 700; }
  .preview-journey { padding: 13px 0 8px; }
  .preview-journey-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 15px; }
  .preview-journey-head strong { color: #253248; font-size: 10px; font-weight: 750; }
  .preview-journey-head span { color: #718096; font-size: 8px; }
  .preview-journey-head b { color: #1D4ED8; font-size: 9px; }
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
  .preview-journey-step > small { font-size: 7.5px; white-space: nowrap; }
  .preview-journey-step.complete > span { color: #2563EB; }
  .preview-journey-step.complete { color: #53647C; }
  .preview-journey-step.current > span { width: 29px; height: 29px; color: #1D4ED8; background: #E7F0FF; box-shadow: 0 0 0 4px rgba(231,240,255,.72); animation: previewSignal 2.5s ease-in-out infinite; }
  .preview-journey-step.current { color: #1D4ED8; font-weight: 700; }
  .preview-lower-grid { display: grid; grid-template-columns: minmax(0, 1.16fr) minmax(180px, .84fr); gap: 30px; min-height: 198px; padding-top: 8px; }
  .preview-match-card { min-width: 0; padding: 0; background: transparent; }
  .preview-next-card { position: relative; align-self: center; min-width: 0; padding: 8px 0 8px 20px; border-left: 3px solid #2563EB; background: linear-gradient(90deg, rgba(219,234,254,.58), rgba(239,246,255,0) 100%); }
  .preview-next-card::after { content: ''; position: absolute; top: 0; bottom: 0; left: -3px; width: 3px; background: #60A5FA; transform-origin: top; animation: previewLineDraw 1.1s ease-out both; }
  .preview-card-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 7px; }
  .preview-card-head strong { color: #1B2738; font-size: 10px; font-weight: 750; }
  .preview-card-head > span { color: #56708F; font-size: 8px; font-weight: 650; white-space: nowrap; }
  .preview-trainer-row { display: flex; align-items: center; gap: 9px; min-height: 48px; border-top: 1px solid rgba(148,163,184,.23); animation: storyRowIn .55s cubic-bezier(.2,.8,.2,1) both; }
  .preview-trainer-row:nth-of-type(2) { animation-delay: .1s; }
  .preview-trainer-row:nth-of-type(3) { animation-delay: .2s; }
  .preview-avatar { width: 28px; height: 28px; display: grid; place-items: center; flex: 0 0 auto; border: 1px solid rgba(191,214,248,.8); border-radius: 50%; color: #1D4ED8; background: rgba(255,255,255,.76); }
  .preview-trainer-row .preview-avatar svg { animation: scaleIn .45s cubic-bezier(.2,.8,.2,1) both; }
  .preview-trainer-details { display: grid; gap: 3px; min-width: 0; }
  .preview-trainer-details strong { color: #344054; font-size: 9px; font-weight: 700; }
  .preview-trainer-details small { overflow: hidden; color: #8794A7; font-size: 7.5px; text-overflow: ellipsis; white-space: nowrap; }
  .preview-score { display: grid; justify-items: end; gap: 4px; margin-left: auto; color: #1D4ED8; font-size: 9px; font-weight: 800; }
  .preview-score i { display: block; width: 42px; height: 2px; overflow: hidden; background: #D7E1EF; }
  .preview-score i::after { content: ''; display: block; width: var(--score); height: 100%; border-radius: inherit; background: #3B82F6; transform-origin: left; animation: previewProgress .9s cubic-bezier(.2,.8,.2,1) both; }
  .preview-trainer-row:nth-of-type(2) .preview-score i::after { animation-delay: .14s; }
  .preview-trainer-row:nth-of-type(3) .preview-score i::after { animation-delay: .28s; }
  .preview-next-kicker { display: flex; align-items: center; gap: 6px; margin: 1px 0 12px; color: #1D4ED8; font-size: 7px; font-weight: 800; letter-spacing: .1em; }
  .preview-next-kicker i { width: 6px; height: 6px; border-radius: 50%; background: #2563EB; }
  .preview-next-card h4 { margin: 0 0 6px; color: #172338; font-size: 15px; font-weight: 800; letter-spacing: -.03em; }
  .preview-next-card p { margin: 0; color: #68788E; font-size: 8px; line-height: 1.55; }
  .preview-next-divider { height: 1px; margin: 12px 0 10px; background: #E1EAF6; }
  .preview-next-foot { display: flex; align-items: center; gap: 7px; color: #42536C; font-size: 7.5px; font-weight: 650; }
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

  /* Product story sections: editorial rhythm with a real interface preview. */
  .problem-solution-band { padding: 24px 24px; background: #FFFFFF; border-bottom: 1px solid #E5EAF2; }
  .problem-solution-inner { max-width: 1200px; margin: 0 auto; }
  .problem-solution-strip { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
  .problem-solution-card { min-height: 116px; padding: 20px 22px; border: 1px solid #DCEBFF; border-left: 5px solid #BFDBFE; border-radius: 14px; background: #fff; }
  .problem-solution-card.solution { border-left-color: #2563EB; background: linear-gradient(110deg,#EFF6FF,#fff 70%); }
  .problem-solution-card strong { display: block; margin-bottom: 8px; color: #2563EB; font-size: 10px; font-weight: 800; letter-spacing: .1em; }
  .problem-solution-card p { margin: 0; color: #475569; font-size: 13px; line-height: 1.65; }
  .product-stories { display: grid; gap: 22px; }
  .product-story {
    --story-color: ${T.brand};
    --story-soft: ${T.brandLight};
    position: relative;
    display: grid;
    grid-template-columns: minmax(0, 0.84fr) minmax(0, 1.16fr);
    align-items: center;
    gap: clamp(26px, 5vw, 72px);
    padding: clamp(24px, 4vw, 48px);
    border: 1px solid #E5EAF2;
    border-radius: 24px;
    background: #fff;
    box-shadow: 0 12px 36px rgba(15,23,42,0.045);
    overflow: hidden;
  }
  .product-story::before { content: ''; position: absolute; top: 0; left: 30px; width: 40px; height: 6px; border-radius: 0 0 999px 999px; background: var(--story-color); }
  .product-story:nth-child(even) { grid-template-columns: minmax(0, 1.16fr) minmax(0, 0.84fr); }
  .product-story:nth-child(even) .story-copy { order: 2; }
  .product-story:nth-child(even) .story-visual { order: 1; }
  .story-copy { position: relative; z-index: 1; max-width: 440px; }
  .story-eyebrow { display: inline-flex; align-items: center; gap: 8px; margin-bottom: 16px; color: var(--story-color); font-size: 11px; font-weight: 800; letter-spacing: .1em; text-transform: uppercase; }
  .story-eyebrow b { display: inline-grid; place-items: center; width: 27px; height: 27px; border-radius: 9px; background: var(--story-soft); font-size: 10px; letter-spacing: 0; }
  .story-copy h3 { margin: 0 0 13px; color: #111827; font-size: clamp(24px, 3vw, 34px); line-height: 1.12; letter-spacing: -.04em; }
  .story-copy > p { margin: 0 0 20px; color: #5A6478; font-size: 14px; line-height: 1.75; }
  .story-points { display: grid; gap: 11px; margin: 0; padding: 0; list-style: none; }
  .story-points li { display: flex; align-items: flex-start; gap: 10px; color: #334155; font-size: 12.5px; line-height: 1.5; }
  .story-points svg { flex: 0 0 auto; margin-top: 1px; color: var(--story-color); }
  .story-visual { min-width: 0; position: relative; padding: 18px; border: 1px solid #E5EAF2; border-radius: 18px; background: linear-gradient(145deg, #F8FAFC, var(--story-soft) 160%); box-shadow: inset 0 1px 0 #fff, 0 18px 40px rgba(30,64,175,.08); transition: transform .25s ease, box-shadow .25s ease; }
  .product-story:hover .story-visual { transform: translateY(-3px); box-shadow: inset 0 1px 0 #fff, 0 24px 48px rgba(30,64,175,.12); }
  .story-visual::before { content: ''; position: absolute; top: 0; left: 24px; width: 40px; height: 6px; border-radius: 0 0 999px 999px; background: var(--story-color); }
  .story-window { overflow: hidden; border: 1px solid #E2E8F0; border-radius: 13px; background: #fff; box-shadow: 0 8px 24px rgba(15,23,42,.06); }
  .story-window-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 46px; padding: 0 15px; border-bottom: 1px solid #EEF2F7; }
  .story-window-head strong { color: #1E293B; font-size: 11px; }
  .story-window-head span { color: #64748B; font-size: 9px; }
  .story-window-body { display: grid; gap: 0; padding: 4px 14px 10px; }
  .story-data-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 12px; min-height: 52px; border-bottom: 1px solid #F1F5F9; animation: storyRowIn .45s cubic-bezier(.2,.8,.2,1) both; }
  .story-data-row:nth-child(2) { animation-delay: .08s; }
  .story-data-row:nth-child(3) { animation-delay: .16s; }
  @keyframes storyRowIn { from { opacity: 0; transform: translateY(7px); } to { opacity: 1; transform: translateY(0); } }
  .story-data-row:last-child { border-bottom: 0; }
  .story-data-main { display: flex; align-items: center; gap: 9px; min-width: 0; }
  .story-data-icon { display: grid; place-items: center; flex: 0 0 auto; width: 29px; height: 29px; border-radius: 9px; color: var(--story-color); background: var(--story-soft); }
  .story-data-copy { display: grid; gap: 3px; min-width: 0; }
  .story-data-copy strong { overflow: hidden; color: #334155; font-size: 10px; text-overflow: ellipsis; white-space: nowrap; }
  .story-data-copy small { color: #94A3B8; font-size: 8px; }
  .story-data-status { padding: 5px 8px; border-radius: 999px; color: var(--story-color); background: var(--story-soft); font-size: 8px; font-weight: 800; white-space: nowrap; }
  .story-score { display: flex; align-items: center; gap: 7px; color: #2563EB; font-size: 9px; font-weight: 800; }
  .story-score i { display: block; width: 52px; height: 5px; overflow: hidden; border-radius: 999px; background: #E2E8F0; }
  .story-score i::after { content: ''; display: block; height: 100%; width: var(--score); border-radius: inherit; background: linear-gradient(90deg, #60A5FA, #2563EB); animation: storyScoreIn .9s cubic-bezier(.2,.8,.2,1) both; transform-origin: left; }
  @keyframes storyScoreIn { from { transform: scaleX(.15); } to { transform: scaleX(1); } }
  .story-bottom-note { display: flex; align-items: center; gap: 8px; margin: 9px 2px 0; color: #64748B; font-size: 9px; }
  .story-bottom-note svg { color: var(--story-color); }
  @media(max-width:800px) {
    .problem-solution-strip { grid-template-columns: 1fr; }
    .product-story, .product-story:nth-child(even) { grid-template-columns: 1fr; gap: 22px; }
    .product-story:nth-child(even) .story-copy, .product-story:nth-child(even) .story-visual { order: initial; }
    .story-copy { max-width: none; }
  }
  @media(prefers-reduced-motion: reduce) { .story-score i::after, .story-data-row { animation: none; } .story-visual { transition: none; } }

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
    .hero-grid { grid-template-columns: minmax(0, 0.95fr) minmax(380px, 1.05fr); gap: 30px; }
    .workflow-grid { gap: 22px; padding-inline: 18px; }
    .workflow-card { padding-inline: 8px; }
    .workflow-step-state { padding-inline: 7px; font-size: 9px; }
    .feature-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  }
  @media(max-width:900px){
    .hero-stage { height: auto; min-height: auto; overflow: visible; }
    .hero-main { padding-top: 42px; padding-bottom: 42px; }
    .hero-grid { grid-template-columns: 1fr; }
    .hero-image-panel { min-height: 480px; }
    .workflow-grid { min-width: 1120px; gap: 30px; padding-inline: 24px; }
    .workflow-card { padding-inline: 11px; }
    .workflow-step-state { padding-inline: 9px; font-size: 10px; }
  }
  @media(max-width:768px){
    .hide-mobile { display:none !important; }
    .cols-mobile-1 { grid-template-columns: 1fr !important; }
    .cols-mobile-2 { grid-template-columns: repeat(2,1fr) !important; }
    .hero-main { padding: 34px 20px; }
    .hero-image-panel { min-height: 430px; }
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
    .hero-image-panel { min-height: 0; border-radius: 0; }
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
const PIPELINE_STAGES = [
  { n: '01', label: 'First Contact',       icon: Send,        color: T.brand,  desc: 'Initial email + WhatsApp outreach to matched trainers' },
  { n: '02', label: 'Details Request',     icon: FileText,    color: '#3B82F6', desc: 'Request profile, rate, availability & domain details' },
  { n: '03', label: 'Slot Booking',        icon: Calendar,    color: '#1D4ED8', desc: 'Send slot options and collect interview availability' },
  { n: '04', label: 'Interview',           icon: PhoneCall,   color: '#60A5FA', desc: 'Conduct interview via Google Meet or Microsoft Teams' },
  { n: '05', label: 'Selection',           icon: UserCheck,   color: '#2563EB', desc: 'Select or reject trainer and notify via email' },
  { n: '06', label: 'ToC / Agenda',        icon: Award,       color: '#3B82F6', desc: 'Request terms of contract and training agenda' },
  { n: '07', label: 'Confirmation',        icon: CheckCircle, color: '#2563EB', desc: 'Final training confirmation and calendar sync' },
]

function PipelineSection() {
  const [active, setActive] = useState(0)
  const [running, setRunning] = useState(true)
  useEffect(() => {
    if (!running) return
    const t = setInterval(() => setActive(a => (a + 1) % PIPELINE_STAGES.length), 2400)
    return () => clearInterval(t)
  }, [running])

  const s = PIPELINE_STAGES[active]
  return (
    <div>
      {/* Stage dots */}
      <div style={{ display: 'grid', gridTemplateColumns: `repeat(${PIPELINE_STAGES.length}, 1fr)`, gap: 4, marginBottom: 24, position: 'relative' }}>
        {/* Track line */}
        <div style={{ position: 'absolute', top: 19, left: '6%', right: '6%', height: 2, background: T.borderLight, zIndex: 0 }} />
        <div style={{ position: 'absolute', top: 19, left: '6%', height: 2, background: `linear-gradient(90deg, ${T.brand}, ${s.color})`, zIndex: 0, width: `${(active / (PIPELINE_STAGES.length - 1)) * 88}%`, transition: 'width 0.5s ease' }} />

        {PIPELINE_STAGES.map((st, i) => {
          const done = i < active, curr = i === active
          let bgColor, iconColor, textColor
          if (curr) {
            bgColor = st.color
            iconColor = '#fff'
            textColor = st.color
          } else if (done) {
            bgColor = `${st.color}20`
            iconColor = st.color
            textColor = st.color
          } else {
            bgColor = T.surface
            iconColor = T.textMuted
            textColor = T.textMuted
          }
          const iconSize = curr || done ? 15 : 14
          return (
            <button key={`stage-${i}-${st.label}`} onClick={() => { setActive(i); setRunning(false) }}
              style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 6, background: 'none', border: 'none', cursor: 'pointer', zIndex: 1 }}>
              <div style={{
                width: 38, height: 38, borderRadius: '50%',
                background: bgColor,
                border: `2px solid ${curr || done ? st.color : T.border}`,
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                transform: curr ? 'scale(1.18)' : 'scale(1)',
                boxShadow: curr ? `0 0 0 5px ${st.color}18, 0 4px 16px ${st.color}30` : 'none',
                transition: 'all 0.35s cubic-bezier(0.34,1.56,0.64,1)'
              }}>
                <st.icon size={iconSize} color={iconColor} />
              </div>
              <span style={{ fontSize: 10, fontWeight: 600, color: textColor, textAlign: 'center', lineHeight: 1.2 }} className="hide-mobile">
                {st.label}
              </span>
            </button>
          )
        })}
      </div>

      {/* Active stage detail */}
      <div style={{ background: `${s.color}08`, border: `1.5px solid ${s.color}25`, borderRadius: 12, padding: '18px 20px', transition: 'all 0.3s ease' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 14, marginBottom: 10 }}>
          <div style={{ width: 44, height: 44, borderRadius: 12, background: s.color, display: 'flex', alignItems: 'center', justifyContent: 'center', boxShadow: `0 6px 18px ${s.color}35`, flexShrink: 0 }}>
            <s.icon size={20} color="#fff" />
          </div>
          <div style={{ flex: 1 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span style={{ fontSize: 11, fontWeight: 700, color: T.textMuted }} className="mono">STAGE {s.n}</span>
              <span style={{ width: 4, height: 4, borderRadius: '50%', background: T.textMuted, display: 'inline-block' }} />
              <span style={{ fontSize: 14.5, fontWeight: 700, color: T.textPrimary }}>{s.label}</span>
              <span style={{ marginLeft: 4, fontSize: 11, fontWeight: 700, padding: '2px 8px', borderRadius: 100, background: s.color, color: '#fff' }}>ACTIVE</span>
            </div>
            <p style={{ fontSize: 13, color: T.textSecondary, margin: '3px 0 0' }}>{s.desc}</p>
          </div>
        </div>
        {/* Progress bar */}
        <div style={{ height: 4, background: `${s.color}15`, borderRadius: 4, overflow: 'hidden' }}>
          <div style={{ height: '100%', width: `${((active + 1) / PIPELINE_STAGES.length) * 100}%`, background: s.color, borderRadius: 4, transition: 'width 0.5s ease' }} />
        </div>
        <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 5 }}>
          <span style={{ fontSize: 11, color: T.textMuted }}>Pipeline completion</span>
          <span style={{ fontSize: 11, fontWeight: 700, color: s.color }} className="mono">{Math.round(((active + 1) / PIPELINE_STAGES.length) * 100)}%</span>
        </div>
      </div>

      <button onClick={() => { setActive(0); setRunning(true) }}
        style={{ marginTop: 10, background: 'none', border: 'none', cursor: 'pointer', fontSize: 12, color: T.textMuted, display: 'flex', alignItems: 'center', gap: 4, fontFamily: 'Inter, sans-serif', transition: 'color 0.15s' }}
        onMouseEnter={e => e.currentTarget.style.color = T.brand}
        onMouseLeave={e => e.currentTarget.style.color = T.textMuted}>
        <RefreshCw size={11} /> Replay
      </button>
    </div>
  )
}

// ─── Feature Cards ────────────────────────────────────────────
const PRODUCT_STORIES = [
  {
    number: '01', color: T.brand, soft: T.brandLight,
    eyebrow: 'Client requirements',
    title: 'Keep every client request moving in its own pipeline.',
    desc: 'Email, trainer details, follow-ups and delivery dates are easy to scatter across tools. TrainerSync gives each requirement its own workspace and status, so ten similar requests can move in parallel without mixing clients, shortlists or decisions.',
    points: ['Parse incoming requirements into structured fields', 'Keep one shortlist and pipeline per requirement', 'See the next action and who it is waiting on'],
    panelTitle: 'Active client requirements', panelMeta: 'Each request keeps its own status',
    rows: [
      { icon: Inbox, name: 'DevOps enablement', detail: 'Client request · 8 trainer matches', status: 'Shortlisting' },
      { icon: Calendar, name: 'Cloud migration', detail: 'Client request · dates to confirm', status: 'Client decision' },
      { icon: FileText, name: 'Data engineering', detail: 'Client request · 5 trainer matches', status: 'New request' },
    ],
    note: 'Separate pipelines keep parallel client work clear',
  },
  {
    number: '02', color: '#3B82F6', soft: '#EFF6FF',
    eyebrow: 'Search, parse and match',
    title: 'Source trainers and explain each suggested match.',
    desc: 'Parse uploaded resumes, search public LinkedIn results for trainer profiles or client requirement posts, and compare trainer skills, experience, rate and availability. LinkedIn search uses public results only; it does not access private data or send LinkedIn messages. Staff review source records and choose whom to shortlist.',
    points: ['Search public LinkedIn results for trainers and requirement leads', 'Extract skills and experience from uploaded resumes', 'Rank matches for staff review; people decide the shortlist'],
    panelTitle: 'Sourcing and trainer matches', panelMeta: 'Public leads plus resume-backed profiles',
    rows: [
      { icon: Inbox, name: 'Client requirement lead', detail: 'Public LinkedIn result · review source', status: 'Verify lead' },
      { icon: UserCheck, name: 'Anil G.', detail: 'AWS · Kubernetes · resume parsed', score: '94%', width: '94%' },
      { icon: UserCheck, name: 'Yamuna P.', detail: 'Python · Azure · availability review', score: '88%', width: '88%' },
    ],
    note: 'Public search and AI ranking assist; staff verify and select',
  },
  {
    number: '03', color: T.brand, soft: T.brandLight,
    eyebrow: 'Ollama AI assistance',
    title: 'Let AI prepare drafts. Keep send decisions with people.',
    desc: 'Ollama can generate requirement-aware trainer emails, replies and curriculum-based tables of contents. Staff review and edit the text, then decide whether to send or share it.',
    points: ['Draft outreach and replies using request context', 'Generate a ToC from the training curriculum', 'Show draft and delivery status separately'],
    panelTitle: 'AI draft review', panelMeta: 'Staff review before sending',
    rows: [
      { icon: MailCheck, name: 'Trainer outreach email', detail: 'Requirement details · proposed slots', status: 'Review draft' },
      { icon: Reply, name: 'Reply to trainer', detail: 'Conversation context · suggested reply', status: 'Review draft' },
      { icon: FileText, name: 'Table of contents', detail: 'Curriculum topics · generated outline', status: 'Review draft' },
    ],
    note: 'AI prepares the draft; staff review before sending',
  },
  {
    number: '04', color: '#3B82F6', soft: '#EFF6FF',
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
    number: '05', color: T.brand, soft: T.brandLight,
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
    number: '06', color: '#3B82F6', soft: '#EFF6FF',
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
function ProductStory({ story }) {
  return (
    <article className="product-story" style={{ '--story-color': story.color, '--story-soft': story.soft }}>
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


// ─── Integration logos ────────────────────────────────────────


// ─── Workflow Flow ────────────────────────────────────────────
const WORKFLOW = [
  { icon: Inbox,       label: 'Client Request', color: '#EA580C', desc: 'Email and public leads organized', mode: 'Request by request' },
  { icon: Brain,       label: 'AI Match',       color: '#3B82F6', desc: 'Resume, skills & availability', mode: 'AI-assisted' },
  { icon: Filter,      label: 'Shortlist',      color: '#1D4ED8', desc: 'Filter by skill & rate', mode: 'Staff reviews' },
  { icon: Send,        label: 'Outreach',       color: '#3B82F6', desc: 'Email + WhatsApp sent', mode: 'Staff-approved send' },
  { icon: Reply,       label: 'Reply Track',    color: '#2563EB', desc: 'Real-time conversation threads', mode: 'Replies tracked' },
  { icon: Calendar,    label: 'Interview',      color: '#3B82F6', desc: 'Meet link, invite & reminders', mode: 'Client chooses' },
  { icon: CheckCircle, label: 'Confirmed',      color: '#059669', desc: 'Delivery, LMS & finance tracking', mode: 'Team confirms' },
]

function HeroImagePanel() {
  return (
    <div className="hero-image-panel" role="img" aria-label="Illustrative operations dashboard showing a client requirement moving through trainer matching and handoff">
      <div className="preview-topbar">
        <div className="preview-brand-icon"><LayoutDashboard size={17} /></div>
        <div className="preview-heading"><strong>Requirement operations</strong><span>Training delivery workspace</span></div>
        <span className="preview-demo-label"><i /> WORKSPACE PREVIEW</span>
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
    ['Features', '#features'],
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
          <div>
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
              TrainerSync keeps each client requirement in its own workspace, from email intake and public LinkedIn sourcing through trainer matching, interviews, course assessments and finance. Teams can follow every decision, reminder, PO, invoice and offline-training detail in one place.
            </p>

            {/* Checklist */}
            <ul className="fade-up" style={{ animationDelay: '0.18s', listStyle: 'none', display: 'flex', flexDirection: 'column', gap: 6, marginBottom: 20 }}>
              {[
                { text: 'A separate, visible pipeline for every client request', icon: Layers, color: '#2563EB' },
                { text: 'Resume parsing, public LinkedIn trainer and requirement search, and shortlist review', icon: Brain, color: '#3B82F6' },
                { text: 'Ollama-assisted email replies and ToCs for staff review', icon: Sparkles, color: '#1D4ED8' },
                { text: 'Meet links, calendar and WhatsApp reminders, plus meeting-assistant status', icon: Calendar, color: '#60A5FA' },
                { text: 'LMS assessments, PO and invoice tracking, and sandbox travel booking', icon: FileText, color: '#2563EB' },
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
          WORKFLOW (end-to-end)
      ══════════════════════════════════════════════ */}
      <section className="problem-solution-band" aria-label="The operations problem and TrainerSync solution">
        <div className="problem-solution-inner">
          <div className="problem-solution-strip">
            <div className="problem-solution-card">
              <strong>THE PROBLEM</strong>
              <p>Client requests, trainer sourcing, interviews, assessment records, PO and invoice details can live in separate places. Teams lose context, repeat follow-ups and struggle to see what is waiting.</p>
            </div>
            <div className="problem-solution-card solution">
              <strong>THE TRAINERSYNC SOLUTION</strong>
              <p>One pipeline per requirement connects public lead search, resume matching, outreach, client decisions, meetings, LMS assessment records and finance status. AI assists with matching and drafts; people review and decide. Travel reservations remain sandbox-only.</p>
            </div>
          </div>
        </div>
      </section>

      <section id="workflow" style={{ background: T.surface, borderTop: `1px solid ${T.border}`, borderBottom: `1px solid ${T.border}`, padding: '56px 24px 60px' }}>
        <div style={{ maxWidth: 1200, margin: '0 auto' }}>
          <div className="workflow-heading">
            <SectionHeader
              label="End-to-End Workflow"
              labelIcon={Layers}
              title="From client request to training delivery"
              sub="AI assists with matching and drafting; clients and staff make the decisions. Every requirement keeps its own status from intake to delivery."
              center
            />
          </div>

          <div className="workflow-shell" style={{ gridTemplateColumns: "1fr" }}>
            <div className="workflow-panel">
              <div className="workflow-panel-head">
                <div className="workflow-panel-kicker">
                  <SquareKanban size={16} color={T.brand} />
                  Connected workflow
                </div>
                <div className="workflow-live"><span /> One trackable pipeline per request</div>
              </div>

              <div className="workflow-flow-scroll">
                {/* Horizontal workflow steps */}
                <div className="workflow-grid">
                  {WORKFLOW.map((w, i) => (
                    <div
                      key={w.label}
                      className="workflow-step"
                      style={{
                        '--workflow-color': w.color,
                        '--workflow-soft': `${w.color}1A`,
                        '--workflow-glow': `${w.color}42`,
                        '--workflow-ring': `${w.color}66`,
                        '--workflow-delay': `${i * 1.7}s`,
                      }}
                    >
                      <div className="card-hover workflow-card">
                        <div className="workflow-number">{i + 1}</div>
                        <div className="workflow-copy">
                          <div className="workflow-icon">
                            <w.icon size={20} color={w.color} />
                          </div>
                          <div>
                            <div className="workflow-title">{w.label}</div>
                            <div className="workflow-desc">{w.desc}</div>
                          </div>
                        </div>
                        <div className="workflow-step-state"><span /> {w.mode}</div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>

          </div>
        </div>
      </section>

      {/* ══════════════════════════════════════════════
          PIPELINE SECTION
      ══════════════════════════════════════════════ */}
      <div style={{ background: '#F4F8FF' }}>
        <section id="pipeline" style={{ padding: '72px 28px', maxWidth: 1200, margin: '0 auto' }}>
          <div>
            <div>
              <SectionHeader
                label="7-Stage Pipeline"
                labelIcon={SquareKanban}
                title="What happens after a trainer is shortlisted"
                sub="An example follow-up sequence: trainer outreach, details, interview slots, client selection, ToC and final confirmation. People make the shortlist and selection decisions."
              />
              <PipelineSection />
            </div>
          </div>
        </section>
      </div>

      {/* ══════════════════════════════════════════════
          FEATURES GRID
      ══════════════════════════════════════════════ */}
      <section id="features" style={{ background: '#F4F8FF', borderTop: `1px solid ${T.border}`, borderBottom: `1px solid ${T.border}`, padding: '84px 28px' }}>
        <div style={{ maxWidth: 1200, margin: '0 auto' }}>
          <SectionHeader
            label="Platform Features"
            labelIcon={Sparkles}
            title="What the platform does at each step."
            sub="See how separate client pipelines connect public sourcing, resume matching, approved outreach, meeting coordination, LMS assessments, PO and invoices, and sandbox travel planning."
            center
          />
          <div className="product-stories">
            {PRODUCT_STORIES.map((story) => <ProductStory key={story.number} story={story} />)}
          </div>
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
