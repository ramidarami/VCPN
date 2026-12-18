# Advanced · Disposable Hyper-V checks and Basalt

The [offline walkthrough](../README.md#quickstart) requires none of this setup. These steps are for Windows operators who want to check model-generated Python. The alpha's offline test suite does not certify your guest or model server.

## Prepare a verifier

Use a Windows host with Hyper-V enabled. Review both [broker](../benchmarks/hyperv/Invoke-HyperVTrialBroker.ps1) and [probe](../benchmarks/hyperv/Invoke-HyperVTrustedProbe.ps1) scripts before granting privileges. Keep project, media, proof and session directories separate. Only allow the intended local operator to write to the staging directory. The elevated broker boots media supplied by that operator.

Use an activated virtual environment at the checkout root. Install the optional media builder with `python -m pip install ".[hyperv]"`. Obtain these files independently from their distributors. Keep the exact names in a separate media directory. Verify the distributor's integrity records as well as the pins in [hyperv.py](../vcpn/hyperv.py).

| File | Required SHA-256 |
|---|---|
| `alpine-virt-3.25.0-x86_64.iso` | `185c413aa9120a3a44caa6a63f8591fd4780f20a551fd3f9a7c96851f3c83360` |
| `cpython-3.12.16+20261201-x86_64-unknown-linux-musl-install_only_stripped.tar.gz` | `ad900e9a764790468b375d17864924907ff7d35cfeea9d43369f41cacfeddb2d` |

In PowerShell, place the verified Alpine digest as the first field of `alpine.sha256` in that media folder. Set the environment variables to fresh paths for the proof ISO and the project and session directories. Use the same absolute paths in both terminals.

```powershell
python -I -m vcpn._hyperv_media "$env:MEDIA\alpine-virt-3.25.0-x86_64.iso" "$env:MEDIA\alpine.sha256" "$env:PROOF"
```

Copy the printed SHA-256 into `$env:PROOF_SHA256` in a separate elevated PowerShell at the checkout root. Start a fresh broker there.

```powershell
New-Item -ItemType Directory -Path $env:SESSION
.\benchmarks\hyperv\Invoke-HyperVTrialBroker.ps1 -SessionPath $env:SESSION -TrustedIso $env:PROOF -TrustedSha256 $env:PROOF_SHA256 -MaxTrials 12
```

Wait for `VERIFIED_PROOF` in `broker.log`. The verifier checks the active broker and the guest report for network isolation, restricted execution, read-only input, and process, memory, disk and time bounds. The broker session has a limited lifetime and number of trials. Stop if evidence is missing or inconsistent. Use a fresh session after expiry.

## Request an edit from a local model

In the **non-elevated** terminal, [initialize a reviewed project](USER_GUIDE_EN.md). Load the model yourself. Verify the server is local, operator-controlled and does not relay prompts elsewhere. Do not put secrets in the project. Basalt must expose a compatible loopback origin, health and metrics data, matching model name, context and completion format. Use the bare origin without an API path. Obtain the lowercase SHA-256 from the verified weights. VCPN records the supplied digest and checks server metadata. It cannot prove which file the server mapped.

```powershell
python -I -m vcpn --project $env:PROJECT run --provider basalt --endpoint $env:BASALT_ORIGIN --model $env:MODEL --weights-sha256 $env:WEIGHTS_SHA256 --sandbox hyperv --hyperv-session $env:SESSION --hyperv-media $env:MEDIA --verified-local-service
python -I -m vcpn --project $env:PROJECT hud
```

Only use the service attestation after the checks above. The active server determines context when no value is supplied. The CLI rejects mismatched explicit context. The example uses the default guarded policy. Experimental navigation diagnostics require an explicit `--repair-policy navigate`. The historical diagnostics measurements used specific policies and do not predict the default's performance.

Each invocation normally targets one ready function. The final step includes test discovery. A candidate can consume more than one verification trial. Inspect the result before proceeding. For an interrupted guest promotion, preserve the working copy and use a verified session with the same media.

```powershell
python -I -m vcpn --project $env:PROJECT recover --sandbox hyperv --hyperv-session $env:SESSION --hyperv-media $env:MEDIA
```

Keep reports and session artifacts private. The scripts, pinned media identifiers and CLI wiring are provided for review. This release check used offline tests and historical observations only.
