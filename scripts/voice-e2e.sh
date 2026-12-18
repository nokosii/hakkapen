#!/usr/bin/env bash
# The voice worker's tests against the real speech services (xAI synthesis, gohakka-infra
# recognition and Hakka synthesis) and the real language identification models; they spend real quota. Keys come only from an explicit, git-ignored env
# file (ADR-0006): HAKKAGPT_V2_E2E_ENV_FILE, default <repo>/.env.v2-e2e.
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
env_file=${HAKKAGPT_V2_E2E_ENV_FILE:-$root/.env.v2-e2e}
[ -f "$env_file" ] || { echo "missing V2 e2e env file: $env_file" >&2; exit 2; }
export HAKKAGPT_V2_E2E_ENV_FILE="$env_file"
# Spoken-language identification (#13): the trained classifiers, and the download
# cache of the base models they read (the Hugging Face cache by default, so they
# are not downloaded again).
export HAKKAGPT_VOICE_LANGUAGE_ID_CLASSIFIER_DIR=${HAKKAGPT_VOICE_LANGUAGE_ID_CLASSIFIER_DIR:-$HOME/.local/share/hakkagpt-v2/language-id/classifiers}
# A human Hakka recording (HAT corpus, research use only, so not in Git) for identification.
export HAKKAGPT_VOICE_E2E_HUMAN_HAKKA_CLIP=${HAKKAGPT_VOICE_E2E_HUMAN_HAKKA_CLIP:-$HOME/lid-research/data/wav16/hak_hatsx_XF0100001A2038_81_4.wav}
export HAKKAGPT_VOICE_LANGUAGE_ID_MODEL_DIR=${HAKKAGPT_VOICE_LANGUAGE_ID_MODEL_DIR:-${HF_HUB_CACHE:-$HOME/.cache/huggingface/hub}}
cd "$root/voice"
uv run --locked pytest -m e2e -q "${@:-tests/e2e}"
