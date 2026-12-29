# Staging self-service releases

Application changes are integrated through pull requests targeting `release/consolidated-staging`. Keep the branch up to date and wait for the required Platform CI and public browser checks before merging. Authorized collaborators can merge a passing change; the integrated Staging workflow runs its full validation and deploys to the dedicated Staging environment without a separate owner review.

Verify the successful deployment receipt in Actions and check https://staging.graviquest.com/api/health/. If validation or deployment fails, inspect the run rather than bypassing checks. Production and root-reviewed infrastructure changes remain owner-controlled; this process does not deploy Production.
