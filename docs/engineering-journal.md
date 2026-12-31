# Engineering journal

Problems that actually happened while building milestone 01, in order.

## 1. The object store said healthy while files were unreadable

- **Symptom:** after stopping and starting SeaweedFS, `/health/ready` returned 200 but a download returned an error. The integration test failed.
- **Cause:** the store's master runs a leader election after a restart. In one traced run, reads worked 18 seconds after the restart and the first write completed after 33 seconds. The health check did not cover this.
- **Fix:** measured the alternatives and moved to RustFS. See [decision 1](decisions/0001-object-store.md).
- **Regression test:** `test_object_store_outage_then_recovery`.

## 2. The helper script ran `python s`

- **Symptom:** `vaultora.ps1 init` failed with `can't open file '...\s'`.
- **Cause:** PowerShell unpacks a single remaining argument into a plain string. Splatting a string passes its characters one by one.
- **Fix:** cast the arguments to `[string[]]`.
- **Regression test:** `test_powershell_helper_passes_a_single_argument_whole`.

## 3. A database outage looked like an empty vault

- **Symptom:** with PostgreSQL stopped, the page showed "No files yet. Upload one to start."
- **Cause:** that text was the default and was hidden only after a successful, non-empty list.
- **Fix:** "the list is empty" and "the list could not be read" are now separate messages.
- **Regression test:** `test_database_outage_does_not_look_like_an_empty_vault`.

## 4. File actions were off screen on a phone

- **Symptom:** at 390 pixels wide, Download and Verify were outside the table's visible area.
- **Fix:** narrow screens hide the hash and date columns and stack the two buttons.
- **Regression test:** `test_actions_are_reachable_on_a_phone`.

## 5. Noticing a stopped object store took 7.7 seconds

- **Symptom:** requests waited about 7.7 seconds before returning 503.
- **Cause:** a stopped container loses its DNS name. Each lookup waited several seconds, and the S3 client tries twice.
- **Fix:** the API container now uses a one-second, one-attempt DNS lookup. The same requests took about 2.0 seconds afterwards.
- **Not covered by a test:** the timing itself is not asserted, because it depends on the machine.

## 6. A full server blamed the client

- **Symptom:** twelve 10 MB uploads sent at the same moment gave one `201` and eleven `400 There was an error parsing the body`.
- **Cause:** the framework saves each upload in `/tmp` before the route runs. `/tmp` holds 64 MiB, so the seventh large file did not fit, and the framework reported that as a bad request.
- **Fix:** at most five uploads run at once. Others get `503 server_busy`, which correctly means "try again".
- **Regression test:** `test_extra_parallel_uploads_are_asked_to_wait`.
- **Still open:** a client that sends very slowly keeps its place. That matters once the service is reachable by strangers.
