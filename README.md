# lego-design-worker

A small queue worker that turns a build idea ("a dog sitting down") into a LEGO design that can be built
from common bricks. It takes one job off an Azure Storage queue, runs
[Brickwright](https://github.com/AvaLovelace1/brickwright), checks the parts against an allowed list,
and uploads the result (an LDraw `.ldr` file plus a status file) to Azure Blob Storage.
It runs as an Azure Container Apps job that starts when a message lands on the queue.

## Job message

```json
{ "id": "design-123", "idea": "a little car with four wheels", "from": "design-122" }
```

`from` is optional: it changes an earlier design instead of starting a new one.

Each design gets one Brickwright run. If the build is valid but uses parts outside the allowed list
(`parts.py`), one short follow-up swaps just those parts. Nothing is retried automatically: a failed
design is marked `failed` and someone decides whether to try again. Everything stays within
`BUDGET_PER_DESIGN`.

Results go to `<container>/<id>/`: `status.json` (state, attempts, cost), `build.ldr`, and
`record.tar.gz` (Brickwright's full record, used by later changes).

## Settings (environment)

| Variable | Meaning |
|---|---|
| `ANTHROPIC_API_KEY` | key for the model |
| `STORAGE_ACCOUNT` | Azure Storage account name |
| `QUEUE_NAME` | queue to read (default `design-jobs`) |
| `BLOB_CONTAINER` | container for results (default `designs`) |
| `AZURE_CLIENT_ID` | client id of the managed identity used for storage |
| `DEFAULT_MODEL` | default `claude-opus-5-5` |
| `BUDGET_PER_DESIGN` | USD budget for one design, all runs included (default 1.50) |

## Image

Built by GitHub Actions on every push to `main` and published as
`ghcr.io/jaseerabubakar/lego-design-worker`. It has no GPU, so it installs Mesa's software
Vulkan driver for Brickwright's preview renders.

## Credits

- [Brickwright and BrickLayer](https://github.com/AvaLovelace1/brickwright), MIT licence, by Ava Pun et al.
- The [LDraw parts library](https://library.ldraw.org/) by the LDraw.org contributors is included in
  the image under [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/) and
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Its licence files are kept in the image
  at `/opt/ldraw/CAreadme.txt`, `CAlicense.txt` and `CAlicense4.txt`.

LEGO® is a trademark of the LEGO Group, which does not sponsor, authorize, or endorse this project.

The worker code is MIT licensed (see LICENSE).
