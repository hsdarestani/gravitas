# Isolated developer browser preview

Cloudflare Pages builds only `preview/*` branches and the isolated base `preview/isolated-hosted`. Use a disposable preview branch for each task. Start from the isolated base, merge or cherry-pick application changes from your feature branch, then push. Find the branch-specific deployment in Cloudflare or the commit checks. Never merge preview-only infrastructure into the release branch.

This is the public frontend rendered with mock content, not a full-stack clone. No secrets, production/staging database, environment bindings, or custom domain are used. Forms and external network requests are blocked by the preview CSP. Do not enter real credentials. The normal application PR stays directed to `release/consolidated-staging` separately.
