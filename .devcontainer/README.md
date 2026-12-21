# exploreit-dev DevContainer

This DevContainer configuration provides a complete development environment for
the exploreit-dev repository with all required tools pre-installed.

## Features

### Pre-installed Tools

- **Git** - Version control
- **GitHub CLI (`gh`)** - Repository management
- **Claude CLI** - Anthropic Claude AI CLI tool
- **Gemini CLI** - Google Gemini AI CLI tool
- **Python 3.11** - For pre-commit hooks and Python scripts
- **Node.js 20** - For markdownlint-cli
- **ShellCheck** - Shell script validation
- **yamllint** - YAML validation
- **markdownlint-cli** - Markdown linting
- **pre-commit** - Git hooks framework
- **black** - Python code formatter
- **ruff** - Python linter
- **isort** - Python import sorter
- **gitleaks** - Secret scanning (optional)

### VS Code Extensions

The DevContainer automatically installs recommended VS Code extensions:

- JSON support
- YAML support
- Docker support
- GitHub Pull Requests
- GitHub Copilot
- ShellCheck
- Markdown linting
- Python support
- Go support
- C# support
- Elixir support

## Usage

### Opening in DevContainer

1. **VS Code / Cursor**:
   - Open the repository in VS Code or Cursor
   - When prompted, click "Reopen in Container"
   - Or use Command Palette: "Dev Containers: Reopen in Container"

2. **GitHub Codespaces**:
   - Click "Code" > "Codespaces" > "Create codespace"
   - GitHub will build the DevContainer in the cloud

### Post-Creation Setup

The DevContainer automatically runs `scripts/setup_workspace.sh` after creation,
which:

- Installs pre-commit hooks
- Configures Git settings
- Sets up development environment

### Environment Variables

The DevContainer uses the following environment variables:

- `GITHUB_TOKEN` - GitHub authentication token (mounted from host)
- `ANTHROPIC_API_KEY` - Anthropic/Claude API key for Claude CLI
- `GOOGLE_API_KEY` - Google API key for Gemini CLI
- `GEMINI_API_KEY` - Alternative Gemini API key (if different from GOOGLE_API_KEY)

### SSH Keys

SSH keys from your host machine are automatically mounted to the container for
Git operations.

### CLI Authentication

The DevContainer automatically mounts configuration directories from your host
machine to preserve authentication state:

- **GitHub CLI**: `~/.config/gh/` - Preserves device code authentication
- **Claude CLI**: `~/.config/anthropic/` or `~/.anthropic/` - Preserves API key
  configuration
- **Gemini CLI**: `~/.config/gemini/` - Preserves API key configuration

**Alternative Authentication Methods:**

You can also authenticate using environment variables:

- Set `GITHUB_TOKEN` on your host (from `.env` file or environment)
- Set `ANTHROPIC_API_KEY` for Claude CLI
- Set `GOOGLE_API_KEY` or `GEMINI_API_KEY` for Gemini CLI

These environment variables are automatically passed through to the container.

## Development Workflow

1. **Open in DevContainer**: Reopen the workspace in the container
2. **Install Hooks**: Pre-commit hooks are installed automatically
3. **Develop**: All tools are available in the container
4. **Commit**: Pre-commit hooks run automatically

## Troubleshooting

### DevContainer Launch Issues

If the devcontainer fails to launch:

1. **Run Diagnostic Script** (recommended first step):

   ```bash
   ./scripts/diagnose_devcontainer.sh
   ```

   This will check Docker version, configuration, and common issues.

2. **Check Cursor IDE Specific Issues**:
   - See `docs/DEVCONTAINER_CURSOR_ISSUES.md` for known Cursor issues
   - Verify extension version >= 1.0.28
   - Check Docker version (Docker 29.x has known issues)

3. **Check Logs**:
   - Cursor: View → Output → Select "Dev Containers"
   - Look for specific error messages

4. **Verify Configuration**:
   - See `docs/DEVCONTAINER_CURSOR_FIXES_APPLIED.md` for applied fixes
   - Ensure user/path consistency in devcontainer.json

### Pre-commit Hooks Not Working

If pre-commit hooks fail:

1. Check that Python 3 is available: `python3 --version`
2. Reinstall hooks: `pre-commit install`
3. Run manually: `pre-commit run --all-files`

### CLI Authentication Troubleshooting

#### GitHub CLI

The devcontainer automatically mounts your host's GitHub CLI configuration, so if
you've authenticated on your host machine (e.g., via `gh auth login` with device
code), your authentication will be available in the container.

**Automatic Authentication Methods:**

1. **Device Code Authentication (Recommended)**:
   - Authenticate on host: `gh auth login`
   - The container will automatically use your host authentication via mounted config

2. **Environment Variable**:
   - Set `GITHUB_TOKEN` on host (from `.env` file or environment)
   - The container will automatically authenticate using the token

**Manual Authentication** (if needed):

- Run: `gh auth login` inside the container
- Or set `GITHUB_TOKEN` environment variable in the container

#### Claude CLI

The devcontainer automatically mounts your host's Claude CLI configuration
(`~/.config/anthropic/` or `~/.anthropic/`), preserving your authentication.

**Authentication Methods:**

1. **Config Mount (Recommended)**:
   - Configure Claude CLI on host (API key stored in config)
   - The container will automatically use your host configuration

2. **Environment Variable**:
   - Set `ANTHROPIC_API_KEY` on host (from `.env` file or environment)
   - The container will automatically use the API key

**Manual Setup** (if needed):

- Set `ANTHROPIC_API_KEY` environment variable in the container
- Or configure Claude CLI inside the container

#### Gemini CLI

The devcontainer automatically mounts your host's Gemini CLI configuration
(`~/.config/gemini/`), preserving your authentication.

**Authentication Methods:**

1. **Config Mount (Recommended)**:
   - Configure Gemini CLI on host (API key stored in config)
   - The container will automatically use your host configuration

2. **Environment Variable**:
   - Set `GOOGLE_API_KEY` or `GEMINI_API_KEY` on host (from `.env` file or
     environment)
   - The container will automatically use the API key

**Manual Setup** (if needed):

- Set `GOOGLE_API_KEY` or `GEMINI_API_KEY` environment variable in the container
- Or configure Gemini CLI inside the container

### Docker-in-Docker

If you need Docker inside the container:

- The DevContainer includes Docker-in-Docker feature
- Docker commands work inside the container

## Customization

To customize the DevContainer:

1. **Add tools**: Edit `.devcontainer/Dockerfile`
2. **Add extensions**: Edit `.devcontainer/devcontainer.json`
3. **Change settings**: Edit VS Code settings in `devcontainer.json`

## Related Documentation

- [DevContainer Guide](../templates/repo/docker/docs/DEVCONTAINER_GUIDE.md)
- [Docker Best Practices](../templates/repo/docker/docs/DOCKER_BEST_PRACTICES.md)
- [Workspace Setup](../scripts/setup_workspace.sh)
