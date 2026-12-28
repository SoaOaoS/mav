<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg" />
  <img src="docs/assets/logo.svg" alt="Mav" width="196" height="64" />
</picture>

**The assistant you hand things to — open source, on your own machine, with the model you choose.**

Say it once. Mav answers, does it in the background, repeats it every week,
keeps an eye on it or remembers it — and only comes back when it matters.

[![CI](https://img.shields.io/github/actions/workflow/status/SoaOaoS/mav/ci.yml?branch=main&label=CI&logo=github)](https://github.com/SoaOaoS/mav/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/SoaOaoS/mav?label=release&color=ff6a3d)](https://github.com/SoaOaoS/mav/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-e9b04a)](LICENSE)
[![Website](https://img.shields.io/badge/website-getmav.dev-ff6a3d)](https://getmav.dev/)
[![CodeQL](https://github.com/SoaOaoS/mav/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/SoaOaoS/mav/actions/workflows/codeql.yml)
[![OpenSSF Scorecard](https://api.securityscorecards.dev/projects/github.com/SoaOaoS/mav/badge)](https://securityscorecards.dev/viewer/?uri=github.com/SoaOaoS/mav)

`curl -fsSL https://raw.githubusercontent.com/SoaOaoS/mav/main/get.sh | sudo bash`

[Live demo](https://getmav.dev/demo/) · [Website](https://getmav.dev/) · [Documentation (FR)](https://getmav.dev/docs/) · [What's next](docs/FEATURES.md)

</div>

<p align="center">
  <img src="docs/assets/screenshots/today.png" alt="Today: the intent bar, two drafts to review, three routine reports delivered" width="900" />
</p>

## Hand it over, don't chat

Most assistants turn everything into a conversation. Mav reads what you
write, guesses its **form**, and shows it before acting (one click, or
Ctrl/⌘ + 1…5, corrects it):

| Form | You write | Mav |
| --- | --- | --- |
| **Ask** | "What time is it in Lima?" | answers in a chat, every step visible |
| **Delegate** | "Compare the e-bikes under €2,000 and make a table" | works in the background, delivers the result with a notification |
| **Every…** | "Every Friday at 6 pm, remind me to water the plants" | opens the routine form, already filled in |
| **Watch** | "Tell me when this TV drops under €400" | keeps an eye on the page, alerts only on a real change |
| **Remember** | "Remember that I'm vegetarian" | stores it in memory, no chat |

The home screen is **Today**: what needs you (drafts to review), what is in
progress, what was delivered, what comes next.

## What else it does

- **The right model for each message** (opt-in): short questions go to a
  fast, cheap model; real work (a plan, an analysis, a file, a page, code)
  to your main one. Each answer says which one wrote it and why.
- **Answers that start by saying back what you asked**, in plain words,
  before Mav goes to work; then they stream word by word, with each tool
  step shown where it happened. Edit a question, regenerate cleanly,
  continue in a new chat from any answer, compact a long chat, give one
  chat its own model.
- **Solid when the network is not**: a message that cannot go stays, with
  "Send again"; Mav out of reach shows a banner and catches up by itself;
  an answer survives a reload, a sleeping phone or a second tab.
- **Helpers**: the Assistant calls in the Researcher, Writer, Planner or
  Money when it helps — or you pick one. Create your own.
- **Memory** you can read and edit, used in every new chat.
- **Routines**: daily, weekly, monthly, every few hours, before a calendar
  event, on a webhook; conditional ("only if it rains"); each with its chat.
- **Proactivity levels**: Quiet only interrupts for what's critical; the rest
  waits for one daily recap.
- **Connections**: 60+ ready services (MCP) with step-by-step guides —
  Notion, Todoist, Linear, GitHub, Home Assistant, maps, weather, stocks… —
  plus mail (IMAP/SMTP), CalDAV/iCal calendars, ntfy/Gotify/Discord/Slack.
- **Your model**: Anthropic, OpenAI, OpenRouter, Ollama (local or cloud), any
  OpenAI-compatible API. Built-in web search (Exa, keyless) if you want it.
- **Claude Code and Codex, with your own subscription** (optional): hand
  code to them from a chat or a routine, on the GitHub and GitLab
  repositories you allow, each run in a sandbox.
- **Costs and budget**, family accounts, one-file backups, a code sandbox
  you can turn on, Prometheus metrics, an installable phone app.

<table>
  <tr>
    <td width="66%"><img src="docs/assets/screenshots/chat.png" alt="An answer with its steps: a search, two pages read" /></td>
    <td rowspan="2" align="center"><img src="docs/assets/screenshots/mobile.png" alt="Mav on a phone" /></td>
  </tr>
  <tr>
    <td><img src="docs/assets/screenshots/routines.png" alt="Routines with their schedules" /></td>
  </tr>
</table>

<sub>Shown with the demo's sample data.</sub>

## Install

### Docker (any machine with Docker Compose, amd64 or arm64)

```bash
git clone https://github.com/SoaOaoS/mav.git && cd mav
cp .env.example .env          # optional: port, database password, time zone, model
docker compose up -d
```

Open `http://<your machine>:8787`, choose a password; the welcome screen
connects your model and sets up your first routines. Update with
`docker compose pull && docker compose up -d`. Ollama on the same machine is
`http://host.docker.internal:11434/v1`. Phones need HTTPS for push: put Mav
behind Caddy, Traefik, Nginx Proxy Manager or `tailscale serve`.

### Installer (Linux with systemd: Debian, Ubuntu, Arch, Fedora)

```bash
curl -fsSL https://raw.githubusercontent.com/SoaOaoS/mav/main/get.sh | sudo bash
```

It asks for your model provider, key (checked live) and model, then
installs everything. Unattended: `sudo ./install.sh --yes` with
`MAV_PROVIDER`, `MAV_PROVIDER_APIKEY`, `MAV_OPENCODE_MODEL`.

```bash
mav status | doctor | update | restart [engine|worker|web] | logs [...] | backup | password | uninstall
```

Moving from the installer to Docker: `sudo ./scripts/migrate-to-docker.sh`.

## How it works

```
   browser / phone (PWA)
          │
          ▼
   mav-dashboard ──────────▶ mav-server
   web app + API             opencode engine (pinned, tuned for an assistant)
          │                        ▲
          ▼                        │
      Postgres  ◀──────────── mav-worker
   memory, alerts             routines, watching, notifications
```

Everything runs on your machine. The only thing that leaves it is what you
send to the model provider you chose — nothing at all with a local Ollama.
No account, no telemetry, not even a font fetched from a CDN.

## Contributing

Plain Python (stdlib server) and plain JavaScript (no bundler), a fake
engine to work without a model, tests for every feature. Start with
[CONTRIBUTING.md](CONTRIBUTING.md); AI coding agents start with
[AGENTS.md](AGENTS.md). The backlog is [docs/FEATURES.md](docs/FEATURES.md),
the order of things [docs/ROADMAP.md](docs/ROADMAP.md).

Every push to `main` is released with a semantic version computed from the
commit messages (Conventional Commits: `feat!` major, `feat` minor, anything
else patch). Security reports: [SECURITY.md](SECURITY.md).

## License

MIT — see [LICENSE](LICENSE).
