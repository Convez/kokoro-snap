# Kokoro inference snap

Local text-to-speech with [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M), on the CPU,
through an OpenAI-compatible HTTP API and a CLI. Built on the inference-snaps conventions
(engines, models, runtimes, components, `modelctl`).

- Snap name and command: `kokoro`
- API: `http://127.0.0.1:18372/v1` (18373 is reserved). Not in the Canonical network-ports table on purpose.
- Engine: `cpu` (ONNX Runtime + kokoro-onnx). amd64 tested; arm64 untested.
- Grade: `devel`. Select the engine by hand if needed: `kokoro use-engine cpu`.

## Install (local build)

```
sudo snap install ./kokoro_*.snap ./kokoro+*.comp --dangerous
sudo snap connect kokoro:hardware-observe   # needed for engine selection
sudo snap restart kokoro.server
kokoro status
```

## Use

CLI:

```
kokoro speak "Hello from Kokoro." -o out.wav
kokoro speak "Good evening." --voice bf_emma --speed 1.1 -o out.wav
kokoro speak "Good evening." -v bf_emma -s 1.1 -o out.wav   # short flags
kokoro speak "First sentence. Second one. A third." --stream | ffplay -nodisp -autoexit -loglevel error -i -
```

HTTP:

```
curl -X POST http://127.0.0.1:18372/v1/audio/speech \
  -H 'Content-Type: application/json' \
  -d '{"input":"Hello from Kokoro.","voice":"af_heart"}' -o out.wav
```

`kokoro speak` needs exactly one of `-o FILE` (write a WAV file) or `--stream` (WAV to stdout, one chunk per sentence, for piping into a player; it refuses to write to a terminal).

List languages: `kokoro languages` (`--all` includes unsupported ones, `--json` for raw output), or `GET /v1/languages`.
List voices: `kokoro voices` (add `-l french` / `--language french`, `-a` / `--all` to include unsupported ja/zh, or `--json`), or `GET /v1/voices`.

Request fields: `input` (required), `voice` (default `af_heart`), `speed` (0.5 to 2.0), `response_format`
(`wav` or `pcm`, 24 kHz, 16-bit mono), `stream` (`true` for chunked audio, one chunk per sentence, so the first audio arrives after the first sentence is synthesized).
`GET /v1/models` lists the model.

Play a stream as it arrives (raw PCM, no header, so any player copes):

```
curl -sN -X POST http://127.0.0.1:18372/v1/audio/speech -H 'Content-Type: application/json' \
  -d '{"input":"One sentence. Another one. A third.","stream_format":"audio","response_format":"pcm"}' \
  | ffplay -nodisp -autoexit -f s16le -ar 24000 -ch_layout mono -
```

(`aplay -q -t raw -f S16_LE -r 24000 -c 1` and `paplay --raw --rate=24000 --channels=1 --format=s16le` also work.
Newer ffplay rejects `-ac 1`; use `-ch_layout mono`.)

Not supported: caller-supplied timings, word timestamps, mp3/opus/flac output.

## Tab completion

Completes the verbs (including `speak`, `voices`, `languages`), flags, config keys for `get`/`set`/`unset`, engine and
model names, and values: `kokoro speak --voice <TAB>` lists the voices from the running service, `--speed` offers
common speeds, `-o` completes file names.

- **bash**: automatic, snapd installs it with the snap (open a new shell). Needs the `bash-completion` package.
- **zsh**: `kokoro completion zsh > "${fpath[1]}/_kokoro"` once, then restart zsh (needs `compinit`).
- **fish**: `kokoro completion fish > ~/.config/fish/completions/kokoro.fish`.
- **sh / dash**: POSIX `sh` has no programmable completion, so there is nothing to install. Use bash, zsh or fish.

snapd only supports bash completers for snaps, which is why zsh and fish need the one-line setup. The scripts are
modelctl's generated ones; they call `kokoro __complete` (a hidden verb) at every TAB, which is answered by
`adapter/kokoro-complete.py`.

## OpenAI compatibility and Kokoro extensions

`POST /v1/audio/speech` follows OpenAI's `createSpeech` (checked against the OpenAI OpenAPI spec and `openai-python`):
`model`, `input`, `voice`, `response_format`, `speed`, `stream_format`. Any OpenAI client works against it:

```python
from openai import OpenAI
c = OpenAI(base_url="http://127.0.0.1:18372/v1", api_key="unused")
c.audio.speech.create(model="kokoro-82m", voice="af_heart", input="Hello", response_format="wav")
```

| OpenAI feature | Kokoro |
|---|---|
| `stream_format: "audio"` | Supported: chunked audio, one chunk per sentence. |
| `stream_format: "sse"` | Supported: `text/event-stream` with `speech.audio.delta` events (base64 audio in `response_format`) and a final `speech.audio.done` event. Kokoro does not meter tokens: `usage.input_tokens` is the word count of the input, `output_tokens` is 0. |
| `voice` | Kokoro voice names (`af_heart`, `bf_emma`, ...; see `kokoro voices`), not OpenAI's (`alloy`, ...). `{"id": "bf_emma"}` is accepted too. |
| `response_format` | `wav` (default here; OpenAI's default is `mp3`) and `pcm` only. `mp3`, `opus`, `aac`, `flac` return 400. |
| `speed` | 0.5 to 2.0 (OpenAI: 0.25 to 4.0). |
| `instructions` | Accepted and ignored. |
| `input` length | Not limited to 4096 characters. |
| authentication | None. Any API key is accepted. |

### Kokoro extensions (not part of the OpenAI API)

These are specific to this snap family; OpenAI clients do not know them. Audio starts after the first complete
sentence (ends with `.` `!` `?` `...`, a CJK end mark, or a newline); text without an end mark is spoken when the input ends.

- **Chunked request bodies** (`Transfer-Encoding: chunked`) on `POST /v1/audio/speech`.
- `GET /v1/voices`, `GET /v1/languages`: the voices and languages (`kokoro voices`, `kokoro languages`).
- **Text stream**, `POST /v1/audio/speech/stream`: plain text in (chunked or fixed length), audio out. Options go in the
  query string: `voice`, `speed`, `response_format` (`wav` or `pcm`), `lang`.

  ```
  ( echo -n "First sentence. "; sleep 2; echo -n "Second sentence." ) \
    | curl -sN -X POST 'http://127.0.0.1:18372/v1/audio/speech/stream?voice=af_heart&response_format=pcm' \
        -H 'Transfer-Encoding: chunked' -H 'Content-Type: text/plain' --data-binary @- \
    | ffplay -nodisp -autoexit -loglevel error -f s16le -ar 24000 -ch_layout mono -
  ```

- **WebSocket**, `ws://127.0.0.1:18372/v1/audio/speech/ws?voice=af_heart&speed=1.0` (query: `voice`, `speed`, `lang`).
  This is a Kokoro protocol, not OpenAI's Realtime API (which is a conversation protocol). The server sends
  `{"type":"ready","format":"pcm_s16le","sample_rate":24000,"channels":1,"voice":...}`, then:

  | Client sends (JSON text message) | Server replies |
  |---|---|
  | `{"type":"text","text":"Some text. "}` | binary frames of raw pcm (s16le, 24 kHz, mono), one per sentence once a sentence is complete |
  | `{"type":"config","voice":"bf_emma","speed":1.1}` | `{"type":"config",...}` (applies to later sentences) |
  | `{"type":"flush"}` | speaks any buffered text, then `{"type":"flushed"}` |
  | `{"type":"end"}` | speaks any buffered text, `{"type":"done"}`, then closes (1000) |

  Errors come back as `{"type":"error","message":...}` and the socket stays open. Client frames must be masked (as any
  WebSocket client does); messages are limited to 1 MiB. There is no authentication and no `Origin` check, so keep the
  service on `127.0.0.1` or behind a firewall. Parallel streams share the CPU.

Tests: `python3 tools/test-input-streaming.py 127.0.0.1:18372` (standard library only) for the extensions, and
`uv run --no-project --python 3.12 --with openai python tools/test-openai-sdk.py http://127.0.0.1:18372/v1` for the OpenAI API through the official SDK.

## Languages

Phonemes come from espeak-ng through kokoro-onnx 0.6.1. The voice prefix picks the language.

| Language | Voices | Status |
|---|---|---|
| English (US, GB) | `af_*`, `am_*`, `bf_*`, `bm_*` | Tested, good |
| Spanish | `ef_*`, `em_*` | Tested (one phrase), good |
| French | `ff_*` | Tested (one phrase), good |
| Italian | `if_*`, `im_*` | Tested (one phrase), good |
| Portuguese (BR) | `pf_*`, `pm_*` | Tested (one phrase), good |
| Hindi | `hf_*`, `hm_*` | Tested (one phrase), acceptable (WER 0.11) |
| **Japanese** | `jf_*`, `jm_*` | **Not supported.** Output is unintelligible. |
| **Chinese (Mandarin)** | `zf_*`, `zm_*` | **Not supported.** Output is poor. |

Japanese and Chinese need the misaki phonemizer (pyopenjtalk for Japanese, jieba and pypinyin for Chinese),
which this snap does not include. The voices are still present in the model component, so a request with one of
them returns audio, but do not rely on it. A separate snap for Asian-language TTS may follow.
Tests were one phrase per language and one voice per language, so this is a smoke test, not a quality benchmark.

## Build and test

Needs `snapcraft` and LXD on the host. The rest comes from the Nix dev shell (`direnv allow`, see `flake.nix`).

```
make init      # fetch pinned weights, verify sha256 (SHA256SUMS.model), build voices.npz
make build     # snapcraft pack -> kokoro_*.snap + two .comp files
```

CI (`.github/workflows/build-test.yaml`) builds the snap and components once, uploads them as a GitHub Actions
artifact, then installs and tests that exact artifact (status, API audio, streaming, CLI audio, SDK checks, and Whisper
round trip with WER <= 0.15). The separate test job does not rebuild the package. Normal pushes and pull requests
never publish to the Snap Store.

## Releasing

The same **Build, test and release** workflow supports manual releases. Its `release` job downloads the artifact from
the successful build job and publishes the already-tested snap/components with
`snapcraft upload --component ... --release=<channel>`; it does not rebuild them. The manual workflow defaults to a
dry run; explicitly set **dry-run** to false to publish to the selected channel. The package artifact is retained for
7 days.

One-time setup (by the snap owner):

1. Register the name: `snapcraft register kokoro`.
2. Export limited credentials and store them as the repo secret `SNAPCRAFT_STORE_CREDENTIALS`:

   ```
   snapcraft export-login --snaps kokoro --channels edge,beta \
     --acls package_access,package_push,package_update,package_release \
     --expires "$(date -u -d '+1 year' +%Y-%m-%dT%H:%M:%SZ)" creds.txt
   gh secret set SNAPCRAFT_STORE_CREDENTIALS --repo <owner>/kokoro-snap < creds.txt && shred -u creds.txt
   ```

   Add `candidate,stable` to `--channels` once the grade is `stable`. Never commit `creds.txt`.

Run it: Actions > Build, test and release > Run workflow, then pick a channel. Leave **dry-run** checked for a test-only
run; uncheck it only when you intend to publish (the `SNAPCRAFT_STORE_CREDENTIALS` secret is required).

`grade` is `devel` in `snap/snapcraft.yaml`, so the store only accepts `edge` and `beta`. The workflow refuses
`candidate`/`stable` until you change the grade in a reviewed commit. It does not edit the grade or the version
itself. The version comes from `snap/snapcraft.yaml` (modelctl version plus the git hash).

## Licences

Snap source: Apache-2.0. Model and voices: Apache-2.0. phonemizer and espeak-ng are GPL-3.0 and ship as separate
packages in the `kokoro-onnx` component. Full table with pins in [LICENSES.md](LICENSES.md); notices in [NOTICE](NOTICE).
