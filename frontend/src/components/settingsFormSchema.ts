/**
 * Form-level zod schema and types for SettingsForm.
 *
 * This mirrors the backend contract in `scraper/api/schemas.py`:
 * - `NOTIFICATION_EVENT_TYPES = ("new_item", "price_drop")`
 * - `VALID_MODES = ("off", "always", "threshold")` (shared/config/notifications.py)
 * - The scheduler ticks every 15s (`_SCHEDULER_TICK_SECONDS`), so an override
 *   below that is pointless and is rejected here too.
 */
import { z } from 'zod'

export const NOTIFICATION_EVENT_TYPES = ['new_item', 'price_drop'] as const
export type NotificationEventType = (typeof NOTIFICATION_EVENT_TYPES)[number]

export const NOTIFICATION_MODES = ['off', 'always', 'threshold'] as const
export type NotificationMode = (typeof NOTIFICATION_MODES)[number]

export const MIN_SCHEDULE_INTERVAL_SECONDS = 15

const notificationRuleFormSchema = z
  .object({
    event_type: z.enum(NOTIFICATION_EVENT_TYPES),
    mode: z.enum(NOTIFICATION_MODES),
    threshold_percent: z.number().min(0).max(100).optional(),
    channel_kind: z.string(),
    channel_config: z.record(z.string(), z.unknown()).nullable().optional(),
  })
  .superRefine((rule, ctx) => {
    if (rule.event_type === 'price_drop' && rule.mode === 'threshold') {
      if (rule.threshold_percent === undefined || Number.isNaN(rule.threshold_percent)) {
        ctx.addIssue({
          code: 'custom',
          path: ['threshold_percent'],
          message: 'Enter a threshold percentage between 0 and 100.',
        })
      }
    }
  })

export const settingsFormSchema = z
  .object({
    scheduleOverrideEnabled: z.boolean(),
    scheduleIntervalSeconds: z.number(),
    notificationRules: z.array(notificationRuleFormSchema).length(NOTIFICATION_EVENT_TYPES.length),
  })
  .superRefine((value, ctx) => {
    if (!value.scheduleOverrideEnabled) return
    if (!Number.isInteger(value.scheduleIntervalSeconds)) {
      ctx.addIssue({
        code: 'custom',
        path: ['scheduleIntervalSeconds'],
        message: 'Enter a whole number of seconds.',
      })
      return
    }
    if (value.scheduleIntervalSeconds < MIN_SCHEDULE_INTERVAL_SECONDS) {
      ctx.addIssue({
        code: 'custom',
        path: ['scheduleIntervalSeconds'],
        message: `Must be at least ${MIN_SCHEDULE_INTERVAL_SECONDS} seconds (the scheduler's tick size).`,
      })
    }
  })

export type SettingsFormValues = z.infer<typeof settingsFormSchema>
