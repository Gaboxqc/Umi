# Third-party notices

Umi is for personal use. These notices are kept anyway, so ported code stays properly attributed.

## OpenAmika

Parts of Umi are adapted from OpenAmika (https://github.com/zeekk0/OpenAmika). Every adapted file
starts with a comment naming its original path. OpenAmika's code is under the MIT License:

```text
MIT License

Copyright (c) 2026 MekaHime Inc.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

OpenAmika's character (Amika), her art, Live2D model and voice are (c) MekaHime Inc. and are not part
of Umi.

Ported files: `backend/umi/tts_text.py` (from `speech/tts_text.py`) and its tests
`backend/tests/test_tts_text.py` (from `tests/test_tts_text.py`); `backend/umi/stt_carry.py` (from
`speech/stt_carry.py`) and its tests `backend/tests/test_stt_carry.py` (from `tests/test_stt_carry.py`);
`backend/umi/avatar.py` (from `speech/api.py`, the avatar registry, banks and model files) with
`backend/tests/test_avatar.py` (new: OpenAmika's avatar tests cover its own registry cache, not the parts
ported); `frontend/src/lib/avatar/` (from `ui/live2d-engine.js`: banks, motion loops, lip sync, model
loading) with `frontend/src/lib/avatar/avatar.test.ts` (new: OpenAmika has no tests for the engine).

## Models and libraries

Add an entry here when a model or library ships with Umi or is downloaded by it: name, source and
license (for example Qwen3.5: Apache 2.0; Whisper large-v3-turbo: MIT; Parakeet TDT 0.6B v3:
CC-BY-4.0, which requires attribution).

| Name | Source | License |
| --- | --- | --- |
| Qwen3.5-9B and Qwen3.5-4B (Unsloth Q4_K_M GGUF) | huggingface.co/unsloth | Apache 2.0 |
| llama.cpp | github.com/ggml-org/llama.cpp | MIT |
| Qwen3-TTS-12Hz-0.6B-Base, Qwen3-TTS-12Hz-1.7B-VoiceDesign | huggingface.co/Qwen | Apache 2.0 |
| faster-qwen3-tts, qwen-tts-hf | pypi.org/project/faster-qwen3-tts | MIT (qwen-tts-hf: Apache 2.0, from Qwen3-TTS) |
| faster-whisper, CTranslate2 | github.com/SYSTRAN/faster-whisper | MIT |
| Whisper large-v3-turbo / small | huggingface.co/Systran | MIT |
| Parakeet TDT 0.6B v3 (int8 ONNX by istupakov) | huggingface.co/nvidia/parakeet-tdt-0.6b-v3, huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx | CC-BY-4.0, (c) NVIDIA; converted to ONNX and quantized |
| onnx-asr | github.com/istupakov/onnx-asr | MIT |
| Silero VAD (bundled with faster-whisper) | github.com/snakers4/silero-vad | MIT |
| PyTorch | pytorch.org | BSD-3-Clause |
| Instrument Sans, M PLUS Rounded 1c (latin subsets) | Google Fonts, in `frontend/public/fonts/` (committed) | SIL Open Font License 1.1, see `OFL.md` there |
| PixiJS 6.5.8 (legacy build) | github.com/pixijs/pixijs; copied from OpenAmika's `ui/vendor/` into `frontend/public/live2d/` (gitignored) by `tools/stage_d/setup_avatar.py` | MIT, (c) 2013-2018 Mathew Groves, Chad Engler |
| pixi-live2d-display 0.4.0 (Cubism 4 build) | github.com/guansss/pixi-live2d-display; same way | MIT, (c) 2020 guansss |
| Live2D Cubism Core for Web | live2d.com; same way, never committed | Live2D Proprietary Software License Agreement ("Redistributable Code"), (c) Live2D Inc. Not MIT |
| Placeholder Live2D model (OpenAmika's) | huggingface.co/MekaHime/MekaHime_Amika, `live2d/Amika/`, into `avatar/placeholder/` (gitignored) by the same script | (c) MekaHime Inc., personal use only, not redistributable. Never committed (hard rule 6) |
| Example face Mao (installer only) | github.com/Live2D/CubismWebSamples, `Samples/Resources/Mao` at b1de66b, downloaded by the setup on the user's PC | Live2D Free Material License. This content uses sample data owned and copyrighted by Live2D Inc. Never committed or bundled |
| Python 3.12.10 (installer only) | nuget.org/packages/python, downloaded by the setup | PSF License |
| NVIDIA CUDA, cuBLAS and cuDNN libraries | pypi.org and llama.cpp's `cudart` zip | NVIDIA's CUDA Toolkit and cuDNN license agreements |
| paraphrase-multilingual-MiniLM-L12-v2 | huggingface.co/sentence-transformers | Apache 2.0 |
| Microsoft Visual C++ runtime (installer only, when missing) | aka.ms/vs/17/release/vc_redist.x64.exe | Microsoft Software License Terms |

The installer (`tools/installer`) contains Umi's code, PixiJS, pixi-live2d-display, Live2D Cubism Core and her voice
clips (made with Qwen3-TTS). Everything else in the table is downloaded from its own page on the first start.

## faster-qwen3-tts

`backend/umi/engines/qwen_stream.py` adapts the voice-clone streaming loop of faster-qwen3-tts 0.5.4
(`faster_qwen3_tts/model.py`, https://github.com/andimarafioti/faster-qwen3-tts), which Umi also
uses as a library. It is under the MIT License (the same text as above):

```text
Copyright (c) 2026 Andres Marafioti
```
