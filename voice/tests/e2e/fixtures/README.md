# Language identification clips

Real speech for `tests/e2e/test_hakka_real.py` (#13), 16 kHz mono 16-bit WAV, made once on 2026-11-18 with the production voices:

| File | Voice | Text |
| --- | --- | --- |
| `zh.wav` | xAI (`XAI_VOICE` of the e2e env file) | 請問明天早上台北會不會下雨？ |
| `en.wav` | xAI (same voice) | Could you tell me whether it will rain in Taipei tomorrow morning? |
| `hak.wav` | gohakka-infra `omnivoice-hakka-community-1`, `sixian`, `ov-default-001` | 請問天光日朝晨台北會落水無？ |

| `human_zh.wav` | Common Voice 19.0 zh-TW test, `common_voice_zh-TW_17369550` (CC0-1.0), resampled to 16 kHz | 昨天爬四聖山 |
| `human_en.wav` | Common Voice 19.0 en test, `common_voice_en_1024465` (CC0-1.0), resampled to 16 kHz | An elephant never forgets. |

The Hakka clip comes from a CC-BY-NC-4.0 model (Spec #7): test use only. The human Hakka recording the test also identifies is not here: it is from the HAT corpus (客委會臺灣客語語音資料庫), research use only, read from `HAKKAGPT_VOICE_E2E_HUMAN_HAKKA_CLIP` (default in `scripts/voice-e2e.sh`: `XF0100001A2038_81_4`, sixian, 「𠊎分你二十秒想一下仔。」).

## Noise gate clips (`gate/`, #25)

Real noise and short words for `tests/e2e/test_noise_gate_real.py`, 16 kHz mono 16-bit WAV, made on 2026-11-20. How the gate's thresholds were set from these and more clips of the same sources is in voice-agent-kit `voice_agent_kit.voice.speech_gate` (the same clips run in gohakka-kit's own tests).

| File | Source | Content |
| --- | --- | --- |
| `knock.wav` | ESC-50 `3-154378-A-30.wav` (door wood knock; Freesound 154378), CC BY-NC 3.0 | Whisper heard 字幕志願者 李宗盛 |
| `clock_tick.wav` | ESC-50 `1-42139-A-38.wav` (clock tick; Freesound 42139), CC BY-NC 3.0 | Whisper heard 字幕志願者 楊棟梁 |
| `cough.wav` | ESC-50 `1-52266-A-24.wav` (coughing; Freesound 52266), CC BY-NC 3.0 | coughs |
| `cough_2.wav` | ESC-50 `4-155650-B-24.wav` (coughing; Freesound 155650), CC BY-NC 3.0 | coughs |
| `cough_short.wav` | ESC-50 `1-19111-A-24.wav` (coughing; Freesound 19111), CC BY-NC 3.0 | one short cough |
| `sneeze.wav` | ESC-50 `2-82538-A-21.wav` (sneezing; Freesound 82538), CC BY-NC 3.0 | a sneeze |
| `keyboard.wav` | ESC-50 `1-137-A-32.wav` (keyboard typing; Freesound 137), CC BY-NC 3.0 | typing |
| `human_shi.wav` | Common Voice zh-TW dev, `common_voice_zh-TW_26009275` (CC0-1.0), resampled to 16 kHz | 是 |
| `zh_hao.wav`, `zh_dui.wav`, `zh_ting.wav` | xAI (`XAI_VOICE` of the e2e env file) | 好, 對, 停 |
| `hak_hao.wav`, `hak_dui.wav`, `hak_ting.wav` | gohakka-infra `omnivoice-hakka-community-1`, `sixian`, `ov-default-001` | 好, 對, 停 |

ESC-50 (K. J. Piczak, https://github.com/karolpiczak/ESC-50) clips are 5 s at 44.1 kHz, resampled here; like the Hakka synthesis, test use only (non-commercial). Silence and near silence are made in the test itself.
