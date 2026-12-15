# Third-Party Notices

This repository distributes the author's vdot changes as patches against fixed
upstream revisions, not as vendored third-party repositories.

- XiangShan, xs-env, NEMU and the XiangShan support repositories retain their
  original copyright notices and licenses.
- Rocket Chip, Berkeley HardFloat, Berkeley SoftFloat, CDE and nanopb retain
  their upstream licenses. Consult the license files in each fetched checkout.
- The bare-metal application patches build against nexus-am; its runtime is
  fetched from upstream, not reimplemented here.
- New workflow scripts and author-written documentation are distributed under
  Mulan PSL v2, included as `LICENSE`. Existing patch context remains under its
  original applicable license.
- Repository URLs and exact revisions are recorded in `deps.lock.json`.

Do not remove upstream notices when applying or redistributing the patches.
No external project's complete source, prebuilt emulator, credentials or Git
object database is included by the submission packaging script.

## Handwritten digit example

E. Alpaydin & C. Kaynak (1998). *Optical Recognition of Handwritten Digits*.
UCI Machine Learning Repository. [DOI 10.24432/C50P49](https://doi.org/10.24432/C50P49).
The [dataset](https://archive.ics.uci.edu/dataset/80/optical+recognition+of+handwritten+digits)
is redistributed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
The contents of `optdigits.tra` and `optdigits.tes` in `examples/digits` have
been gzip-compressed without changing their records. The parameter file
is a locally trained, quantized model. Training, packing, predictions and
measurements are this project's work. No endorsement is implied.

## Physical evaluation

The [OpenROAD flow platforms](https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts)
supply the Nangate45 and ASAP7 libraries. Their original licenses and
notices apply. Only version locks, evaluation scripts and measurement
reports are included here. The optional tool installer verifies its inputs
against `physical/tools.lock.json` and stores them under the build tree.
