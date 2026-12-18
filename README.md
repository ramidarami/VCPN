<div align="center">

# 🧭 VCPN · Vibe-Coding Progress Navigator

### Tired of AI amnesia and hallucinated "fixes"?
### **Your vibe-coding GPS just arrived.**

> *You:* "Add free shipping over $50."  
> *AI:* "Done! All good!" *(quietly makes $5 orders free too and forgets every rule from 10 minutes ago)*  
> *VCPN:* 🚨 **"Recalculating... You just broke `test_small_order_fee`. Click to U-turn back to `2/2`."**

`0.1.0a11` · `Python 3.10–3.12` · `Windows 1-Click Launcher` · `CLI` · `Local Console` · `Read-only MCP` · `Apache-2.0`

[🚀 Try in 1 Minute](#-quickstart-no-gpu-no-api-key) · [🧭 How the GPS Works](#-how-the-gps-works) · [🔁 Swap Models Without Recap](#-different-models-one-destination) · [📊 Honest Numbers (0/12 Included)](#-honest-numbers--no-hype) · [🇰🇷 한국어](#-한국어-바이브코딩-네비게이션)

</div>

---

## 🧭 How the GPS Works

VCPN is a **local GPS + dashcam** sitting beside your Python project between Git commits. It won't drive the car for you — it just stops your AI from silently driving off a cliff.

![VCPN Vibe-Coding GPS: 1. Drop Pin, 2. AI Detour, 3. Recalculating, 4. 1-Click U-Turn](docs/diagram-loop.svg)

| 🚨 Busted (`2/2 → 1/2`) | 🟢 U-Turn Complete (`2/2`) |
|---|---|
| ![Regression caught in English console](docs/regression.png) | ![Restored and rechecked in English console](docs/verified.png) |
| AI broke the small-order fee rule. VCPN caught it on save. | One click restored the passing file and re-verified both checks. |

*Real English console captures from an offline run of the Shipping example (local paths hidden, zero AI needed).*

---

## 🎯 Why Vibe-Coders Use It

| 🛑 Stop Silent Regressions (`Protect`) | 🧭 Cure AI Amnesia (`Navigate`) | 🔁 Swap Drivers Mid-Trip (`Continue`) |
|---|---|---|
| Every full test pass drops a **GPS pin**. If an AI edit breaks an old check, VCPN flags it and rolls back clean. | Pin project goals & rules outside the chat (`vcpn remember`) so AI stops "forgetting" what not to touch. | Context full? Switching from Qwen to Gemma, or Cursor to Codex? Hand over the `.vcpn/` capsule — **no 2-page recap**. |

### "Wait — don't I already have Git and agent checkpoints?"

| | Manual Git | Single-Agent Checkpoints | **VCPN (GPS + Dashcam)** |
|---|---|---|---|
| **When it saves** | When you remember to commit | Whenever that one agent feels like it | **Every time all tests pass** |
| **Catches broken old rules?** | Only if you remember to run tests | Depends on the tool | **Optional auto-check on save** |
| **Undo a bad AI detour** | Find commit & checkout | Trapped inside one editor | **Inspect lost pass → 1-click U-turn → recheck** |
| **Memory across tools** | Commit logs & scattered notes | Gone when you switch tools | **Local `.vcpn/` capsule across models & editors** |

*Keep Git for history and backups. Use VCPN for the chaotic edits **between** commits — especially when two or more AI tools touch the same folder.*

---

## 🚀 Quickstart (No GPU, No API Key)

![Classic AI amnesia example in shop.py](docs/diagram-shipping-diff.svg)

### 🪟 Windows (Double-Click & Drive)
1. Download **`VCPN-0.1.0a11-Windows.zip`** from **GitHub Releases → Assets** *(needs Python 3.10+ with Tk & pip)*.
2. Extract to a new personal folder → double-click **`Start VCPN.cmd`** → pick **Try a new example**.
3. Open **Shipping**, approve the example checks, turn on **Auto-check**, and run once (**`2/2`**).
4. Break it on purpose: in `shop.py`, change `else 5` → `else 0` and save → watch **`2/2 → 1/2`**.
5. Click **Restore passing files** → **Recheck** → back to **`2/2`**.

> ⚠️ Only allow local checks on projects and future edits you trust — tests execute with your account permissions.

### 💻 CLI / macOS & Linux

```sh
# Offline wheel (from GitHub Releases)
python -m pip install --no-index --no-deps vcpn-0.1.0a11-py3-none-any.whl
vcpn demo
```

```sh
# macOS / Linux from source (suggested path; release testing was on Windows)
python3 -m venv .venv && . .venv/bin/activate
python -m pip install .
vcpn demo
```

<details>
<summary><b>💡 "I'm vibe-coding — I don't even have tests yet!"</b> (Click for a 1-copy starter prompt)</summary>

Tell your AI to write 1–2 tiny guardrails before it starts improvising:

> Write one or two Python `unittest` tests for a rule I want to keep. Ask me for the rule and an example if either is missing. Leave the application and existing tests unchanged. Show me the proposed test file and explain what would make each test fail. Wait for my review before running anything.

</details>

---

## 🔁 Different Models. One Destination.

![Multi-model and multi-session handoff via local .vcpn capsule](docs/diagram-handoff.svg)

- **Local LLM Proxy (Ollama / Basalt / OpenAI-compatible):** Inserts your project note right before the latest user message, keeping the earlier prompt prefix intact *(actual KV-cache reuse depends on the engine)*.
- **Ask AI in Console:** Ask a connected local model directly with optional goal sharing (starts off; replies never edit your files).
- **Read-only MCP:** Share verified progress with Codex, Claude Code, OpenCode, or Cursor project configs. [Connection & MCP guide](docs/CONSOLE.md)

<details>
<summary><b>🧰 Full CLI & Capsule Commands</b> (<code>vcpn setup</code>, <code>start</code>, <code>next</code>, <code>remember</code>, <code>review</code>, <code>board</code>)</summary>

```sh
vcpn setup --background     # Open local console & watcher
vcpn console                # Reopen console
vcpn stop                   # Stop background service
vcpn start "Fix discount and shipping"
```

| Goal | Command |
|---|---|
| See next task, constraints & checks | `vcpn next` |
| Pin a rule across sessions | `vcpn remember pricing "Apply discounts before shipping"` |
| Edit a function in a separate draft | `vcpn next --draft ../edit.py` |
| Review diff & block out-of-scope edits | `vcpn review ../edit.py` |
| Open EN/KO project board | `vcpn board` |
| Connect read-only MCP over stdio | [MCP setup](docs/MCP.md) |

Keep `.vcpn/` private and add it to `.gitignore`.

</details>

---

## 📊 Honest Numbers — No Hype

Does VCPN magically turn a small model into a 10x architect? **No.** In an older build (`0.1.0a6.dev19`), both vanilla and VCPN scored **`0/12`** on a 3D game, and guardrails can spend extra tokens. We publish the wins **and** the wipeouts so you know exactly what you're installing.

**`0.1.0a11` (Windows freeze):** `577/577` tests passed on Python `3.10.11`, `3.11.17` & `3.12.10` (source & wheel) · `394/394` saved request replays matched · `1` live local request verified (`Basalt-Ada`, `RTX 4070`, `Qwen4-35B-A3B Q4`, `72` in / `1,266` out tokens).

<details>
<summary><b>✅ Expand 0.1.0a11 Verification Details</b></summary>

| Check | Observation |
|---|---|
| Python `3.10.11`, `3.11.17`, `3.12.10` | `577/577` passed on each version (source & installed wheel). |
| Saved requests | `394/394` replay records matched reference (consistency check, no new generations). |
| Windows launcher | Offline install, isolated example copies, managed uninstall & reinstall passed. |
| English console screenshots | `2/2 → 1/2` → byte-for-byte restore → `2/2` recheck (no model invoked). |
| Live local request (original a11 trial) | `Basalt-Ada` + `Qwen4-35B-A3B Q4` (`RTX 4070`): reply preserved the small-order fee rule from the saved goal (`72` in / `1,266` out tokens). Only the Basalt route received a real model call. |
| Browser flow | `4/4` automated checks (simulated service) at `500px` & `1,114px`; narrower layouts unverified. |

</details>

<details>
<summary><b>📉 Historical Benchmarks — Wins & Wipeouts</b> (prior builds, NOT <code>0.1.0a11</code>)</summary>

See [benchmarks/README.md](benchmarks/README.md) for full controls, timing, and sample limits.

| Build & scope | Observation | Limitation |
|---|---|---|
| `0.1.0a4` · Mini Shop · 8K | Qwen2.5-Coder 7B → Gemma 4 26B in a new process; **`0` manual recap chars**; `4/4` independent checks. | One two-step project. |
| `0.1.0a3.dev1` · TicketDesk · Q4 · 8K | Steps `9 → 15/15`; independent checks `35 → 59/60`. | One project & seed; total tokens increased. |
| `0.1.0a6.dev19` · Math100 · Q3 · 32K | Score `30.8% → 51.2%` (`+20.4` pp); mean paired time per solved problem `-34.1%`. | 3 runs of same 100 problems; total work time & tokens increased. |
| `0.1.0a6.dev19` · Cargo Relay 3D · 32K | **0/12 game completions** across both arms; Q4 checks `106 → 104/120` (`−1.67`). | Only one run reached a playable loop. |
| `0.1.0a6.dev22` · movement repairs | Accepted in `4/5` vs `1/5` (`dev19`); `+12` checks, `0` lost. | 5 selected failures; neither completed delivery. |
| `0.1.0a6.dev25` · Yeoul Island · Q4 · 32K | Both `19/21` dev checks; tokens `16,921 → 20,987` with VCPN. | 2 earlier regressions remained in both arms. |

</details>

<details>
<summary><b>🔒 Safety, Scope & Clean Uninstall</b></summary>

- **Execution trust:** Local checks run with your account permissions (including future edits if auto-check is enabled). Keep backups and use [isolation](docs/ISOLATION.md) for untrusted code.
- **Scope:** Watcher checks saved files; behavior without tests can still break. Restore can overwrite later edits within snapshot scope. VCPN does not guarantee automatic project design, universal editor integration, or recovery of quantization accuracy loss.
- **Dependencies:** Base wheel has `0` required third-party runtime packages. For Codex on Python 3.10, install the optional TOML reader (Python `3.11+` recommended).
- **Clean removal:** Use **Uninstall VCPN** in the launcher or `vcpn uninstall` to disconnect managed a11 links before removing the package (`pip uninstall` skips cleanup). Projects, snapshots, and the launcher's Python environment remain on disk. Restore manually entered app addresses yourself.

[Install & Use](docs/USER_GUIDE_EN.md) · [Hyper-V & Basalt](docs/ISOLATION.md) · [Operating Boundaries](docs/SECURITY.md) · [Changelog](CHANGELOG.md)

</details>

---

## 🇰🇷 한국어 · 바이브코딩 네비게이션

**바이브코딩하다 AI 치매와 환각에 시달렸다면, 여기로 오세요.**  
AI가 "다 고쳤습니다!" 해놓고 멀쩡하던 기존 기능을 조용히 부수거나, 새 세션 열자마자 어제 규칙을 싹 잊어버릴 때 — VCPN은 커밋 사이를 지켜보는 **로컬 GPS + 블랙박스**입니다.

- **경로 이탈 감지 & 원클릭 유턴:** 통과하던 테스트가 깨지면(`2/2 → 1/2`) 저장 순간 잡아내고 클릭 한 번으로 정상 파일(`2/2`)로 되돌립니다.
- **운전자 교체(모델·세션 인계):** 컨텍스트가 꽉 차서 새 세션이나 다른 모델로 갈아타도 `.vcpn/` 캡슐이 목표·규칙·통과 기록을 이어줍니다.
- **Windows 1분 체험:** **Releases → Assets**에서 `VCPN-0.1.0a11-Windows.zip`을 받아 새 폴더에 풀고 **`Start VCPN.cmd` → 새 예제로 체험하기**를 눌러보세요.

[한국어 콘솔 안내](docs/CONSOLE_KO.md) · [설치와 사용법](docs/USER_GUIDE_KO.md) · [캡슐 진행 화면](docs/board-ko.png) · [Apache-2.0](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
