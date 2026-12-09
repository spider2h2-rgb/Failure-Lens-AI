# Phase 3 intelligence

Phase 3 adds background classifier training, an LSTM autoencoder, approved model deployment, adaptive inference, one evidence investigation graph and owner-approved actions.

## Install and run on Windows

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-ai.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver
```

Run the worker lanes in separate PowerShell terminals. Keep the Phase 2 monitoring worker running for data preprocessing, retention and heartbeat maintenance.

```powershell
.\.venv\Scripts\python.exe manage.py intelligence_worker inference
.\.venv\Scripts\python.exe manage.py intelligence_worker training
.\.venv\Scripts\python.exe manage.py intelligence_worker investigation
```

`--once` performs one eligible pass. The CPU training lane defers new work when available memory is below 768 MiB, memory use reaches 94%, or current sampled CPU load reaches 85%. CPU tree and LSTM fitting use a single compute thread per worker. Use one process per lane on a laptop.

## Prepare, evaluate and approve

1. **Personal Model Registry → Prepare saved recordings** combines three or more completed recordings from one owned device. Record different time intervals with a stable cadence and preserve independent session identifiers. For workload context, label the actual workload in the recording. A reviewed normal cohort can also produce a normal-operation version for LSTM fitting.
2. **Machine Learning Training** supports XGBoost, Random Forest and a one-split decision-tree threshold baseline. Choose the source version, timestamp, entity, session ID, cadence, measurement columns and independently recorded label. A context classifier estimates a selected workload class from past/current measurements.
3. For CPU, memory, disk, network, general degradation or failure forecasts, upload an attributed version with independently observed binary outcomes, a known timestamp unit and a defensible horizon. An outcome is positive for a window only when a later event occurs within that horizon. Assessment gaps and session ends censor uncertain windows. Use source measurements and event records in matching units and time bases.
4. **Deep Learning Training** uses reviewed normal windows to fit the LSTM autoencoder. The threshold is the 95th percentile of normal validation reconstruction error. A score above one means the reconstruction crossed that threshold. Review unusual windows together with data quality and workload context.
5. Review independent held-out metrics, the full feature schema and training settings in **Model Registry**. Approve individual versions after evaluation. An approved compatible personal version can be deployed to its recorded device. The device owner can turn off a slot or roll it back to the previous compatible version. Public research versions have an approval state and evaluation results in the admin workspace.

The split groups entire recording sessions in chronological order and rejects overlap across boundaries. Feature windows stay within one entity, session and sampling segment. Scaling is fitted on training windows. Probability calibration and classifier cutoffs come from validation data, with minimum class support for calibration. Missing required inputs cause inference to report insufficient compatible evidence. Runtime uses the same trailing-window feature code as training. The registry signs immutable artifact metadata and validates the payload hash before deserialization. XGBoost returns native TreeSHAP contributions in raw log odds. Random Forest and the threshold baseline return feature-replacement effects. The PyTorch artifact stores weights and loads them with `weights_only=True`.

Google Borg 2011 machine events are available for public research. The source describes scheduler events and machine capacity. It has no independently verified hardware-failure outcomes for this application.

## Adaptive inference and investigation

**Device Intelligence** sets the inference and periodic LSTM intervals. A calibrated, sufficiently clear healthy classifier result normally skips LSTM. Insufficient confidence, a suspicious result, baseline drift, a critical observation or a periodic check may trigger deeper analysis. The owner can review a normal baseline by workload and optionally set an independent memory floor. Critical notifications are emitted immediately by the decision worker. Prediction pages show probability, decision-boundary margin category, reconstruction evidence, model versions, latency and skipped stages separately.

An investigation starts from an eligible incident and uses the same bounded read-only tool graph. It selects tools for the affected metrics, compares roughly recent history, records observable tool activity and can report that a cause is uncertain. Remote measurements arrive through the authorized collector protocol. Process and log evidence depend on which collector options were enabled. Log tools return Windows error-event counts.

The evidence report works without an LLM. For optional summaries, set `FAILURELENS_AI_PROVIDER` to `ollama` or `openai-compatible`, set `FAILURELENS_AI_URL` and `FAILURELENS_AI_MODEL`, and supply `FAILURELENS_AI_KEY` for compatible HTTPS providers. The owner enables summaries under **AI Agent Investigation**. Requests contain bounded aggregate evidence categories. Provider timeouts leave the local report intact.

## Actions and verification

The agent can propose follow-up review. The owner can approve or reject actions and separately request an in-app notification or sampling-interval change. The record includes the device, target, evidence, impact, approval actor and execution status. Recovery verification compares fresh post-action measurements and records limited evidence as inconclusive.

Remote test operations require the collector's local `--approved-actions` manifest, a live authorized collector, an enrolled target and owner approval of that exact proposal. The manifest grants a particular same-user test-process PID, executable name and creation time, or a Windows test service with a `FailureLensTest_` name and locally reviewed service-definition digest. Collectors recheck the manifest and live target identity before execution. A local journal prevents repeating a dispatched action. Production service restart and general process termination are outside this test adapter. Keep the manifest private to the collector account and use only explicitly created test targets.

For a process manifest, create an object with a `grants` array. Each process grant has a fresh UUID `id`, `kind` set to `stop_test_process`, and the recorded `pid`, `name` and `created_at` from that exact test process. A service grant uses `kind` set to `restart_service`, the `service` name, and `definition_sha256` computed over the UTF-8 service binary-path definition. Collector approval expires if the local target identity changes.

## Verification and reporting

Run `python manage.py test` for authorization, data integrity, session splitting, prospective labels, adaptive escalation, disconnection and action tests. The isolated hardware smoke test is `python -m scripts.verify_phase3`. Its optional `--reuse` argument accepts a previously recorded Phase 3 QA workspace under `.local-qa`.

The smoke test used 84 genuine Windows CPU and RAM readings from three independent recording sessions with separate idle and low-duty computation segments. XGBoost, Random Forest, the threshold baseline and the LSTM trained on those observations. The held-out results are workload and normal-reconstruction checks. The 24-window XGBoost workload test measured 47.1% precision and 66.7% recall. P95 classifier scoring latency ranged from 1.05 to 6.06 ms across two runs on that cohort. The held-out classifiers used the same 24 windows in one independent session. The LSTM was evaluated against 26 reviewed normal windows.

| Model | Workload precision | Workload recall | Normal windows flagged |
| --- | ---: | ---: | ---: |
| XGBoost | 47.1% | 66.7% | — |
| Random Forest | 56.3% | 75.0% | — |
| Decision-stump threshold baseline | 50.0% | 100.0% | — |
| LSTM autoencoder | — | — | 76.9% |

Live inference computed both model outputs and native TreeSHAP contributions. The investigation executed ten allowlisted evidence tools when the optional Ollama endpoint was unavailable. Owner approval started a recovery observation. A separate local executor check rejected a mismatched process creation time and stopped its own dedicated test process. The Windows service adapter has test coverage at the dispatch boundary. No live service was restarted.

The experiment establishes functional execution under variable workload conditions. A representative degradation forecasting study needs independently observed outcomes, more devices or sessions, lead-time verification and a prospective comparison.

Matched replay compares thresholds, classifier scores, LSTM scores, adaptive alerts and investigation routing on the same labelled predictive evaluation inputs when compatible versions exist. Root-cause evaluation uses independently reviewed incident outcomes and separates inconclusive reports from stated causes. Model comparison keeps public research and personal device sources identifiable. Device owners can record independently verified outcomes on predictive windows. The live report compares reviewed precision and recall with the model's held-out metrics once enough outcomes are recorded. Training measurements include worker CPU time and working-set snapshots. Live predictions record elapsed inference and sample-to-decision times.
