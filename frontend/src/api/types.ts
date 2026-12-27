/**
 * TypeScript mirrors of the Pydantic models in `scraper/api/schemas.py`.
 *
 * Optionality convention:
 * - Response ("Out") models: a Pydantic `Optional[X] = None` field is always
 *   present in the serialized JSON (FastAPI/Pydantic emits `null`, it does
 *   not omit the key), so it is typed here as `field: X | null` (required
 *   key, nullable value).
 * - Request ("In") models: a Pydantic field with a default is optional for
 *   the caller to supply, so it is typed here as `field?: X | null`
 *   (optional key, nullable value) when the field itself is also nullable.
 */

export interface NotificationRuleOut {
  event_type: string
  mode: string
  threshold_percent: number | null
  channel_kind: string
  channel_config: Record<string, unknown> | null
}

export interface NotificationRuleIn {
  event_type: string
  mode: string
  threshold_percent?: number | null
  channel_kind?: string
  channel_config?: Record<string, unknown> | null
  is_enabled?: boolean
}

/**
 * PATCH body for a store's or a job's settings. A field left out of the
 * request body is untouched server-side; passing
 * `schedule_interval_seconds: null` explicitly clears that override.
 */
export interface SettingsIn {
  schedule_interval_seconds?: number | null
  notification_rules?: NotificationRuleIn[] | null
}

export interface StoreOut {
  store_key: string
  display_name: string
  is_enabled: boolean
  job_count: number
  resolved_schedule_interval_seconds: number
  /** Daily check times; `null` while an interval is in effect. */
  check_times?: string[] | null
  check_timezone?: string | null
  enabled_job_count?: number
  /** Enabled searches whose last check was blocked. */
  blocked_job_count?: number
  /** Enabled searches whose last check stopped early without being blocked. */
  incomplete_job_count?: number
  /** Newest check of an enabled search, without a time zone. */
  last_checked_at?: string | null
  /** End of the latest active pause, UTC with offset. */
  paused_until?: string | null
  /** Every enabled search is paused until `paused_until`. */
  pause_covers_all?: boolean
}

export interface StoreDetailOut extends StoreOut {
  schedule_interval_seconds_override: number | null
  notification_rules: NotificationRuleOut[]
}

export interface JobOut {
  search_id: number
  provider: string
  job_id: string
  query_text: string | null
  last_status: string | null
  article_count: number
  resolved_schedule_interval_seconds: number
  /** Daily check times; `null` while an interval is in effect. */
  check_times?: string[] | null
  check_timezone?: string | null
  importance?: string | null
}

export interface JobDetailOut extends JobOut {
  schedule_interval_seconds_override: number | null
  is_first_run: boolean
  last_synced_at: string | null
  notification_rules: NotificationRuleOut[]
}

export interface ArticleSummaryOut {
  article_id: number
  identifier: string
  title: string
  price: number
  url: string
  search_status: string
  first_seen_at: string
  last_seen_at: string
  /** Prior recorded price, derived from history; `null` when there isn't one
   * (mirrors `ArticleSummaryOut.previous_price` in `scraper/api/schemas.py`). */
  previous_price: number | null
  /** Percent change from `previous_price` to `price`; `null` alongside
   * `previous_price` (mirrors `ArticleSummaryOut.percent_change`). */
  percent_change: number | null
  /** Up to 12 prices, oldest first, ending with `price` (mirrors
   * `ArticleSummaryOut.price_trend`). */
  price_trend: number[]
}

export interface ArticlesPageOut {
  items: ArticleSummaryOut[]
  next_cursor: string | null
}

export interface ArticleAppearsInOut {
  search_id: number
  provider: string
  job_id: string
  query_text: string | null
  search_status: string
  last_seen_at: string
}

export interface ArticleHistoryEntryOut {
  recorded_at: string
  title: string | null
  price: number | null
}

export interface ArticlePreviewOut {
  image_url: string | null
}

export interface ArticleDetailOut {
  article_id: number
  provider: string
  identifier: string
  title: string
  price: number
  initial_price: number
  lowest_price: number
  lowest_price_at: string | null
  highest_price: number
  highest_price_at: string | null
  url: string
  status: string
  created_at: string
  last_updated: string | null
  history: ArticleHistoryEntryOut[]
  appears_in: ArticleAppearsInOut[]
}

export interface ArticleSearchOut {
  article_id: number
  provider: string
  title: string
  price: number
  /** Active, and active in a search that is turned on. */
  is_current: boolean
  /** Newest sighting by any search, without a time zone. */
  last_seen_at: string | null
}

export interface DealOut {
  article_id: number
  provider: string
  title: string
  price: number
  /** The price before the drop, or the highest recorded one for `lowest`. */
  old_price: number
  /** Positive, one decimal. */
  percent_below: number
  /** Newest sighting by an enabled search, without a time zone. */
  last_seen_at: string
}
