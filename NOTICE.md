# Third-party notices

The pipeline of forge3d is derived from bottleneck-earbud/wheatear-tarn-knowe
(https://github.com/bottleneck-earbud/wheatear-tarn-knowe), used under the MIT License below.

`maker/edits.py`, `maker/rescue.py` and the SEARCH/REPLACE edit request text in `maker/prompts/` come from a project
released under the MIT License below.

The weights in `maker/rater/weights` were trained by the authors of forge3d from DINOv2
(https://github.com/facebookresearch/dinov2), Copyright (c) Meta Platforms, Inc. and affiliates, licensed under the Apache
License, Version 2.0. The authors changed them by training; a copy of the license is in `maker/rater/weights/LICENSE`. In a
part of the training they learned to predict the outputs of the vision part of GLM-4.6V-Flash
(https://huggingface.co/zai-org/GLM-4.6V-Flash, MIT License); no weights or code of that model are included. For this
miner the weights were changed again by further training.

MIT License

Copyright (c) 2026 The authors

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the
Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
