# Intelligence Hub (prototype)

An internal place for company profiles, Drive documents, search, an AI assistant and related Asana tasks. It runs on your own computer. The Research Library in this repository is separate and unchanged.

**This repository is public.** Company data, keys and the search index stay in `hub/private/`, `hub/data/` and `hub/.env`, which git ignores. Keep it that way.

## Preview on a Mac

```bash
bash start-mac.sh
```

Run this in the `hub` folder. It needs nothing installed first, and opens the Hub with sample data. Downloads go into `hub/.tools`.

## Try it with sample data (own Python)

Needs Python 3.10 or newer.

```bash
cd hub
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python run.py
```

On Windows use `.venv\Scripts\pip` and `.venv\Scripts\python`.

The Hub starts in **sample mode** at http://localhost:8000: invented companies, documents and tasks, no sign-in, and no contact with Google Drive or Asana. Everything is marked as sample data, including file names and the first line of every file. Use "Signed in as" in the sidebar to compare roles. The first start downloads the search model (about 35 MB) from Hugging Face; search then runs on your computer.

- Start again from fresh sample data: `.venv/bin/python run.py --reset-sample`
- Add sample companies: put JSON files in `hub/private/samples/` (git ignores them) and reset

Without an AI key, the assistant and summaries quote sentences from the documents word for word. Add `ANTHROPIC_API_KEY` (see Settings) for written answers.

## Switch to Google Drive

1. **Once:** in Google Cloud Console, open the Research Library's project, then APIs & Services > Credentials > the existing web client. Under **Authorized JavaScript origins** add `http://localhost` and `http://localhost:8000`, and save. It can take a few minutes. No new project, client or secret is needed. If the consent screen is in testing, each person must also be listed there as a test user.
2. Set `HUB_MODE=live` in `hub/.env` (or start with `run.py --live`) and restart. Open http://localhost:8000, not 127.0.0.1.
3. Optional: a prepared company file at `hub/private/seed.json` is loaded at the next live start.

Sample mode uses `data/demo.db` and live mode `data/hub.db`, so the two never mix. Set `HUB_MODE=sample` to go back. The first person to sign in becomes admin and adds others under People and roles.

## Settings

Copy `.env.example` to `.env`. Everything is optional.

| Setting | For |
|---|---|
| `HUB_MODE` | `sample` (default) or `live` |
| `ANTHROPIC_API_KEY` | AI answers, summaries, suggestions. Instead of a key: `ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart` |
| `HUB_AI_MODEL` | Default `claude-opus-5-6`, which needs 30-day data retention. With a zero-data-retention account use `claude-opus-5-5` |
| `ASANA_TOKEN` | Personal access token from https://app.asana.com/0/my-apps |
| `ASANA_WORKSPACE_GID` | Only if that account has several workspaces |
| `HUB_ADMIN_EMAILS`, `HUB_ALLOWED_DOMAINS` | Who is admin, and which domains may sign in without being added first |
| `GOOGLE_CLIENT_ID`, `HUB_PORT` | Defaults: the Research Library's client, 8000. A different port must be added as an origin too |

AI is also off for each company until an admin allows it under **Access and AI** on the company page. Until then no document text is sent to the AI provider.

## What is protected, and what is not

- **Real:** a document, and every fact taken from it, is shown only if Drive lets the signed-in person open it. Search and AI use the same filter before they read anything. An unanswered check hides the document. Results are remembered for 10 minutes.
- **Inside the Hub only:** role limits by section, document type, company and document. A document whose type nobody has confirmed counts as unclassified.
- **Not protected:** `hub/data/hub.db` holds extracted text without encryption. Anyone with access to the computer can read it.
- **Simulated:** "Preview as role" uses the admin's own Drive access. Sample mode simulates everything.
- **Shared:** Asana is read with one token, so everyone with the Tasks section sees what that account sees.
- Drive is opened read-only; the Hub contains no code that changes files there. Google tokens are kept in server memory for about an hour and never written to disk.

## Before the whole team uses it

Host it on one private server with HTTPS and an encrypted disk; add that address to the OAuth client and to the allowed hosts in `app/main.py`; schedule the sync; use per-person Asana sign-in; back up `hub.db`; get a security review.

## Tests

```bash
.venv/bin/python tests/test_hub.py
```

## Code

`app/main.py` routes, `access.py` who sees what, `drive.py` read-only Drive, `extract.py` file text, `index.py` sync, `textproc.py` and `search.py` search, `ai.py` assistant, `local.py` answers without AI, `asana.py` tasks, `static/` the page, `demo/` sample mode. The embedding model, query syntax and ranking come from infinity-research-library-v2.
