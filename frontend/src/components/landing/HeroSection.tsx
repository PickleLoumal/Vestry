import { useState, useEffect } from 'react'
import { Badge, Icon, Icons } from '../common'
import { AgentChatDemo } from './AgentChatDemo'

function FeatureTicker() {
  const features = [
    { title: "Natural Language Query", desc: "No SQL, no filters. Just ask." },
    { title: "Scenario Simulation", desc: "\"What if I buy a Porsche?\" See the impact instantly." },
    { title: "Proactive Warnings", desc: "Vestry finds the risks you didn't know existed." },
  ]

  const [index, setIndex] = useState(0)

  useEffect(() => {
    const timer = setInterval(() => {
      setIndex((prev) => (prev + 1) % features.length)
    }, 4000)
    return () => clearInterval(timer)
  }, [features.length])

  return (
    <div className="h-8 relative w-full max-w-3xl mx-auto mb-16 flex justify-center overflow-hidden [mask-image:linear-gradient(transparent,white_20%,white_80%,transparent)]">
      {features.map((item, i) => (
        <div 
          key={i}
          className={`absolute inset-0 flex items-center justify-center transition-all duration-1000 ease-in-out will-change-[opacity,transform,filter] ${
            i === index 
              ? 'opacity-100 translate-y-0 blur-0 scale-100' 
              : 'opacity-0 translate-y-8 blur-md scale-95'
          }`}
        >
          <div className="text-sm md:text-base font-light tracking-wide text-brown-900/80 font-sans antialiased">
            <span className="font-medium text-brown-900 mr-3">{item.title}</span>
            <span className="opacity-70 italic border-l border-brown-900/20 pl-3">{item.desc}</span>
          </div>
        </div>
      ))}
    </div>
  )
}

export function HeroSection() {
  return (
    <section className="relative min-h-screen flex flex-col pt-32 pb-20 px-6 border-b border-brown-900/5 bg-paper">
      <div className="absolute inset-0 bg-grid-pattern opacity-60 pointer-events-none"></div>
      
      <div className="max-w-[1600px] mx-auto w-full relative z-10 flex flex-col gap-24">
        
        {/* Text Content - Centered */}
        <div className="max-w-5xl mx-auto text-center animate-fade-in-up">
          <div className="mb-10 flex justify-center">
            <Badge>Sovereign Wealth Intelligence</Badge>
          </div>
          <h1 className="text-[3.5rem] leading-[0.95] md:text-[5.5rem] lg:text-[7rem] font-serif text-brown-900 tracking-tighter mb-6">
            Ask Your Money<br/>
            <span className="text-brown-600 italic font-light opacity-90">Anything.</span>
          </h1>
          
          <h2 className="text-xl md:text-3xl text-brown-900 font-sans font-normal mb-8 tracking-tight">
            Context-Aware Financial Reasoning.
          </h2>

          <p className="text-lg md:text-xl text-brown-900/70 font-sans font-light leading-relaxed mb-12 text-balance mx-auto max-w-3xl">
            Forget dashboards with static pie charts. Talk to <span className="text-brown-900 font-medium font-serif italic">Vestry.</span> like you would talk to a CFO. 
            
          </p>

          {/* Immersive Subtitle Ticker */}
          <FeatureTicker />

          <div className="flex flex-col sm:flex-row gap-6 items-center justify-center">
            <button className="px-10 py-4 bg-brown-900 text-paper-light rounded-sm font-mono text-xs tracking-widest uppercase hover:bg-brown-800 transition-all shadow-2xl shadow-brown-900/20 hover:scale-105 duration-500">
              Request Access
            </button>
            <div className="flex items-center gap-3 py-4 text-xs font-mono text-brown-900/50 uppercase tracking-wide bg-white/50 px-6 rounded-sm border border-brown-900/5">
              <span className="w-2 h-2 bg-green-600 rounded-full animate-pulse shadow-[0_0_8px_rgba(22,163,74,0.4)]"></span>
              System Operational
            </div>
          </div>
        </div>
        
        {/* Hero Visual - Full Width */}
        <div className="w-full animate-fade-in-up delay-200 transform hover:scale-[1.01] transition-transform duration-1000">
          <AgentChatDemo />
        </div>
      </div>
    </section>
  )
}
