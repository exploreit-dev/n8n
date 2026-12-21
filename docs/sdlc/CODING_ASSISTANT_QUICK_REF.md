# Coding Assistant Quick Reference

Quick reference for implementing framework features.

## Finding & Evaluating Issues

```bash
# List all framework issues
gh issue list -R <org>/<repo> \
  --search 'in:body "<!-- exploreit-sdlc:sdlc_v1:"' \
  --state open \
  --json number,title,url

# View specific issue
gh issue view <num> -R <org>/<repo> --json number,title,body,labels,url

# Find associated branch
git branch -r | grep 'feature/issue-<num>'

# Find associated PR
gh pr list -R <org>/<repo> --head feature/issue-<num>-*
```

## Working with Branches & PRs

```bash
# Checkout feature branch
git checkout feature/issue-<num>-<slugified-title>
git pull origin main

# View PR details
gh pr view <pr-num> -R <org>/<repo> --json title,body,headRefName,state,url

# Update PR
gh pr comment <pr-num> -R <org>/<repo> --body "Progress update..."
gh pr ready <pr-num> -R <org>/<repo>

# Check CI status
gh pr checks <pr-num> -R <org>/<repo>
```

## Implementation Checklist

### Before Starting

- [ ] Read issue thoroughly
- [ ] Understand repository structure
- [ ] Check for dependencies
- [ ] Review similar implementations

### During Implementation

- [ ] Break into atomic tasks
- [ ] Follow project conventions
- [ ] Write tests (if applicable)
- [ ] Commit incrementally
- [ ] Update PR with progress

### Before Completing

- [ ] All requirements met
- [ ] Tests pass locally
- [ ] CI checks pass
- [ ] Documentation updated
- [ ] PR description complete

## Review & Evaluation

### Evaluate Completeness

```bash
# Get issue and PR details
gh issue view <num> -R <org>/<repo>
gh pr view <pr-num> -R <org>/<repo>

# Check branch changes
git checkout feature/issue-<num>-*
git diff origin/main --name-status
git log --oneline origin/main..HEAD
```

### Evaluation Checklist

- [ ] All explicit requirements addressed
- [ ] All implicit requirements identified
- [ ] Code quality verified
- [ ] Tests written and passing
- [ ] Documentation updated
- [ ] CI/CD updated (if needed)

### Document Findings

- Create/update evaluation in branch README
- Update PR description with status
- Note gaps and recommendations

## Common Task Patterns

### CI/CD Feature

- Modify `.github/workflows/*.yml`
- Add required checks
- Configure parallelization
- Test pipeline

### Testing Feature

- Select framework
- Configure test runner
- Set up coverage
- Add CI integration
- Write example tests

### Documentation Feature

- Review existing docs
- Create missing docs
- Set up doc structure
- Update README

### Security Feature

- Configure Dependabot
- Set up security scanning
- Configure update cadence
- Document process

## Commit Message Format

```text
feat: <description> (#<issue-num>)
fix: <description> (#<issue-num>)
docs: <description> (#<issue-num>)
test: <description> (#<issue-num>)
```

## PR Description Template

```markdown
Implements #<issue-num>

<issue-url>

## Description
<summary of implementation>

## Changes
- [x] Task 1
- [x] Task 2
- [ ] Task 3

## Testing
<how to test>

## Checklist
- [ ] Requirements from issue #<num> implemented
- [ ] Tests added/updated
- [ ] Documentation updated
- [ ] Ready for review
```

## Quick Commands

```bash
# Get issue number from branch name
echo "feature/issue-4-changelog" | grep -oP 'issue-\K\d+'

# Get PR number from branch
gh pr list -R <org>/<repo> --head feature/issue-<num>-* --json number -q '.[0].number'

# Check if feature is complete
gh issue view <num> -R <org>/<repo> --json state,closedAt
gh pr view <pr-num> -R <org>/<repo> --json state,mergedAt
```

---

**Full Guide**: See `docs/sdlc/CODING_ASSISTANT_GUIDE.md` for detailed instructions.
