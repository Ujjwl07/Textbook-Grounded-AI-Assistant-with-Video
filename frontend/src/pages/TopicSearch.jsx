import React, { useEffect, useState } from 'react'
import { generateVideo } from '../services/api'
import { useNavigate, useSearchParams } from 'react-router-dom'
import AuthIcons from '../components/AuthIcons'

const SUBJECTS = [
  { value: 'physics', label: 'Physics', c: '#2563eb', c2: '#60a5fa' },
  { value: 'biology', label: 'Biology', c: '#10b981', c2: '#5eead4' },
  { value: 'chemistry', label: 'Chemistry', c: '#8b5cf6', c2: '#c4b5fd' },
]
const CLASS_LEVELS = [{ value: '11', label: 'Class 11' }, { value: '12', label: 'Class 12' }]
const LENGTHS = [
  { value: 30, label: '30 sec' }, { value: 60, label: '1 min' },
  { value: 120, label: '2 min' }, { value: 300, label: '5 min' },
]
const FORMATS = [
  { value: 'landscape', label: 'Landscape', note: '16:9' },
  { value: 'portrait', label: 'Portrait', note: '9:16' },
]

const SUGGESTIONS = {
  physics: ["Newton's Laws of Motion", 'Work, Energy & Power', 'Electrostatics', 'Thermodynamics'],
  biology: ['Cell: The Unit of Life', 'Human Digestive System', 'Photosynthesis', 'Genetics & Evolution'],
  chemistry: ['Chemical Bonding', 'The p-Block Elements', 'Mole Concept', 'Chemical Kinetics'],
}

const LANGUAGES = [
  { value: 'en-IN', label: 'English' },
  { value: 'hi-IN', label: 'Hindi', note: 'हिन्दी' },
  { value: 'pa-IN', label: 'Punjabi', note: 'ਪੰਜਾਬੀ' },
]
const PACES = [
  { value: 0.8, label: 'Slow' }, { value: 1, label: 'Normal' }, { value: 1.25, label: 'Fast' },
]

function SubjectIcon({ subject, on }) {
  if (subject === 'physics') {
    const ink = on ? '#fff' : '#2563eb'
    return <svg viewBox="0 0 48 48" fill="none" aria-hidden="true">
      {[0, 60, 120].map((angle) => <ellipse key={angle} cx="24" cy="24" rx="17" ry="7" stroke={ink} strokeWidth="2.2" transform={`rotate(${angle} 24 24)`} />)}
      <circle cx="24" cy="24" r="5" fill={ink} />
    </svg>
  }
  if (subject === 'biology') {
    return <svg viewBox="0 0 48 48" fill="none" aria-hidden="true">
      <path d="M16 10c0 9 16 10 16 19s-16 10-16 19" stroke={on ? '#fff' : '#10b981'} strokeWidth="2.8" strokeLinecap="round" />
      <path d="M32 10c0 9-16 10-16 19s16 10 16 19" stroke={on ? '#d1fae5' : '#2563eb'} strokeWidth="2.8" strokeLinecap="round" />
      <path d="M18 15h12M19 23h10M19 31h10M18 38h12" stroke={on ? 'rgba(255,255,255,.7)' : '#5aa6d6'} strokeWidth="2" strokeLinecap="round" />
    </svg>
  }
  return <svg viewBox="0 0 48 48" fill="none" aria-hidden="true">
    <path d="M20 9h8v10l7 15a4 4 0 0 1-3.7 5.6H16.7A4 4 0 0 1 13 34l7-15V9z" fill="url(#au-gGlass)" stroke={on ? '#fff' : '#8b5cf6'} strokeWidth="2" />
    <path d="M15.5 28h17l2.5 5.4A4 4 0 0 1 31.3 39H16.7A4 4 0 0 1 13 33.4z" fill="url(#au-gLiq)" />
    <rect x="18" y="7" width="12" height="3" rx="1.5" fill={on ? '#fff' : '#8b5cf6'} />
  </svg>
}

function FloatingScience() {
  return <div aria-hidden="true">
    <div className="gl-sci p1"><SubjectIcon subject="physics" /></div>
    {['flask', 'dna', 'cell', 'play', 'book'].map((icon, i) => (
      <div key={icon} className={`gl-sci p${i + 2}`}><svg><use href={`#au-ic-${icon}`} /></svg></div>
    ))}
    <span className="gl-spark s1">✦</span>
    <span className="gl-spark s2">✦</span>
    <span className="gl-spark s3">✦</span>
  </div>
}

function Choices({ label, id, options, selected, onChange, className, optionClass, children }) {
  return <>
    <span className="gl-label" id={id}>{label}</span>
    <div className={className} role="radiogroup" aria-labelledby={id}>
      {options.map((option) => (
        <button key={option.value} type="button" role="radio" aria-checked={selected === option.value}
          className={`${optionClass}${selected === option.value ? ' on' : ''}`}
          style={option.c ? { '--sc': option.c, '--sc2': option.c2 } : undefined}
          onClick={() => onChange(option.value)}>
          {children ? children(option, selected === option.value) : option.label}
        </button>
      ))}
    </div>
  </>
}

export default function TopicSearch() {
  // The header search can open this page with ?topic=&subject=&class= filled in.
  const [params] = useSearchParams()
  const paramSubject = params.get('subject')
  const paramClass = params.get('class')
  const [topic, setTopic] = useState(params.get('topic') || '')
  const [subject, setSubject] = useState(SUBJECTS.some((s) => s.value === paramSubject) ? paramSubject : 'physics')
  const [classLevel, setClassLevel] = useState(CLASS_LEVELS.some((c) => c.value === paramClass) ? paramClass : '11')
  const [lengthSec, setLengthSec] = useState(60)
  const [orientation, setOrientation] = useState('landscape')
  const [bilingual, setBilingual] = useState(false)
  const [voiceLang, setVoiceLang] = useState('en-IN')
  const [capLang, setCapLang] = useState('en-IN')
  const [pace, setPace] = useState(1)
  // Captions follow the voice unless bilingual mode picks a second language.
  const captionLang = bilingual ? capLang : voiceLang
  const toggleBilingual = () => {
    const on = !bilingual
    setBilingual(on)
    // Bilingual means two languages: start with Hindi voice, English captions.
    if (on && voiceLang === 'en-IN' && capLang === 'en-IN') setVoiceLang('hi-IN')
  }

  // Pick up new values when the header search is used while already on this page.
  useEffect(() => {
    if (params.get('topic')) setTopic(params.get('topic'))
    if (SUBJECTS.some((s) => s.value === paramSubject)) setSubject(paramSubject)
    if (CLASS_LEVELS.some((c) => c.value === paramClass)) setClassLevel(paramClass)
  }, [params, paramSubject, paramClass])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const nav = useNavigate()

  async function onGenerate() {
    if (!topic.trim() || loading) return
    setLoading(true)
    setError(null)
    try {
      const res = await generateVideo({
        topic: topic.trim(), subject, class_level: classLevel,
        duration_seconds: lengthSec, orientation,
        voice_language: voiceLang, caption_language: captionLang, pace,
      })
      if (!res.data?.job_id) throw new Error('The server did not return a job.')
      nav(`/generate/${res.data.job_id}`)
    } catch (err) {
      const detail = err.response?.data?.detail
      setError(
        typeof detail === 'string' ? detail
          : !err.response ? 'Couldn’t reach the TextbookAI server. Make sure the backend is running, then try again.'
          : `Failed to start generation (error ${err.response.status}).`,
      )
      setLoading(false)
    }
  }

  const activeSub = SUBJECTS.find((s) => s.value === subject)
  const languageName = (code) => LANGUAGES.find((language) => language.value === code)
  const languageChoice = ({ value, label, note }) => <><span lang={value}>{note || label}</span><small>{label}</small></>
  const formatIcon = (value) => value === 'landscape'
    ? <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><rect x="2" y="6" width="20" height="12" rx="2" /><path d="m10 9 5 3-5 3V9z" fill="currentColor" stroke="none" /></svg>
    : <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><rect x="7" y="2" width="10" height="20" rx="2.5" /><path d="m10 9 5 3-5 3V9z" fill="currentColor" stroke="none" /></svg>

  return (
    <div className="gl-page" style={{ '--accent': activeSub.c, '--accent-2': activeSub.c2 }}>
      <AuthIcons />
      <div className="gl-glow a" aria-hidden="true" />
      <div className="gl-glow b" aria-hidden="true" />
      <FloatingScience />
      <div className="gl-wrap">
        <h1 className="gl-h1">
          Generate a{' '}
          <span className="gl-u">
            <span className="gl-g">Video Lesson</span>
            <svg viewBox="0 0 300 16" preserveAspectRatio="none" aria-hidden="true"><path pathLength="1" d="M3 11C70 3 230 3 297 9" /></svg>
          </span>
        </h1>
        <p className="gl-lede">
          Enter any NCERT topic and we’ll build a personalised microlearning video, with every fact drawn straight from your textbook.
        </p>
        <form className="gl-panel gl-search-form" onSubmit={(e) => { e.preventDefault(); onGenerate() }}>
          <Choices label="Subject" id="gl-subject-label" options={SUBJECTS} selected={subject} onChange={setSubject} className="gl-subjects" optionClass="gl-subj">
            {(option, on) => <><span className="gl-check" aria-hidden="true">✓</span><SubjectIcon subject={option.value} on={on} /><span className="gl-subj-name">{option.label}</span></>}
          </Choices>
          <div className="gl-mt">
            <Choices label="Class level" id="gl-class-label" options={CLASS_LEVELS} selected={classLevel} onChange={setClassLevel} className="gl-classes" optionClass="gl-cls" />
          </div>
          <label className="gl-label gl-mt" htmlFor="gl-topic">Topic</label>
          <div className="gl-topicwrap">
            <svg className="gl-ti" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="m21 21-4.3-4.3" /></svg>
            <input id="gl-topic" className="gl-topic" value={topic} onChange={(e) => setTopic(e.target.value)}
              placeholder={`e.g. ${SUGGESTIONS[subject][0]}`} autoComplete="off" />
          </div>
          <div className="gl-chips" aria-label="Suggested topics">
            {SUGGESTIONS[subject].map((t) => (
              <button key={t} type="button" className={`gl-chip${topic === t ? ' on' : ''}`} onClick={() => setTopic(t)}>{t}</button>
            ))}
          </div>
          <div className="gl-mt">
            <Choices label="Video length" id="gl-len-label" options={LENGTHS} selected={lengthSec} onChange={setLengthSec} className="gl-lengths" optionClass="gl-len">
              {({ label }) => { const [amount, unit] = label.split(' '); return <><span>{amount}</span><small>{unit}</small></> }}
            </Choices>
          </div>
          <div className="gl-langcard">
            <span className="gl-label">Language</span>
            <div className={`gl-bilin${bilingual ? ' on' : ''}`}>
              <div className="gl-bt"><span className="gl-bi" aria-hidden="true">अ&thinsp;A</span><div><b>Bilingual mode</b><small>Hear one language, read captions in another</small></div></div>
              <button type="button" role="switch" aria-checked={bilingual} aria-label="Bilingual mode"
                className={`gl-sw${bilingual ? ' on' : ''}`} onClick={toggleBilingual}><i /></button>
            </div>
            <div className="gl-lrow">
              <Choices label={bilingual ? 'Voice language' : 'Narration language'} id="gl-voice-label" options={LANGUAGES}
                selected={voiceLang} onChange={setVoiceLang} className="gl-langs" optionClass="gl-lang">{languageChoice}</Choices>
            </div>
            {bilingual && <div className="gl-lrow">
              <Choices label="Caption language" id="gl-cap-label" options={LANGUAGES}
                selected={capLang} onChange={setCapLang} className="gl-langs cap" optionClass="gl-lang">{languageChoice}</Choices>
            </div>}
            <div className="gl-lopt">
              <span>Speaking pace<small>{voiceLang === 'en-IN' ? 'Narrator voice speed' : 'Bulbul v3 voice speed'}</small></span>
              <div className="gl-seg" role="radiogroup" aria-label="Speaking pace">
                {PACES.map((p) => <button key={p.value} type="button" role="radio" aria-checked={pace === p.value}
                  className={pace === p.value ? 'on' : ''} onClick={() => setPace(p.value)}>{p.label}</button>)}
              </div>
            </div>
          </div>
          <div className="gl-mt">
            <Choices label="Orientation" id="gl-fmt-label" options={FORMATS} selected={orientation} onChange={setOrientation} className="gl-formats" optionClass="gl-fmt">
              {({ value, note }) => <><span className="gl-fi">{formatIcon(value)}</span><span className="gl-ft">{value === 'portrait' ? 'Reel' : 'Video'}<small>{note} · {value === 'portrait' ? 'Shorts' : 'YouTube'}</small></span></>}
            </Choices>
          </div>
          {error && <div className="search-error" role="alert"><span>⚠️</span> {error}</div>}
          <button type="submit" className="gl-gen" disabled={!topic.trim() || loading}>
            <svg viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2" aria-hidden="true"><path d="m22 8-6 4 6 4V8z" /><rect x="2" y="6" width="14" height="12" rx="2" /></svg>
            <span>{loading
              ? `Building your ${activeSub.label} ${orientation === 'portrait' ? 'reel' : 'lesson'}…`
              : `Generate ${orientation === 'portrait' ? 'Reel' : 'Video'} for ${activeSub.label}${bilingual
                ? ` · ${languageName(voiceLang).note || languageName(voiceLang).label} + ${languageName(captionLang).note || languageName(captionLang).label}`
                : voiceLang !== 'en-IN' ? ` · ${languageName(voiceLang).note}` : ''}`}</span>
          </button>
          {!topic.trim() && <p className="gl-hint">Type a topic or pick one above to start.</p>}
        </form>
      </div>
    </div>
  )
}
