#!/usr/bin/env bash
# Downloads the pinned local Qwen models and llama.cpp runtime onto the E2E VM.
# Every asset is verified by size and SHA256; already verified assets are reused.
set -Eeuo pipefail

DEST="${1:?usage: fetch-models.sh DEST}"
mkdir -p "${DEST}"

fetch() {
    local name="$1" url="$2" bytes="$3" sha="$4" target="${DEST}/$1"
    if [ -f "${target}" ] && [ "$(stat -c %s "${target}")" = "${bytes}" ] \
        && [ "$(sha256sum "${target}" | cut -d' ' -f1)" = "${sha}" ]; then
        echo "Reusing verified ${name}"
        return 0
    fi
    mkdir -p "$(dirname "${target}")"
    local attempt
    for attempt in 1 2 3; do
        rm -f "${target}.part"
        if curl -fsSL --retry 3 --retry-delay 5 --max-time 900 --proto '=https' --proto-redir '=https' \
            -o "${target}.part" "${url}" \
            && [ "$(stat -c %s "${target}.part")" = "${bytes}" ] \
            && [ "$(sha256sum "${target}.part" | cut -d' ' -f1)" = "${sha}" ]; then
            mv "${target}.part" "${target}"
            echo "Verified ${name} (${bytes} bytes, sha256 ${sha})"
            return 0
        fi
        echo "Download attempt ${attempt} failed for ${name}" >&2
        sleep 10
    done
    return 1
}

HF=https://huggingface.co
QWEN_EMB_REV=97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3

fetch Qwen3-Embedding-0.6B-Q8_0.gguf \
    "${HF}/Qwen/Qwen3-Embedding-0.6B-GGUF/resolve/370f27d7550e0def9b39c1f16d3fbaa13aa67728/Qwen3-Embedding-0.6B-Q8_0.gguf" \
    639150592 06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439 &
pids=($!)
fetch Qwen3-1.7B-Q8_0.gguf \
    "${HF}/Qwen/Qwen3-1.7B-GGUF/resolve/90862c4b9d2787eaed51d12237eafdfe7c5f6077/Qwen3-1.7B-Q8_0.gguf" \
    1834426016 061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a &
pids+=($!)

fetch tokenizer/config.json "${HF}/Qwen/Qwen3-Embedding-0.6B/resolve/${QWEN_EMB_REV}/config.json" \
    727 b5bf1f51fc45be473a54718cef92448d90a1be001bf9b9a44b8c7f10a19feaa9
fetch tokenizer/tokenizer_config.json "${HF}/Qwen/Qwen3-Embedding-0.6B/resolve/${QWEN_EMB_REV}/tokenizer_config.json" \
    9706 253153d0738ceb4c668d2eff957714dd2bea0b56de772a9fdccd96cbf517e6a0
fetch tokenizer/tokenizer.json "${HF}/Qwen/Qwen3-Embedding-0.6B/resolve/${QWEN_EMB_REV}/tokenizer.json" \
    11423705 def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a
fetch llama-b13735.tar.gz \
    https://github.com/ggml-org/llama.cpp/releases/download/b13735/llama-b13735-bin-ubuntu-x64.tar.gz \
    24846639 225f8bc8050b5a897390e2d686dff5c61603c1f830351d2c2563855ad09f9dd5

for pid in "${pids[@]}"; do
    wait "${pid}"
done

rm -rf "${DEST}/llama"
mkdir -p "${DEST}/llama"
tar -xzf "${DEST}/llama-b13735.tar.gz" -C "${DEST}/llama"
test -x "${DEST}/llama/llama-b13735/llama-server"
chmod -R a+rX "${DEST}"
echo "Local model assets ready in ${DEST}"
