import { useId, useState } from 'react'
import type { Cadence, Rhythm } from '../../lib/api'
import { CADENCE_LABELS, WEEKDAYS } from '../../lib/regularTasks'
import { FIELD, FIELD_LABEL } from '../agents/styles'

interface Props {
  rhythm: Rhythm
  disabled?: boolean
  onChange: (rhythm: Rhythm) => void
}

const CADENCES = Object.entries(CADENCE_LABELS) as [Cadence, string][]

/** When something is done again (spec 063, FR-2): the rhythm, its day if it has one, the hour. */
export function ScheduleFields({ rhythm, disabled = false, onChange }: Props) {
  const ids = useId()
  const { cadence, weekday, month_day, at_minute } = rhythm
  /** What is being typed: empty until the hour is whole, and the last whole one stands. */
  const [hour, setHour] = useState(timeOf(at_minute))
  const change = (wanted: Cadence) =>
    onChange({
      cadence: wanted,
      weekday: wanted === 'weekly' ? (weekday ?? 0) : null,
      month_day: wanted === 'monthly' ? (month_day ?? 1) : null,
      at_minute,
    })
  return (
    <div role="group" aria-label="Horaire" className="flex flex-wrap gap-3">
      <div className="min-w-44 flex-1">
        <label htmlFor={`${ids}-cadence`} className={FIELD_LABEL}>
          Rythme
        </label>
        <select
          id={`${ids}-cadence`}
          value={cadence}
          disabled={disabled}
          onChange={(event) => change(event.target.value as Cadence)}
          className={FIELD}
        >
          {CADENCES.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </div>
      {(cadence === 'weekly' || cadence === 'monthly') && (
        <div className="min-w-32 flex-1">
          <label htmlFor={`${ids}-day`} className={FIELD_LABEL}>
            Jour
          </label>
          <select
            id={`${ids}-day`}
            value={(cadence === 'weekly' ? weekday : month_day) ?? undefined}
            disabled={disabled}
            onChange={(event) => {
              const day = Number(event.target.value)
              onChange({ ...rhythm, ...(cadence === 'weekly' ? { weekday: day } : { month_day: day }) })
            }}
            className={FIELD}
          >
            {cadence === 'weekly'
              ? WEEKDAYS.map((name, day) => (
                  <option key={name} value={day}>
                    {name}
                  </option>
                ))
              : Array.from({ length: 31 }, (_, before) => before + 1).map((day) => (
                  <option key={day} value={day}>
                    {/* A shorter month has its last day instead. */}
                    {day > 28 ? `${day} ou dernier jour` : day}
                  </option>
                ))}
          </select>
        </div>
      )}
      <div className="min-w-28">
        <label htmlFor={`${ids}-hour`} className={FIELD_LABEL}>
          Heure
        </label>
        <input
          id={`${ids}-hour`}
          type="time"
          required
          value={hour}
          disabled={disabled}
          onChange={(event) => {
            setHour(event.target.value)
            if (event.target.value === '') return
            const [hours, minutes] = event.target.value.split(':').map(Number)
            onChange({ ...rhythm, at_minute: hours * 60 + minutes })
          }}
          onBlur={() => setHour(timeOf(at_minute))}
          className={FIELD}
        />
      </div>
    </div>
  )
}

function timeOf(minute: number): string {
  const two = (part: number) => String(part).padStart(2, '0')
  return `${two(Math.floor(minute / 60))}:${two(minute % 60)}`
}
