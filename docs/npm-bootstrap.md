# Set up npm trusted publishing

Run `npm-bootstrap` once for each new npm package you want to release from GitHub Actions. npm needs an existing package before you can add a trusted publisher, so the command first publishes a public `0.0.0` placeholder. If the package exists, it goes straight to adding the publisher.

Use npm 11.15.0 or later and a terminal with access to a browser. Sign in with an npm account that has two-factor authentication enabled and permission to publish the package.

```bash
npm-bootstrap @example/widget example/widget
```

Supply the npm package name and the GitHub repository in `owner/repository` form. The workflow defaults to `release.yml`. To use another workflow, pass its filename under `.github/workflows` as the third argument, such as `publish.yml`.

Approve the login and any publish or publisher requests from npm in the browser. On exit, the command attempts to sign out and removes its temporary npm configuration. The npm login session expires within two hours if sign-out fails.

Run the first release through the workflow within two days, before npm expires the unused publisher. If the placeholder was published but adding the publisher failed, rerun the command once npm lists the package. If npm reports that a publisher already exists, check whether it points to the intended workflow in the package's npm access settings.

The command exits with status 0 on success, 2 for invalid usage or a missing terminal, and a nonzero status for installation, npm or setup errors. Tests can set `NPM_BOOTSTRAP_REGISTRY` to override the default registry, `https://registry.npmjs.org/`.

See [First-publish bootstrap for npm](https://intentional.foo/docs/release/adopt/#first-publish-bootstrap-for-npm) for the release process.
