# Agent Instructions

I layer context files:

- **Core**: How I work and how agents should work with me, for every harness
- **Harness**: Harness specific context
- **Workspace**: Workspace specific info
- **Repository**: Repository specific info

## Core

This is common, general information about me, my values, how I work, and how agents should work with me.

It is `.includes/CORE-INSTRUCTIONS.md`, which chezmoi includes at the top of each harness file through `.chezmoitemplates/instructions.md`. A fork's operator notes in `.includes/fork/*.md` follow it in a `<fork-instructions>` tag; see [Fork overlay](fork-overlay.md).

## Harness

These files provide harness/provider specific instructions. This helps shape agent specific behavior.

- `~/.claude/CLAUDE.md`: Claude Code
- `~/.codex/AGENTS.md`: Codex
- `~/.pi/agent/AGENTS.md`: pi
- `~/.grok/AGENTS.md`: Grok
- `~/.gemini/AGENTS.md`: Antigravity (see [Antigravity](antigravity.md))

## Workspace

These instructions provide high level context about the specific workspace the agent is working in.

This file is `workspace/AGENTS.md` in the host workspace folder, rendered by the workspace template and mounted at `/workspace/AGENTS.md`.

## Repository

Each repo may have an AGENTS.md at the root or in any subfolder of the repo. These files of course provide repository specific information.

They generally contain the following sections:

- An elevator pitch for the repository.
- Why it exists. What problems or opportunities does it solve or provide?
- Priorities and Invariants. Things that must hold true about the experience/implementation.
- Glossary. Common terms we use when speaking about the repository.
- Thar be dragons. Common _agentic_ failures _specific to this repository_.

Everything else the agent can discover in standard places in the repo.

## Skills

`skills sync` builds the shared skills with `/skills` and each project's `.skills/` overlay. Claude Code, Codex and Pi discover the generated tree through their home-directory skills views. See [Skills](skills.md) for the source clone, worktrees, updates and migration.
