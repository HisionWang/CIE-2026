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
