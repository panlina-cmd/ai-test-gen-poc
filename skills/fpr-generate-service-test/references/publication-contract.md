# TestGen Result Contract

TestGen creates or updates the local canonical Test Document bytes and owns the GitHub Test PR. It returns a publication-free `WorkerResult` for `TEST_GENERATED`, `NEEDS_INPUT`, or `FAILED`; it echoes the assigned `run_key`, `request_id`, `session_id`, and `worker_request_sha256`, and `publication_claims` is empty.

The successful result binds the Test Document URI/revision/Hash, Test PR, exact head commit, manifest, `TestRunHandoff`, Case IDs, coverage metrics, owner, and next action. A blocking result includes a structured failure and deterministic resume condition.

TestGen does not write Meegle, publish the Wiki document or Task Index, send an owner notification, claim CI execution, or publish `COMPLETED`. Supervisor validates the result, publishes the existing stable Wiki pages and Meegle milestone, and plans the notification. A publication failure belongs to Supervisor, not TestGen.
