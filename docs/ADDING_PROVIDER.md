# Adding a Provider

Follow the existing factory-map and motor pattern. Keep provider-specific parsing
inside the new provider package, and split parser helpers there when a provider
needs multiple parsing modes or pagination helpers.

## Steps

1. Create a provider package under `provider/<provider_name>/`.
2. Add a motor class that subclasses `shared.scraping.motor.Motor`.
3. Set `PROVIDER_KEY` on the motor.
4. Implement `scrape_page(self, body)` and return `(items, next_url)`.
5. Add a factory function to `scraper/jobs/factories.py` and key it by the
   provider's short key in `DEFAULT_FACTORIES`. Factory signatures must
   include `job_id`, `url`, and `query`.
6. Add any enum coercion needed by YAML jobs to `_PROVIDER_FIELD_COERCERS` in
   `scraper/jobs/loader.py`.
7. Add default or provider-specific policy in `config/motors.yaml`.
8. Add a safe example job to `config/jobs.yaml.example`.
9. Add parser and configuration tests in `tests/`.
10. Update `README.md` and `docs/CONFIGURATION.md` if the public setup changes.

Provider packages should use purpose-specific helper modules such as
`parser.py`, `urls.py`, `options.py`, or `selectors.py`. Do not add shared
scraper logic or generic provider root modules under `provider/`.

## Motor Contract

`scrape_page` receives:

```python
{"content": html, "url": current_url}
```

It should return:

```python
([{"identifier": "...", "title": "...", "price": 123.45, "url": "..."}], next_url)
```

`next_url` should be `None` when there is no next page.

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
python -m unittest discover -v
```
