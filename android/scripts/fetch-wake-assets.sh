#!/usr/bin/env bash
# "Hey Jinx": downloads the keyword spotter (sherpa-onnx, Apache-2.0) and its 3 M-parameter model (same project),
# checks them against pinned SHA-256 sums and puts them where Gradle expects them (all git-ignored):
#   app/libs/sherpa-onnx.jar, app/src/main/jniLibs/arm64-v8a/*.so, app/src/main/assets/wake/*.
# Idempotent: does nothing when everything is already there. Run by Gradle before the build.
set -euo pipefail
cd "$(dirname "$0")/../app"
JAR=libs/sherpa-onnx.jar
SO=src/main/jniLibs/arm64-v8a
ASSETS=src/main/assets/wake
if [ -f "$JAR" ] && [ -f "$SO/libsherpa-onnx-jni.so" ] && [ -f "$SO/libonnxruntime.so" ] && [ -f "$ASSETS/joiner.onnx" ] && [ -f "$ASSETS/keywords.txt" ] && grep -q "▁G IN X$\|▁G IN X :" "$ASSETS/keywords.txt"; then exit 0; fi

AAR_URL=https://github.com/k2-fsa/sherpa-onnx/releases/download/v2.0.3/sherpa-onnx-2.0.3.aar
AAR_SHA=4c766e2e74c9d33d595338c21fe3b305c73ba45d47e96a235675c33142a2ec50
MODEL_URL=https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01.tar.bz2
MODEL_SHA=f170013b4716e41b62b9bfd809687c207cef798ef9bc6534d524e17af9b6561a
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
check() { echo "$2  $1" | sha256sum -c --quiet - || { echo "fetch-wake-assets: $1 does not match its pinned checksum" >&2; exit 1; }; }

curl -fsSL -o "$tmp/sherpa.aar" "$AAR_URL"; check "$tmp/sherpa.aar" "$AAR_SHA"
curl -fsSL -o "$tmp/model.tar.bz2" "$MODEL_URL"; check "$tmp/model.tar.bz2" "$MODEL_SHA"
mkdir -p "$tmp/aar" "$tmp/model" libs "$SO" "$ASSETS"
unzip -qo "$tmp/sherpa.aar" classes.jar jni/arm64-v8a/libsherpa-onnx-jni.so jni/arm64-v8a/libonnxruntime.so -d "$tmp/aar"
cp "$tmp/aar/classes.jar" "$JAR"
cp "$tmp"/aar/jni/arm64-v8a/*.so "$SO/"
tar xjf "$tmp/model.tar.bz2" -C "$tmp/model" --strip-components=1
m=chunk-16-left-64
cp "$tmp/model/encoder-epoch-12-avg-2-$m.onnx" "$ASSETS/encoder.onnx"
cp "$tmp/model/decoder-epoch-12-avg-2-$m.onnx" "$ASSETS/decoder.onnx"
cp "$tmp/model/joiner-epoch-12-avg-2-$m.onnx" "$ASSETS/joiner.onnx"
cp "$tmp/model/tokens.txt" "$ASSETS/tokens.txt"
# the phrase in the model's own word pieces (sherpa-onnx-cli text2token), with its boost and threshold
cat > "$ASSETS/keywords.txt" <<'KW'
▁HE Y ▁ J IN X :3.5 #0.1 @hey_jinx
▁HE Y ▁ J IN K S :3.5 #0.1 @hey_jinx
▁HE Y ▁G IN X :3.5 #0.1 @hey_jinx
▁HE Y ▁ Y IN X :3.5 #0.1 @hey_jinx
▁HI ▁ J IN X :3.5 #0.1 @hey_jinx
▁E Y ▁ J IN X :3.5 #0.1 @hey_jinx
▁ J IN X :3.5 #0.1 @hey_jinx
▁ J IN K S :3.5 #0.1 @hey_jinx
▁G IN X :3.5 #0.1 @hey_jinx
▁ Y IN X :3.5 #0.1 @hey_jinx
KW
echo "fetch-wake-assets: ready"
