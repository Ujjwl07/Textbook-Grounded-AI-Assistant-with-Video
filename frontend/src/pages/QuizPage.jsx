import React, { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { generateQuiz, getNextQuestion, getPyqChapters, submitQuiz } from '../services/api'
import MathText from '../components/MathText'

const DIFFICULTY = {
  EASY: { label: 'Easy', dot: '#16a34a', text: '#15803d' },
  MEDIUM: { label: 'Medium', dot: '#f59e0b', text: '#b45309' },
  HARD: { label: 'Hard', dot: '#dc2626', text: '#b91c1c' },
}

const COUNTS = [[3, 'Quick'], [5, 'Standard'], [8, 'Deep'], [10, 'Full']]
const SUBJECT_CHOICES = [['', 'Any'], ['physics', 'Physics'], ['chemistry', 'Chemistry'], ['biology', 'Biology']]
const MODES = [['mixed', 'Mixed', 'Textbook + some PYQs'], ['pyq', 'PYQs only', 'Real NEET questions']]
const SUGGESTED = ['Laws of Motion', 'Photosynthesis', 'Chemical Kinetics', 'Human Eye', 'The Mole Concept', 'Genetics']

// Sample questions that cycle in the preview panel.
const SAMPLE = [
  { q: "A body continues in its state of rest or uniform motion unless acted on by an external force. This is Newton's —", o: ['Third Law of Motion', 'First Law of Motion', 'Law of Gravitation', 'Second Law of Motion'], a: 1, d: 'MEDIUM', s: 'PHYSICS' },
  { q: 'The green pigment in plants that captures light energy for photosynthesis is —', o: ['Haemoglobin', 'Chlorophyll', 'Carotene', 'Melanin'], a: 1, d: 'EASY', s: 'BIOLOGY' },
  { q: 'The rate constant of a first-order reaction has the units —', o: ['mol L⁻¹ s⁻¹', 's⁻¹', 'L mol⁻¹ s⁻¹', 'mol s⁻¹'], a: 1, d: 'HARD', s: 'CHEMISTRY' },
]

function DiffTag({ level, subject }) {
  const d = DIFFICULTY[level] || DIFFICULTY.MEDIUM
  return (
    <span className="qz-difftag" style={{ '--dc': d.dot, '--dt': d.text }}>
      <i />{d.label.toUpperCase()}{subject ? ` · ${subject.toUpperCase()}` : ''}
    </span>
  )
}

// Which previous-year questions this quiz holds, or that its chapter has none yet.
function PyqLine({ labels, topic }) {
  const list = labels || []
  if (!list.length) {
    return <p className="qz-pyqline none">No previous-year questions stored for {topic} yet · all questions are from the textbook</p>
  }
  const years = [...new Set(list)].join(', ')
  return <p className="qz-pyqline">Includes {list.length} previous-year question{list.length > 1 ? 's' : ''}: <b>{years}</b></p>
}

function PracticeCard({ subject }) {
  const [index, setIndex] = useState(() => Math.max(0, SAMPLE.findIndex(item => item.s.toLowerCase() === subject)))
  const [answer, setAnswer] = useState(null)
  const item = SAMPLE[index]
  return (
    <aside className="practice-card" aria-label="Sample question">
      <header><span>Practice card</span><span>{item.s}</span></header>
      <h2>{item.q}</h2>
      <div className="practice-answers">
        {item.o.map((option, i) => (
          <button key={option} type="button" disabled={answer !== null}
            data-correct={answer !== null && i === item.a}
            onClick={() => setAnswer(i)}><span>{'ABCD'[i]}</span>{option}</button>
        ))}
      </div>
      <footer>
        <span role="status">{answer === null ? 'Try a sample answer' : answer === item.a ? 'Correct answer' : `Answer: ${item.o[item.a]}`}</span>
        {!subject && <button type="button" onClick={() => { setIndex((index + 1) % SAMPLE.length); setAnswer(null) }}>Next card →</button>}
      </footer>
    </aside>
  )
}

function errorText(err, fallback) {
  const detail = err.response?.data?.detail
  return typeof detail === 'string' ? detail : fallback
}

/**
 * Quiz on a topic, with or without a video.
 *   /quiz          -> pick any topic
 *   /quiz/:jobId   -> quiz on the lesson that video was made from
 * Questions are chosen one at a time by the server according to the student's
 * ability, so the quiz adapts as they answer.
 */
export default function QuizPage() {
  const { jobId } = useParams()

  const [phase, setPhase] = useState(jobId ? 'loading' : 'setup')
  const [topic, setTopic] = useState('')
  const [count, setCount] = useState(5)
  const [subject, setSubject] = useState('')
  const [mode, setMode] = useState('mixed')
  const [pyqChapters, setPyqChapters] = useState(null)
  const [pyqError, setPyqError] = useState(null)
  const [quiz, setQuiz] = useState(null)
  const [step, setStep] = useState(null)
  const [selected, setSelected] = useState(null)
  const [feedback, setFeedback] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [score, setScore] = useState(0)
  const startedFor = useRef(null)

  async function start(payload) {
    setPhase('loading')
    setError(null)
    setScore(0)
    setSelected(null)
    setFeedback(null)
    try {
      const res = await generateQuiz(payload)
      setQuiz(res.data)
      await loadNext(res.data.quiz_id)
    } catch (err) {
      setError(errorText(err, 'Could not build a quiz. Please try again.'))
      setPhase(jobId ? 'error' : 'setup')
    }
  }

  async function loadNext(quizId) {
    const res = await getNextQuestion(quizId)
    setStep(res.data)
    setSelected(null)
    setFeedback(null)
    setPhase(res.data.done ? 'result' : 'question')
  }

  // A quiz opened from a video starts by itself. The ref stops React's
  // development double-render from generating two quizzes.
  useEffect(() => {
    if (jobId && startedFor.current !== jobId) {
      startedFor.current = jobId
      start({ job_id: jobId, num_questions: count })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId])

  // The chapters that have PYQs are loaded the first time PYQs only is chosen.
  useEffect(() => {
    if (mode !== 'pyq' || pyqChapters) return
    getPyqChapters()
      .then((res) => setPyqChapters(res.data))
      .catch((err) => setPyqError(errorText(err, 'Could not load the chapters with previous-year questions.')))
  }, [mode, pyqChapters])

  const chapterChoices = (pyqChapters || []).filter((c) => !subject || c.subject.toLowerCase() === subject)

  function pickChapter(c) {
    setTopic(c.chapter_name)
    setSubject(c.subject.toLowerCase())
  }

  function handleStart(e) {
    e.preventDefault()
    if (topic.trim().length < 2) return
    const chosen = (pyqChapters || []).find((c) => c.chapter_name === topic.trim())
    start({
      topic: topic.trim(), num_questions: count, mode,
      ...(subject ? { subject } : {}),
      ...(mode === 'pyq' && chosen ? { class_level: chosen.class_level } : {}),
    })
  }

  async function handleConfirm() {
    if (!selected || busy) return
    setBusy(true)
    setError(null)
    try {
      const res = await submitQuiz({ question_id: step.question.question_id, selected_option: selected })
      setFeedback(res.data)
      if (res.data.correct) setScore((s) => s + 1)
    } catch (err) {
      setError(errorText(err, 'Could not record your answer.'))
    } finally {
      setBusy(false)
    }
  }

  async function handleNext() {
    setBusy(true)
    try {
      await loadNext(quiz.quiz_id)
    } catch (err) {
      setError(errorText(err, 'Could not load the next question.'))
    } finally {
      setBusy(false)
    }
  }

  function again() {
    start(jobId
      ? { job_id: jobId, num_questions: count }
      : { topic: quiz.topic, num_questions: count, mode: quiz.mode || 'mixed', ...(quiz.subject ? { subject: quiz.subject } : {}), ...(quiz.class_level ? { class_level: quiz.class_level } : {}) })
  }

  // ---- setup -------------------------------------------------------------
  if (phase === 'setup') {
    return (
      <div className="gl-page qz-page">

        <div className="gl-wrap">
          <div className="practice-layout">
            <form className="gl-panel qz-panel" onSubmit={handleStart}>
              <h1>Quiz <em>workbook.</em></h1>
              <span className="gl-label" id="qz-mode-label">Questions</span>
              <div className="qz-counts qz-modes" role="radiogroup" aria-labelledby="qz-mode-label">
                {MODES.map(([v, label, hint]) => (
                  <button key={v} type="button" role="radio" aria-checked={mode === v} className={`qz-cnt${mode === v ? ' on' : ''}`} onClick={() => setMode(v)}>
                    <span>{label}</span><small>{hint}</small>
                  </button>
                ))}
              </div>

              <label className="gl-label gl-mt" htmlFor="qz-topic">{mode === 'pyq' ? 'Chapter' : 'Topic'}</label>
              <div className="gl-topicwrap">
                <svg className="gl-ti" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="m21 21-4.3-4.3" /></svg>
                <input
                  id="qz-topic" className="gl-topic qz-topic" value={topic} autoComplete="off"
                  onChange={(e) => setTopic(e.target.value)}
                  placeholder={mode === 'pyq' ? 'Pick a chapter below' : 'e.g. Photosynthesis, Laws of Motion, Chemical Kinetics'}
                />
              </div>
              {mode === 'pyq' ? (
                <div className="gl-chips qz-pyqchips" aria-label="Chapters with previous-year questions">
                  {pyqError && <span className="qz-pyqline none">{pyqError}</span>}
                  {!pyqError && !pyqChapters && <span className="qz-pyqline none">Loading chapters…</span>}
                  {chapterChoices.map((c) => (
                    <button key={`${c.class_level}-${c.subject}-${c.chapter_name}`} type="button"
                      className={`gl-chip qz-chip${topic === c.chapter_name ? ' on' : ''}`} onClick={() => pickChapter(c)}
                      title={`Class ${c.class_level} ${c.subject} · ${c.count} PYQs${c.min_year ? `, ${c.min_year}–${c.max_year}` : ''}`}>
                      {c.chapter_name} <small>· {c.count}</small>
                    </button>
                  ))}
                  {pyqChapters && !chapterChoices.length && <span className="qz-pyqline none">No previous-year questions stored for this subject yet.</span>}
                </div>
              ) : (
                <div className="gl-chips" aria-label="Suggested topics">
                  {SUGGESTED.map((t) => (
                    <button key={t} type="button" className={`gl-chip qz-chip${topic === t ? ' on' : ''}`} onClick={() => setTopic(t)}>{t}</button>
                  ))}
                </div>
              )}

              <span className="gl-label gl-mt" id="qz-count-label">Number of questions</span>
              <div className="qz-counts" role="radiogroup" aria-labelledby="qz-count-label">
                {COUNTS.map(([n, label]) => (
                  <button key={n} type="button" role="radio" aria-checked={count === n} className={`qz-cnt${count === n ? ' on' : ''}`} onClick={() => setCount(n)}>
                    <span>{n}</span><small>{label}</small>
                  </button>
                ))}
              </div>

              <span className="gl-label gl-mt" id="qz-subj-label">Subject <em className="qz-opt-note">optional</em></span>
              <div className="qz-diffs" role="radiogroup" aria-labelledby="qz-subj-label">
                {SUBJECT_CHOICES.map(([v, label]) => (
                  <button key={label} type="button" role="radio" aria-checked={subject === v} className={`qz-diff${subject === v ? ' on' : ''}`} onClick={() => setSubject(v)}>
                    {label}
                  </button>
                ))}
              </div>

              {error && <div className="search-error" role="alert">{error}</div>}

              <button type="submit" className="gl-gen" disabled={topic.trim().length < 2}>
                <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M5 3l14 9-14 9V3z" fill="#fff" /></svg>
                <span>Start {count}-Question {mode === 'pyq' ? 'PYQ ' : ''}Quiz</span>
              </button>
              <p className="gl-hint">{mode === 'pyq'
                ? 'Real NEET previous-year questions from the chapter, each marked with its exam year.'
                : 'Questions start at your current level and get harder or easier as you answer.'}</p>
            </form>

            <PracticeCard key={subject} subject={subject} />
          </div>
        </div>
      </div>
    )
  }

  // ---- loading / error ---------------------------------------------------
  if (phase === 'loading') {
    return (
      <div className="gl-page qz-page">

        <div className="qz-center">
          <div className="gl-panel qz-panel qz-state" role="status">
            <div className="qz-spinner" aria-hidden="true" />
            <h2>{mode === 'pyq' ? 'Picking previous-year questions…' : 'Building your quiz…'}</h2>
            <p>Picking questions from your textbook. This usually takes under half a minute; when many students are starting quizzes at once, you may wait in a short queue.</p>
          </div>
        </div>
      </div>
    )
  }

  if (phase === 'error') {
    return (
      <div className="gl-page qz-page">

        <div className="qz-center">
          <div className="gl-panel qz-panel qz-state">

            <h2>No quiz this time</h2>
            <p>{error}</p>
            <button type="button" onClick={again} className="gl-gen"><span>Try again</span></button>
            <Link to="/quiz" className="qz-secondary" onClick={() => { setError(null); setPhase('setup'); startedFor.current = null }}>Quiz on another topic</Link>
          </div>
        </div>
      </div>
    )
  }

  // ---- result ------------------------------------------------------------
  if (phase === 'result') {
    const summary = step.summary
    const pct = summary.total ? Math.round((summary.correct / summary.total) * 100) : 0
    const good = pct >= 60
    return (
      <div className="gl-page qz-page">

        <div className="qz-center qz-center-wide">
          <div className="gl-panel qz-panel qz-state qz-result">
            {/* Left: the score. Right: what it means and what to do next. Two
                columns keep the whole result on one screen, no scrolling. */}
            <div className="qz-res-left">

              <h2>Quiz complete!</h2>
              <p className="qz-result-topic">{quiz.topic}</p>
              <div className="qz-score">
                <svg viewBox="0 0 120 120" aria-hidden="true">
                  <circle cx="60" cy="60" r="52" fill="none" stroke="var(--db-track, #eceef3)" strokeWidth="9" />
                  <circle
                    cx="60" cy="60" r="52" fill="none" stroke={good ? '#16a34a' : 'var(--gl-red)'} strokeWidth="9" strokeLinecap="round"
                    strokeDasharray={`${(pct / 100) * 326.7} 326.7`} transform="rotate(-90 60 60)" className="qz-score-ring"
                  />
                </svg>
                <span>{summary.correct}/{summary.total}</span>
              </div>
              <p className="qz-score-label">{pct}% · {pct >= 80 ? 'Excellent!' : good ? 'Good job!' : 'Keep practising!'}</p>
            </div>

            <div className="qz-res-right">
              <div className="qz-rows">
                <div className="qz-row">
                  <span>Your ability score</span>
                  {/* The adaptive engine scores ability from -3 to 3; shown out of 10 as on the Dashboard. */}
                  <b className="qz-badge ok">{(Math.max(0, Math.min(10, ((summary.ability + 3) / 6) * 10))).toFixed(1)}/10</b>
                </div>
                {summary.mastery != null && (
                  <div className="qz-row"><span>Mastery of this topic</span><b className="qz-badge ok">{Math.round(summary.mastery * 100)}%</b></div>
                )}
                {summary.next_topic && (
                  <div className="qz-row"><span>Revise next: {summary.next_topic}</span><Link to={`/search?topic=${encodeURIComponent(summary.next_topic)}`} className="qz-badge warn">Make a video</Link></div>
                )}
              </div>

              <button type="button" onClick={again} className="gl-gen"><span>New questions on this topic</span></button>
              <Link to="/quiz" className="qz-secondary" onClick={() => { setError(null); setPhase('setup'); startedFor.current = null }}>Quiz on another topic</Link>
            </div>
          </div>
        </div>
      </div>
    )
  }

  // ---- question ----------------------------------------------------------
  const q = step.question
  const confirmed = Boolean(feedback)
  const isLast = step.answered + 1 >= step.total
  const progress = ((step.answered + (confirmed ? 1 : 0)) / step.total) * 100

  return (
    <div className="gl-page qz-page">

      <div className="qz-center">
        <div className="gl-panel qz-panel qz-live-card">
          <div className="qz-top">
            <div className="qz-prog">
              <div className="qz-pl"><span>Question {step.answered + 1} of {step.total}</span><span>Score {score}</span></div>
              <div className="qz-bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(progress)}><i style={{ width: `${progress}%` }} /></div>
            </div>
          </div>

          <PyqLine labels={quiz.pyq_labels} topic={quiz.topic} />

          <div className="qz-meta">
            <DiffTag level={q.difficulty} subject={quiz.subject} />
            {q.source === 'pyq' && (
              <span className="qz-pyqtag" title="A real question from a past exam paper">{q.pyq_label || 'NEET'} · PYQ</span>
            )}
            <span className="qz-topicname">{quiz.topic}</span>
          </div>

          <h2 className="qz-question qz-question-lg"><MathText text={q.question} /></h2>

          <div className="qz-opts" role="radiogroup" aria-label="Answer options">
            {Object.entries(q.options).map(([key, val]) => {
              let cls = 'qz-opt qz-choice'
              if (confirmed) {
                if (key === feedback.correct_option) cls += ' correct'
                else if (key === selected) cls += ' wrong'
              } else if (key === selected) cls += ' selected'
              return (
                <button key={key} type="button" role="radio" aria-checked={selected === key} className={cls} onClick={() => !confirmed && setSelected(key)} disabled={confirmed}>
                  <span className="qz-k">{key}</span><span className="qz-tx"><MathText text={val} /></span>
                  <span className="qz-mark">{confirmed && key === feedback.correct_option ? '✓' : confirmed && key === selected ? '✗' : ''}</span>
                </button>
              )
            })}
          </div>

          {confirmed && (
            <div className={`qz-foot qz-explain ${feedback.correct ? 'ok' : 'bad'}`} aria-live="polite">

              <span><b>{feedback.correct ? 'Correct.' : 'Not quite.'}</b> <MathText text={feedback.explanation} /></span>
            </div>
          )}

          {error && <div className="search-error" role="alert">{error}</div>}

          {!confirmed ? (
            <button type="button" className="gl-gen" onClick={handleConfirm} disabled={selected === null || busy}>
              <span>{busy ? 'Checking…' : 'Confirm answer'}</span>
            </button>
          ) : (
            <button type="button" className="gl-gen" onClick={handleNext} disabled={busy}>
              <span>{isLast ? 'See results' : 'Next question →'}</span>
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
