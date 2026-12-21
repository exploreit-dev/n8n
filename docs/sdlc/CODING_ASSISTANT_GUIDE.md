# Coding Assistant Guide: Framework Feature Implementation

This guide provides instructions for AI coding assistants (like Claude,
ChatGPT, etc.) to evaluate, plan, and implement SDLC framework features in
repositories.

## Table of Contents

1. [Overview](#overview)
2. [Finding Framework Issues](#finding-framework-issues)
3. [Evaluating Framework Features](#evaluating-framework-features)
4. [Task Breakdown & Planning](#task-breakdown--planning)
5. [Working with Feature Branches & PRs](#working-with-feature-branches--prs)
6. [Implementation Workflow](#implementation-workflow)
7. [Review & Evaluation Process](#review--evaluation-process)
8. [Quality Checklist](#quality-checklist)
9. [Common Patterns](#common-patterns)

---

## Overview

### What are Framework Features?

Framework features are standardized SDLC requirements that are
automatically created in repositories via the `setup_project_from_template.sh`
script. Each feature:

- Has a GitHub issue with a marker: `<!-- exploreit-sdlc:sdlc_v1:<key> -->`
- Has an associated feature branch: `feature/issue-<num>-<slugified-title>`
- Has a PR linking the branch to `main`
- Is tracked in the repository's SDLC project

### Your Role as a Coding Assistant

When asked to implement a framework feature, you should:

1. **Evaluate** the feature requirements from the issue
2. **Break down** the feature into actionable tasks
3. **Plan** the implementation approach
4. **Implement** the feature incrementally
5. **Verify** completeness against the requirements
6. **Update** documentation and PR status

---

## Finding Framework Issues

### Method 1: Via GitHub CLI

```bash
# List all framework issues
gh issue list -R <org>/<repo> \
  --search 'in:body "<!-- exploreit-sdlc:sdlc_v1:"' \
  --state open \
  --json number,title,url,body

# View a specific issue
gh issue view <number> -R <org>/<repo> --json number,title,body,labels,url
```

### Method 2: Via GitHub Web UI

1. Go to the repository's Issues page
2. Search for: `in:body "<!-- exploreit-sdlc:sdlc_v1:"`
3. Filter by state: `is:open`

### Method 3: Via Feature Branches

```bash
# List all feature branches
git branch -r | grep 'feature/issue-'

# Checkout a feature branch
git checkout feature/issue-<num>-<slugified-title>

# View associated PR
gh pr list -R <org>/<repo> --head feature/issue-<num>-<slugified-title>
```

### Identifying Framework Issues

Framework issues have:

- **Marker in body**: `<!-- exploreit-sdlc:sdlc_v1:<key> -->`
- **Labels**: Typically include `onboarding`, `initiative`, `feature`,
  `testing`, `documentation`, `ci-cd`, `security`, etc.
- **Branch**: `feature/issue-<num>-<slugified-title>`
- **PR**: Links branch to `main` with title format: `<Issue Title> (#<num>)`

---

## Evaluating Framework Features

### Step 1: Read the Issue

```bash
# Get full issue details
ISSUE_NUM=<number>
gh issue view $ISSUE_NUM -R <org>/<repo> --json number,title,body,labels,url
```

**Key Information to Extract:**

- **Title**: What the feature is called
- **Body**: Requirements, bullet points, acceptance criteria
- **Labels**: Context (e.g., `testing`, `ci-cd`, `documentation`)
- **Dependencies**: Check if other issues must be completed first

### Step 2: Understand the Context

**Check the Repository:**

```bash
# Repository type/stack
ls -la | grep -E '(package.json|go.mod|Cargo.toml|requirements.txt|*.csproj)'

# Existing structure
tree -L 2 -I 'node_modules|.git'  # or find . -maxdepth 2 -type d

# Current CI/CD setup
ls -la .github/workflows/
cat .github/workflows/*.yml 2>/dev/null | head -50
```

**Review Related Files:**

- `README.md` - Project overview
- `.github/workflows/` - Existing CI/CD
- `docs/` - Existing documentation
- `tests/` or `*_test.go` or `test_*.py` - Existing test patterns

### Step 3: Identify Dependencies

**Check for blocking issues:**

```bash
# Find issues that might block this one
gh issue list -R <org>/<repo> --state open --label "blocked" --json number,title

# Check if this issue blocks others
gh issue view $ISSUE_NUM -R <org>/<repo> --json body | grep -i "block\|depend"
```

**Common dependency patterns:**

- **Onboarding** → Must be done first
- **CI/CD** → Often needed before testing features
- **Documentation** → Can be done in parallel
- **Testing** → Requires CI/CD to be set up

---

## Task Breakdown & Planning

### Step 1: Parse Requirements

From the issue body, extract:

- **Explicit requirements** (bullet points, numbered lists)
- **Implicit requirements** (inferred from labels/context)
- **Acceptance criteria** (if stated)

**Example: "🧪 Unit testing baseline"**

**Explicit:**

- Framework selection
- Coverage target
- CI enforcement

**Implicit (from context):**

- Test directory structure
- Test runner configuration
- Coverage reporting setup
- Integration with existing CI

### Step 2: Create Task List

Break down into **atomic, testable tasks**:

```markdown
## Task Breakdown for "🧪 Unit testing baseline"

### 1. Framework Selection & Setup
- [ ] Identify project stack (Python/Go/.NET/etc.)
- [ ] Select appropriate testing framework
- [ ] Install/configure testing framework
- [ ] Create test directory structure

### 2. Coverage Configuration
- [ ] Configure coverage tool
- [ ] Set coverage target (e.g., 80%)
- [ ] Add coverage reporting to CI
- [ ] Create coverage badge (optional)

### 3. CI Integration
- [ ] Add test step to CI workflow
- [ ] Configure coverage reporting in CI
- [ ] Set coverage threshold enforcement
- [ ] Test CI pipeline

### 4. Documentation
- [ ] Update README with testing instructions
- [ ] Document coverage target
- [ ] Add examples/test patterns
```

### Step 3: Prioritize Tasks

**Priority Order:**

1. **Foundation** (setup, configuration)
2. **Core functionality** (main feature)
3. **Integration** (CI/CD, tooling)
4. **Documentation** (docs, examples)
5. **Polish** (optimization, cleanup)

### Step 4: Estimate Complexity

For each task, estimate:

- **Simple** (< 30 min): Configuration, file creation
- **Medium** (30 min - 2 hours): Implementation, integration
- **Complex** (2+ hours): Architecture changes, major refactoring

---

## Working with Feature Branches & PRs

### Step 1: Locate the Branch and PR

```bash
# Find the branch for an issue
ISSUE_NUM=<number>
git fetch origin
git branch -r | grep "feature/issue-$ISSUE_NUM-"

# Find the PR for an issue (PRs may not be numbered sequentially)
gh pr list -R <org>/<repo> --search "issue #$ISSUE_NUM" --json number,title,headRefName,state

# Or find PR by branch name pattern
gh pr list -R <org>/<repo> --head "feature/issue-$ISSUE_NUM-*" --json number,title,headRefName,state

# Note: PR numbers may not match issue numbers (e.g., Issue #1 → PR #38)
```

### Step 2: Checkout and Update

```bash
# Checkout the feature branch
git checkout feature/issue-<num>-<slugified-title>

# Ensure it's up to date
git pull origin main  # or rebase if preferred
git merge origin/main
```

### Step 3: Review the PR

```bash
# View PR details
gh pr view <pr-number> -R <org>/<repo> --json title,body,headRefName,baseRefName,url,state

# Check PR status
gh pr checks <pr-number> -R <org>/<repo>
```

**PR Information:**

- **Title**: Should match issue title with `(#<num>)`
- **Body**: Should include "Implements #<num>" and issue URL
- **State**: `OPEN`, `MERGED`, `CLOSED`
- **Checks**: CI status, review status

### Step 4: Update PR as You Work

**When starting work:**

```bash
# Add a comment to the PR
gh pr comment <pr-number> -R <org>/<repo> \
  --body "Starting implementation. Breaking down into tasks..."
```

**When making progress:**

```bash
# Update PR description with progress
gh pr edit <pr-number> -R <org>/<repo> \
  --body "$(gh pr view <pr-number> -R <org>/<repo> --json body -q '.body')

## Progress Update
- [x] Task 1 completed
- [x] Task 2 completed
- [ ] Task 3 in progress
"
```

**When completing:**

```bash
# Mark PR as ready for review
gh pr ready <pr-number> -R <org>/<repo>

# Or request review
gh pr review <pr-number> -R <org>/<repo> --approve --body "Implementation complete"
```

---

## Implementation Workflow

### Phase 1: Preparation

1. **Read the issue thoroughly**

   ```bash
   gh issue view <num> -R <org>/<repo>
   ```

2. **Checkout the feature branch**

   ```bash
   git checkout feature/issue-<num>-<slugified-title>
   git pull origin main
   ```

3. **Review existing codebase**
   - Understand project structure
   - Identify similar patterns
   - Check for existing implementations

4. **Create implementation plan**
   - Break into tasks (see above)
   - Identify files to create/modify
   - Plan test approach

### Phase 2: Implementation

**For each task:**

1. **Create/modify files**
   - Follow existing code style
   - Use project conventions
   - Add appropriate comments

2. **Write tests** (if applicable)
   - Unit tests for new functions
   - Integration tests for workflows
   - Update existing tests if needed

3. **Update documentation**
   - README.md if needed
   - Inline code comments
   - Architecture docs if significant

4. **Commit incrementally**

   ```bash
   git add <files>
   git commit -m "feat: <task description> (#<issue-num>)"
   ```

### Phase 3: Verification

1. **Run tests locally**

   ```bash
   # Example commands (adjust for project stack)
   npm test          # Node.js
   go test ./...     # Go
   pytest            # Python
   dotnet test       # .NET
   ```

2. **Check CI locally** (if possible)

   ```bash
   # Run linters, formatters
   npm run lint
   go fmt ./...
   black .
   ```

3. **Verify requirements met**
   - Review issue body checklist
   - Ensure all bullet points addressed
   - Check implicit requirements

### Phase 4: Completion

1. **Update PR description**
   - Mark all checklist items complete
   - Add implementation summary
   - Note any deviations/decisions

2. **Push changes**

   ```bash
   git push origin feature/issue-<num>-<slugified-title>
   ```

3. **Verify CI passes**

   ```bash
   gh pr checks <pr-number> -R <org>/<repo>
   ```

4. **Request review** (if needed)

   ```bash
   gh pr ready <pr-number> -R <org>/<repo>
   ```

---

## Review & Evaluation Process

### When to Review

Review implementation completeness:

- **Before marking PR as ready** - Ensure all requirements met
- **After significant changes** - Verify nothing was missed
- **When requested** - User asks for evaluation
- **Periodically** - Check progress on long-running features

### Step 1: Gather Context

```bash
# Get issue details
ISSUE_NUM=<number>
gh issue view $ISSUE_NUM -R <org>/<repo> --json number,title,body,labels,url

# Get PR details
gh pr list -R <org>/<repo> --head feature/issue-$ISSUE_NUM-* --json number,title,headRefName,state,url

# Checkout branch
git checkout feature/issue-$ISSUE_NUM-<slugified-title>
git pull origin main
```

### Step 2: Extract Requirements

**From Issue Body:**

- Parse explicit requirements (bullet points, numbered lists)
- Identify implicit requirements (from labels, context)
- Note acceptance criteria (if stated)
- Check for dependencies on other issues

**Example Parsing:**

```markdown
Issue: "🧭 Repository onboarding"
Body: "Includes:
- Repo hygiene
- CI enablement
- SDLC alignment
- Documentation baseline"

Requirements:
1. Repo hygiene (explicit)
2. CI enablement (explicit)
3. SDLC alignment (explicit)
4. Documentation baseline (explicit)
```

### Step 3: Evaluate Current State

**Check Branch Contents:**

```bash
# See what's changed
git diff origin/main --name-status

# Review commits
git log --oneline origin/main..HEAD

# Check file contents
git diff origin/main
```

**Evaluate Each Requirement:**

For each requirement, check:

- [ ] **Implemented**: Code/files exist
- [ ] **Complete**: Meets the requirement fully
- [ ] **Tested**: Has tests or validation
- [ ] **Documented**: Documented appropriately

**Example Evaluation:**

```markdown
## Requirement: CI Enablement

### Current State:
- ✅ Basic CI workflow exists (.github/workflows/seed_ci.yml)
- ⚠️ CI is minimal (just echo statement)
- ❌ No linting/formatting checks
- ❌ No security scanning
- ❌ No test automation

### Gaps:
1. Need linting (shellcheck, yamllint, markdownlint)
2. Need formatting checks
3. Need security scanning (CodeQL, Dependabot)
4. Need test automation

### Status: ⚠️ PARTIALLY COMPLETE (25%)
```

### Step 4: Document Findings

Create or update evaluation document:

```markdown
# Implementation Evaluation: Issue #<num>

## Requirements Analysis
[List requirements from issue]

## Implementation Status
[For each requirement:]
- ✅ Complete
- ⚠️ Partial
- ❌ Missing

## Gaps Identified
[List specific gaps with priority]

## Recommendations
[Action items to complete implementation]
```

### Step 5: Update PR and Issue

**Update PR Description:**

```bash
# Add evaluation section to PR
gh pr edit <pr-num> -R <org>/<repo> \
  --body "$(gh pr view <pr-num> -R <org>/<repo> --json body -q '.body')

## Implementation Evaluation

### Status: ⚠️ PARTIALLY COMPLETE

**Completed:**
- [x] Requirement 1
- [x] Requirement 2

**In Progress:**
- [ ] Requirement 3 (50% complete)

**Gaps:**
- Requirement 4 not started
"
```

**Comment on Issue (if needed):**

```bash
gh issue comment <issue-num> -R <org>/<repo> \
  --body "Evaluation complete. See PR #<pr-num> for details."
```

### Step 6: Iterative Enhancement

**After Review:**

1. **Update Guide** - Add learnings to guide
2. **Document Patterns** - Note common gaps/patterns
3. **Improve Process** - Refine evaluation checklist
4. **Share Findings** - Update PR/issue with results

### Evaluation Checklist Template

```markdown
## Implementation Evaluation Checklist

### Requirements Coverage
- [ ] All explicit requirements addressed
- [ ] All implicit requirements identified and addressed
- [ ] Dependencies resolved
- [ ] Acceptance criteria met

### Code Quality
- [ ] Code follows project conventions
- [ ] No linter errors
- [ ] Appropriate error handling
- [ ] Code is maintainable

### Testing
- [ ] Tests written (if applicable)
- [ ] Tests pass
- [ ] Coverage adequate

### Documentation
- [ ] README updated
- [ ] Code documented
- [ ] Architecture documented (if significant)

### CI/CD
- [ ] CI updated (if needed)
- [ ] CI passes
- [ ] No breaking changes

### Completeness Score
- **Complete**: 100% - All requirements met, ready to merge
- **Near Complete**: 80-99% - Minor gaps, can merge with follow-up
- **Partial**: 50-79% - Significant gaps, needs more work
- **Incomplete**: <50% - Major gaps, not ready
```

### Common Evaluation Patterns

**Pattern 1: "Onboarding" Issues**

- Often require multiple components (CI, docs, structure)
- Check for completeness across all areas
- Verify integration between components

**Pattern 2: "Feature" Issues**

- Focus on functional completeness
- Verify edge cases handled
- Check for proper error handling

**Pattern 3: "Documentation" Issues**

- Verify all sections complete
- Check for examples
- Ensure accuracy and clarity

**Pattern 4: "CI/CD" Issues**

- Verify all checks configured
- Test pipeline locally if possible
- Check for proper failure handling

---

## Quality Checklist

Before marking a feature as complete, verify:

### Functionality

- [ ] All explicit requirements from issue implemented
- [ ] All implicit requirements addressed
- [ ] Feature works as expected
- [ ] Edge cases handled

### Code Quality

- [ ] Code follows project style guide
- [ ] No linter errors/warnings
- [ ] Appropriate error handling
- [ ] Code is maintainable

### Testing

- [ ] Tests written (if applicable)
- [ ] Tests pass locally
- [ ] Coverage meets target (if specified)
- [ ] Integration tests updated (if needed)

### Documentation

- [ ] README updated (if needed)
- [ ] Code comments added
- [ ] Architecture docs updated (if significant)
- [ ] Examples provided (if applicable)

### CI/CD

- [ ] CI pipeline updated (if needed)
- [ ] CI checks pass
- [ ] No breaking changes (or documented)

### PR Status

- [ ] PR description updated
- [ ] Checklist in PR completed
- [ ] Issue linked correctly
- [ ] Ready for review

---

## Common Patterns

### Pattern 1: CI/CD Feature

**Example**: "🔁 CI pipeline hardening"

**Typical tasks:**

1. Review existing `.github/workflows/*.yml`
2. Add required checks
3. Configure parallelization
4. Set fail-fast rules
5. Test pipeline

**Files typically modified:**

- `.github/workflows/*.yml`
- `README.md` (CI status badges)

### Pattern 2: Testing Feature

**Example**: "🧪 Unit testing baseline"

**Typical tasks:**

1. Select framework
2. Configure test runner
3. Set up coverage
4. Add CI integration
5. Write example tests

**Files typically created:**

- `tests/` or `*_test.go` or `test_*.py`
- `.coveragerc` or `coverage.yml`
- `docs/testing.md` (optional)

### Pattern 3: Documentation Feature

**Example**: "📘 Documentation baseline"

**Typical tasks:**

1. Review existing docs
2. Create missing docs
3. Set up doc structure
4. Add ADR template (if needed)
5. Update README

**Files typically created:**

- `docs/architecture.md`
- `docs/adr/` (Architecture Decision Records)
- `docs/api.md` (if applicable)

### Pattern 4: Security Feature

**Example**: "🔐 Dependency & vulnerability management"

**Typical tasks:**

1. Configure Dependabot
2. Set up security scanning
3. Configure update cadence
4. Add security policies
5. Document process

**Files typically created:**

- `.github/dependabot.yml`
- `.github/security.md` (if needed)
- `docs/security.md`

---

## Example: Complete Workflow

### Scenario: Implement "🧾 Changelog automation"

**Step 1: Evaluate**

```bash
gh issue view 4 -R exploreit-dev/exploreit-dev
# Issue #4: 🧾 Changelog automation
# Requirements:
# - CHANGELOG.md
# - Conventional commits (or equivalent)
# - Release notes generation
```

**Step 2: Plan**

```markdown
Tasks:
1. Create CHANGELOG.md with format
2. Configure conventional commits (commitlint or similar)
3. Set up automated changelog generation
4. Integrate with release workflow
5. Document usage
```

**Step 3: Implement**

```bash
git checkout feature/issue-4-changelog-automation

# Create CHANGELOG.md
cat > CHANGELOG.md <<EOF
# Changelog
...
EOF

# Add commitlint config
# Add changelog generation script
# Update release workflow
# Update README

git add .
git commit -m "feat: add changelog automation (#4)"
git push
```

**Step 4: Verify**

- [x] CHANGELOG.md created
- [x] Conventional commits configured
- [x] Release notes generation works
- [x] CI updated
- [x] Documentation updated

**Step 5: Complete**

```bash
gh pr comment 47 -R exploreit-dev/exploreit-dev \
  --body "Implementation complete. All requirements met."
gh pr ready 47 -R exploreit-dev/exploreit-dev
```

---

## Tips for Coding Assistants

1. **Always read the full issue** before starting
2. **Check existing patterns** in the codebase first
3. **Break down into small tasks** - easier to verify
4. **Commit incrementally** - easier to review and rollback
5. **Update PR as you go** - keeps stakeholders informed
6. **Test locally first** - don't rely only on CI
7. **Follow project conventions** - consistency matters
8. **Document decisions** - especially if deviating from requirements
9. **Ask for clarification** if requirements are ambiguous
10. **Verify completeness** against the issue checklist

---

## Quick Reference Commands

```bash
# Find framework issues
gh issue list -R <org>/<repo> --search 'in:body "<!-- exploreit-sdlc:sdlc_v1:"' --state open

# View issue details
gh issue view <num> -R <org>/<repo>

# Find feature branch
git branch -r | grep 'feature/issue-<num>'

# Checkout branch
git checkout feature/issue-<num>-<slugified-title>

# View PR
gh pr list -R <org>/<repo> --head feature/issue-<num>-<slugified-title>
gh pr view <pr-num> -R <org>/<repo>

# Update PR
gh pr comment <pr-num> -R <org>/<repo> --body "Update message"
gh pr ready <pr-num> -R <org>/<repo>

# Check CI status
gh pr checks <pr-num> -R <org>/<repo>
```

---

## Additional Resources

- **SDLC Templates**: `scripts/init_org/templates/project/sdlc_v1/`
- **PRD Template**: `docs/sdlc/PRD_TEMPLATE.md`
- **ADR Template**: `docs/sdlc/ADR_TEMPLATE.md`
- **Release Checklist**: `docs/sdlc/RELEASE_CHECKLIST.md`
- **Repo Standards**: `docs/standards/REPO_STANDARDS.md`

---

**Last Updated**: 2024
**Version**: 1.0
