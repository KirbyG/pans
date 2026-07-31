# Workflow layer

Command patterns for operating the chain and the library around it. Every one
here has been run against `spile-372020` and did what it says. Patterns that
touch the live system say so.

The chain is four Cloud Run Jobs, each starting the next and exiting:

```
ingress (SERVICE, public) → sanitizer → pans-spec → presenter → egress
```

## Running the chain

Start a submission from the first link. The sanitizer reads the submission
document itself, so this is the whole chain from a single command:

```bash
gcloud run jobs execute sanitizer --region=us-central1 --project=spile-372020 \
  --update-env-vars=SUBMISSION_ID=<uuid>
```

Stages queue before they start — commonly three to six minutes each — so an
execution sitting at `Waiting for execution to start` is normal rather than
stuck. What distinguishes the two is the `Retry` condition:

```bash
gcloud run jobs executions describe <execution> --region=us-central1 \
  --project=spile-372020 --format='value(status.conditions)' | tr ';' '\n'
```

`WaitingForOperation` with a five-minute poll is queueing. A `ContainerReady`
of `True` means the image is fine and the wait is capacity.

Where each stage got to, in one line per job:

```bash
for J in sanitizer pans-spec presenter egress; do printf '%-10s ' "$J"
  gcloud run jobs executions list --job=$J --region=us-central1 \
    --project=spile-372020 --limit=1 \
    --format='value(metadata.name,metadata.creationTimestamp,status.succeededCount,status.failedCount)'
done
```

A job's own output is more informative than its exit code:

```bash
gcloud logging read 'resource.labels.job_name="egress"' --project=spile-372020 \
  --limit=20 --format='value(timestamp,textPayload)' --freshness=1h
```

## Waiting

Poll in a background command that exits on the condition, not in a loop that
sleeps and hopes. Match on what settles rather than on a timestamp format —
`gsutil stat` prints RFC dates and `gcloud` prints ISO ones, and a pattern
written for one silently never matches the other.

```bash
for i in $(seq 1 30); do
  S=$(gcloud run jobs executions list --job=egress --region=us-central1 \
      --project=spile-372020 --limit=1 --format='value(metadata.name,status.succeededCount)')
  case "$S" in *1*) echo "SETTLED: $S"; break;; esac
  sleep 20
done
```

## Before a re-run

A re-run writes to the same paths and overwrites what is there. Snapshot first;
this is a server-side copy, so nothing is downloaded:

```bash
SRC=gs://spile-pans-findings/jobs/<id>
for F in findings.jsonl findings.jsonl.status.json presented.json report.html spec.yaml; do
  gsutil cp "$SRC/$F" "$SRC-before-<change>/$F"
done
```

The same trick makes a new submission out of an old one without the file ever
leaving the cloud — copy the object, then write the document that points at it.

## Reading a run

What the miner concluded, without opening the findings:

```bash
gsutil cat gs://spile-pans-findings/jobs/<id>/findings.jsonl.status.json \
  | python3 -c "import sys,json; d=json.load(sys.stdin); print(d['outcome'], d['findings'], d['elapsed_seconds'])"
```

Counting a property across findings is how a change to the search is measured.
Comparing the same expression against a snapshot is how it is believed:

```bash
gsutil cat gs://spile-pans-findings/jobs/<id>/findings.jsonl | python3 -c "
import sys, json
n = t = 0
for line in sys.stdin:
    if line.strip():
        r = json.loads(line); n += 1
        t += 'IS NOT NULL' in r.get('left_sql','') + r.get('right_sql','')
print(n, 'findings,', t, 'with the atom')"
```

## Quotas

Counter documents are keyed by a salted digest, so the id has to be derived
before it can be read. The salt falls back to the project id when `QUOTA_SALT`
is unset:

```bash
python3 -c "
import hashlib, time
salt, subject = 'spile-372020', '<ip-or-address>'
d = hashlib.sha256((salt + subject).encode()).hexdigest()[:32]
print(f'ip:{d}:hour:{int(time.time())//3600}')"
```

Then read it through the Firestore REST API, url-encoding the colons:

```bash
TOKEN=$(gcloud auth print-access-token)
ENC=$(python3 -c "import urllib.parse,sys; print(urllib.parse.quote(sys.argv[1], safe=''))" "$DOC")
curl -sS -H "Authorization: Bearer $TOKEN" \
  "https://firestore.googleapis.com/v1/projects/spile-372020/databases/(default)/documents/quotas/$ENC"
```

A limiter is only known to work when it has refused something. Run the service
locally against real Firestore with the ceiling set to one, and charge a
synthetic caller so real counters are untouched:

```bash
IP_PER_HOUR=1 GCP_PROJECT_ID=spile-372020 GCS_BUCKET=spile-372020-ingestion \
  .venv/bin/python -m uvicorn app.main:app --port 8099 &
curl -X POST http://127.0.0.1:8099/upload -H 'X-Forwarded-For: 203.0.113.7' \
  -F 'email=probe@example.com' -F 'file=@probe.exe'
```

An invalid file is refused at 415 *after* the quota is spent, so this exercises
the limiter without queuing a mine. Expect the second call to return 429 in the
server log; a local client may time out waiting because the refusal arrives
before the body is read, which is an artefact of there being no front end
buffering the request rather than a fault.

## Entitlements

A quota and an entitlement fail in opposite directions — the quota fails open,
the ledger fails closed — so the same probe does not test both. The invalid-file
trick does not reach the ledger either: validation refuses at 415 before the
entitlement is consulted, which is deliberate, and means a probe needs a valid
file and would start a real mine.

`scripts/probe_entitlement.py` in the ingestion repository answers the question
without the chain. It charges an address on `.invalid`, which cannot be a
mailbox, and deletes every document it wrote:

```bash
services/ingress/.venv/bin/python scripts/probe_entitlement.py
```

What only real Firestore can settle is `firestore.Increment`: it is a sentinel
the server resolves, so a local stand-in that adds one proves the stand-in.

Which documents a subject owns, given the values:

```bash
services/ingress/.venv/bin/python -c "
import os; os.environ['GCP_PROJECT_ID']='spile-372020'
import sys; sys.path.insert(0, 'services/ingress')
from app.services import identity
for s in identity.subjects(email='<address>', client_ip='<ip>', visitor=''):
    print(f'{s.kind}:{s.digest}')"
```

Enforcement is off unless `REQUIRE_ENTITLEMENT` is set, so the endpoint gives
away every run until it is turned on.

## Payments

Stripe hosts the payment page, so the service holds no card detail. What it
holds is the mapping from a completed checkout back to a ledger subject, carried
in the session's metadata as a digest.

Nothing is offered for sale until `STRIPE_SECRET_KEY` and `STRIPE_PRICE_ID` are
both set; a 402 then goes out with `checkout_url: null` rather than a link that
fails. `STRIPE_WEBHOOK_SECRET` has no default at all — unset refuses events
rather than trusting them, because the signature is the only thing between
`/webhook/stripe` and anyone who can reach it minting runs.

Deliver events to a local service without exposing it, using Stripe's own
listener, which prints the signing secret it is using:

```bash
stripe listen --forward-to http://127.0.0.1:8099/webhook/stripe
stripe trigger checkout.session.completed
```

A trigger produces a session with no metadata, so it credits nothing and logs
that it named no subject. To exercise the credit, create a session the way the
service does and pay it with a test card:

```bash
stripe checkout sessions create --mode=payment \
  --line-items "price=$STRIPE_PRICE_ID,quantity=1" \
  --success-url https://example.com/paid --cancel-url https://example.com/ \
  --metadata "spile_subject_kind=email,spile_subject_digest=<digest>,spile_runs=1"
```

The digest comes from the subject derivation above. What the ledger recorded:

```bash
gcloud firestore documents get "entitlements/email:<digest>" --project=spile-372020 2>/dev/null \
  || services/ingress/.venv/bin/python -c "
from google.cloud import firestore
d = firestore.Client(project='spile-372020').collection('entitlements').document('email:<digest>').get()
print(d.to_dict())"
```

A payment is credited at most once however often it is reported: the guard
document in `payments/<event_id>` and the credit are written in one transaction,
so a redelivery finds the guard and returns `credited: false` with a 200. That
200 matters — reporting a redelivery as a failure teaches Stripe to keep sending
it.

## Publishing the library

`uv build`, then upload with the credentials in the environment so the token is
never an argument:

```bash
uv build
export UV_PUBLISH_USERNAME=oauth2accesstoken
export UV_PUBLISH_PASSWORD=$(gcloud auth print-access-token)
uv publish --publish-url "https://us-central1-python.pkg.dev/spile-372020/pans-python/" \
  dist/spile_pans-<version>*
unset UV_PUBLISH_PASSWORD
```

`uv.lock` records the project's own version, so a bump that does not relock
fails every image build at `uv sync --frozen`. Run `uv lock` in the same commit.

Which version a service actually has, as opposed to what it pins:

```bash
services/<name>/.venv/bin/python -c "
import importlib.metadata as m; print(m.version('spile-pans'))"
```

## Building images

`gcloud builds submit` uploads the directory it is given, and the repository's
`.gitignore` does not reach it. Without a `.gcloudignore` beside the Dockerfile
the virtualenv goes up on every build — 318 MB for this repo, 112 MB for the
ingress service.

```bash
gcloud builds submit --tag us-central1-docker.pkg.dev/spile-372020/pans/pans:spec . \
  --project spile-372020
```

The miner job resolves `pans:spec` at execution time, so rebuilding that tag is
what puts a change to the search in front of the next run.

## Mail

Deliverability can be established without sending anything to anyone. The key
lives in Secret Manager and should be checked by length and prefix, never
printed:

```bash
KEY=$(gcloud secrets versions access latest --secret=resend-api-key --project=spile-372020)
printf 'length %s, prefix %s\n' "${#KEY}" "${KEY:0:3}"
curl -sS -X POST https://api.resend.com/emails -H "Authorization: Bearer $KEY" \
  -H "Content-Type: application/json" \
  -d '{"from":"onboarding@resend.dev","to":["<address>"],"subject":"probe","text":"probe"}'
```

A 403 names the constraint it is enforcing, including which account the key
belongs to and which single address it may reach without a verified domain.
That is cheaper to read than to infer.

## Testing

A test that has not been seen to fail proves nothing. Revert the change under
it and confirm the failure before trusting the pass:

```bash
cp src/pans/<file>.py /tmp/fixed.py
git checkout HEAD -- src/pans/<file>.py
python -m pytest tests/<test>.py -q     # expect failures
cp /tmp/fixed.py src/pans/<file>.py
python -m pytest tests/ -q
```

Lint the files that changed rather than the tree, and compare the total against
the tree's own baseline — a repository with pre-existing findings makes a whole
run uninformative:

```bash
python -m ruff check <changed files>
git stash -q -u && python -m ruff check . | tail -1 && git stash pop -q
```

## Where the reference data lives

Uploads are deleted thirty days after they arrive — the bucket carries a
lifecycle rule on `submissions/` and nothing else does the deleting:

```json
{"action": {"type": "Delete"}, "condition": {"age": 30, "matchesPrefix": ["submissions/"]}}
```

So a file that a result is worth reproducing from cannot stay where it was
uploaded. The periodic table is kept outside that prefix, which the rule does
not match:

```
gs://spile-372020-ingestion/datasets/periodic-table.csv
```

118 elements, 28 columns, blanks and duplicate columns intact — `AtomicNumber`,
`NumberofProtons` and `NumberofElectrons` are the same numbers three times, and
one column is called `Group`, which is how the identifier quoting came to be
needed. Copy it into a submission prefix server-side to re-run it, rather than
downloading and re-uploading; the bytes never leave the cloud that way.

`gs://spile-pans-findings` has no lifecycle configuration, so findings, reports
and the snapshots taken before a change keep indefinitely. Only the input was
ever at risk.
