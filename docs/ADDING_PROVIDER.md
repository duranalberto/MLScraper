# Adding a Provider

Follow the existing factory-map, motor, and page-strategy pattern. Keep
provider-specific parsing inside the new provider package, and split parser helpers there when a provider
needs multiple parsing modes or pagination helpers.

## Steps

1. Create a provider package under `provider/<provider_name>/`.
2. Add a motor class that subclasses `shared.scraping.motor.Motor`.
3. Set `PROVIDER_KEY` on the motor.
4. Implement `PageScrapeStrategy.parse_page` (`shared/scraping/page_strategy.py`)
   in the provider's `parser.py` and set it as the motor's `PAGE_STRATEGY`.
5. Add a factory function to `scraper/jobs/factories.py` and key it by the
   provider's short key in `DEFAULT_FACTORIES`. Factory signatures must
   include `job_id`, `url`, and `query`, and name every other option: keys only
   taken by `**_` are reported as unknown when jobs load.
6. Add any enum coercion needed by YAML jobs to `_PROVIDER_FIELD_COERCERS` in
   `scraper/jobs/loader.py`.
7. Register the store key where stores are listed:
   - `STORE_DISPLAY_NAMES` in `shared/stores.py` (API store list).
   - `PROVIDER_STORAGE_PREFIX_TO_KEY` in `utils/db/schema.py` (storage-path
     prefix to key).
   - `_PROVIDER_NAMES` in `utils/telegram.py` (message labels).
   - `register_url_previewer` in `scraper/runtime/url_preview.py`
     (`preview-url` command).
   - `KNOWN_STORES` in `frontend/src/components/stores.ts` (web UI navigation).
8. Add default or provider-specific policy in `config/motors.yaml`, and
   check times or an interval in `config/scheduling.yaml` if the default does not
   fit.
9. Add a safe example job to `config/jobs.yaml.example`.
10. Add parser and configuration tests in `tests/`.
11. Add a provider guide under `docs/`, link it from `docs/README.md` and
    `README.md`, and update `docs/CONFIGURATION.md` with the new job fields.

Provider packages should use purpose-specific helper modules such as
`parser.py`, `urls.py`, `options.py`, or `selectors.py`. Do not add shared
scraper logic or generic provider root modules under `provider/`.

## Page Strategy Contract

`Motor` fetches each page and calls the strategy:

```python
def parse_page(self, content: str, url: str, *, job_id: str = "") -> PageScrapeResult: ...
```

It should return:

```python
PageScrapeResult(
    items=[{"identifier": "...", "title": "...", "price": 123.45, "url": "..."}],
    next_url=next_url,
)
```

`next_url` should be `None` when there is no next page. Set `blocked_reason` when
the page is an anti-bot or login gate, and `incomplete_reason` when the expected
results are missing, so items are not wrongly marked as gone. A `blocked_reason`
also starts a persisted, escalating cooldown for the store or job when
`BLOCKED_BACKOFF_SECONDS` is above zero (see
[CONFIGURATION.md](CONFIGURATION.md#configmotorsyaml)).

Required item fields:

- `identifier`
- `title`
- `price`

Optional item fields:

- `url`

## Storage Paths

`storage_path` is a stable, unique identifier for a search — it is the
`searches.storage_path` unique key in the database, not a filesystem path.
Factories build it as a descriptive, provider-grouped string:

```text
provider_name/job-id.json
provider_name/job-id__qualifier.json
```

Do not let job input produce absolute paths or parent-directory traversal.

## Shared Job Contract

All providers must support this minimum `config/jobs.yaml` interface:

- `job_id` (required): stable provider-local identity.
- `url` (optional): explicit URL bypass.
- `query` (optional): human-readable search text for generated provider routes.

Behavior requirements:

- Non-blank `url` is the only bypass of generated provider option logic.
- When `url` is set, providers must use it unchanged for routing.
- Provider-specific generated options remain provider-owned and optional when
  `url` is absent.

## Tests

At minimum, add tests for:

- Factory construction.
- Job loader coercion or validation if new job fields need it.
- Parser behavior using a small HTML or JSON fixture string.
- Pagination URL behavior.
- Empty or gated pages when the provider has known block modes.

Run:

```bash
docker compose exec -T workspace python -m unittest discover -v
```
