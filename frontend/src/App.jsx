import React, { useEffect, useRef, useState } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { Search, Loader2, EyeOff, ExternalLink, BookmarkPlus, CheckCheck, Save, Trash2, Download, Bell } from 'lucide-react'

const API = (import.meta.env.VITE_API_BASE || 'http://localhost:8000')

export default function App(){
  const [cfg, setCfg] = useState(null)
  const [resume, setResume] = useState('')
  const [loading, setLoading] = useState(false)
  const [jobs, setJobs] = useState([])
  const [tab, setTab] = useState('discover') // discover | saved | searches
  const [saved, setSaved] = useState([])
  const [searches, setSearches] = useState([])
  const [pushReady, setPushReady] = useState(false)

  const [params, setParams] = useState({
    recency_days: 21, h1b_required: true, remote_only: false, locations: [],
    min_score: 0, coding_heavy_only: false,
    weights: { seniority: 3, remote: 1, keywords: 5 },
    company_blacklist: [], keyword_blacklist: []
  })

  useEffect(()=>{
    fetch(API+'/api/config').then(r=>r.json()).then(c => {
      setCfg(c); setParams(p => ({...p, locations: c.locations||[], company_blacklist: c.company_blacklist||[], keyword_blacklist: c.keyword_blacklist||[]}))
    })
    refreshSaved(); refreshSearches()
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('/service-worker.js').then(()=>{
        setPushReady(true)
      }).catch(()=>{})
    }
  },[])

  async function refreshSaved(){
    const r = await fetch(API+'/api/saved')
    setSaved(await r.json())
  }
  async function refreshSearches(){
    const r = await fetch(API+'/api/saved-searches')
    setSearches(await r.json())
  }

  async function saveResume(){
    const form = new FormData(); form.append('text', resume)
    const r = await fetch(API+'/api/resume', { method:'POST', body: form })
    const data = await r.json()
    alert('Keywords saved: '+data.keywords.slice(0,10).join(', '))
  }
  async function runSearch(){
    setLoading(true)
    const body = { ...params, locations: params.locations.filter(Boolean) }
    const r = await fetch(API+'/api/search', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body) })
    const data = await r.json(); setJobs(data); setLoading(false)
  }
  async function exportCsv(){
    const body = { ...params, locations: params.locations.filter(Boolean) }
    const r = await fetch(API+'/api/export', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body) })
    const blob = await r.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url; a.download = 'drivehire_export.csv'; a.click()
    URL.revokeObjectURL(url)
  }
  async function markSeen(id){
    const j = jobs.find(x=>x.id===id)
    await fetch(API+'/api/mark-seen', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(j) })
    setJobs(jobs.filter(x=>x.id!==id))
  }
  async function saveJob(id){
    const j = jobs.find(x=>x.id===id)
    await fetch(API+'/api/save', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(j) })
    await refreshSaved()
  }
  async function appliedJob(id){
    const j = jobs.find(x=>x.id===id) || saved.find(x=>x.id===id)
    await fetch(API+'/api/applied', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(j) })
    await refreshSaved()
  }

  // Saved searches
  async function createSavedSearch(){
    const name = prompt('Name this search:')
    if(!name) return
    const r = await fetch(API+'/api/saved-searches', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({ name, params }) })
    await refreshSearches()
    alert('Saved search created. Enable daily digest or push to include it.')
  }
  async function toggleDigest(id, enabled){
    await fetch(API+'/api/saved-searches/toggle-digest', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({ search_id:id, enabled }) })
    await refreshSearches()
  }
  async function deleteSearch(id){
    await fetch(API+'/api/saved-searches?search_id='+id, { method:'DELETE' })
    await refreshSearches()
  }
  async function runAllDigests(){
    const r = await fetch(API+'/api/run-saved-searches', { method:'POST' })
    const data = await r.json()
    alert(data.sent ? 'Digest triggered' : data.message || 'No updates')
  }

  // Web Push
  async function enablePush(){
    if (!('Notification' in window) || !pushReady) return alert('Push not supported here.')
    const perm = await Notification.requestPermission()
    if (perm !== 'granted') return
    const reg = await navigator.serviceWorker.ready
    const publicKey = (import.meta.env.VITE_VAPID_PUBLIC_KEY || '').trim()
    if (!publicKey) return alert('Missing VAPID public key on frontend.')
    const sub = await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(publicKey)
    })
    await fetch(API+'/api/subscribe', {
      method:'POST',
      headers:{'Content-Type':'application/x-www-form-urlencoded'},
      body: new URLSearchParams({
        endpoint: sub.endpoint,
        p256dh: arrayBufferToBase64(sub.getKey('p256dh')),
        auth: arrayBufferToBase64(sub.getKey('auth'))
      })
    })
    alert('Push notifications enabled. You will get a push when new jobs are found.')
  }

  function urlBase64ToUint8Array(base64String) {
    const padding = '='.repeat((4 - base64String.length % 4) % 4);
    const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
    const rawData = window.atob(base64);
    const outputArray = new Uint8Array(rawData.length);
    for (let i = 0; i < rawData.length; ++i) { outputArray[i] = rawData.charCodeAt(i); }
    return outputArray;
  }
  function arrayBufferToBase64(buffer) {
    const bytes = new Uint8Array(buffer);
    let binary = '';
    for (let i = 0; i < bytes.byteLength; i++) binary += String.fromCharCode(bytes[i]);
    return btoa(binary);
  }

  // Resume scoring upload handlers
  const fileInputs = useRef({})
  function triggerResumeUpload(id){ fileInputs.current[id]?.click() }
  async function handleResumeUpload(id, file){
    const job = jobs.find(x=>x.id===id)
    const form = new FormData()
    form.append('job_json', JSON.stringify(job))
    form.append('file', file)
    const r = await fetch(API+'/api/score-resume', { method:'POST', body: form })
    const data = await r.json()
    alert(`Resume match: ${data.percent}%\nMatched: ${data.matched_skills.join(', ')}\nMissing: ${data.missing_skills.join(', ')}`)
  }

  return (
    <div className="min-h-screen">
      {/* Header */}
      <header className="sticky top-0 z-10 bg-white/70 backdrop-blur border-b border-gray-100">
        <div className="mx-auto max-w-5xl px-4 py-3 flex items-center justify-between">
          <div className="font-medium tracking-tight">DriveHire</div>
          <div className="flex gap-2">
            <button className={"tab "+(tab==='discover'?'tab-active':'')} onClick={()=>setTab('discover')}>Discover</button>
            <button className={"tab "+(tab==='saved'?'tab-active':'')} onClick={()=>{setTab('saved'); refreshSaved()}}>Saved / Applied</button>
            <button className={"tab "+(tab==='searches'?'tab-active':'')} onClick={()=>{setTab('searches'); refreshSearches()}}>Saved Searches</button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-4 py-8 space-y-8">
        {tab==='discover' && <>
        {/* Hero */}
        <section className="text-center space-y-2">
          <motion.h1 initial={{opacity:0, y:6}} animate={{opacity:1, y:0}} transition={{duration:0.4}} className="text-2xl md:text-3xl font-semibold tracking-tight">Find senior embedded roles that fit <span className="whitespace-nowrap">your profile</span></motion.h1>
          <motion.p initial={{opacity:0}} animate={{opacity:1}} transition={{delay:0.1, duration:0.4}} className="text-gray-500">Paste your resume → extract skills → search ATS job boards. De‑duplicated. H‑1B aware.</motion.p>
        </section>

        {/* Resume */}
        <section className="card p-4 md:p-6 space-y-3">
          <div className="label">1) Paste your resume text</div>
          <textarea className="input h-40" placeholder="Paste your resume here…" value={resume} onChange={e=>setResume(e.target.value)} />
          <div className="flex gap-2 justify-between">
            <button className="button" onClick={saveResume}>Save & Extract</button>
            <button className="button" onClick={enablePush}><Bell className="w-4 h-4 mr-2" />Enable push notifications</button>
          </div>
        </section>

        {/* Controls */}
        {cfg && (
          <section className="card p-4 md:p-6 space-y-4">
            <div className="grid md:grid-cols-4 gap-3">
              <div className="md:col-span-2">
                <div className="label">Locations</div>
                <input className="input" defaultValue={(cfg.locations||[]).join(', ')} onChange={e=>setParams({...params, locations: e.target.value.split(',').map(s=>s.trim())})} />
              </div>
              <div>
                <div className="label">Recency (days)</div>
                <input className="input" type="number" min="1" max="90" value={params.recency_days} onChange={e=>setParams({...params, recency_days: parseInt(e.target.value||'21')})} />
              </div>
              <div className="flex items-end gap-3">
                <label className="inline-flex items-center gap-2"><input type="checkbox" checked={params.remote_only} onChange={e=>setParams({...params, remote_only:e.target.checked})} /> Remote only</label>
                <label className="inline-flex items-center gap-2"><input type="checkbox" checked={params.h1b_required} onChange={e=>setParams({...params, h1b_required:e.target.checked})} /> H‑1B required</label>
              </div>
            </div>

            {/* Score & weights */}
            <div className="grid md:grid-cols-3 gap-3 items-center">
              <div>
                <div className="label">Minimum match score: {params.min_score}%</div>
                <input className="slider" type="range" min="0" max="100" value={params.min_score} onChange={e=>setParams({...params, min_score: parseInt(e.target.value)})} />
              </div>
              <div className="space-y-1">
                <div className="label">Weight — Keywords: {params.weights.keywords}</div>
                <input className="slider" type="range" min="0" max="5" value={params.weights.keywords} onChange={e=>setParams({...params, weights:{...params.weights, keywords: parseInt(e.target.value)}})} />
              </div>
              <div className="space-y-1">
                <div className="label">Weight — Seniority: {params.weights.seniority}</div>
                <input className="slider" type="range" min="0" max="5" value={params.weights.seniority} onChange={e=>setParams({...params, weights:{...params.weights, seniority: parseInt(e.target.value)}})} />
              </div>
              <div className="space-y-1">
                <div className="label">Weight — Remote: {params.weights.remote}</div>
                <input className="slider" type="range" min="0" max="5" value={params.weights.remote} onChange={e=>setParams({...params, weights:{...params.weights, remote: parseInt(e.target.value)}})} />
              </div>
              <div className="flex items-end">
                <label className="inline-flex items-center gap-2"><input type="checkbox" checked={params.coding_heavy_only} onChange={e=>setParams({...params, coding_heavy_only:e.target.checked})} /> Coding‑heavy only</label>
              </div>
            </div>

            {/* Blacklists */}
            <div className="grid md:grid-cols-2 gap-3">
              <div>
                <div className="label">Company blacklist (comma-separated)</div>
                <input className="input" defaultValue={(params.company_blacklist||[]).join(', ')} onChange={e=>setParams({...params, company_blacklist: e.target.value.split(',').map(s=>s.trim()).filter(Boolean)})} />
              </div>
              <div>
                <div className="label">Keyword blacklist (comma-separated)</div>
                <input className="input" defaultValue={(params.keyword_blacklist||[]).join(', ')} onChange={e=>setParams({...params, keyword_blacklist: e.target.value.split(',').map(s=>s.trim()).filter(Boolean)})} />
              </div>
            </div>

            <div className="flex justify-between">
              <button className="button" onClick={createSavedSearch}><Save className="w-4 h-4 mr-2" />Save search</button>
              <div className="space-x-2">
                <button className="button" onClick={exportCsv}><Download className="w-4 h-4 mr-2" />Export CSV</button>
                <button className="button" onClick={runSearch} disabled={loading}>
                  {loading ? <Loader2 className="w-4 h-4 mr-2 animate-spin" /> : <Search className="w-4 h-4 mr-2" />}
                  {loading ? 'Searching…' : 'Search'}
                </button>
              </div>
            </div>
          </section>
        )}

        {/* Results */}
        <section className="space-y-3">
          <div className="flex items-baseline justify-between">
            <h2 className="text-lg font-semibold">Results</h2>
            <div className="text-sm text-gray-500">{jobs.length} matches</div>
          </div>
          <AnimatePresence>
            {jobs.map(j => (
              <motion.div key={j.id} initial={{opacity:0, y:6}} animate={{opacity:1, y:0}} exit={{opacity:0, y:-6}} className="card p-4 md:p-5">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="font-medium">{j.title}</div>
                    <div className="text-sm text-gray-600">{(j.company||'').toUpperCase()} · {j.location}</div>
                    <div className="flex gap-2 mt-1">
                      <span className="badge">Match {j.match_score || 0}%</span>
                      {j.coding_heavy && <span className="badge">Coding‑heavy</span>}
                      <span className="badge">{(j.source||'').toUpperCase()}</span>
                    </div>
                    {j.posted && <div className="text-xs text-gray-500 mt-1">Posted: {j.posted}</div>}
                  </div>
                  <div className="flex gap-2 items-center">
                    <a className="button" href={j.url} target="_blank" rel="noreferrer"><ExternalLink className="w-4 h-4 mr-2" />Open</a>
                    <button className="button" onClick={()=>saveJob(j.id)}><BookmarkPlus className="w-4 h-4 mr-2" />Save</button>
                    <button className="button" onClick={()=>appliedJob(j.id)}><CheckCheck className="w-4 h-4 mr-2" />Applied</button>
                    <button className="button" onClick={()=>markSeen(j.id)}><EyeOff className="w-4 h-4 mr-2" />Hide</button>
                    <input type="file" accept=".docx,.txt" style={{display:'none'}} ref={el=>fileInputs.current[j.id]=el} onChange={e=>{ if(e.target.files[0]) handleResumeUpload(j.id, e.target.files[0]) }} />
                    <button className="button" onClick={()=>triggerResumeUpload(j.id)}>Score with my resume</button>
                  </div>
                </div>
              </motion.div>
            ))}
          </AnimatePresence>
          {!jobs.length && (
            <div className="text-sm text-gray-500">No new matching jobs yet. Try widening locations or recency.</div>
          )}
        </section>
        </>}

        {tab==='saved' && (
          <section className="space-y-3">
            <div className="flex items-baseline justify-between">
              <h2 className="text-lg font-semibold">Saved / Applied</h2>
              <button className="button" onClick={refreshSaved}>Refresh</button>
            </div>
            <div className="grid gap-3">
              {saved.map(j => (
                <div key={j.id} className="card p-4 md:p-5">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <div className="font-medium">{j.title}</div>
                      <div className="text-sm text-gray-600">{(j.company||'').toUpperCase()} · {j.location}</div>
                      <div className="text-xs text-gray-500 mt-1">First seen: {j.first_seen}</div>
                      <div className="flex gap-2 mt-1">
                        {j.saved && <span className="badge">Saved</span>}
                        {j.applied && <span className="badge">Applied</span>}
                        <span className="badge">{(j.source||'').toUpperCase()}</span>
                      </div>
                    </div>
                    <div className="flex gap-2">
                      <a className="button" href={j.url} target="_blank" rel="noreferrer"><ExternalLink className="w-4 h-4 mr-2" />Open</a>
                      {!j.applied && <button className="button" onClick={()=>appliedJob(j.id)}><CheckCheck className="w-4 h-4 mr-2" />Mark Applied</button>}
                    </div>
                  </div>
                </div>
              ))}
              {!saved.length && <div className="text-sm text-gray-500">Nothing saved yet.</div>}
            </div>
          </section>
        )}

        {tab==='searches' && (
          <section className="space-y-3">
            <div className="flex items-baseline justify-between">
              <h2 className="text-lg font-semibold">Saved Searches</h2>
              <div className="space-x-2">
                <button className="button" onClick={runAllDigests}>Run daily digest now</button>
                <button className="button" onClick={refreshSearches}>Refresh</button>
              </div>
            </div>
            <div className="grid gap-3">
              {searches.map(s => (
                <div key={s.id} className="card p-4 md:p-5">
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <div className="font-medium">{s.name}</div>
                      <div className="text-xs text-gray-500">Created: {s.created_at}</div>
                      <div className="text-xs text-gray-500 mt-1">Digest: {s.enabled_digest ? 'Enabled' : 'Disabled'}</div>
                    </div>
                    <div className="flex gap-2">
                      <button className="button" onClick={()=>toggleDigest(s.id, !s.enabled_digest)}>{s.enabled_digest? 'Disable digest':'Enable digest'}</button>
                      <button className="button" onClick={()=>deleteSearch(s.id)}><Trash2 className="w-4 h-4 mr-2" />Delete</button>
                    </div>
                  </div>
                </div>
              ))}
              {!searches.length && <div className="text-sm text-gray-500">No saved searches yet. Create one from the Discover tab.</div>}
            </div>
            <div className="text-xs text-gray-500">Tip: schedule a daily HTTP call to <code>/api/run-saved-searches</code> (GitHub Actions or any scheduler) to automate sending.</div>
          </section>
        )}
      </main>
    </div>
  )
}
