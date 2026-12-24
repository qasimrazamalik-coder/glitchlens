# Requirements and their tests

| Requirement | Tested by |
|---|---|
| All six mistake types are found | `test_detect.py`: `test_each_type_is_found_alone`, `test_every_type_in_one_video` |
| A clean video gives no mistakes; fast movement and real cuts are not mistakes | `test_detect.py`: `test_clean_video_has_no_mistakes`, `test_fast_movement_is_not_a_cut`, `test_a_real_cut_is_a_cut_and_not_a_mistake` |
| Repairs work and are close to the true frames | `test_repair.py`: `test_fix_and_verify_every_type`, `test_repaired_frames_are_close_to_the_true_ones` |
| Verify catches bad repairs, lost length and lost sound | `test_repair.py`: `test_verify_*` |
| Guesswork is refused | `test_repair.py`: `test_long_freeze_and_gap_are_refused` |
| The original and other files are never overwritten by accident | `test_repair.py`: `test_original_and_existing_files_are_protected`, `test_bad_output_names` |
| A full disk or a cancelled run leaves nothing behind | `test_repair.py`: `test_full_disk`, `test_disk_fills_up_while_writing`, `test_cancelled_run_leaves_nothing_behind` |
| A repair copies the other track unchanged | `test_repair.py`: `test_sound_only_repair_...`, `test_picture_only_repair_...` |
| Variable frame rate, rotated phone video, no sound, very short and long videos | `test_files.py` |
| Damaged files, files that are not video, spaces and non-English names | `test_files.py` |
| No network access through a path or playlist | `test_files.py`: `test_addresses_are_refused`, `test_playlist_cannot_reach_the_network` |
| Text from a video cannot add lines to an answer | `test_files.py`: `test_file_name_cannot_add_lines_to_the_answer` |
| A normal scan answer stays under 600 tokens | `test_front.py`: `test_scan_answer_stays_small_with_many_problems` |
| Look stays inside its token budget and is useful as text | `test_front.py`: `test_look_*` |
| The command line and the MCP server work end to end | `test_front.py`: `test_cli_*`, `test_mcp_over_stdio` |
| The MCP server starts quickly | `test_front.py`: `test_no_heavy_import_before_the_first_tool_call` |
| Speed and memory limits | `test_limits.py`: at least 2 times real time and under 700 MB for a small clip |
| Works on Windows, Linux and macOS | the CI matrix, Python 3.11 and 3.13 |
| No secrets, personal data or media in files or history | `tools/check_public.py` and gitleaks in CI |
| No known vulnerable dependencies, only permissive licences | pip-audit and `tools/check_licences.py` in CI |
| The plugin is valid | `claude plugin validate --strict` in CI |
