/**
 * SettingsForm — edits the schedule-interval override and notification rules
 * for either a store or a job.
 *
 * Schedule override semantics (matches `scraper/api/routers/stores.py` /
 * `jobs.py`, which key off `model_fields_set`):
 * - No override set and the user leaves it alone -> `schedule_interval_seconds`
 *   is omitted from the submitted payload entirely (untouched server-side).
 * - The user turns "Override" on and sets a value -> the payload carries that
 *   value.
 * - The user clicks "Reset to default" on a field that had an override ->
 *   the payload carries `schedule_interval_seconds: null`, which explicitly
 *   clears the override server-side and falls back to the parent in the
 *   hierarchy.
 *
 * The schedule field has two visual states: "inherited" (ghost/muted, shows
 * the resolved effective value, disabled until the user clicks "Override")
 * and "overridden" (solid styling, editable, with a "Reset to default"
 * button).
 */
import { useId, useMemo, useState } from 'react'
import { useForm, useWatch, type Resolver } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import clsx from 'clsx'
import { LiveRegion } from './LiveRegion'
import { ApiError, apiErrorDetail } from '../api/client'
import { formatCheckTimes } from '../lib/formatCheckTimes'
import type { JobDetailOut, NotificationRuleIn, SettingsIn, StoreDetailOut } from '../api/types'
import {
  MIN_SCHEDULE_INTERVAL_SECONDS,
  NOTIFICATION_EVENT_TYPES,
  NOTIFICATION_MODES,
  settingsFormSchema,
  type NotificationEventType,
  type NotificationMode,
  type SettingsFormValues,
} from './settingsFormSchema'

export interface SettingsFormProps {
  scope: 'store' | 'job'
  initial: StoreDetailOut | JobDetailOut
  onSubmit: (data: SettingsIn) => void | Promise<void>
}

const MODE_LABELS: Record<NotificationMode, string> = {
  off: 'Off',
  always: 'Always',
  threshold: 'On price drop threshold',
}

const EVENT_TYPE_LABELS: Record<NotificationEventType, string> = {
  new_item: 'New item found',
  price_drop: 'Price drop',
}

function buildDefaultValues(initial: StoreDetailOut | JobDetailOut): SettingsFormValues {
  const hasOverride = initial.schedule_interval_seconds_override != null
  const notificationRules = NOTIFICATION_EVENT_TYPES.map((eventType) => {
    const existing = initial.notification_rules.find((rule) => rule.event_type === eventType)
    return {
      event_type: eventType,
      mode: (existing?.mode as NotificationMode | undefined) ?? 'off',
      threshold_percent: existing?.threshold_percent ?? undefined,
      channel_kind: existing?.channel_kind ?? 'telegram',
      channel_config: existing?.channel_config ?? null,
    }
  })

  return {
    scheduleOverrideEnabled: hasOverride,
    scheduleIntervalSeconds:
      initial.schedule_interval_seconds_override ?? initial.resolved_schedule_interval_seconds,
    notificationRules,
  }
}

export default function SettingsForm({ scope, initial, onSubmit }: SettingsFormProps) {
  const defaultValues = useMemo(() => buildDefaultValues(initial), [initial])
  const hadInitialOverride = initial.schedule_interval_seconds_override != null
  const resolvedSeconds = initial.resolved_schedule_interval_seconds

  const {
    register,
    control,
    handleSubmit,
    setValue,
    getValues,
    formState: { errors, isSubmitting },
  } = useForm<SettingsFormValues>({
    resolver: zodResolver(settingsFormSchema) as Resolver<SettingsFormValues>,
    defaultValues,
  })

  const scheduleOverrideEnabled = useWatch({ control, name: 'scheduleOverrideEnabled' })
  const notificationRules = useWatch({ control, name: 'notificationRules' })

  // The server's refusal of the last submitted interval.
  const [intervalRefusal, setIntervalRefusal] = useState<string>()

  const scheduleFieldId = useId()
  const thresholdLiveRegionId = useId()

  // Tracks the previous visibility of each rule's threshold field so we only
  // announce on a genuine appear/disappear transition, not every render.
  const [thresholdAnnouncement, setThresholdAnnouncement] = useState('')
  const [priorThresholdVisible, setPriorThresholdVisible] = useState<boolean | null>(null)

  const priceDropIndex = NOTIFICATION_EVENT_TYPES.indexOf('price_drop')
  const priceDropRule = notificationRules?.[priceDropIndex]
  const thresholdVisible = priceDropRule?.mode === 'threshold'

  if (priorThresholdVisible === null) {
    setPriorThresholdVisible(thresholdVisible ?? false)
  } else if (thresholdVisible !== priorThresholdVisible) {
    setPriorThresholdVisible(thresholdVisible ?? false)
    setThresholdAnnouncement(
      thresholdVisible ? 'Threshold percentage field shown' : 'Threshold percentage field hidden',
    )
  }

  function handleEnableOverride() {
    setValue('scheduleOverrideEnabled', true, { shouldValidate: true })
    if (!Number.isInteger(getValues('scheduleIntervalSeconds'))) {
      setValue('scheduleIntervalSeconds', Math.ceil(resolvedSeconds), { shouldValidate: true })
    }
  }

  function handleResetToDefault() {
    setIntervalRefusal(undefined)
    setValue('scheduleOverrideEnabled', false, { shouldValidate: true })
    setValue('scheduleIntervalSeconds', resolvedSeconds, { shouldValidate: true })
  }

  const submit = handleSubmit(async (values) => {
    setIntervalRefusal(undefined)
    const payload: SettingsIn = {
      notification_rules: values.notificationRules.map(
        (rule): NotificationRuleIn => ({
          event_type: rule.event_type,
          mode: rule.mode,
          threshold_percent:
            rule.event_type === 'price_drop' && rule.mode === 'threshold'
              ? rule.threshold_percent
              : null,
          channel_kind: rule.channel_kind,
          channel_config: rule.channel_config ?? null,
          is_enabled: true,
        }),
      ),
    }

    if (values.scheduleOverrideEnabled) {
      payload.schedule_interval_seconds = values.scheduleIntervalSeconds
    } else if (hadInitialOverride) {
      // The user reset an existing override back to the inherited value:
      // explicitly clear it server-side.
      payload.schedule_interval_seconds = null
    }
    // Otherwise there was never an override and the user left it alone, so
    // the key is omitted entirely and the server leaves it untouched.

    try {
      await onSubmit(payload)
    } catch (error) {
      // The caller reports the failure; only a refused interval is shown here.
      const refused = error instanceof ApiError && error.status === 400
      if (refused && typeof payload.schedule_interval_seconds === 'number') {
        setIntervalRefusal(apiErrorDetail(error))
      }
    }
  })

  return (
    <form
      onSubmit={(event) => {
        void submit(event)
      }}
      className="flex flex-col gap-6 text-fg"
      aria-label={`${scope === 'store' ? 'Store' : 'Job'} settings`}
    >
      <LiveRegion id={thresholdLiveRegionId} message={thresholdAnnouncement} />

      <fieldset className="flex flex-col gap-2 rounded-md border border-border bg-surface p-4">
        <legend className="px-1 text-sm font-medium text-fg">Schedule interval</legend>
        <label htmlFor={scheduleFieldId} className="text-sm text-muted">
          Seconds between scraper runs
          {!scheduleOverrideEnabled && (
            <span className="ml-1 text-faint" data-testid="schedule-inherited-label">
              (inherited)
            </span>
          )}
        </label>
        <div className="flex flex-wrap items-center gap-2">
          <input
            id={scheduleFieldId}
            type="number"
            inputMode="numeric"
            disabled={!scheduleOverrideEnabled}
            aria-describedby={`${scheduleFieldId}-help`}
            className={clsx(
              'min-w-0 max-w-40 flex-1 rounded border px-2 py-1 text-sm',
              scheduleOverrideEnabled
                ? 'border-border-strong bg-bg text-fg'
                : 'border-border bg-surface-2 text-faint',
            )}
            {...register('scheduleIntervalSeconds', {
              valueAsNumber: true,
              onChange: () => {
                if (!scheduleOverrideEnabled) {
                  setValue('scheduleOverrideEnabled', true)
                }
              },
            })}
          />
          {scheduleOverrideEnabled ? (
            <button
              type="button"
              onClick={handleResetToDefault}
              className="shrink-0 rounded border border-border-strong px-3 py-1.5 text-xs text-muted hover:text-fg"
            >
              Reset to default
            </button>
          ) : (
            <button
              type="button"
              onClick={handleEnableOverride}
              className="shrink-0 rounded border border-border-strong px-3 py-1.5 text-xs text-muted hover:text-fg"
            >
              Override
            </button>
          )}
        </div>
        <p id={`${scheduleFieldId}-help`} className="text-xs text-faint">
          Minimum {MIN_SCHEDULE_INTERVAL_SECONDS} seconds (the scheduler ticks every{' '}
          {MIN_SCHEDULE_INTERVAL_SECONDS}s, so a lower value has no effect).
          {!scheduleOverrideEnabled &&
            (initial.check_times
              ? ` Currently inherited: checks ${formatCheckTimes(initial.check_times, initial.check_timezone)}. An override replaces them with a fixed interval.`
              : ` Currently inherited: ${resolvedSeconds}s effective.`)}
        </p>
        {errors.scheduleIntervalSeconds && (
          <p className="text-xs text-danger" role="alert">
            {errors.scheduleIntervalSeconds.message}
          </p>
        )}
        {intervalRefusal && (
          <p className="text-xs text-danger" role="alert">
            {intervalRefusal}
          </p>
        )}
      </fieldset>

      <fieldset className="flex flex-col gap-4 rounded-md border border-border bg-surface p-4">
        <legend className="px-1 text-sm font-medium text-fg">Notification rules</legend>
        {NOTIFICATION_EVENT_TYPES.map((eventType, index) => {
          const mode = notificationRules?.[index]?.mode
          const showThreshold = eventType === 'price_drop' && mode === 'threshold'
          const modeFieldId = `${scope}-notif-mode-${eventType}`
          const thresholdFieldId = `${scope}-notif-threshold-${eventType}`

          return (
            <div key={eventType} className="flex flex-col gap-2 border-t border-border pt-3 first:border-t-0 first:pt-0">
              <input type="hidden" {...register(`notificationRules.${index}.event_type`)} />
              <input type="hidden" {...register(`notificationRules.${index}.channel_kind`)} />
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label htmlFor={modeFieldId} className="text-sm text-fg">
                  {EVENT_TYPE_LABELS[eventType]}
                </label>
                <select
                  id={modeFieldId}
                  aria-describedby={showThreshold ? thresholdLiveRegionId : undefined}
                  className="rounded border border-border-strong bg-bg px-2 py-1 text-sm text-fg"
                  {...register(`notificationRules.${index}.mode`)}
                >
                  {NOTIFICATION_MODES.map((modeOption) => (
                    <option key={modeOption} value={modeOption}>
                      {MODE_LABELS[modeOption]}
                    </option>
                  ))}
                </select>
              </div>
              {showThreshold && (
                <div className="flex flex-col gap-1">
                  <label htmlFor={thresholdFieldId} className="text-xs text-muted">
                    Threshold percent (0-100)
                  </label>
                  <input
                    id={thresholdFieldId}
                    type="number"
                    min={0}
                    max={100}
                    className="w-32 rounded border border-border-strong bg-bg px-2 py-1 text-sm text-fg"
                    {...register(`notificationRules.${index}.threshold_percent`, {
                      valueAsNumber: true,
                    })}
                  />
                  {errors.notificationRules?.[index]?.threshold_percent && (
                    <p className="text-xs text-danger" role="alert">
                      {errors.notificationRules[index]?.threshold_percent?.message}
                    </p>
                  )}
                </div>
              )}
            </div>
          )
        })}
      </fieldset>

      <button
        type="submit"
        disabled={isSubmitting}
        className="w-full rounded bg-accent px-4 py-2 text-sm font-medium text-accent-fg disabled:opacity-60 sm:w-auto sm:self-start"
      >
        {isSubmitting ? 'Saving…' : 'Save settings'}
      </button>
    </form>
  )
}
