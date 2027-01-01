# release-tools

[![.github/workflows/test.yml](https://github.com/python/release-tools/actions/workflows/test.yml/badge.svg)](https://github.com/python/release-tools/actions/workflows/test.yml)

Scripts for making CPython releases.

## Starting the Windows build via the API

`run_release.py` can start the Windows build on
[Azure Pipelines](https://dev.azure.com/Python/cpython/_build?definitionId=21)
for you, instead of you clicking through the web UI. This needs an Azure DevOps
personal access token (PAT), created in your user settings:

1. Go to https://dev.azure.com/Python/_usersSettings/tokens (or the user
   settings icon at the top right, then "Personal access tokens").
2. Click "New Token".
3. Give it a name, set Organization to python, and pick an expiration (the
   maximum is one year).
4. Under Scopes, choose "Custom defined" and tick only Build → "Read & execute".
5. Click "Create" and copy the token, it is only shown once.

Then make it available to the script as `AZURE_DEVOPS_EXT_PAT`, for example
using [direnv](https://hugovk.dev/blog/2025/secrets-in-env-vars/).

If you leave the variable unset, the script prompts for the token.
