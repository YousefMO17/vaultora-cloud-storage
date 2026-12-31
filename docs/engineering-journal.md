# Engineering journal

Problems that actually happened while building Vaultora, in order. 1 to 6 belong to milestone 01, 7 to 11 to milestone 02, 12 to 14 to milestone 03, 15 to 17 to milestone 04.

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

## 7. A clean machine could not start the worker

- **Symptom:** CI failed with `pull access denied for vaultora-api`. The same commit worked on the laptop.
- **Cause:** the worker named the API's image but had no `build` line. The laptop already had that image. A clean machine tried to download it.
- **Fix:** both services now share the `build` line.
- **Regression test:** `test_every_service_with_our_image_can_build_it`.

## 8. The worker never stopped by itself

- **Symptom:** `docker compose stop` ended the worker with exit code 137, which means it was killed. Repeated without the fix, four stops took 3.7 to 3.8 seconds each. With `--timeout 10`, a stop took 10.8 seconds, so the wait is Docker's grace period and not cleanup work.
- **Cause:** the first process in a container ignores SIGTERM unless it installs a handler. Docker waited, then killed it.
- **Fix:** the worker handles SIGTERM and closes its database connections. Stopping it now takes 0.8 seconds, with exit code 0.
- **Regression test:** `test_worker_stops_when_asked_instead_of_being_killed`.

## 9. A user's pause was logged as a server error

- **Symptom:** pressing Pause wrote `unhandled_error`, a traceback and status `500` for each part on the way.
- **Cause:** a closed connection raises an exception while the body is read, and nothing handled it. An error alarm would have rung for normal use.
- **Fix:** a closed connection is now status `499`, which Nginx made common for this case, without a traceback.
- **Regression test:** `test_half_a_part_is_never_recorded_and_frees_its_place`.

## 10. The Resume button stayed disabled after the server disappeared

- **Symptom:** while recording the demo, the API was killed. The page reported the failure, but the upload still said "sending now" and could not be resumed without a reload.
- **Cause:** the list of uploads was drawn again only when the server answered, which it could not do.
- **Fix:** the page keeps the last known list and draws it as "waiting for the server".
- **Regression test:** `test_an_upload_can_continue_after_the_server_disappears`.

## 11. A slow connection could never finish a large upload

- **Symptom:** with the browser limited to 1.35 Mbps, the first three parts were all answered with `408` after exactly 60 seconds. Every retry would have ended the same way, so the upload could not make any progress.
- **Cause:** 60 seconds was the limit for a whole part. Three parts of 8 MiB at the same time need about 3.4 Mbps to fit into that. The tests had only checked a sender that sends nothing.
- **Fix:** the clock now measures silence, and every arriving piece restarts it. A second limit, based on an average of 16 KiB per second, still stops a sender that trickles.
- **Regression tests:** `test_a_slow_sender_may_take_longer_than_the_silence_limit` and `test_a_trickle_of_bytes_cannot_hold_a_place_for_ever`.

## 12. The consistency check never finished when much was missing

- **Symptom:** the check was run on a database with 200,000 synthetic rows that had no objects. It printed nothing and was stopped after about three minutes.
- **Cause:** a file can be uploaded while the objects are being listed, and then it looks missing. To settle that, the check asked the store about every missing file, one request each. That is fine for two files and useless in the one case where the check matters most: an empty or wrong store.
- **Fix:** the rows are now read before *and* after the listing. Bytes are always written before their row, so a file known before the listing must appear in it. No question per file is needed. The same check then took 1.9 seconds.
- **Regression tests:** `test_a_file_that_arrives_during_the_check_is_not_reported` and `test_the_check_reads_the_rows_on_both_sides_of_the_listing`. The timing itself is not asserted.

## 13. A test expected an orphan that no longer appeared

- **Symptom:** `test_database_outage_then_recovery` from milestone 01 failed. It stopped the database, uploaded a file and looked for the bytes that were left without a row. There were none.
- **Cause:** a good change. The API now asks the database for the owner first, so an upload during an outage is refused before any byte is stored.
- **Remaining gap:** the database can still die in the moment between the bytes and the row.
- **Fix:** the old test now asserts that nothing is stored. A new test holds a lock on the table, waits until the bytes are stored, and kills the database at exactly that moment.
- **Regression tests:** `test_database_crash_between_bytes_and_row_leaves_a_logged_orphan` and `test_the_orphan_of_a_database_outage_is_found_and_removed`.

## 14. The index served every folder except the top level

- **Symptom:** while preparing the teaching material for this release, the plan was measured for the top level instead of a folder. With 200,000 synthetic files there, one page read 4,970 blocks and took 20.7 ms, with the index in place.
- **Cause:** the top level is stored as `NULL`. For `folder_id = '…'` PostgreSQL knows that all rows are equal in that column, so the rest of the index order is the order we want. For `folder_id IS NULL` it does not draw that conclusion, reads the whole table and sorts it.
- **Why the tests missed it:** the plan test had its own copy of the query and only asked for a folder.
- **Fix:** sort by `folder_id` first. The result is the same and the order now matches the index word for word: 9 blocks, 0.06 ms. The list of folders had the same weakness and got the same fix.
- **Regression test:** `test_a_crowded_top_level_is_read_through_the_index_too`. Both plan tests now take the query from the application.

## 15. The backup drill wanted the port of the running vault

- **Symptom:** the first drill failed while starting the API of its disposable copy. The restore itself had worked.
- **Cause:** the drill passed port `0`, which means "any free port". The script tested `if port`, and in Python `0` counts as false. So the setting was left out and Compose used the port of the original vault, which was busy.
- **Fix:** test for `None`, because "no port given" and "port zero" are different answers.
- **Regression test:** `test_a_drill_notices_a_damaged_backup_and_cleans_up`. It needs the copy to start next to the original.

## 16. A backup could be saved but not restored

- **Symptom:** saving worked. The first restore ended with `Chunks.read() missing 1 required positional argument: 'size'`.
- **Cause:** our small stream class had `read(size)`. The S3 library also calls `read()` without a size, for small objects.
- **Fix:** `size` is optional and then means "everything that is left".
- **Regression test:** `test_a_backup_restores_files_versions_and_trash_elsewhere`.
- **The lesson is older than this bug:** a backup that was never restored is a hope. That is why the drill is one command.

## 17. A long retention round would have made the worker look dead

- **Symptom:** none for a user. A measurement with 5,000 expired versions took 20.6 seconds for one round, mostly one request and one short transaction per object.
- **Cause:** the worker reports its health after each round. A round without a limit could pass the three minutes that the health check allows, at roughly 45,000 objects.
- **Fix:** a round handles at most ten batches of 500 per step. The rest waits for the next round.
- **Regression test:** `test_more_rows_than_one_batch_are_finished_in_one_round` covers the batches. The limit itself is not covered by a test.

## 18. Deleting a folder threw away an edit from the other device

- **Symptom:** a test failed. The laptop deleted a folder with a file in it. The desktop had edited that file and sent it first. After both had synced, the file was gone everywhere. The edit was in the trash, but nobody had asked for that.
- **Cause:** the laptop tried to download the newer version. The folder did not exist any more, so that failed. The round went on, saw a file that was missing here, and sent a deletion. It deleted a version that it had never seen.
- **Fix:** two parts. A download creates the missing folder. And a deletion or an upload is only sent for a file whose newest version this device holds. Everything else waits for the next round, whatever the reason for the failed download was.
- **Regression tests:** `test_a_deletion_that_arrives_after_an_edit_brings_the_file_back` and `test_a_deletion_waits_until_the_newer_version_was_seen`. The second one was added after a deliberate mistake in that rule was not noticed by any test.

## 19. A round with nothing to do took 1.3 seconds

- **Symptom:** none in the tests, which use a handful of files. A measurement with 500 files showed 1,312 ms for a round that changes nothing.
- **Cause:** for every file, the device read the whole table of agreements from SQLite. 500 files meant 500 × 500 rows. With 5,000 files it would have been about a hundred times more work, not ten.
- **Fix:** the agreements are kept in memory and written to the file when they change. The same round then took 172 ms.
- **Regression tests:** `test_a_quiet_round_does_not_ask_the_file_again_for_every_item` counts SQL statements instead of time. `test_memory_and_file_say_the_same` checks the risk that the fix brought in.

## 20. After five milestones nothing new could start

- **Symptom:** the full test run ended with errors in files that had not been touched. Alone, each of them passed. The next run failed in other files.
- **Cause:** the output of Docker said it: `all predefined address pools have been fully subnetted`. Every Compose project uses two networks, and `stop` keeps them. Nine stopped milestones and practice copies held 18 networks, and the tests needed more than was left. A user who prepares a few more copies would have met the same message at `start`.
- **Fix:** `milestone.ps1` now uses `down` where it used `stop`. That removes containers and networks, which hold no files. Volumes stay.
- **Regression test:** none. Checked by hand: the list of volumes was the same before and after, and the full run then passed.
- **Lesson:** "it passes alone" is a clue about the environment, not a reason to run it again until it is green.

## 21. A renamed file could swallow a new one with the same name

- **Symptom:** none reported. Found by reading the code of milestone 05 while adding the base. It is present in v0.5.0.
- **Cause:** a file is renamed to `b.txt` in the web page. On the laptop, somebody has just written their own `b.txt`. The device connected the renamed file with the path, so the new text was sent as its next version. Two unrelated files became one, and the older text was only in the history.
- **Fix:** if the content at the new place is different, the device drops the agreement. Its file is sent as a new one, and the server keeps both and asks.
- **Regression test:** `test_a_renamed_file_meets_a_new_one_with_that_name`.

## 22. The page could have replaced a file in the folder before

- **Symptom:** none. Found in a review before the release.
- **Cause:** the page remembered which files its list shows, by name. After opening another folder, the old list stays on the screen until the new one arrives. An upload in that moment took the id of a file with the same name from the previous folder. The server follows an id, so it would have made a new version there.
- **Fix:** the base is used only if the listed file belongs to the folder that is open. Otherwise the page says `new`, and the worst result is a question.
- **Regression test:** `test_a_name_in_the_previous_folder_does_not_count` holds the list back and uploads.
