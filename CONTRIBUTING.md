# Contributing to iPad Bridge

iPad Bridge is a Python 3 + PySide6 application for streaming a Linux desktop to an iPad as a secondary display. Read this before opening a pull request.

## Table of Contents

- [Development Environment Setup](#development-environment-setup)
- [Running Tests](#running-tests)
- [Code Style](#code-style)
- [Commit Conventions](#commit-conventions)
- [Pull Request Process](#pull-request-process)
- [Architecture and Decisions](#architecture-and-decisions)

## Development Environment Setup

### Prerequisites

- Python 3.8 or later
- Git
- pip and venv

### Initial Setup

Clone the repository and set up the virtual environment:

```bash
git clone https://github.com/vex/ipad-bridge.git
cd ipad-bridge
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
```

### Install Dependencies

Install the core application dependencies (PySide6):

```bash
pip install PySide6
```

Install development and test dependencies:

```bash
pip install -r requirements-test.txt
```

The project uses pytest for testing and optionally linting tools for code quality.

### Verify Setup

Verify your setup by running the test suite:

```bash
.venv/bin/python -m pytest tests/ -q
```

You should see all tests pass. Currently there are 198 tests.

## Running Tests

### Run All Tests

```bash
.venv/bin/python -m pytest tests/ -q
```

For verbose output:

```bash
.venv/bin/python -m pytest tests/ -v
```

### Run Specific Test File

```bash
.venv/bin/python -m pytest tests/test_telemetry_collectors.py -v
```

### Run Tests Matching a Pattern

```bash
.venv/bin/python -m pytest tests/ -k "pattern" -v
```

### Test Configuration

Test settings are in `pytest.ini`:
- Tests are discovered in the `tests/` directory
- Test files follow the `test_*.py` naming convention
- Test classes follow the `Test*` naming convention
- Test functions follow the `test_*` naming convention

## Code Style

### Guidelines

- **Type Hints**: Use type hints for function parameters and return types. This improves code clarity and enables static type checking.

```python
def process_config(config: Dict[str, Any]) -> Optional[str]:
    """Process configuration and return result."""
    ...
```

- **Docstrings**: Include module-level and function-level docstrings. Use the Google/NumPy style format.

```python
"""Network management: NetworkManager profiles and firewall rules."""

def get_profile(name: str) -> Optional[NetworkProfile]:
    """Retrieve a network profile by name.
    
    Args:
        name: The connection profile name.
        
    Returns:
        The NetworkProfile if found, None otherwise.
    """
    ...
```

- **Dataclasses**: Use `@dataclass` for structured data. This is preferred over plain classes for data containers.

```python
from dataclasses import dataclass

@dataclass
class NetworkProfile:
    """NetworkManager connection profile."""
    name: str
    interface: str
    type: str
    uuid: Optional[str] = None
```

- **Line Length**: Keep lines reasonably readable. While there's no strict hard limit, prefer clarity.

- **Imports**: Organize imports in this order:
  1. Standard library
  2. Third-party packages (PySide6, etc.)
  3. Local application imports

- **Naming**: 
  - Classes: `PascalCase`
  - Functions and variables: `snake_case`
  - Constants: `UPPER_SNAKE_CASE`

### Code Quality

While the project does not mandate specific linters, we recommend:

- Using an IDE with Python language server support (VSCode with Pylance, PyCharm)
- Running mypy for type checking: `mypy app/`
- Using black for formatting consistency (optional): `black app/ tests/`

## Commit Conventions

We follow a simple, semantic commit message convention to keep history clear and meaningful.

### Format

```
<type>: <subject>

<body>

<references>
```

### Type

Use one of:

- **feat**: A new feature or capability
- **fix**: A bug fix
- **test**: Adding or updating tests
- **docs**: Documentation changes (including docstrings, README, CONTRIBUTING)
- **refactor**: Code refactoring without feature changes
- **perf**: Performance improvements
- **chore**: Build, tooling, dependency updates (no code/test changes)

### Subject

- Imperative mood ("add" not "added" or "adds")
- Do not capitalize first letter
- Do not end with a period
- Maximum 50 characters
- Specific and descriptive

### Body (Optional)

- Explain **what** and **why**, not how
- Wrap at 72 characters
- Use imperative mood
- Reference related issues or discussions

### References (Optional)

- Mention issue numbers: `Fixes #123` or `Related to #456`
- Include any context needed for understanding

### Examples

```
feat: add telemetry collectors for latency and traffic

Implement latency and traffic collectors that measure
network conditions during streaming. Latency uses ICMP
ping, traffic uses iptables counters. Both follow the
measurement patterns in D6 (telemetry honesty).

Fixes #42
```

```
fix: strip ANSI escape codes from kscreen output

The parser was failing on systems with colorized kscreen
output. Add regex stripping in the display module.
```

```
test: add comprehensive connection probe tests

Add fixtures for device status parsing and test all
candidate detection paths from real hardware output.
```

## Pull Request Process

### Before You Start

1. **Create a branch** from `master`:
   ```bash
   git checkout master
   git pull origin master
   git checkout -b feature/your-feature-name
   ```

2. **Keep branches focused**: Each branch should address a single concern (feature, fix, or refactor).

3. **Consult DECISIONS.md**: Before making architectural decisions, review `DECISIONS.md` to understand the existing decisions (D1–D9) that guide this project. If your work challenges a decision, discuss it first.

### During Development

1. **Write tests first (or alongside)**: Follow a test-driven approach where possible.

2. **Commit frequently** with semantic messages as described above.

3. **Keep the branch up to date**:
   ```bash
   git fetch origin
   git rebase origin/master
   ```

4. **Run tests locally** before pushing:
   ```bash
   .venv/bin/python -m pytest tests/ -q
   ```

### Submitting a Pull Request

1. **Push your branch**:
   ```bash
   git push origin feature/your-feature-name
   ```

2. **Open a PR** with:
   - Clear title summarizing the change
   - Description explaining the motivation, design, and testing
   - Reference to related issues

3. **Enable CI**: The project may run automated tests on PR. All tests must pass.

4. **Address feedback**: Respond to review comments and push fixes to the same branch (they appear in the PR automatically).

5. **Merge strategy**: When merging, use `git merge --no-ff` to preserve branch history:
   ```bash
   git checkout master
   git pull origin master
   git merge --no-ff feature/your-feature-name
   git push origin master
   ```

   If you do not have merge permissions, the maintainer will handle this.

### Git Discipline (D9)

**Important**: Do not use destructive git operations on `master`:
- Never `git reset --hard` on master
- Never `git rebase` on master
- Never `git push --force` to master
- Always work on a branch and merge with `--no-ff`

This prevents accidental loss of committed work. See `DECISIONS.md` (D9) for the full rationale.

## Architecture and Decisions

The iPad Bridge project is guided by explicit architectural decisions documented in `DECISIONS.md`. Key decisions include:

- **D1**: Python 3 + PySide6 for native Qt/KDE Plasma integration
- **D2**: Privilege model using polkit helpers (never password prompts in the app)
- **D3**: Session detection via portal virtual output (not logs or sockets)
- **D4**: Virtual output at scale 1.0 to avoid cursor offset issues
- **D5**: Re-implement from reference projects, do not reuse their code
- **D6**: Telemetry honesty—every metric measured or marked unavailable
- **D7**: Information panel reuses extended KScreen layout
- **D8**: Input isolation limitations documented (Wayland/KWin constraints)
- **D9**: Git discipline—no destructive operations on shared branches

**Before proposing changes that affect architecture or design, please read `DECISIONS.md` carefully.** If your contribution challenges a decision, open an issue or discussion first to propose a change.

## Questions or Issues?

- Open an issue on GitHub for bugs or feature requests
- Review existing issues and pull requests before opening a new one
- For design questions, start a discussion before writing code

Thank you for contributing to iPad Bridge!
