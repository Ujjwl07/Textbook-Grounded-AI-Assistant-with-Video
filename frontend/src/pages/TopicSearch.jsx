import React, { useEffect, useRef, useState } from 'react'
import { generateVideo } from '../services/api'
import { useNavigate, useSearchParams } from 'react-router-dom'

const SUBJECTS = [
  { value: 'physics', label: 'Physics' },
  { value: 'biology', label: 'Biology' },
  { value: 'chemistry', label: 'Chemistry' },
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

function Choices({ label, name, options, selected, onChange, orientation = false }) {
  return (
    <fieldset className={`lesson-search-choice${orientation ? ' orientation' : ''}`}>
      <legend>{label}</legend>
      <div className="lesson-search-options">
        {options.map(({ value, label: text, note }) => (
          <label key={value}>
            <input type="radio" name={name} value={value} checked={selected === value} onChange={() => onChange(value)} />
            <span className="lesson-search-option">
              {orientation && <span className={`lesson-search-frame ${value}`} aria-hidden="true" />}
              <span>{text}{note && <small lang={orientation ? undefined : value}>{note}</small>}</span>
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  )
}

export default function TopicSearch() {
  // The header search can open this page with ?topic=&subject=&class= filled in.
  const [params] = useSearchParams()
  const paramSubject = params.get('subject')
  const paramClass = params.get('class')
  const topicInput = useRef(null)
  const [topic, setTopic] = useState(params.get('topic') || '')
  const [subject, setSubject] = useState(SUBJECTS.some((s) => s.value === paramSubject) ? paramSubject : 'physics')
  const [classLevel, setClassLevel] = useState(CLASS_LEVELS.some((c) => c.value === paramClass) ? paramClass : '11')
  const [lengthSec, setLengthSec] = useState(60)
  const [orientation, setOrientation] = useState('landscape')
  const [bilingual, setBilingual] = useState(false)
  const [voiceLang, setVoiceLang] = useState('en-IN')
  const [capLang, setCapLang] = useState('en-IN')
  const [settings, setSettings] = useState('Course')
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

  const subjectName = SUBJECTS.find(({ value }) => value === subject).label
  const duration = LENGTHS.find(({ value }) => value === lengthSec).label
  const format = FORMATS.find(({ value }) => value === orientation).label
  const voice = LANGUAGES.find(({ value }) => value === voiceLang).label
  const captions = LANGUAGES.find(({ value }) => value === captionLang).label

  return (
    <div className="lesson-search">
      <form onSubmit={(e) => { e.preventDefault(); onGenerate() }} aria-busy={loading}>
        <div className="studio-composer">
        <aside className={`studio-cover cover-${subject}`} aria-label="Lesson cover preview">
          <span>NCERT / Class {classLevel}</span>
          <div className="studio-print" aria-hidden="true">
            {Array.from({ length: 14 }, (_, i) => <i key={i} style={{ '--turn': i }} />)}
          </div>
          <div className="studio-caption"><small>{subjectName}</small><strong>{topic.trim() || 'Your video lesson'}</strong></div>
          <footer>{duration} <span>{format} · {voice}</span></footer>
        </aside>
        <div className="studio-editor">
        <header className="lesson-search-header"><h1>Create a <em>video lesson.</em></h1></header>
        <section className="lesson-search-topic" aria-labelledby="lesson-search-topic-label">
          <label id="lesson-search-topic-label" className="lesson-search-input-label" htmlFor="lesson-search-input">NCERT topic</label>
          <div className="lesson-search-command">
            <div className="lesson-search-field">
              <input ref={topicInput} id="lesson-search-input" className="lesson-search-input"
                value={topic} onChange={(e) => setTopic(e.target.value)}
                placeholder={`e.g. ${SUGGESTIONS[subject][0]}`} autoComplete="off" />
              {topic && (
                <button type="button" className="lesson-search-clear" aria-label="Clear topic"
                  onClick={() => { setTopic(''); setError(null); topicInput.current?.focus() }}>×</button>
              )}
            </div>

          </div>
          {error && <p className="lesson-search-error" role="alert">{error}</p>}

          <div className="lesson-search-suggestions">
            <h2>Suggested topics</h2>
            <ul>
              {SUGGESTIONS[subject].map((suggestion) => (
                <li key={suggestion}>
                  <button type="button" aria-pressed={topic === suggestion} onClick={() => setTopic(suggestion)}>
                    {suggestion}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <div className="lesson-search-tray">
          <div className="studio-switch" role="group" aria-label="Lesson settings">
            {['Course', 'Video', 'Audio and captions'].map(group => <button key={group} type="button" aria-pressed={settings === group} onClick={() => setSettings(group)}>{group}</button>)}
          </div>
          <div className="lesson-search-grid">
            <section hidden={settings !== 'Course'} className="lesson-search-settings" aria-labelledby="lesson-search-course-title">
              <h2 id="lesson-search-course-title">Course</h2>
              <Choices label="Subject" name="subject" options={SUBJECTS} selected={subject} onChange={setSubject} />
              <Choices label="Class level" name="class" options={CLASS_LEVELS} selected={classLevel} onChange={setClassLevel} />
            </section>

            <section hidden={settings !== 'Video'} className="lesson-search-settings" aria-labelledby="lesson-search-format-title">
              <h2 id="lesson-search-format-title">Video</h2>
              <Choices label="Orientation" name="orientation" options={FORMATS} selected={orientation} onChange={setOrientation} orientation />
              <Choices label="Duration" name="duration" options={LENGTHS} selected={lengthSec} onChange={setLengthSec} />
            </section>

            <section hidden={settings !== 'Audio and captions'} className="lesson-search-settings" aria-labelledby="lesson-search-audio-title">
              <h2 id="lesson-search-audio-title">Audio and captions</h2>
              <Choices label="Narration" name="voice" options={LANGUAGES} selected={voiceLang} onChange={setVoiceLang} />
              <Choices label="Speaking pace" name="pace" options={PACES} selected={pace} onChange={setPace} />
              <label className="lesson-search-bilingual">
                <input type="checkbox" checked={bilingual} onChange={toggleBilingual} />
                Use a different language for captions
              </label>
              {bilingual && (
                <Choices label="Caption language" name="captions" options={LANGUAGES} selected={capLang} onChange={setCapLang} />
              )}
            </section>
          </div>
          <div className="lesson-search-summary" aria-label="Selected lesson settings">
            <strong>{subjectName} · Class {classLevel}</strong>
            <span>{duration} · {format} · {voice}{bilingual && ` · ${captions} captions`}</span>
          </div>
        </div>
            <button type="submit" className="lesson-search-submit" disabled={!topic.trim() || loading}>
              {loading ? 'Starting lesson…' : 'Generate video'} <span aria-hidden="true">→</span>
            </button>
        </div></div>
      </form>
    </div>
  )
}
