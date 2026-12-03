# Evidence supplied with the extension handoff

`current/` contains the reviewed source-file hash inventory, actual selected-test output, and compact remote surface report inputs. `color/` and `bb/` contain the finite audit probe scripts, result JSON, and pinned source manifests. These are research/review evidence, not product implementation modules or final benchmark results.

The bundle does not duplicate the upstream Git repositories or the completed runtime source. To rerun a probe, materialize the exact source files identified by its manifest from the listed repository/commit and verify their Git blob identities. The BB script expects its manifest paths below `evidence/bb/`; the color script needs the pinned `clorco/gen` source on its research PYTHONPATH and native Chromobius 1.1.1 installed. This temporary source-path arrangement is for auditing only; the new production provider must use a proper private package boundary.

Historical probe commands retain their original absolute paths so the evidence describes what actually ran. Replace command paths for a new checkout, and record a new execution log. Do not overwrite the original result JSON with an unlabelled new run.

The BB legacy probe intentionally records defects present at the old/current audited source, including incorrect time coordinates. It is an E00 comparison tool, not a test that should continue requiring the defect after E03 fixes it. Convert relevant invariants into proper product tests with corrected expected times.

Neither the 512-shot color probe nor the BB decoder-free probe meets the required 10,000-shot smoke gate. The stock Chromobius probe also does not test the proposed fork's exact prior-cost output.
