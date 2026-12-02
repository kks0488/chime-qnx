# Third-party software and model

- [llama2.c](https://github.com/karpathy/llama2.c/tree/350e04fe35433e6d2941dce5a1f53308f87058eb) by Andrej Karpathy. The repository vendors the original `run.c` at revision `350e04fe35433e6d2941dce5a1f53308f87058eb`. The demo compiles it with its own generation loop and fetches the matching `tokenizer.bin` from the same revision.
- [TinyLlamas model card](https://huggingface.co/karpathy/tinyllamas). The `stories15M.bin` checkpoint comes from Andrej Karpathy's 15-million-parameter TinyStories model, whose model card lists the MIT license. The demo fetches the checkpoint from [revision `0bd21da`](https://huggingface.co/karpathy/tinyllamas/tree/0bd21da7698eaf29a0d7de3992de8a46ef624add), checks its SHA-256, and caches it locally along with the tokenizer.

The demo separately downloads `tokenizer.bin`, a binary conversion of Meta's Llama 2 tokenizer. Before running the demo, review the [Llama 2 Community License Agreement](https://github.com/meta-llama/llama/blob/llama_v2/LICENSE) and [Acceptable Use Policy](https://github.com/meta-llama/llama/blob/llama_v2/USE_POLICY.md). Chime uses the tokenizer for a story-generation workload in a QEMU benchmark.

## llama2.c MIT license

```text
MIT License

Copyright (c) 2023 Andrej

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
