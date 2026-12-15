# Contributing to Shopify Integration

Thank you for your help. This page tells you how to set up the app, how to test a change, and how to send it.

Everyone who takes part must follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Set Up

You need a bench with Frappe and ERPNext v16, and a site for tests.

1. Get the app:

   ```bash
   bench get-app https://github.com/UnifyXperts/Shopify_Integration --branch develop
   ```

2. Install the app on the test site:

   ```bash
   bench --site <site> install-app shopify_integration
   bench --site <site> set-config allow_tests true
   ```

3. Install the code checks:

   ```bash
   pip install pre-commit
   pre-commit install
   ```

The first test run sets up the site. On a new site, it completes the setup wizard with the company `_Test Shopify Company` in USD. On a site that is set up already, it adds only that company. It also adds the Shopify Marketplace, the warehouses and the accounts that the tests use.

## Make a Change

- Start a branch from `develop`.
- Keep the default small. A new feature is an option in **Shopify Integration Settings**, and the option is off by default. Put the field in the tab and the section of its subject.
- Put a custom field of another doctype in the `shopify_integration/shopify_integration/custom` folder, with the module `Shopify Integration`.
- Add or change a test for each change. A bug fix gets a test that fails without the fix.
- Change the user guide in the [wiki](https://github.com/UnifyXperts/Shopify_Integration/wiki) when the change affects users. Say in the pull request which pages you changed.
- Make one commit for each logical change.

## Test

Run all the tests:

```bash
bench --site <site> run-tests --app shopify_integration
```

Run one module:

```bash
bench --site <site> run-tests --app shopify_integration --module shopify_integration.tests.test_order_import
```

The tests do not call Shopify. They use the sample orders in `shopify_integration/tests/shopify_payloads.py`.

Run the code checks before you push:

```bash
pre-commit run --all-files
```

## Send a Pull Request

1. Push your branch, and open a pull request to `develop`.
2. Start the title with a conventional commit type: `feat`, `fix`, `perf`, `refactor`, `docs`, `style`, `test`, `build`, `ci`, `chore` or `revert`. For example: `fix: keep the discount of a partial Delivery Note`.
3. Say what changes for the user, and how you tested it.

CI runs the code checks, the Frappe semgrep rules and all the tests. A maintainer merges the pull request after they pass.

## Releases

`develop` goes to `version-16` in a release pull request. A release reads the commit types:

- `fix:` gives a patch version.
- `feat:` gives a minor version.
- `feat!:`, or a `BREAKING CHANGE:` footer, gives a major version. Explain the change in the footer.
- The other types give no release.

After a release, the Marketplace workflow opens a pull request on `frappe/marketplace`. It lists the new version in Frappe's app registry, which Pilot reads. The registry checks the release and merges the pull request.

## Security

Do not report a security problem in a public issue. See [SECURITY.md](SECURITY.md).
