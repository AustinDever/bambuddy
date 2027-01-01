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


## Custom roadmap validation checkpoint

The completed custom-dev development image currently verified by push CI is:

`ghcr.io/austindever/bambuddy-custom@sha256:0e713547a529df41f6b2cd1b05ba30c879ede1904d5da38614322543cc75e1b5`

This digest includes catalog and stock history, profitability estimates, quote-only shipping, customer and order management, shipping fulfillment safeguards, QR workflows, automatic filament deal search, authorized Etsy/eBay order snapshots, and business analytics. Marketplace synchronization remains intentionally unconfigured until the operator supplies approved developer credentials and OAuth consent. Etsy and eBay data is read-only and never purchases postage or creates a Bambuddy sale automatically.

### Manual deployment checklist

1. Confirm the printer is idle or that the operator accepts an application restart during an active print. Bambuddy reconnects to the printer and restores active-print state after startup, but do not begin a migration during a critical print step.
2. From the deployment host, create a PostgreSQL dump and copy `/opt/bambuddy-config/.env` and the application data volume to a protected backup directory. Record the current image digest as the rollback target.
3. Set `BAMBUDDY_IMAGE` in the external compose override to the pinned digest above. Keep secrets, marketplace credentials, and the encryption key outside Git.
4. Run `docker pull ghcr.io/austindever/bambuddy-custom@sha256:0e713547a529df41f6b2cd1b05ba30c879ede1904d5da38614322543cc75e1b5` followed by `bambuddy-compose up -d --no-build`.
5. Verify `bambuddy-compose ps`, the health endpoint, application logs, PostgreSQL connectivity, the Business catalog, Filament Deals search panel, QR lookup, order list, and analytics summary/export. Confirm an existing printer reconnects before dispatching any new job.

### Smoke-test coverage

- Create and archive a catalog product, link a library file/plate, adjust finished stock, and inspect the audit history.
- Calculate a product estimate with material, electricity, wear, labor, packaging, shipping, marketplace fees, waste allowance, and quantity; confirm cents and margin remain stable after reload.
- Request shipping quotes in test mode, compare rates, and verify no label purchase occurs without explicit confirmation.
- Create a manual customer order, transition it transactionally, scan a valid opaque QR token, and reject an unknown token.
- Run a read-only filament lookup and verify that a received spool is added only after landed-cost confirmation.
- Review Etsy/eBay connection status with no credentials configured, confirm manual fallback remains available, and never paste tokens into logs.
- Filter analytics by date, channel, SKU, and cancelled state; compare estimated versus realized freight and download the privacy-safe CSV.

### Rollback

If the smoke test fails, stop the application, restore the previous `BAMBUDDY_IMAGE` digest, and start with `bambuddy-compose up -d --no-build`. Keep the database dump and volume backup. Restore the database only when the previous image cannot read a migration introduced by the new image. Do not delete named volumes or run destructive schema commands. After rollback, verify printer reconnection and the health endpoint before resuming prints.

This guide is operational documentation, not a claim that live Etsy/eBay credentials, marketplace approval, or production EasyPost access have been verified. Those external prerequisites remain the operator's responsibility.
