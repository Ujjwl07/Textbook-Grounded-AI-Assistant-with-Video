import React, { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import useWebSocket from '../hooks/useWebSocket'
import { generateVideo, getStatus } from '../services/api'

const STEPS = [
  { key: 'retrieve', label: 'Find textbook passages', active: 'Finding textbook passages' },
  { key: 'script', label: 'Write the lesson', active: 'Writing the lesson' },
  { key: 'narrate', label: 'Record narration', active: 'Recording narration' },
  { key: 'render', label: 'Render the slides', active: 'Rendering the slides' },
  { key: 'encode', label: 'Assemble the video', active: 'Assembling the video' },
]

const isTerminal = (status) => status === 'completed' || status === 'failed'
const lengthLabel = (seconds) => (seconds < 60 ? `${seconds} sec` : `${seconds / 60} min`)
const partLabel = (part) => String(part).toLowerCase().replaceAll('_', ' ').replace(/^neet|^./, (word) => word.toUpperCase())

function formatTime(seconds) {
  const rounded = Math.max(0, Math.round(seconds))
  if (rounded < 60) return `${rounded} sec`
  return `${Math.floor(rounded / 60)} min ${rounded % 60} sec`
}

// Backend timestamps may omit the UTC marker.
function timestamp(raw) {
  if (!raw) return null
  const time = Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(raw) ? raw : `${raw}Z`)
  return Number.isFinite(time) ? time : null
}

function mergeStatus(previous, update) {
  if (isTerminal(previous?.status) && !isTerminal(update.status)) return previous
  const previousTime = timestamp(previous?.updated_at)
  const incomingTime = timestamp(update.updated_at)
  if (previousTime != null && incomingTime != null && incomingTime < previousTime) return previous
  return { ...previous, ...update }
}

export default function VideoGeneration() {
  const { jobId } = useParams()
  return <GenerationStatus key={jobId} jobId={jobId} />
}

function GenerationStatus({ jobId }) {
  const navigate = useNavigate()
  const [status, setStatus] = useState(null)
  const [now, setNow] = useState(Date.now)
  const [loadError, setLoadError] = useState(null)
  const [retryError, setRetryError] = useState(null)
  const [retrying, setRetrying] = useState(false)
  const done = useRef(false)
  const finished = status?.status === 'completed'
  const failed = status?.status === 'failed'
  done.current = finished || failed

  useEffect(() => {
    let active = true
    const load = async () => {
      try {
        const response = await getStatus(jobId)
        if (!active) return
        setStatus((previous) => mergeStatus(previous, response.data))
        setLoadError(null)
      } catch (error) {
        if (active) setLoadError(error.response?.data?.detail || 'Could not load this video job.')
      }
    }
    load()
    const poll = setInterval(() => { if (!done.current) load() }, 4000)
    return () => { active = false; clearInterval(poll) }
  }, [jobId])

  useWebSocket(`/ws/${jobId}`, (update) => {
    if (update?.status) setStatus((previous) => mergeStatus(previous, update))
  })

  useEffect(() => {
    if (finished || failed) return undefined
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [finished, failed])

  const subject = status?.resolved_subject || status?.subject
  const classLevel = status?.resolved_class_level || status?.class_level
  const course = [subject && subject.charAt(0).toUpperCase() + subject.slice(1), classLevel && `Class ${classLevel}`].filter(Boolean).join(' · ')
  const topic = status?.topic
  const progress = Math.max(0, Math.min(100, status?.progress ?? 0))
  const step = status?.step
  const stepIndex = STEPS.findIndex(({ key }) => key === step)
  const stepTimes = status?.step_times || {}
  const saving = status?.stage === 'uploading'
  const started = timestamp(status?.created_at)
  const ended = timestamp(status?.updated_at)
  const elapsed = started != null ? formatTime(((finished || failed ? ended ?? now : now) - started) / 1000) : null
  const missingTopic = status?.stage === 'topic_not_found'
  const headline = finished ? 'Your lesson is ready'
    : failed ? (missingTopic ? 'Topic not found' : 'Generation stopped')
    : loadError && !status ? 'Couldn’t load this lesson' : 'Generating your lesson'
  const current = saving ? 'Saving the video' : STEPS[stepIndex]?.active || 'Starting the job'
  const parts = status?.scene_parts || []
  const titles = status?.scene_titles || []

  async function retry() {
    setRetrying(true)
    setRetryError(null)
    try {
      const response = await generateVideo({
        topic: status.topic,
        subject: status.subject || undefined,
        class_level: status.class_level || undefined,
        duration_seconds: status.duration_seconds || 60,
        orientation: status.orientation || 'landscape',
        voice_language: status.voice_language,
        caption_language: status.caption_language,
        pace: status.pace,
      })
      if (!response.data?.job_id) throw new Error('The server did not return a job.')
      navigate(`/generate/${response.data.job_id}`)
    } catch (error) {
      setRetryError(error.response?.data?.detail || 'Could not restart generation. Try again.')
      setRetrying(false)
    }
  }

  const unavailable = loadError && !status
  return (
    <div className="vg-page">
      <nav className="vg-crumb" aria-label="Lesson navigation"><Link to="/search">Search</Link></nav>
      <header className={`vg-cover cover-${String(subject || '').toLowerCase()}`}>
        <div className="vg-cover-copy">
          {course && <p>{course}</p>}
          <h1>{topic || headline}</h1>
          {topic && <span role="status">{headline}</span>}
        </div>
        <div className="studio-print" aria-hidden="true">
          {Array.from({ length: 14 }, (_, i) => <i key={i} style={{ '--turn': i }} />)}
        </div>
      </header>

      {failed || unavailable ? (
        <section className="vg-panel vg-error" aria-label="Generation error">
          <p role="alert">{unavailable ? loadError : status.error || status.message || 'Could not generate this lesson.'}</p>
          {retryError && <p role="alert">{retryError}</p>}
          <div className="vg-actions">
            {failed && !missingTopic && (
              <button className="vg-button" type="button" onClick={retry} disabled={retrying}>{retrying ? 'Restarting…' : 'Try again'}</button>
            )}
            <Link to="/search">Choose another topic</Link>
          </div>
        </section>
      ) : (
        <div className="vg-layout">
          <section className={`vg-panel vg-status${finished ? ' is-ready' : ''}`} aria-label={finished ? 'Completed video' : undefined} aria-labelledby={finished ? undefined : 'vg-status-title'}>
            <div className="vg-status-banner">
              {finished ? (
                <div className="vg-ready">
                  <div>
                    <h2 id="vg-status-title">Generation complete</h2>
                    {elapsed && <p>Generated in {elapsed}</p>}
                  </div>
                  <Link className="vg-button" to={`/watch/${jobId}`}>Watch lesson <span aria-hidden="true">→</span></Link>
                </div>
              ) : (
                <>
                  <div className="vg-progress-head">
                    <h2 id="vg-status-title" aria-live="polite">{current}</h2>
                    <strong>{progress}<span>%</span></strong>
                  </div>
                  <progress aria-label="Video generation progress" max={100} value={progress} />
                  <div className="vg-progress-meta">
                    <span role="status">{status?.message || 'Connecting to the generation job…'}</span>
                    {elapsed && <span className="vg-clock">{elapsed} elapsed</span>}
                  </div>
                </>
              )}
            </div>
            <StageList stepTimes={stepTimes} stepIndex={stepIndex} saving={saving} finished={finished} />
          </section>

          {status && (
            <aside className="vg-panel vg-details" aria-labelledby="vg-details-title">
              <h2 id="vg-details-title">Lesson details</h2>
              <dl>
                {course && <div><dt>Course</dt><dd>{course}</dd></div>}
                {status.duration_seconds && <div><dt>Duration</dt><dd>{lengthLabel(status.duration_seconds)}</dd></div>}
                {status.orientation && <div><dt>Format</dt><dd>{status.orientation === 'portrait' ? 'Portrait · 9:16' : 'Landscape · 16:9'}</dd></div>}
                {status.source_label && <div><dt>Textbook</dt><dd>{status.source_label}</dd></div>}
              </dl>
              {parts.length > 0 && (
                <details className="vg-history" open>
                  <summary>Lesson outline</summary>
                  <ol className="vg-outline">
                    {parts.map((part, i) => <li key={i}>{titles[i] || partLabel(part)}</li>)}
                  </ol>
                </details>
              )}
            </aside>
          )}
        </div>
      )}
    </div>
  )
}

function StageList({ stepTimes, stepIndex, saving, finished }) {
  return (
    <div className="vg-stage-browser">
      <h2>Generation stages</h2>
      <ol className="vg-steps" aria-label="Generation stages">
        {STEPS.map(({ key, label }, index) => {
          const complete = finished || saving || index < stepIndex || stepTimes[key] != null
          const active = !complete && index === stepIndex
          return (
            <li key={key} className={active ? 'active' : complete ? 'complete' : undefined}
              aria-current={active ? 'step' : undefined}>
              <span className="vg-step-marker" aria-hidden="true">{complete ? '✓' : index + 1}</span>
              <span>{label}</span>
              <span className="vg-step-state">{active ? 'In progress' : complete ? (stepTimes[key] != null ? formatTime(stepTimes[key]) : 'Done') : 'Waiting'}</span>
            </li>
          )
        })}
      </ol>
    </div>
  )
}
