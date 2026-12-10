# Installing the Oniesoft Auto-Pilot Plugin for Claude


The Auto-Pilot plugin connects Claude to the Oniesoft test automation platform. Once it's installed, Claude can generate, push, run and analyse your test cases. Setup takes about 10 minutes and works in the **Claude desktop app** or the **Claude Code CLI**. You add the public GitHub marketplace, install the plugin, then drop two downloaded files into your project folder. Each step below has a desktop app path and a CLI path; follow the one you use.

## Before you start

| You need | Why | How to get it |
| --- | --- | --- |
| Claude desktop app **or** Claude Code CLI | Runs Claude and the plugin | Desktop: [claude.ai/download](https://claude.ai/download) (Pro, Max, Team or Enterprise plan) · CLI: [install Claude Code](https://code.claude.com/docs/en/install) |
| uv | Starts the plugin's server and installs its Python dependencies | See below |
| Python 3.10 or newer | Runs the plugin's server | Installed automatically by uv on first run |
| Access to an Oniesoft project | The plugin works inside one platform project | Ask your Oniesoft administrator |

You need uv whichever app you use. Install it from a terminal (macOS: Terminal app; Windows: PowerShell):

```bash
# macOS / Linux
curl -LsSf https://astral.sh/uv/install.sh | sh
```

```powershell
# Windows (PowerShell)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Check it worked by opening a new terminal and running `uv --version`. If you use the desktop app, **quit and reopen it** after installing uv so it picks uv up.

CLI users only: install Claude Code with `curl -fsSL https://claude.ai/install.sh | bash` (macOS/Linux) or `irm https://claude.ai/install.ps1 | iex` (Windows PowerShell), then check with `claude --version`.

## Step 1 — Add the Oniesoft marketplace

The plugin is published through the **oniesoft** marketplace in a public GitHub repository, [os-auto-pilot/claude-plugin](https://github.com/os-auto-pilot/claude-plugin). You don't need a GitHub account or a token, and you only add the marketplace once per machine.

### In the Claude desktop app

1. Click **Customize** in the left sidebar.
2. Open the **Plugins** tab.
3. Click **Add** (the **+** button next to *Personal plugins*), then choose **Add marketplace**.
4. Choose **Add from a repository** and enter:

```
https://github.com/os-auto-pilot/claude-plugin
```

The short form `os-auto-pilot/claude-plugin` also works. The **oniesoft** marketplace now appears under Plugins.

If Claude refuses the repository, your organization limits which marketplaces can be added. Ask your Claude Team or Enterprise owner to allow `github.com/os-auto-pilot/claude-plugin`.

### In the Claude Code CLI

From a terminal:

```bash
claude plugin marketplace add https://github.com/os-auto-pilot/claude-plugin.git
```

Or inside a `claude` session: `/plugin marketplace add https://github.com/os-auto-pilot/claude-plugin.git`. Check it with `claude plugin marketplace list`; `oniesoft` should be listed.

## Step 2 — Install the plugin

Install **auto-pilot by Oniesoft** (`auto-pilot@oniesoft`). Choose **user** scope when asked, so the plugin is available in every project folder.

### In the Claude desktop app

The plugin works on files in your project folder, so install and use it from the **Code** tab:

1. Open the **Code** tab and start a **local** session. (Plugins don't load in cloud or WSL sessions.)
2. Click **+** next to the prompt box and choose **Add plugins**. If the menu shows **Plugins** instead, choose **Plugins → Browse plugins**.
3. Find **auto-pilot by Oniesoft** in the plugin browser and select it.
4. Choose a scope: **user** (recommended), project or local.

To use the plugin in **Cowork** as well, go to **Customize → Plugins → Discover**, select **auto-pilot by Oniesoft** and click **Add**.

### In the Claude Code CLI

```bash
claude plugin install auto-pilot@oniesoft --scope user
```

Or inside a `claude` session, run `/plugin install auto-pilot@oniesoft` and pick a scope.

The CLI and the desktop app's local Code sessions share the same plugin settings on your computer. A plugin installed at user scope in one appears in the other.

| Scope | Who gets the plugin |
| --- | --- |
| User (recommended) | You, in every project on this machine |
| Project | Everyone who opens this project folder (saved to `.claude/settings.json`, which you commit) |
| Local | Only you, only in this project folder |

### First start

The first session after install sets the plugin up automatically. uv downloads Python and the plugin's dependencies, which can take up to a minute. The plugin also registers its server with the Claude desktop app, so **quit and reopen the desktop app once** after that first session. CLI users can start a new `claude` session or run `/reload-plugins`.

## Step 3 — Download your project files

The platform gives you both files the plugin needs. You don't create or edit anything by hand.

1. In the Oniesoft platform, open the project (workspace) you want to test.
2. Click **Download config**. This downloads two files:
   - `config.json`: your company, project and user IDs, plus the platform URLs
   - `.env`: your personal API key
3. Move both files into one folder on your computer, for example `Documents/oniesoft-checkout-tests`. This is your project folder.

```
oniesoft-checkout-tests/
├── config.json
└── .env
```

4. Open that folder in Claude:
   - **Desktop app:** in the Code tab, click the project folder control under the prompt box and choose the folder.
   - **CLI:** `cd` into the folder and run `claude`.

Things to know:

- `.env` starts with a dot, so it's hidden in Finder (macOS: press **Cmd+Shift+.** to show it) and in File Explorer. It must be named exactly `.env`. Some browsers save it as `env` or `.env.txt`; rename it if that happens.
- `.env` holds your personal key. Never share it, send it in chat or commit it to git. If the folder is a git repository, add `.env` to `.gitignore`.
- To work on another Oniesoft project, download that project's files into a separate folder and open that folder instead.

## Step 4 — Check it works

With your project folder open in Claude, run these three checks.

- [ ] **The plugin is enabled.** Desktop app: click **+** next to the prompt box, choose **Plugins → Manage plugins**, and look for **auto-pilot by Oniesoft**. CLI: run `claude plugin list`.
- [ ] **The tools are loaded.** Ask Claude: *"List the available auto-pilot tools."* You should see tools such as `save_claude_test_cases`, `run_test_case` and `fetch_test_run_results`.
- [ ] **The platform answers.** Ask Claude: *"Show the projects assigned to me in Oniesoft."* If your projects appear, the downloaded `config.json` and `.env` are working.

Once all three pass, try a first workflow. Ask Claude to *"analyze requirements"* for a feature document, or to *"run test case \<name>"*.

## Updating and uninstalling

The oniesoft marketplace doesn't auto-update by default, so new plugin versions arrive only when you update.

| Task | Claude desktop app | Claude Code CLI |
| --- | --- | --- |
| Update to the latest version | Run the two CLI commands in a terminal, then quit and reopen the app | `claude plugin marketplace update oniesoft`, then `claude plugin update auto-pilot@oniesoft` |
| Turn on auto-update | — | In a `claude` session: `/plugin` → **Marketplaces** → **oniesoft** → **Enable auto-update** |
| Disable or uninstall | **+** next to the prompt box → **Plugins → Manage plugins** | `claude plugin disable auto-pilot@oniesoft` or `claude plugin uninstall auto-pilot@oniesoft` |
| Remove the marketplace | **Customize → Plugins**, open the marketplace's menu → **Remove** | `claude plugin marketplace remove oniesoft` |

Removing the marketplace also uninstalls the plugin. Neither action deletes your `config.json` or `.env`, so delete those yourself if you no longer need them.

## Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| Repository refused when adding the marketplace | Your organization restricts which marketplaces can be added | Ask your Claude Team or Enterprise owner to allow `github.com/os-auto-pilot/claude-plugin` |
| Adding the marketplace fails or times out | No network access to GitHub, or a typo in the URL | Check you can open [github.com/os-auto-pilot/claude-plugin](https://github.com/os-auto-pilot/claude-plugin) in a browser, then retry with the exact URL from Step 1 |
| auto-pilot isn't in the desktop plugin browser | Marketplace not added yet, or a cloud/WSL session | Do Step 1, then open a **local** session in the Code tab and try again |
| `/plugin isn't available in this environment` | `/plugin` commands don't run in the desktop app | Use the plugin browser: **+** next to the prompt box → **Add plugins** |
| `Plugin auto-pilot not found in marketplace oniesoft` (CLI) | Stale marketplace cache | `claude plugin marketplace update oniesoft`, then install again |
| `uv: command not found`, or the tools never appear | uv isn't installed, or the app started before uv was installed | Install uv, then quit and reopen the desktop app (or open a new terminal) |
| Tools still don't appear after a restart | Server setup failed | Start a new session and wait a minute. CLI: run `/mcp` to see the server's status and error |
| `no PLATFORM_API_KEY configured` | `.env` isn't in the open folder, or was saved under another name | Put the downloaded `.env` in the folder you opened, named exactly `.env` (Step 3) |
| `No project_id given and no default configured` | `config.json` isn't in the open folder | Put the downloaded `config.json` next to `.env` and reopen the folder |
| `401` on a tool call | API key expired or revoked | Click **Download config** again and replace both files |
| `403` on a tool call | Your key lacks a needed permission | Ask your Oniesoft administrator to check your role, then download the files again |
| Connection refused or timeout on tool calls | Platform not reachable from your machine | Check your network or VPN, and the URLs in `config.json` |

Still stuck? Send your Oniesoft administrator the exact error message, plus a screenshot of **Plugins → Manage plugins** (desktop app) or the output of `claude plugin list` (CLI). Never include the contents of `.env`.

More on Claude Code plugins: [Discover and install plugins](https://code.claude.com/docs/en/discover-plugins).
