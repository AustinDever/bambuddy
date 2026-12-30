# Custom Bambuddy deployment

This fork keeps `main` as an upstream mirror. Develop on feature branches and open pull requests into `custom-dev`. Merge tested changes from `custom-dev` into `custom` only after review. The custom workflow runs backend/frontend checks and builds the image for PRs, and publishes on pushes to either custom branch only after tests and a PostgreSQL 16 smoke test pass.

## Images

- `ghcr.io/austindever/bambuddy-custom:dev`: latest successful development image.
- `ghcr.io/austindever/bambuddy-custom:stable`: latest successful approved production image.
- `ghcr.io/austindever/bambuddy-custom:sha-<full-commit-sha>`: commit-specific tag. Pin the registry digest for immutable deployment.

GitHub Packages may make the package private initially. Enable public visibility if desired, or authenticate the deployment host using a token with read:packages access. Do not store credentials in source control.

Enable GitHub Actions on the fork if needed. Disable unrelated inherited workflows via the Actions UI, particularly upstream cleanup, Windows installer, repository statistics and issue maintenance. Do not configure the upstream's publishing or cleanup secrets. Use the dedicated Custom CI and container workflow instead.

## Deployment on the existing LXC

Keep the existing external Compose override, database, named volumes and environment. Before first registry deployment, create a full backup and retain the baseline image.

1. Set BAMBUDDY_IMAGE in /opt/bambuddy-config/.env to the selected image tag or digest.
2. Keep pull_policy: never in the override; explicitly pull the chosen image before starting it.
3. Run docker pull <chosen-image>, then bambuddy-compose up -d --no-build.
4. Verify bambuddy-compose ps and bambuddy-compose logs --tail=100 bambuddy.

Do not use the official image or in-app upstream update flow for this fork. Do not deploy the dev channel against production data without a backup. Use an isolated development instance with separate database, volumes and ports and no live printer control.

## Upstream releases

Fetch upstream tags, create a temporary branch from custom-dev, merge a verified stable release tag, resolve conflicts and open a PR. Test against development data. Promote to custom with a separate PR after successful testing. Never force reset custom branches to upstream.

## Rollback

Keep the previous successful image and a matching pre-upgrade database/application backup. Change BAMBUDDY_IMAGE back to that image and start with --no-build; restore the matching backup if the database schema is not backward compatible. Do not delete named volumes.
