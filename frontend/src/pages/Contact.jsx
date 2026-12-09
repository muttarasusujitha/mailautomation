import { useState, useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { Mail, Phone } from 'lucide-react'
import clsx from 'clsx'
import { randomBetween, randomInt } from '../utils/random'
import PublicFooter from '../components/PublicFooter'
import BrandMark from '../components/BrandMark'

/* ── Keyframes ─────────────────────────────────────────── */
const STYLES = `
@keyframes morphBg1{0%,100%{border-radius:60% 40% 70% 30%/50% 60% 40% 50%;transform:translate(0,0) scale(1)}33%{border-radius:40% 60% 30% 70%/70% 30% 60% 40%;transform:translate(18px,-12px) scale(1.04)}66%{border-radius:70% 30% 50% 50%/30% 70% 50% 50%;transform:translate(-8px,16px) scale(0.97)}}
@keyframes morphBg2{0%,100%{border-radius:40% 60% 30% 70%/60% 40% 70% 30%}50%{border-radius:60% 40% 70% 30%/40% 60% 30% 70%;transform:translate(-16px,12px)}}
@keyframes floatY{0%,100%{transform:translateY(0)}50%{transform:translateY(-18px)}}
@keyframes floatBadge1{0%,100%{transform:translateY(0) rotate(-1.5deg)}50%{transform:translateY(-10px) rotate(1deg)}}
@keyframes floatBadge2{0%,100%{transform:translateY(0) rotate(1deg)}50%{transform:translateY(-14px) rotate(-1deg)}}
@keyframes floatBadge3{0%,100%{transform:translateY(-6px)}50%{transform:translateY(6px)}}
@keyframes floatBadge4{0%,100%{transform:translateY(0) rotate(1deg)}50%{transform:translateY(-8px) rotate(-0.5deg)}}
@keyframes slideLeft{from{opacity:0;transform:translateX(-40px)}to{opacity:1;transform:translateX(0)}}
@keyframes slideRight{from{opacity:0;transform:translateX(40px)}to{opacity:1;transform:translateX(0)}}
@keyframes slideUp{from{opacity:0;transform:translateY(28px)}to{opacity:1;transform:translateY(0)}}
@keyframes ping2{0%{transform:scale(1);opacity:0.8}100%{transform:scale(2.2);opacity:0}}
@keyframes rotate360{from{transform:rotate(0deg)}to{transform:rotate(360deg)}}
@keyframes dash{to{stroke-dashoffset:0}}
@keyframes fadeInUp{from{opacity:0;transform:translateY(20px)}to{opacity:1;transform:translateY(0)}}
@keyframes glowPulse{0%,100%{box-shadow:0 0 20px rgba(37,99,235,0.2)}50%{box-shadow:0 0 40px rgba(37,99,235,0.4),0 0 60px rgba(6,182,212,0.2)}}
.ani-left{animation:slideLeft 0.7s cubic-bezier(.22,1,.36,1) both}
.ani-right{animation:slideRight 0.7s cubic-bezier(.22,1,.36,1) both}
.ani-up{animation:slideUp 0.6s cubic-bezier(.22,1,.36,1) both}
.fb1{animation:floatBadge1 5s ease-in-out infinite}
.fb2{animation:floatBadge2 6s ease-in-out infinite}
.fb3{animation:floatBadge3 4s ease-in-out infinite}
.fb4{animation:floatBadge4 5.5s ease-in-out infinite}
.glow{animation:glowPulse 3s ease-in-out infinite}
`

/* ── Particle Canvas ───────────────────────────────────── */
// eslint-disable-next-line no-unused-vars
function ParticleCanvas() {
  const ref = useRef(null)
  useEffect(() => {
    const canvas = ref.current; if (!canvas) return
    const ctx = canvas.getContext('2d')
    let raf
    const resize = () => { canvas.width = canvas.offsetWidth; canvas.height = canvas.offsetHeight }
    resize(); window.addEventListener('resize', resize)
    const colors = ['#3b82f6','#06b6d4','#10b981','#8b5cf6']
    const dots = Array.from({ length: 40 }, () => ({
      x: randomBetween(0, canvas.width), y: randomBetween(0, canvas.height),
      vx: randomBetween(-0.15, 0.15), vy: randomBetween(-0.15, 0.15),
      r: randomBetween(0.5, 2.5), pulse: randomBetween(0, Math.PI*2),
      color: colors[randomInt(colors.length)],
    }))
    const draw = () => {
      ctx.clearRect(0,0,canvas.width,canvas.height)
      dots.forEach(d => {
        d.x+=d.vx; d.y+=d.vy; d.pulse+=.012
        if(d.x<0||d.x>canvas.width) d.vx*=-1
        if(d.y<0||d.y>canvas.height) d.vy*=-1
        ctx.beginPath(); ctx.arc(d.x,d.y,d.r+Math.sin(d.pulse)*.3,0,Math.PI*2)
        ctx.fillStyle=d.color+'99'; ctx.fill()
      })
      dots.forEach((a,i)=>dots.slice(i+1).forEach(b=>{
        const dist=Math.hypot(a.x-b.x,a.y-b.y)
        if(dist<100){ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.lineTo(b.x,b.y)
          ctx.strokeStyle=`rgba(59,130,246,${.07*(1-dist/100)})`;ctx.lineWidth=.5;ctx.stroke()}
      }))
      raf=requestAnimationFrame(draw)
    }
    draw()
    return ()=>{cancelAnimationFrame(raf);window.removeEventListener('resize',resize)}
  },[])
  return <canvas ref={ref} className="absolute inset-0 w-full h-full pointer-events-none z-0"/>
}

/* ── Badge component ───────────────────────────────────── */
function PhotoSection() {
  return (
    <div className="relative flex items-center justify-center ani-right" style={{ animationDelay:'.15s', minHeight:580 }}>
      <style>{STYLES}</style>

      {/* Morphing background blobs */}
      <div style={{ position:'absolute', top:'0%', left:'0%', width:380, height:380,
        background:'linear-gradient(135deg,rgba(37,99,235,0.10),rgba(6,182,212,0.07))',
        animation:'morphBg1 10s ease-in-out infinite', pointerEvents:'none', zIndex:0 }}/>
      <div style={{ position:'absolute', bottom:'0%', right:'0%', width:320, height:320,
        background:'linear-gradient(135deg,rgba(16,185,129,0.08),rgba(139,92,246,0.06))',
        animation:'morphBg2 12s ease-in-out infinite', pointerEvents:'none', zIndex:0 }}/>
      <div style={{ position:'absolute', top:'50%', right:'5%', width:180, height:180,
        borderRadius:'50%', background:'rgba(245,158,11,0.06)',
        animation:'floatY 7s ease-in-out infinite', pointerEvents:'none', zIndex:0 }}/>

      {/* Rotating ring */}
      <div style={{ position:'absolute', width:440, height:440, borderRadius:'50%',
        border:'1.5px dashed rgba(37,99,235,0.15)',
        animation:'rotate360 18s linear infinite', pointerEvents:'none', zIndex:1 }}/>
      <div style={{ position:'absolute', width:360, height:360, borderRadius:'50%',
        border:'1px dashed rgba(16,185,129,0.12)',
        animation:'rotate360 12s linear infinite reverse', pointerEvents:'none', zIndex:1 }}/>

      {/* Glow circle behind photo */}
      <div className="glow" style={{ position:'absolute', width:340, height:340, borderRadius:'50%',
        background:'radial-gradient(circle,rgba(37,99,235,0.15),transparent 70%)',
        filter:'blur(20px)', zIndex:1, pointerEvents:'none' }}/>

      {/* Photo card — BIGGER */}
      <div className="relative z-10 rounded-3xl overflow-hidden"
        style={{ width:340, height:460, border:'3px solid rgba(255,255,255,0.95)',
          boxShadow:'0 25px 60px rgba(37,99,235,0.18)',
          background:'linear-gradient(160deg,#e0eaff 0%,#f0f9ff 60%,#e8f5e9 100%)' }}>
        <img src="/images/boy.png" alt="TrainerSync Support"
          style={{ width:'100%', height:'120%', objectFit:'cover', objectPosition:'center top',
            marginTop:-15, filter:'brightness(1.05) contrast(1.05) saturate(1.1)', 
            clipPath:'polygon(0 0, 100% 0, 100% 85%, 90% 100%, 0 100%)' }}/>
        {/* Bottom gradient overlay */}
        <div style={{ position:'absolute', bottom:0, left:0, right:0, height:80,
          background:'linear-gradient(to top,rgba(37,99,235,0.15),transparent)' }}/>
      </div>

    </div>
  )
}

/* ── Counter ───────────────────────────────────────────── */
export default function Contact() {
  const navigate = useNavigate()
  const [mounted, setMounted] = useState(false)
  useEffect(() => { setTimeout(() => setMounted(true), 60) }, [])

  return (
    <div className="min-h-screen relative overflow-hidden"
      style={{ background:'linear-gradient(135deg,#f0f9ff 0%,#ffffff 50%,#f0fdf4 100%)' }}>

      {/* Nav — Logo on left edge, Buttons on right edge */}
      <nav className="fixed top-0 left-0 right-0 z-50 flex items-center justify-between px-8 py-5">
        <BrandMark size="sm" onClick={() => navigate('/dashboard')} />
        <div className="flex items-center gap-3">
          <button onClick={() => navigate('/feedback')} className="text-sm text-slate-600 hover:text-blue-600 transition-colors px-3 py-2">Reviews</button>
          <button onClick={() => navigate('/login')}
            className="text-white px-5 py-2.5 rounded-xl text-sm font-semibold hover:shadow-lg transition-all duration-300 hover:scale-105"
            style={{ background:'linear-gradient(90deg,#2563eb,#06b6d4)' }}>
            Get Started
          </button>
        </div>
      </nav>

      {/* Hero */}
      <section className="relative z-10 max-w-7xl mx-auto px-8 pt-24 pb-6 grid lg:grid-cols-2 gap-12 items-center">

        {/* Left */}
        <div className={clsx('space-y-6 transition-all duration-700 ani-left', mounted && 'opacity-100')}
          style={{ animationDelay:'.05s' }}>

          <div className="inline-flex items-center gap-2 rounded-full px-4 py-1.5 border border-blue-200"
            style={{ background:'rgba(239,246,255,0.8)' }}>
            <span className="relative flex h-2 w-2">
              <span className="absolute inline-flex h-full w-full rounded-full bg-green-400 opacity-75"
                style={{ animation:'ping2 1.2s cubic-bezier(0,0,0.2,1) infinite' }}/>
              <span className="relative inline-flex h-2 w-2 rounded-full bg-green-500"/>
            </span>
            <span className="text-blue-700 text-sm font-semibold">Contact our team</span>
          </div>

          <h1 style={{ fontFamily:"'Plus Jakarta Sans',sans-serif", fontSize:'clamp(2rem,4vw,3.2rem)', fontWeight:800, lineHeight:1.15, color:'#0f172a' }}>
            Let's Build Your<br/>
            <span style={{ background:'linear-gradient(90deg,#2563eb,#06b6d4)', WebkitBackgroundClip:'text', WebkitTextFillColor:'transparent' }}>
              Dream Team
            </span>
          </h1>

          <p className="text-slate-500 text-lg leading-relaxed max-w-lg">
            Have a training requirement? We <strong className="text-slate-700">match</strong>, <strong className="text-slate-700">email</strong>, and <strong className="text-slate-700">track</strong> — so you don't have to chase.
          </p>

          {/* Contact info */}
          <div className="grid grid-cols-2 gap-3">
            {[
              { icon:Mail,  label:'Email Us', value:'hello@trainersync.ai', color:'from-blue-500 to-cyan-500' },
              { icon:Phone, label:'Call Us',  value:'+91 78158 47710',      color:'from-green-500 to-emerald-500' },
            ].map((item,i) => (
              <div key={i} className="flex items-center gap-3 bg-white rounded-2xl p-4 shadow-md border border-slate-100 hover:shadow-xl hover:-translate-y-1 transition-all duration-300 group cursor-pointer">
                <div className={clsx('w-11 h-11 rounded-xl flex items-center justify-center flex-shrink-0 bg-gradient-to-br group-hover:scale-110 transition-transform duration-300', item.color)}>
                  <item.icon className="w-5 h-5 text-white"/>
                </div>
                <div>
                  <p className="text-xs text-slate-400 font-semibold uppercase tracking-wide">{item.label}</p>
                  <p className="text-sm font-semibold text-slate-800">{item.value}</p>
                </div>
              </div>
            ))}
          </div>

        </div>

        {/* Right — photo with badges */}
        <PhotoSection />
      </section>

      {/* Footer */}
      <PublicFooter />

    </div>
  )
}
