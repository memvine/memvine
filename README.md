<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/memvine-dark.svg">
    <img src="docs/images/memvine-light.svg" width="100%" alt="Memvine">
  </picture>
</p>

<p align="center"><strong>Shared memory for Claude Code, Codex and your team.</strong></p>

<p align="center">
  <a href="https://www.npmjs.com/package/memvine"><img src="https://img.shields.io/npm/v/memvine?style=for-the-badge&amp;label=npm&amp;labelColor=343b46&amp;color=1665b8&amp;logo=npm&amp;logoColor=white" alt="npm version"></a>
  <a href="https://nodejs.org/en/download"><img src="https://img.shields.io/node/v/memvine?style=for-the-badge&amp;label=node.js&amp;labelColor=343b46&amp;color=1665b8&amp;logo=nodedotjs&amp;logoColor=white" alt="Supported Node.js versions"></a>
  <a href="https://www.npmjs.com/package/memvine?activeTab=versions"><img src="https://img.shields.io/npm/dm/memvine?style=for-the-badge&amp;label=downloads&amp;labelColor=343b46&amp;color=1665b8" alt="Monthly npm downloads"></a>
  <a href="LICENSE"><img src="https://img.shields.io/npm/l/memvine?style=for-the-badge&amp;label=license&amp;labelColor=343b46&amp;color=1665b8" alt="MIT license"></a>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/how-memory-works.md">How it works</a> ·
  <a href="https://www.memvine.dev/">Website</a>
</p>

Switch from Claude Code to Codex without explaining the project all over again.
Memvine keeps track of decisions and why you made them. You choose what to share with teammates.

## Quick start

```sh
npx memvine
```

### Save and recall your first memory

Choose **None for now** to try Memvine without a model. Skip agent setup for this walkthrough.

1. In the console, open **Ask → Add** and save a project rule such as “Release `orders-api` with `make deploy` because it runs database migrations first.”
2. Select **Ask about it** and ask “How do we release `orders-api`?”
3. Check **What the agent receives** to see the context Memvine would send.

<p align="center">
  <img src="site/orders-recall.png" width="660" alt="The Memvine console recalls the orders-api release rule and shows the exact context sent to the agent.">
</p>

<a id="2-connect-an-agent"></a>

## Connect an agent

Connect [Claude Code](plugins/claude-code/README.md) or [Codex](plugins/codex/README.md) to the same project. In Codex, review and trust the hooks with `/hooks`.

| Command | What it does |
| --- | --- |
| `npx memvine model` | Choose a model to enable automatic learning from sessions. |
| `npx memvine connect` | Connect your coding agents to the project. |
| `npx memvine open` | Reopen the console. |

[Local setup and troubleshooting →](packaging/npm/memvine/README.md)

> **Privacy**<br>
> In a local install, Memvine stores and searches memory on your machine. Your chosen model provider receives session text for processing and may charge for usage.

## Review and share memories

Open a memory in the console to see the original quote, correct it or forget it.
You can share a decision with your team and keep the rest of the session private.
When a linked file changes, Memvine flags the memory for review.

## Resources

| Topic | Links |
| --- | --- |
| **Build with Memvine** | [Python](sdk/python/README.md) · [TypeScript](sdk/typescript/README.md) · [MCP](server/README.md#mcp) · [Server API](server/README.md) |
| **Learn more** | [Capabilities and limits](docs/what-memvine-does.md) · [Security](docs/security.md) · [Changelog](CHANGELOG.md) |
| **Project** | [Contributing](CONTRIBUTING.md) · [Report a security issue privately](SECURITY.md) · [Benchmark credits](benchmark/beam/NOTICE.md) · [MIT license](LICENSE) |

## System requirements

Requires Node.js 18+ on macOS 13+ or Linux with glibc 2.35+ (arm64 or x64). Allow about 800 MB for the local install.
